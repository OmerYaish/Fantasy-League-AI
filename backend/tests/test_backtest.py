"""Walk-forward backtesting framework: splits, leakage, target quality, metrics, reproducibility."""
import asyncio
import math
import unittest
from datetime import datetime, timedelta

from app.prediction.backtest import (
    BACKTEST_COLLECTION,
    BacktestInputs,
    BacktestIntegrityError,
    run_backtest,
    write_report,
)
from app.prediction.baselines import ConstantMeanDummy, PlayerMeanDummy
from app.prediction.interface import row_key
from app.prediction.metrics import average_ranks, mae, rmse, spearman, top_k
from app.repositories.fantasy import FantasyRepository
from tests.db.fake_mongo import FakeDatabase

V = "pd_test"
D1 = datetime(2026, 9, 8, 19, 45)
CUTOFFS = {1: D1, 2: D1 + timedelta(days=7), 3: D1 + timedelta(days=14)}
SEASON = 12


def feature(rnd, pid, team=1, apps=1, **extra):
    cutoff = CUTOFFS[rnd]
    return {"dataset_version": V, "season_id": SEASON, "round_id": 100 + rnd, "round_index": rnd, "player_id": pid, "team_id": team,
            "cutoff_at": cutoff, "max_source_kickoff": cutoff - timedelta(days=3) if rnd > 1 else None,
            "apps": apps, "prev_apps": 0, "position_code": None, "position_source": "unknown", "availability_source": "not_captured_before_cutoff",
            "price": None, "injured_status_code": None, "expelled_status_code": None, "missing_status_code": None,
            "provenance": {"pool_snapshot_synced_at": None}, "team_uefa_point_in_time": False, **extra}


def target(rnd, pid, points, quality="reconstructed_validated_rules", verified=True, **extra):
    return {"dataset_version": V, "season_id": SEASON, "round_id": 100 + rnd, "round_index": rnd, "player_id": pid,
            "target_points": points, "target_quality": quality, "scoring_rules_verified": verified,
            "appeared": quality != "no_appearance", "in_feature_universe": True, **extra}


POINTS = {1: {1: 2, 2: 6, 3: 0}, 2: {1: 4, 2: 8, 3: 1}, 3: {1: 3, 2: 9, 3: 2}}


def inputs(**overrides) -> BacktestInputs:
    feats = [feature(r, p) for r in (1, 2, 3) for p in (1, 2, 3)]
    tgts = [target(r, p, POINTS[r][p]) for r in (1, 2, 3) for p in (1, 2, 3)]
    last = {(SEASON, 100 + r): CUTOFFS[r] + timedelta(hours=2) for r in (1, 2, 3)}
    data = dict(features=feats, targets=tgts, last_kickoff=last, duplicate_identities=[], dataset_version=V)
    data.update(overrides)
    return BacktestInputs(**data)


class SpyModel:
    """Records what it is given; predicts the matchday index (deterministic) or abstains."""

    name, version, description, is_framework_dummy = "spy", "1", "test spy", True
    calls: list = []

    def __init__(self, abstain=()):
        self.abstain = set(abstain)

    def fit(self, training):
        SpyModel.calls.append({"cutoff": training.cutoff_at, "matchdays": [m.round_index for m in training.matchdays],
                               "targets": [row_key(t) for t in training.targets], "empty": training.is_empty})

    def predict(self, rows):
        SpyModel.calls[-1]["rows"] = [dict(r) for r in rows]
        return {row_key(r): (None if r["player_id"] in self.abstain else float(r["player_id"])) for r in rows}


def by_md(report):
    return {m["round_index"]: m for m in report["matchdays"]}


