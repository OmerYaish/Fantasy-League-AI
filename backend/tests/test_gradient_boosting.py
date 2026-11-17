"""Boosting feature provenance, supervised fitting, chronology, ablations and serialization."""
import asyncio
import contextlib
import copy
import io
import math
import pickle
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

from app import cli
from app.prediction.backtest import BacktestIntegrityError, run_backtest
from app.prediction.gradient_boosting import EXPERIMENTS, GradientBoosting, GradientBoostingConfig
from app.prediction.gradient_evaluation import format_gradient_evaluation, run_gradient_evaluation
from app.prediction.gradient_features import FeatureEncoder
from app.prediction.interface import freeze, row_key
from app.prediction.position_evaluation import CurrentSeasonPool, PoolPosition
from app.prediction.registry import GB_COMPARISON, MODELS
from tests.test_event_based import D, S, candidates, data, training

FAST = GradientBoostingConfig(max_iter=12, min_samples_leaf=2, min_training_rows=2)


def encoder(train=None, **options):
    return FeatureEncoder(train or training(), uefa=options.get("uefa", True),
                          appearance=options.get("appearance", True))


def assert_same_nan(test, first, second):
    test.assertEqual(len(first), len(second))
    for a, b in zip(first, second):
        test.assertTrue(a == b or math.isnan(a) and math.isnan(b), (a, b))


