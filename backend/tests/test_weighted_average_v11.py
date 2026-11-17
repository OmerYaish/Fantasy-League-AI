"""Algorithm 1 v1.1: appearance probability, anchor shrinkage, versions, ablations, leakage."""
import unittest
from datetime import datetime

from app.prediction.appearance import (
    AppearanceConfig,
    AppearanceEstimator,
    appearance_label,
    previous_band,
    recent_band,
    season_band,
)
from app.prediction.backtest import BacktestIntegrityError, appearance_summary, run_backtest
from app.prediction.interface import TrainingData, freeze
from app.prediction.registry import MODELS
from app.prediction.weighted_average import Priors, WeightedAverageConfig, WeightedAverageUefa, predict_row
from app.prediction.weighted_average_v11 import (
    ABLATIONS,
    RELEASE_CONFIG,
    WeightedAverageUefaV11,
    WeightedAverageV11Config,
    expected_points,
    points_given_appearance,
    previous_anchor,
)
from tests.test_backtest import inputs

PRIOR = Priors(points_per_appearance=2.0, appearance_rate=0.5, exact_appearances=10)
T0 = datetime(2026, 1, 1)


def row(pid=1, **kw):
    base = {"season_id": 12, "round_id": 1, "player_id": pid, "apps": 0, "starts": 0, "prev_apps": 0, "points_known_apps": 0,
            "points_avg_known": None, "prev_points_known_apps": 0, "prev_points_avg_known": None, "team_matches_played_before": 0,
            "form_last3_team_matches": 0, "form_last3_team_minutes": 0, "form_last3_team_starts": 0,
            "team_weighted_strength": 20.0, "team_uefa_missing_ranking": False, "availability_source": "not_captured_before_cutoff",
            "fixtures": [{"opp_weighted_strength": 20.0, "opp_uefa_missing_ranking": False}]}
    base.update(kw)
    return base


def training(pairs):
    """pairs: (feature row, appeared) -> TrainingData with matching targets."""
    feats, tgts = [], []
    for i, (r, y) in enumerate(pairs):
        r = dict(r, player_id=i + 100)
        feats.append(r)
        tgts.append({"season_id": r["season_id"], "round_id": r["round_id"], "player_id": r["player_id"], "appeared": y,
                     "in_feature_universe": True, "target_quality": "official" if y else "no_appearance",
                     "target_points": 2 if y else 0, "matches_played": int(y)})
    return TrainingData(T0, (), freeze(feats), freeze(tgts))


class AppearanceEstimatorTest(unittest.TestCase):
    def test_bands(self):
        self.assertEqual([season_band(x) for x in (0.0, 0.1, 0.29, 0.5, 0.95)], [0, 1, 1, 3, 5])
        self.assertEqual(recent_band(row()), "no_recent_matches")
        self.assertEqual(recent_band(row(form_last3_team_matches=3, form_last3_team_minutes=0)), "no_minutes")
        self.assertEqual(recent_band(row(form_last3_team_matches=3, form_last3_team_minutes=270, form_last3_team_starts=3)), "regular_starter")
        self.assertEqual(recent_band(row(form_last3_team_matches=3, form_last3_team_minutes=60, form_last3_team_starts=0)), "low_minutes")
        self.assertEqual(recent_band(row(form_last3_team_matches=3, form_last3_team_minutes=150, form_last3_team_starts=1)), "rotation")
        self.assertEqual([previous_band(row(prev_apps=n)) for n in (0, 2, 5, 9)], ["prev_0", "prev_1_2", "prev_3_5", "prev_6plus"])

    def test_no_training_data_returns_none(self):
        est = AppearanceEstimator()
        est.fit(TrainingData(T0, (), (), ()))
        self.assertIsNone(est.predict(row()))

    def test_hand_calculated_rates(self):
        # 4 labelled rows of segment current_only: 3 appeared -> overall 0.75; segment rate (3 + 10*0.75)/(4 + 10) = 0.75
        r = row(apps=2, team_matches_played_before=2)
        est = AppearanceEstimator(AppearanceConfig(season_smoothing=3, table_smoothing=10))
        est.fit(training([(r, True), (r, True), (r, True), (r, False)]))
        self.assertAlmostEqual(est.overall, 0.75)
        self.assertAlmostEqual(est.segment_rates["current_only"], 0.75)
        # season rate for a 1-of-4 player: (1 + 3*0.75) / (4 + 3)
        self.assertAlmostEqual(est.season_rate(row(apps=1, team_matches_played_before=4)), (1 + 2.25) / 7)
        # all four training rows share one cell: (3 + 10*band)/(4 + 10) with band = (3 + 10*0.75)/(4 + 10) = 0.75
        self.assertAlmostEqual(est.predict(r), 0.75)

    def test_bounds_and_availability_flags(self):
        cfg = AppearanceConfig(p_min=0.05, p_max=0.9, injured_multiplier=0.5)
        est = AppearanceEstimator(cfg)
        r = row(apps=3, team_matches_played_before=3)
        est.fit(training([(r, True)] * 30))
        self.assertEqual(est.predict(r), 0.9)  # clamped at p_max
        est.fit(training([(r, False)] * 30))
        self.assertEqual(est.predict(r), 0.05)  # clamped at p_min
        est.fit(training([(r, True)] * 5 + [(r, False)] * 5))
        p = est.predict(r)
        snap = dict(availability_source="pool_snapshot_before_cutoff")
        self.assertAlmostEqual(est.predict(dict(r, injured_status_code=1, **snap)), p * 0.5)
        self.assertEqual(est.predict(dict(r, expelled_status_code=1, **snap)), 0.05)
        self.assertEqual(est.predict(dict(r, missing_status_code=2, **snap)), 0.05)
        self.assertEqual(est.predict(dict(r, injured_status_code=1)), p)  # flag without a pre-cutoff snapshot is ignored
        for q in (est.predict(row(apps=a, team_matches_played_before=t)) for a in range(5) for t in range(a, 6)):
            self.assertTrue(0.05 <= q <= 0.9)

    def test_doubtful_labels_are_not_used(self):
        self.assertIsNone(appearance_label({"target_quality": "no_appearance_lineup_incomplete", "appeared": False}))
        self.assertTrue(appearance_label({"target_quality": "provisional_assumed_position", "appeared": True}))

    def test_invalid_configuration(self):
        for bad in (dict(p_min=0.5, p_max=0.4), dict(injured_multiplier=2), dict(season_smoothing=0)):
            with self.assertRaises(ValueError):
                AppearanceConfig(**bad)


