"""Exploratory position opt-in, provenance, isolation, common populations and reporting."""
import asyncio
import contextlib
import copy
import io
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

from app import cli
from app.prediction.backtest import BacktestIntegrityError, format_report, run_backtest
from app.prediction.event_based import EventBased
from app.prediction.interface import freeze, row_key
from app.prediction.position_evaluation import (
    RETROSPECTIVE_SOURCE, CurrentSeasonPool, ExploratoryEventBased, PoolPosition,
    format_position_evaluation, load_current_season_pool, retrospective_view, run_position_evaluation,
)
from app.prediction.registry import MODELS
from app.repositories.fantasy import FantasyRepository
from tests.db.fake_mongo import FakeDatabase
from tests.test_event_based import D, S, candidates, data, training


def historical_data():
    inputs = data()
    inputs.features = [{
        **r, "position_code": None if r["round_id"] == 1 else r["position_code"],
        "position_source": "unknown" if r["round_id"] == 1 else "current_season_pool",
        "provenance": {**r["provenance"], "pool_snapshot_synced_at": None},
    } for r in inputs.features]
    return inputs


def current_pool():
    return CurrentSeasonPool(S, {p: PoolPosition((p - 1) % 4 + 1, D + timedelta(days=100)) for p in range(1, 10)})


def viewed_training_and_candidates():
    inputs, _ = retrospective_view(historical_data(), current_pool(), allow_retrospective_positions=True)
    train = replace(training(), features=freeze([r for r in inputs.features if r["round_id"] < 4]))
    rows = [r for r in inputs.features if r["round_id"] == 4]
    return train, rows