class SafeFeatureTest(unittest.TestCase):
    def test_retrospective_positions_availability_prices_and_targets_are_never_features(self):
        row = dict(candidates()[0], position_source="current_season_pool", position_code=2,
                   availability_source="current_pool", injured_status_code=1, price=100,
                   target_points=999, provisional_points_avg=999, position_code_assumed=4)
        enc = encoder()
        a = enc.transform([row])[0]
        changed = dict(row, position_code=4, injured_status_code=0, price=1, target_points=-999,
                       provisional_points_avg=-999, position_code_assumed=1, player_id=row["player_id"])
        assert_same_nan(self, a, enc.transform([changed])[0])
        self.assertTrue(math.isnan(enc.values(row)["position_2"]))
        self.assertTrue(math.isnan(enc.values(row)["injured_status_code"]))
        self.assertFalse(any("price" in name or "player_id" in name or "provisional" in name
                             for name in enc.feature_names))

    def test_verified_pool_fields_require_real_strictly_earlier_capture(self):
        row = copy.deepcopy(candidates()[0])
        row.update(injured_status_code=1)
        enc = encoder()
        self.assertEqual(enc.values(row)["position_1"], 1)
        self.assertEqual(enc.values(row)["injured_status_code"], 1)
        row["provenance"]["pool_snapshot_synced_at"] = row["cutoff_at"]
        self.assertTrue(math.isnan(enc.values(row)["position_1"]))
        self.assertTrue(math.isnan(enc.values(row)["injured_status_code"]))

    def test_missing_uefa_is_distinct_from_verified_zero_and_retrospective_values_are_masked(self):
        row = copy.deepcopy(candidates()[0])
        row.update(team_uefa_point_in_time=False, team_weighted_strength=999)
        enc = encoder()
        self.assertTrue(math.isnan(enc.values(row)["team_weighted_strength"]))
        row.update(team_uefa_point_in_time=True, team_weighted_strength=0, team_uefa_missing_ranking=True)
        self.assertEqual(enc.values(row)["team_weighted_strength"], 0)
        self.assertEqual(enc.values(row)["team_uefa_missing_ranking"], 1)
        zero = enc.transform([row])[0]
        row["team_weighted_strength"] = None
        missing = enc.transform([row])[0]
        index = enc.feature_names.index("team_weighted_strength__missing")
        self.assertEqual((zero[index], missing[index]), (0, 1))

    def test_multi_fixture_context_and_missing_opponent_are_not_silently_averaged_away(self):
        row = copy.deepcopy(candidates()[0])
        row["fixtures"] = [
            {"is_home": True, "neutral_venue_possible": False, "opp_uefa_point_in_time": True,
             "opp_weighted_strength": 10},
            {"is_home": False, "neutral_venue_possible": False, "opp_uefa_point_in_time": False,
             "opp_weighted_strength": 1000},
        ]
        values = encoder().values(row)
        self.assertEqual(values["home_fraction"], 0.5)
        self.assertTrue(math.isnan(values["opp_weighted_strength"]))

    def test_fixed_ablations_remove_whole_direct_feature_groups(self):
        self.assertFalse(any("uefa" in n or "weighted_strength" in n for n in encoder(uefa=False).raw_names))
        names = encoder(appearance=False).raw_names
        for name in ("apps", "prev_apps", "minutes_per_app", "form_last3_team_minutes",
                     "points_known_apps", "injured_status_code"):
            self.assertNotIn(name, names)
        self.assertIn("prev_points_avg_known", names)
        self.assertIn("goals_per_90", names)

    def test_missing_numeric_values_remain_nan_with_explicit_indicators(self):
        row = dict(candidates()[0], points_avg_known=None)
        enc = encoder()
        vector = enc.transform([row])[0]
        self.assertTrue(math.isnan(vector[enc.feature_names.index("points_avg_known")]))
        self.assertEqual(vector[enc.feature_names.index("points_avg_known__missing")], 1)
        row["points_avg_known"] = math.inf
        with self.assertRaises(BacktestIntegrityError):
            enc.transform([row])

    def test_goals_use_safe_asof_events_not_pdv1_position_dependent_counts(self):
        train = training()
        enc = encoder(train)
        early = next(r for r in train.features if r["round_id"] == 2 and r["player_id"] == 4)
        values = enc.values(early)
        self.assertEqual(values["goals_known_sum"], 2)  # not the six goals known by outer cutoff
        self.assertEqual(enc.values(dict(early, goals=999, goals_per_90=999))["goals_known_sum"], 2)
        mutated = tuple(dict(a, events={**a["events"], "goals": 999}) if a["round_id"] == 3 else dict(a)
                        for a in train.appearances)
        assert_same_nan(self, enc.transform([early])[0],
                        encoder(replace(train, appearances=freeze(mutated))).transform([early])[0])

    def test_unknown_event_counts_are_not_imputed_as_zero(self):
        train = training()
        unknown = freeze([{**a, "events": {**a["events"], "goals": None, "assists": None}} for a in train.appearances])
        enc = encoder(replace(train, appearances=unknown))
        values = enc.values(candidates()[0])
        self.assertTrue(math.isnan(values["goals_known_sum"]))
        self.assertEqual(values["goals_coverage"], 0)
        self.assertEqual(enc.values(dict(candidates()[0], apps=0))["goals_known_sum"], 0)
        incomplete = freeze([{**a, "events": {**a["events"], "goals": None,
                                              "goals_quality": "incomplete_or_unvalidated_goal_stream"}}
                             for a in train.appearances])
        self.assertTrue(math.isnan(encoder(replace(train, appearances=incomplete)).values(candidates()[0])["assists_known_sum"]))

    def test_event_prefixes_wait_for_result_delay_and_keep_previous_seasons_separate(self):
        train = training()
        row = dict(candidates()[3], cutoff_at=D+timedelta(hours=2), apps=1)
        enc = encoder(train)
        self.assertTrue(math.isnan(enc.events.features(row)["goals_known_sum"]))
        row["cutoff_at"] = D+timedelta(hours=3)
        self.assertEqual(enc.events.features(row)["goals_known_sum"], 2)
        old_at = D-timedelta(days=365)
        old_md = replace(train.matchdays[0], season_id=2, cutoff_at=old_at, last_kickoff=old_at)
        old_fixture = dict(train.fixtures[0], season_id=2, kickoff=old_at)
        old_app = dict(next(a for a in train.appearances if a["player_id"] == 4), season_id=2)
        train = replace(train, matchdays=(old_md, *train.matchdays),
                        fixtures=(*train.fixtures, old_fixture), appearances=(*train.appearances, old_app))
        values = encoder(train).values(dict(candidates()[3], prev_season_id=2, prev_apps=1))
        self.assertEqual(values["prev_goals_known_sum"], 2)
        self.assertEqual(values["goals_known_sum"], 6)

    def test_unfinished_or_out_of_split_event_history_is_rejected(self):
        train = training()
        for changes in ({"is_finished": False}, {"kickoff": train.cutoff_at}, {"round_id": 99}):
            fixture = {**train.fixtures[0], **changes}
            with self.assertRaises(BacktestIntegrityError):
                encoder(replace(train, fixtures=freeze([fixture, *map(dict, train.fixtures[1:])])))