class ShrinkageTest(unittest.TestCase):
    def test_previous_anchor(self):
        cfg = WeightedAverageV11Config(k_prev=5)
        self.assertAlmostEqual(previous_anchor(4, 6.0, 2.0, cfg)[0], (4 * 6 + 5 * 2) / 9)
        self.assertEqual(previous_anchor(0, None, 2.0, cfg), (2.0, "population_prior"))
        self.assertEqual(previous_anchor(3, 5.0, None, cfg), (5.0, "previous_season_unshrunk_no_prior"))
        self.assertEqual(previous_anchor(1, 9.0, 2.0, WeightedAverageV11Config(prev_shrinkage=False)), (9.0, "previous_season"))

    def test_points_given_appearance_hand_case(self):
        cfg = WeightedAverageV11Config(k=5, k_prev=5)
        r = row(apps=3, points_known_apps=3, points_avg_known=4.0, prev_apps=4, prev_points_known_apps=4, prev_points_avg_known=6.0)
        anchor = (4 * 6 + 5 * 2) / 9
        self.assertAlmostEqual(points_given_appearance(r, cfg, PRIOR)[0], (3 * 4 + 5 * anchor) / 8)

    def test_sparse_and_missing_data(self):
        cfg = WeightedAverageV11Config()
        self.assertEqual(points_given_appearance(row(), cfg, PRIOR), (None, "abstain_no_player_history"))
        self.assertEqual(points_given_appearance(row(apps=2), cfg, PRIOR), (2.0, "population_prior"))  # no known points
        self.assertEqual(points_given_appearance(row(apps=2), cfg, Priors(None, None, 0)), (None, "abstain_no_prior"))

    def test_original_rules_reproduce_version_1_0(self):
        v10 = WeightedAverageConfig(k=5, uefa_beta=0.2)
        v11 = ABLATIONS["wa11_original_rules"]
        rows = [row(apps=3, points_known_apps=3, points_avg_known=4.0, prev_apps=4, prev_points_known_apps=4, prev_points_avg_known=6.0,
                    team_weighted_strength=30.0, fixtures=[{"opp_weighted_strength": 5.0, "opp_uefa_missing_ranking": False}]),
                row(apps=2), row(prev_apps=1, prev_points_known_apps=1, prev_points_avg_known=-1.0), row()]
        for r in rows:
            self.assertEqual(predict_row(r, v10, PRIOR)[0], expected_points(r, v11, PRIOR, None, v11.uefa_beta))