class ChronologicalSplitTest(unittest.TestCase):
    def setUp(self):
        SpyModel.calls = []

    def test_training_contains_only_completed_earlier_matchdays(self):
        report = run_backtest(inputs(), {"spy": SpyModel})
        self.assertEqual([c["matchdays"] for c in SpyModel.calls], [[], [1], [1, 2]])
        for call in SpyModel.calls:
            for key in call["targets"]:
                self.assertLess(CUTOFFS[key[1] - 100], call["cutoff"])  # no target of the evaluated matchday or later
        self.assertTrue(by_md(report)[1]["cold_start"])
        self.assertFalse(by_md(report)[2]["cold_start"])

    def test_matchday_still_running_at_the_cutoff_is_not_training_data(self):
        data = inputs()
        data.last_kickoff[(SEASON, 101)] = CUTOFFS[2] - timedelta(hours=1)  # its last match kicks off 1 h before round 2
        run_backtest(data, {"spy": SpyModel})
        self.assertEqual([c["matchdays"] for c in SpyModel.calls], [[], [], [1, 2]])

    def test_models_never_see_prices_and_get_read_only_rows(self):
        data = inputs()
        run_backtest(data, {"spy": SpyModel})
        self.assertTrue(all("price" not in r for c in SpyModel.calls for r in c["rows"]))

    def test_future_targets_do_not_change_earlier_results(self):
        base = run_backtest(inputs(), {"m": PlayerMeanDummy})
        data = inputs()
        data.targets = [dict(t, target_points=50) if t["round_index"] == 3 else t for t in data.targets]
        changed = run_backtest(data, {"m": PlayerMeanDummy})
        for r in (1, 2):
            self.assertEqual(by_md(base)[r]["models"], by_md(changed)[r]["models"])
        self.assertNotEqual(by_md(base)[3]["models"], by_md(changed)[3]["models"])


class IntegrityTest(unittest.TestCase):
    def assertRejected(self, data, pattern):
        with self.assertRaisesRegex(BacktestIntegrityError, pattern):
            run_backtest(data, {"m": ConstantMeanDummy})

    def test_source_event_at_or_after_cutoff(self):
        data = inputs()
        data.features[4]["max_source_kickoff"] = data.features[4]["cutoff_at"]
        self.assertRejected(data, "at or after the cutoff")

    def test_inconsistent_cutoff_and_version_and_duplicates(self):
        data = inputs()
        data.features[4]["cutoff_at"] += timedelta(hours=1)
        self.assertRejected(data, "several cutoffs")
        data = inputs()
        data.features[4]["dataset_version"] = "other"
        self.assertRejected(data, "dataset version")
        data = inputs()
        data.features.append(dict(data.features[4]))
        self.assertRejected(data, "duplicate feature rows")

    def test_retrospective_pool_values_are_not_accepted_as_pre_cutoff(self):
        data = inputs()
        late = data.features[4]["cutoff_at"] + timedelta(days=1)
        data.features[4].update(position_code=2, position_source="pool_snapshot_before_cutoff", provenance={"pool_snapshot_synced_at": late})
        self.assertRejected(data, "position labelled pre-cutoff")
        data = inputs()
        data.features[4].update(price=5.0, availability_source="current_pool")
        self.assertRejected(data, "price/availability without a pre-cutoff pool snapshot")

    def test_incomplete_split(self):
        data = inputs()
        data.targets = [t for t in data.targets if not (t["round_index"] == 2 and t["player_id"] == 3)]
        self.assertRejected(data, "incomplete split")

    def test_bad_model_output(self):
        class Outside(ConstantMeanDummy):
            def predict(self, rows):
                return {(SEASON, 999, 1): 1.0}

        class NotFinite(ConstantMeanDummy):
            def predict(self, rows):
                return {row_key(r): math.nan for r in rows}

        for model, pattern in ((Outside, "outside the evaluated population"), (NotFinite, "non-finite")):
            with self.assertRaisesRegex(BacktestIntegrityError, pattern):
                run_backtest(inputs(), {"m": model})