class PositionPolicyTest(unittest.TestCase):
    def test_explicit_opt_in_required_everywhere(self):
        with self.assertRaises(ValueError):
            ExploratoryEventBased()
        with self.assertRaises(ValueError):
            retrospective_view(historical_data(), current_pool())
        with self.assertRaises(ValueError):
            run_position_evaluation(historical_data(), pool=current_pool())
        with self.assertRaises(ValueError):
            run_position_evaluation(historical_data(), allow_retrospective_positions=True)
        with self.assertRaises(ValueError):
            PoolPosition(8, D)

    def test_overlay_labels_future_capture_and_preserves_every_other_field(self):
        inputs = historical_data()
        before = copy.deepcopy(inputs)
        viewed, summary = retrospective_view(inputs, current_pool(), allow_retrospective_positions=True)
        self.assertEqual(inputs, before)
        self.assertEqual(viewed.targets, before.targets)
        self.assertEqual(viewed.appearances, before.appearances)
        for original, row in zip(inputs.features, viewed.features):
            self.assertEqual(row["position_source"], RETROSPECTIVE_SOURCE)
            provenance = row["exploratory_position_provenance"]
            self.assertEqual(provenance["quality"], "retrospective_unverified")
            self.assertGreater(provenance["captured_at"], row["cutoff_at"])
            self.assertEqual(provenance["original_position_source"], original["position_source"])
            for key, value in original.items():
                if key not in {"position_code", "position_source"}:
                    self.assertEqual(row[key], value)
        self.assertEqual(summary["feature_counts"]["retrospective_position"], len(inputs.features))
        self.assertIn("NOT fully leakage-free", summary["warning"])

    def test_no_cross_season_filling_and_no_assumed_or_tactical_position_use(self):
        inputs = historical_data()
        older = dict(inputs.features[0], season_id=2, position_code=None, position_code_assumed=4)
        missing = dict(inputs.features[0], player_id=99, position_code=None,
                       position_code_assumed=2, formation_position=3)
        inputs.features = [older, missing]
        viewed, summary = retrospective_view(inputs, current_pool(), allow_retrospective_positions=True)
        self.assertEqual(viewed.features, inputs.features)
        self.assertEqual(summary["feature_counts"]["no_same_season_pool_position"], 2)

    def test_verified_positions_are_not_overwritten_by_current_pool(self):
        inputs = data()
        different = CurrentSeasonPool(S, {p: PoolPosition(4, D + timedelta(days=100)) for p in range(1, 10)})
        viewed, summary = retrospective_view(inputs, different, allow_retrospective_positions=True)
        self.assertEqual(inputs.features, viewed.features)
        self.assertEqual(summary["feature_counts"]["preserved_pre_cutoff_position"], len(inputs.features))

    def test_strict_model_still_rejects_retrospective_positions(self):
        train, rows = viewed_training_and_candidates()
        strict = EventBased()
        strict.fit(train)
        self.assertTrue(all(v is None for v in strict.predict(rows).values()))
        self.assertEqual(strict.fit_summary["point_in_time_position_appearances"], 0)
        exploratory = ExploratoryEventBased(allow_retrospective_positions=True)
        exploratory.fit(train)
        self.assertTrue(all(v is not None for v in exploratory.predict(rows).values()))
        self.assertEqual(exploratory.fit_summary["point_in_time_position_appearances"], 0)
        self.assertGreater(exploratory.fit_summary["retrospective_position_appearances"], 0)
        self.assertTrue(all(e["position_quality"] == "retrospective_unverified" for e in exploratory.explanations.values()))
        self.assertEqual(MODELS["event_v3"]().version, "3.0+9346222839")
        self.assertTrue(exploratory.version.startswith("3.1-exploratory+"))

    def test_real_pre_cutoff_positions_remain_verified_in_exploratory_summary(self):
        model = ExploratoryEventBased(allow_retrospective_positions=True)
        model.fit(training())
        model.predict(candidates())
        self.assertGreater(model.fit_summary["point_in_time_position_appearances"], 0)
        self.assertEqual(model.fit_summary["retrospective_position_appearances"], 0)
        self.assertTrue(all(e["position_quality"] == "pre_cutoff_verified" for e in model.explanations.values()))

    def test_exploratory_opt_in_does_not_allow_future_events(self):
        train, rows = viewed_training_and_candidates()
        model = ExploratoryEventBased(allow_retrospective_positions=True)
        with self.assertRaises(BacktestIntegrityError):
            model.fit(replace(train, fixtures=(dict(train.fixtures[0], kickoff=train.cutoff_at),)))
        model.fit(train)
        with self.assertRaises(BacktestIntegrityError):
            model.predict([dict(rows[0], max_source_kickoff=rows[0]["cutoff_at"])])

    def test_pool_fingerprint_tracks_position_and_capture_changes(self):
        inputs = historical_data()
        _, before = retrospective_view(inputs, current_pool(), allow_retrospective_positions=True)
        positions = dict(current_pool().positions)
        positions[1] = PoolPosition(2, D + timedelta(days=100))
        _, changed = retrospective_view(inputs, CurrentSeasonPool(S, positions), allow_retrospective_positions=True)
        self.assertNotEqual(before["pool_fingerprint"], changed["pool_fingerprint"])