class BoostingModelTest(unittest.TestCase):
    def fitted(self, config=FAST, train=None):
        model = GradientBoosting(config)
        model.fit(train or training())
        return model

    def test_supervised_learning_and_unseen_player_predictions_are_finite(self):
        train = training()
        features, targets = [], []
        for i in range(120):
            row = dict(train.features[0], player_id=1000+i, points_avg_known=float(i % 12))
            target = dict(train.targets[0], player_id=1000+i, target_points=float(i % 12) * 2)
            features.append(row)
            targets.append(target)
        model = self.fitted(train=replace(train, features=freeze(features), targets=freeze(targets)))
        rows = [dict(candidates()[0], player_id=1000, points_avg_known=x) for x in (0, 11)]
        low = model.predict([rows[0]])[row_key(rows[0])]
        high = model.predict([rows[1]])[row_key(rows[1])]
        self.assertGreater(high, low)
        unseen = dict(candidates()[0], player_id=99999, apps=0, prev_apps=0, points_avg_known=None,
                      prev_points_avg_known=None, minutes=None)
        self.assertTrue(math.isfinite(model.predict([unseen])[row_key(unseen)]))

    def test_sparse_and_empty_training_abstain_without_stale_fitted_state(self):
        model = self.fitted()
        empty = replace(training(), matchdays=(), features=(), targets=(), fixtures=(), appearances=())
        model.fit(empty)
        self.assertTrue(all(v is None for v in model.predict(candidates()).values()))
        self.assertEqual(model.fit_summary["training_rows"], 0)
        self.assertTrue(all(e["reason"] == "abstain_insufficient_training_targets"
                            for e in model.explanations.values()))
        self.assertEqual(model.predict([]), {})

    def test_provisional_unavailable_and_incomplete_lineup_targets_are_not_regression_labels(self):
        train = training()
        targets = [dict(t) for t in train.targets]
        for t, quality in zip(targets[:3], ("provisional_assumed_position", "unavailable", "no_appearance_lineup_incomplete")):
            t.update(target_quality=quality, target_points=99999)
        model = self.fitted(train=replace(train, targets=freeze(targets)))
        self.assertEqual(model.fit_summary["training_rows"], len(targets)-3)
        self.assertEqual(sum(model.fit_summary["excluded_training"].values()), 3)

    def test_two_stage_trains_only_appearing_labels_and_multiplies_probability_once(self):
        model = self.fitted(replace(FAST, two_stage=True))
        train = training()
        expected = sum(t["appeared"] for t in train.targets)
        self.assertEqual(model.fit_summary["training_rows"], expected)
        rows = candidates()
        predictions = model.predict(rows)
        for row in rows:
            e = model.explanations[row_key(row)]
            self.assertAlmostEqual(predictions[row_key(row)],
                                   max(0, e["regression_points"] * e["appearance_probability"]))

    def test_no_observed_appearances_cannot_train_conditional_points(self):
        train = training()
        train = replace(train, targets=freeze([{**t, "appeared": False} for t in train.targets]))
        model = self.fitted(replace(FAST, two_stage=True), train)
        self.assertTrue(all(v is None for v in model.predict(candidates()).values()))
        self.assertEqual(model.abstention, "abstain_insufficient_conditional_targets")

    def test_contradictory_nonappearance_points_are_not_false_classifier_labels(self):
        train = training()
        targets = freeze([dict(t, appeared=False, target_points=7) if i == 0 else dict(t)
                          for i, t in enumerate(train.targets)])
        model = self.fitted(replace(FAST, two_stage=True), replace(train, targets=targets))
        self.assertEqual(model.fit_summary["contradictory_nonappearance_labels_excluded"], 1)
        self.assertEqual(model.fit_summary["appearance_training_rows"], len(targets)-1)

    def test_negative_regression_predictions_use_explicit_output_floor(self):
        train = training()
        train = replace(train, targets=freeze([{**t, "target_points": -2} for t in train.targets]))
        model = self.fitted(train=train)
        self.assertEqual(set(model.predict(candidates()).values()), {0.0})
        self.assertTrue(all(e["nonnegative_floor_adjustment"] > 0 for e in model.explanations.values()))

    def test_reproducibility_serialization_and_training_order_independence(self):
        first = self.fitted()
        second = self.fitted(train=replace(training(), features=tuple(reversed(training().features)),
                                           targets=tuple(reversed(training().targets))))
        self.assertEqual(first.predict(candidates()), second.predict(candidates()))
        restored = pickle.loads(pickle.dumps(first))
        self.assertEqual(first.version, restored.version)
        self.assertEqual(first.predict(candidates()), restored.predict(candidates()))
        self.assertFalse(first.estimator.early_stopping)

    def test_constant_training_features_are_an_explicit_learned_intercept(self):
        train = training()
        features = freeze([dict(train.features[0], player_id=1000+i) for i in range(10)])
        targets = freeze([dict(train.targets[0], player_id=1000+i, target_points=float(i)) for i in range(10)])
        model = self.fitted(train=replace(train, features=features, targets=targets))
        self.assertEqual(model.fit_summary["fit_kind"], "intercept_only_no_variable_features")
        self.assertEqual(model.fit_summary["iterations"], 0)
        self.assertEqual(set(model.predict(candidates()).values()), {4.5})

    def test_prediction_ignores_retrospective_overlay_and_current_prices(self):
        model = self.fitted()
        rows = [dict(r, position_source="unknown", availability_source="not_captured_before_cutoff") for r in candidates()]
        before = model.predict(rows)
        changed = [dict(r, position_code=4, position_source="exploratory_current_season_pool", price=999,
                        target_points=999, team_weighted_strength=999, team_uefa_point_in_time=False) for r in rows]
        self.assertEqual(before, model.predict(changed))

    def test_training_and_prediction_cutoff_guards(self):
        train = training()
        for change in (
            {"targets": (*train.targets, dict(train.targets[0], round_id=99))},
            {"features": (*train.features, train.features[0])},
            {"matchdays": (*train.matchdays, replace(train.matchdays[-1], last_kickoff=train.cutoff_at))},
            {"features": (dict(train.features[0], cutoff_at=train.cutoff_at), *train.features[1:])},
        ):
            with self.assertRaises(BacktestIntegrityError):
                self.fitted(train=replace(train, **change))
        model = self.fitted()
        for row in (dict(candidates()[0], cutoff_at=train.cutoff_at+timedelta(days=1)),
                    dict(candidates()[0], max_source_kickoff=train.cutoff_at)):
            with self.assertRaises(BacktestIntegrityError):
                model.predict([row])

    def test_config_versioning_and_invalid_configs(self):
        versions = {MODELS[name]().version for name in EXPERIMENTS}
        self.assertEqual(len(versions), len(EXPERIMENTS))
        self.assertTrue(all(v.startswith("4.0+") for v in versions))
        for changes in ({"max_iter": 0}, {"max_bins": 256}, {"learning_rate": float("nan")},
                        {"two_stage": True, "appearance_features": False}):
            with self.assertRaises(ValueError):
                GradientBoostingConfig(**changes)