class TargetQualityAndPopulationTest(unittest.TestCase):
    def test_excluded_categories_never_enter_accuracy(self):
        data = inputs()
        data.targets = [t for t in data.targets if t["round_index"] != 2] + [
            target(2, 1, None, "provisional_assumed_position", verified=False, provisional_points=7),
            target(2, 2, None, "unavailable", verified=False),
            target(2, 3, 0, "no_appearance_lineup_incomplete"),
        ]
        report = run_backtest(data, {"m": ConstantMeanDummy})
        md = by_md(report)[2]
        self.assertEqual(md["population"]["groups"], {"excluded_lineup_doubt": 1, "excluded_provisional": 1, "excluded_unavailable": 1})
        self.assertEqual(md["models"]["m"]["coverage"]["verified"]["eligible"], 0)
        self.assertEqual(report["exclusions"]["excluded_provisional"], 1)

    def test_historical_rules_unverified_reported_separately(self):
        data = inputs()
        data.targets = [dict(t, target_quality="reconstructed_rules_unverified", scoring_rules_verified=False) if t["round_index"] == 3 else t
                        for t in data.targets]
        md = by_md(run_backtest(data, {"m": PlayerMeanDummy}))[3]
        self.assertEqual(md["population"]["groups"], {"historical_rules_unverified": 3})
        self.assertEqual(md["models"]["m"]["groups"]["verified"]["n"], 0)
        self.assertEqual(md["models"]["m"]["groups"]["historical_rules_unverified"]["n"], 3)

    def test_cold_start_abstention_lowers_coverage_and_is_not_scored_as_zero(self):
        md = by_md(run_backtest(inputs(), {"m": ConstantMeanDummy}))[1]
        self.assertEqual(md["models"]["m"]["coverage"]["verified"], {"eligible": 3, "predicted": 0, "rate": 0.0})
        self.assertIsNone(md["models"]["m"]["groups"]["verified"]["mae"])

    def test_same_population_individual_and_common_metrics(self):
        SpyModel.calls = []
        report = run_backtest(inputs(), {"all": SpyModel, "partial": lambda: SpyModel(abstain={3})})
        md = by_md(report)[2]
        self.assertEqual(md["models"]["all"]["coverage"]["verified"]["predicted"], 3)
        self.assertEqual(md["models"]["partial"]["coverage"]["verified"]["predicted"], 2)
        self.assertEqual(md["common_population"]["verified"]["n"], 2)
        self.assertEqual(md["common_population"]["verified"]["excluded_vs_population"], 1)
        # predictions are player ids (1, 2, 3); actual round 2: 4, 8, 1
        self.assertAlmostEqual(md["models"]["all"]["groups"]["verified"]["mae"], (3 + 6 + 2) / 3)
        self.assertAlmostEqual(md["common_population"]["verified"]["per_model"]["all"]["mae"], (3 + 6) / 2)

    def test_duplicate_identities_and_stale_pool_entries(self):
        data = inputs()
        data.features.append(feature(2, 9, apps=0))
        data.targets.append(target(2, 9, 0, "no_appearance"))
        data.features.append(feature(2, 8, missing_status_code=2, availability_source="pool_snapshot_before_cutoff",
                                     provenance={"pool_snapshot_synced_at": CUTOFFS[2] - timedelta(days=1)}))
        data.targets.append(target(2, 8, 0, "no_appearance"))
        data.duplicate_identities = [frozenset({1, 9})]
        md = by_md(run_backtest(data, {"m": ConstantMeanDummy}))[2]
        self.assertEqual(md["population"]["excluded"], {"stale_pool_entry": 1, "duplicate_identity": 1})
        self.assertEqual(md["population"]["eligible"], 3)

    def test_skipped_matchdays_and_no_history_segment(self):
        data = inputs()
        data.features = [f for f in data.features if f["round_index"] != 1]
        data.features.append(feature(2, 7, apps=0))
        data.targets.append(target(2, 7, 0, "no_appearance"))
        data.features.append(dict(feature(3, 1), round_id=104, round_index=4, cutoff_at=CUTOFFS[3] + timedelta(days=7),
                                  max_source_kickoff=CUTOFFS[3]))
        data.last_kickoff[(SEASON, 104)] = CUTOFFS[3] + timedelta(days=7)
        report = run_backtest(data, {"m": PlayerMeanDummy})
        self.assertEqual([(s["round_index"], s["reason"]) for s in report["skipped_matchdays"]], [(1, "no_feature_rows"), (4, "no_targets_yet")])
        md = by_md(report)[2]
        self.assertEqual(md["population"]["no_prior_history"], 1)
        self.assertEqual(md["training"]["matchdays"], 1)  # round 1 targets are still training data
        self.assertEqual(set(md["models"]["m"]["segments"]["verified"]), {"current_only", "no_prior_history"})

    def test_positions_reported_as_verified_only_from_pre_cutoff_snapshots(self):
        data = inputs()
        snap = CUTOFFS[2] - timedelta(days=1)
        data.features = [dict(f, position_code=4, position_source="pool_snapshot_before_cutoff", provenance={"pool_snapshot_synced_at": snap})
                         if f["round_index"] == 2 and f["player_id"] == 1 else
                         dict(f, position_code=3, position_source="current_season_pool") if f["round_index"] == 2 else f
                         for f in data.features]
        md = by_md(run_backtest(data, {"m": PlayerMeanDummy}))[2]
        self.assertEqual(set(md["models"]["m"]["positions"]["verified"]), {"verified:4", "retrospective_same_season:3"})