class ExpectedPointsTest(unittest.TestCase):
    def setUp(self):
        self.est = AppearanceEstimator()
        r = row(apps=2, team_matches_played_before=4)
        self.est.fit(training([(r, True), (r, False)] * 10))

    def test_probability_times_points_over_fixtures(self):
        cfg = WeightedAverageV11Config(uefa_beta=0.0)
        r = row(apps=2, team_matches_played_before=4, points_known_apps=2, points_avg_known=3.0,
                fixtures=[{"opp_weighted_strength": 1.0, "opp_uefa_missing_ranking": False}] * 2)
        ppa = points_given_appearance(r, cfg, PRIOR)[0]
        self.assertAlmostEqual(expected_points(r, cfg, PRIOR, self.est, 0.0), self.est.predict(r) * 2 * ppa)

    def test_abstains_without_an_appearance_model_and_stays_nonnegative(self):
        cfg = WeightedAverageV11Config()
        r = row(apps=2, points_known_apps=2, points_avg_known=-5.0)
        self.assertIsNone(expected_points(r, cfg, PRIOR, None, 0.0))
        self.assertEqual(expected_points(r, cfg, PRIOR, self.est, 0.0), 0.0)


class VersionsAndAblationsTest(unittest.TestCase):
    def test_version_1_0_is_unchanged(self):
        self.assertEqual(MODELS["wa_uefa"]().version, "1.0+01808b2382")
        self.assertEqual(MODELS["wa_no_uefa"]().version, "1.0+a16435c2a5")

    def test_version_1_1_is_reproducible_and_distinct(self):
        self.assertEqual(MODELS["wa_uefa_v1_1"]().version, WeightedAverageUefaV11(RELEASE_CONFIG).version)
        versions = {n: MODELS[n]().version for n in ("wa_uefa_v1_1", *ABLATIONS)}
        self.assertEqual(len(set(versions.values())), len(versions))
        self.assertTrue(all(v.startswith("1.1+") for v in versions.values()))

    def test_ablation_configurations(self):
        flags = {n: (c.appearance, c.prev_shrinkage, c.uefa_beta) for n, c in ABLATIONS.items()}
        self.assertEqual(flags["wa11_original_rules"], (False, False, 0.2))
        self.assertEqual(flags["wa11_plus_appearance"], (True, False, 0.2))
        self.assertEqual(flags["wa11_plus_shrinkage"], (False, True, 0.2))
        self.assertEqual(flags["wa11_plus_both"], (True, True, 0.2))
        self.assertEqual(flags["wa11_improved_no_uefa"], (True, True, 0.0))
        self.assertEqual(RELEASE_CONFIG.uefa_beta_grid, (0.0, 0.05, 0.1))
        with self.assertRaises(ValueError):
            WeightedAverageV11Config(uefa_beta_grid=())


class WalkForwardTest(unittest.TestCase):
    def test_later_results_do_not_change_earlier_predictions_or_selection(self):
        models = {"v11": MODELS["wa_uefa_v1_1"], "app": MODELS["wa11_plus_appearance"]}
        base = run_backtest(inputs(), models)
        data = inputs()
        data.targets = [dict(t, target_points=40, appeared=True) if t["round_index"] == 3 else t for t in data.targets]
        changed = run_backtest(data, models)
        for a, b in zip(base["matchdays"][:2], changed["matchdays"][:2]):
            self.assertEqual(a["models"], b["models"])
        sel_a = [s for s in base["models"][1]["fit_summaries"]][:2]
        sel_b = [s for s in changed["models"][1]["fit_summaries"]][:2]
        self.assertEqual(sel_a, sel_b)

    def test_reproducible_report(self):
        a = run_backtest(inputs(), {"v11": MODELS["wa_uefa_v1_1"]})
        b = run_backtest(inputs(), {"v11": MODELS["wa_uefa_v1_1"]})
        self.assertEqual(a["report_fingerprint"], b["report_fingerprint"])


class AppearanceMetricsTest(unittest.TestCase):
    def test_brier_and_buckets(self):
        s = appearance_summary([(0.9, True), (0.2, False), (0.25, True)])
        self.assertAlmostEqual(s["brier"], (0.01 + 0.04 + 0.5625) / 3)
        self.assertEqual([(b["range"][0], b["n"]) for b in s["buckets"]], [(0.2, 2), (0.9, 1)])
        self.assertIsNone(appearance_summary([])["brier"])

    def test_invalid_probability_is_rejected(self):
        class Bad:
            name, version, description, is_framework_dummy = "bad", "1", "", True

            def fit(self, training):
                pass

            def predict(self, rows):
                return {(r["season_id"], r["round_id"], r["player_id"]): 1.0 for r in rows}

            def predict_appearance(self, rows):
                return {(r["season_id"], r["round_id"], r["player_id"]): 1.5 for r in rows}

        with self.assertRaisesRegex(BacktestIntegrityError, "invalid appearance probability"):
            run_backtest(inputs(), {"bad": Bad})


if __name__ == "__main__":
    unittest.main()