class WalkForwardBoostingTest(unittest.TestCase):
    def test_future_targets_do_not_change_earlier_fits_or_predictions(self):
        original = data()
        factories = {"gb": lambda: GradientBoosting(FAST)}
        first = run_backtest(original, factories)
        changed = copy.deepcopy(original)
        for target in changed.targets:
            if target["round_id"] == 4:
                target["target_points"] = 9999
        second = run_backtest(changed, factories)
        for a, b in zip(first["matchdays"][:3], second["matchdays"][:3]):
            self.assertEqual(a["models"], b["models"])
        summaries = first["models"][0]["fit_summaries"]
        self.assertEqual([s["training_rows"] for s in summaries], [0, 9, 18, 27])

    def test_verified_and_historical_targets_remain_separate(self):
        inputs = data()
        inputs.targets = [dict(t, scoring_rules_verified=False, target_quality="reconstructed_rules_unverified")
                          if t["round_id"] < 3 else t for t in inputs.targets]
        report = run_backtest(inputs, {"gb": lambda: GradientBoosting(FAST)})
        self.assertGreater(report["aggregate"]["gb"]["verified"]["n"], 0)
        self.assertGreater(report["aggregate"]["gb"]["historical_rules_unverified"]["n"], 0)
        self.assertIn("no_prior_history", report["aggregate"]["gb"]["historical_rules_unverified"]["segments"])

    def test_comparison_keeps_strict_event_separate_and_exploration_opt_in(self):
        inputs = data()
        inputs.features = [dict(r, position_source="unknown", position_code=None) for r in inputs.features]
        with self.assertRaises(ValueError):
            run_gradient_evaluation(inputs, allow_retrospective_positions=True)
        factories = {n: (lambda c=c, n=n: GradientBoosting(replace(c, max_iter=5, min_training_rows=2,
                                                                  min_samples_leaf=2), n))
                     for n, c in EXPERIMENTS.items()}
        with mock.patch.dict(MODELS, factories):
            default = run_gradient_evaluation(inputs)
            self.assertEqual(set(default["reports"]), {"primary", "strict_event"})
            self.assertGreater(default["reports"]["primary"]["common_population"]["verified"]["gb_v4"]["n"], 0)
            self.assertEqual(default["reports"]["strict_event"]["aggregate"]["event_v3"]["verified"]["n"], 0)
            pool = CurrentSeasonPool(S, {p: PoolPosition((p-1) % 4+1, D+timedelta(days=100)) for p in range(1, 10)})
            result = run_gradient_evaluation(inputs, pool=pool, allow_retrospective_positions=True)
        self.assertEqual(default["reports"]["primary"], result["reports"]["primary"])
        self.assertEqual(result["reports"]["exploratory"]["evaluation_mode"], "exploratory_retrospective_unverified")
        self.assertIn("NOT fully leakage-free", "\n".join(format_gradient_evaluation(result)))
        self.assertEqual(set(GB_COMPARISON), {"wa_uefa_v1_1", "rf_uefa_v2_0", *EXPERIMENTS})

    def test_readonly_cli_requires_opt_in_and_has_no_write_flag(self):
        with mock.patch.object(cli, "run_gradient_evaluation_command", new_callable=mock.AsyncMock) as command:
            command.return_value = 0
            self.assertEqual(cli.main(["backtest-gradient"]), 0)
            command.assert_awaited_once_with(False, None, 11, None)
            command.reset_mock()
            self.assertEqual(cli.main(["backtest-gradient", "--allow-retrospective-positions", "--seasons", "12"]), 0)
            command.assert_awaited_once_with(True, [12], 11, None)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            cli.main(["backtest-gradient", "--write"])
        self.assertEqual(exc.exception.code, 2)

    def test_readonly_command_does_not_call_repository_writes(self):
        client = mock.MagicMock()
        client.close = mock.AsyncMock()
        with mock.patch.object(cli, "create_client", return_value=client), \
             mock.patch.object(cli, "FantasyRepository") as repo, \
             mock.patch.object(cli, "load_backtest_inputs", new_callable=mock.AsyncMock, return_value=data()), \
             mock.patch("app.prediction.gradient_evaluation.run_gradient_evaluation", return_value={"reports": {}}), \
             contextlib.redirect_stdout(io.StringIO()):
            repo.return_value.ensure_indexes = mock.AsyncMock(side_effect=AssertionError("must not write"))
            repo.return_value.upsert = mock.AsyncMock(side_effect=AssertionError("must not write"))
            self.assertEqual(asyncio.run(cli.run_gradient_evaluation_command(False, None, 11, None)), 0)
            repo.return_value.ensure_indexes.assert_not_called()
            repo.return_value.upsert.assert_not_called()
            client.close.assert_awaited_once()