class ComparisonTest(unittest.TestCase):
    def test_default_strict_and_exploratory_common_population_and_abstentions(self):
        inputs = historical_data()
        original = copy.deepcopy(inputs)
        default = run_position_evaluation(inputs)
        self.assertEqual(set(default["reports"]), {"strict"})
        self.assertFalse(default["allow_retrospective_positions"])
        result = run_position_evaluation(inputs, pool=current_pool(), allow_retrospective_positions=True)
        self.assertEqual(inputs, original)
        self.assertEqual(result["reports"]["strict"], default["reports"]["strict"])
        strict, exploratory = result["reports"]["strict"], result["reports"]["exploratory"]
        self.assertEqual(strict["evaluation_mode"], "strict")
        self.assertEqual(exploratory["evaluation_mode"], "exploratory_retrospective_unverified")
        self.assertEqual(strict["aggregate"]["event_v3"]["verified"]["coverage"]["predicted"], 0)
        self.assertEqual(len(exploratory["models"]), 7)  # two references and five isolated event configurations
        common = exploratory["common_population"]["verified"]
        self.assertEqual({metrics["n"] for metrics in common.values()}, {24})
        self.assertEqual(result["comparison_populations"]["exploratory"]["verified"]["common_predicted"], 24)
        for name, groups in strict["aggregate"].items():
            a = groups["verified"]
            self.assertEqual(sum(a["abstentions"].values()), a["coverage"]["eligible"] - a["coverage"]["predicted"])
        self.assertIn("abstain_position_not_point_in_time", strict["aggregate"]["event_v3"]["verified"]["abstentions"])
        for name in ("wa_uefa_v1_1", "rf_uefa_v2_0"):
            self.assertEqual(strict["aggregate"][name], exploratory["aggregate"][name])
        self.assertTrue(any("NOT fully leakage-free" in warning for warning in exploratory["limitations"]))
        self.assertIn("EXPLORATORY", "\n".join(format_report(exploratory)))
        self.assertIn("abstentions", "\n".join(format_position_evaluation(result)))
        self.assertEqual(result, run_position_evaluation(inputs, pool=current_pool(), allow_retrospective_positions=True))

    def test_generic_framework_marks_exploratory_model_even_outside_comparison_command(self):
        viewed, _ = retrospective_view(historical_data(), current_pool(), allow_retrospective_positions=True)
        report = run_backtest(viewed, {"test_exploratory": lambda: ExploratoryEventBased(allow_retrospective_positions=True)})
        self.assertEqual(report["evaluation_mode"], "exploratory_retrospective_unverified")
        self.assertTrue(report["models"][0]["is_exploratory"])
        self.assertIn("EXPLORATORY", "\n".join(format_report(report)))

    def test_future_pool_changes_only_exploratory_not_strict_results(self):
        inputs = historical_data()
        first = run_position_evaluation(inputs, pool=current_pool(), allow_retrospective_positions=True)
        changed_pool = CurrentSeasonPool(S, {p: PoolPosition(4, D + timedelta(days=200)) for p in range(1, 10)})
        second = run_position_evaluation(inputs, pool=changed_pool, allow_retrospective_positions=True)
        self.assertEqual(first["reports"]["strict"], second["reports"]["strict"])
        self.assertNotEqual(first["position_overlay"]["pool_fingerprint"], second["position_overlay"]["pool_fingerprint"])
        self.assertNotEqual(first["reports"]["exploratory"]["aggregate"], second["reports"]["exploratory"]["aggregate"])


class ReadOnlyCommandTest(unittest.TestCase):
    def test_pool_loader_reads_only_current_in_pool_records(self):
        db = FakeDatabase()
        for doc in ({"id": S, "is_current": True}, {"id": 8, "is_current": False}):
            asyncio.run(db.seasons.insert_one(doc))
        for doc in ({"id": 1, "season_id": S, "position_code": 2, "in_pool": True, "synced_at": D},
                    {"id": 2, "season_id": 8, "position_code": 4, "in_pool": True},
                    {"id": 3, "season_id": S, "position_code": 4, "in_pool": False},
                    {"id": 4, "season_id": S, "position_code": None, "in_pool": True}):
            asyncio.run(db.players.insert_one(doc))
        before = {name: copy.deepcopy(c.docs) for name, c in db._collections.items()}
        for collection in before:
            for operation in ("bulk_write", "update_many", "delete_many", "insert_one", "create_indexes"):
                db.fail_on[f"{collection}.{operation}"] = RuntimeError("position evaluation must not write")
        pool = asyncio.run(load_current_season_pool(FantasyRepository(db)))
        self.assertEqual(pool.season_id, S)
        self.assertEqual(dict(pool.positions), {1: PoolPosition(2, D)})
        self.assertEqual(pool.excluded_unknown_positions, 1)
        self.assertEqual(before, {name: c.docs for name, c in db._collections.items()})

    def test_pool_loader_requires_unambiguous_current_season(self):
        with self.assertRaises(BacktestIntegrityError):
            asyncio.run(load_current_season_pool(FantasyRepository(FakeDatabase())))

    def test_cli_defaults_strict_opt_in_is_explicit_and_write_flag_is_absent(self):
        with mock.patch.object(cli, "run_position_evaluation_command", new_callable=mock.AsyncMock) as command:
            command.return_value = 0
            self.assertEqual(cli.main(["backtest-positions"]), 0)
            command.assert_awaited_once_with(False, None, 11, None)
            command.reset_mock()
            self.assertEqual(cli.main(["backtest-positions", "--allow-retrospective-positions", "--seasons", "12"]), 0)
            command.assert_awaited_once_with(True, [12], 11, None)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            cli.main(["backtest-positions", "--write"])
        self.assertEqual(exc.exception.code, 2)