class MetricsTest(unittest.TestCase):
    def test_mae_rmse(self):
        self.assertEqual(mae([1, 2, 3], [2, 2, 5]), 1.0)
        self.assertAlmostEqual(rmse([1, 2, 3], [2, 2, 5]), math.sqrt(5 / 3))
        self.assertIsNone(mae([], []))

    def test_spearman(self):
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertEqual(average_ranks([5, 1, 5, 3]), [3.5, 1.0, 3.5, 2.0])
        # ranks pred [1,2,3,4], actual [1.5,1.5,3,4]: Pearson of ranks = 0.9486832981
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [0, 0, 5, 9]), 0.9486832981, places=9)
        self.assertIsNone(spearman([1, 1, 1], [1, 2, 3]))  # constant prediction: undefined
        self.assertIsNone(spearman([1, 2], [1, 2]))

    def test_top_k(self):
        # predicted top 2 = keys c (9) and a (5, tie with d broken by key); actual: a 1, b 7, c 7, d 2
        r = top_k([5, 3, 9, 5], [1, 7, 7, 2], ["a", "b", "c", "d"], 2)
        self.assertEqual((r["precision"], r["points"], r["best_points"]), (0.5, 8, 14))
        self.assertAlmostEqual(r["capture"], 8 / 14)
        self.assertIsNone(top_k([1], [1], ["a"], 2))


class ReproducibilityAndStorageTest(unittest.TestCase):
    def test_same_inputs_same_report(self):
        a = run_backtest(inputs(), {"m": PlayerMeanDummy}, generated_at=datetime(2026, 1, 1))
        b = run_backtest(inputs(), {"m": PlayerMeanDummy}, generated_at=datetime(2026, 2, 2))
        self.assertEqual(a["report_fingerprint"], b["report_fingerprint"])
        self.assertEqual(a["input_fingerprint"], b["input_fingerprint"])

    def test_dummies_are_labelled_as_framework_dummies(self):
        report = run_backtest(inputs(), {"c": ConstantMeanDummy, "p": PlayerMeanDummy})
        self.assertTrue(all(m["is_framework_dummy"] for m in report["models"]))

    def test_write_report_only_touches_backtest_runs(self):
        db = FakeDatabase()
        db["prediction_targets"].docs.append({"_id": 1, "x": 1})
        report = run_backtest(inputs(), {"m": PlayerMeanDummy}, generated_at=datetime(2026, 1, 1))
        asyncio.run(write_report(FantasyRepository(db), report, datetime(2026, 1, 1)))
        asyncio.run(write_report(FantasyRepository(db), report, datetime(2026, 1, 2)))
        self.assertEqual(len(db[BACKTEST_COLLECTION].docs), 1)
        self.assertEqual(db["prediction_targets"].docs, [{"_id": 1, "x": 1}])


if __name__ == "__main__":
    unittest.main()
