"""Algorithm 1 (Weighted Average + UEFA): hand-calculated cases, fallbacks, bounds, walk-forward safety."""
import math
import unittest
from datetime import datetime

from app.prediction.backtest import run_backtest
from app.prediction.interface import TrainingData, freeze
from app.prediction.registry import MODELS
from app.prediction.weighted_average import (
    CalibratedWeightedAverageUefa,
    Priors,
    WeightedAverageConfig,
    WeightedAverageUefa,
    matchup_factor,
    population_priors,
    predict_row,
)
from tests.test_backtest import CUTOFFS, inputs

PRIOR = Priors(points_per_appearance=3.0, appearance_rate=0.5, exact_appearances=10)
NO_UEFA = WeightedAverageConfig(k=5, uefa_beta=0.0)


def row(**kw):
    base = {"season_id": 12, "round_id": 1, "player_id": 1, "apps": 0, "prev_apps": 0, "points_known_apps": 0, "points_avg_known": None,
            "prev_points_known_apps": 0, "prev_points_avg_known": None, "team_weighted_strength": 30.0, "team_uefa_missing_ranking": False,
            "team_matches_played_before": 0, "fixtures": [{"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False}]}
    base.update(kw)
    return base


class FormulaTest(unittest.TestCase):
    def test_weighted_average_hand_case(self):
        r = row(apps=3, points_known_apps=3, points_avg_known=4.0, prev_apps=10, prev_points_known_apps=10, prev_points_avg_known=2.0)
        p, basis = predict_row(r, NO_UEFA, PRIOR)
        self.assertAlmostEqual(p, (3 * 4.0 + 5 * 2.0) / 8)  # 2.75
        self.assertEqual(basis, "current+previous_season")

    def test_k_zero_and_large_k(self):
        r = row(apps=3, points_known_apps=3, points_avg_known=4.0, prev_apps=10, prev_points_known_apps=10, prev_points_avg_known=2.0)
        self.assertAlmostEqual(predict_row(r, WeightedAverageConfig(k=0, uefa_beta=0), PRIOR)[0], 4.0)
        self.assertAlmostEqual(predict_row(r, WeightedAverageConfig(k=1e9, uefa_beta=0), PRIOR)[0], 2.0, places=6)

    def test_no_current_appearances_uses_previous_season(self):
        r = row(prev_apps=6, prev_points_known_apps=6, prev_points_avg_known=2.5)
        self.assertEqual(predict_row(r, NO_UEFA, PRIOR), (2.5, "previous_season"))

    def test_missing_previous_season_falls_back_to_the_prior(self):
        r = row(apps=2, points_known_apps=2, points_avg_known=6.0)
        self.assertAlmostEqual(predict_row(r, NO_UEFA, PRIOR)[0], (2 * 6.0 + 5 * 3.0) / 7)

    def test_zero_appearances_abstains_unless_configured(self):
        self.assertEqual(predict_row(row(), NO_UEFA, PRIOR), (None, "abstain_no_player_history"))
        cfg = WeightedAverageConfig(k=5, uefa_beta=0, predict_without_player_history=True)
        self.assertEqual(predict_row(row(), cfg, PRIOR)[0], 3.0)

    def test_incomplete_point_coverage_counts_only_known_points(self):
        # 4 appearances, only 1 with known points (1.0): n = 1, the unknown three are no evidence.
        r = row(apps=4, points_known_apps=1, points_avg_known=1.0)
        self.assertAlmostEqual(predict_row(r, NO_UEFA, PRIOR)[0], (1 * 1.0 + 5 * 3.0) / 6)
        # appearances but no known points at all: prior only
        self.assertEqual(predict_row(row(apps=4), NO_UEFA, PRIOR), (3.0, "population_prior"))

    def test_no_training_data_abstains_when_the_prior_is_needed(self):
        empty = Priors(None, None, 0)
        self.assertEqual(predict_row(row(apps=4), NO_UEFA, empty), (None, "abstain_no_prior"))
        self.assertEqual(predict_row(row(apps=2, points_known_apps=2, points_avg_known=6.0), NO_UEFA, empty)[0], 6.0)

    def test_nonnegative(self):
        r = row(apps=2, points_known_apps=2, points_avg_known=-3.0, prev_apps=1, prev_points_known_apps=1, prev_points_avg_known=-1.0)
        self.assertEqual(predict_row(r, NO_UEFA, PRIOR)[0], 0.0)

    def test_provisional_history_only_in_the_labelled_experiment(self):
        r = row(apps=4, points_known_apps=1, points_avg_known=1.0, provisional_points_avg=5.0)
        self.assertAlmostEqual(predict_row(r, NO_UEFA, PRIOR)[0], (1 + 15) / 6)
        exp = WeightedAverageConfig(k=5, uefa_beta=0, history="provisional_experiment")
        self.assertAlmostEqual(predict_row(r, exp, PRIOR)[0], (4 * 5.0 + 5 * 3.0) / 9)
        self.assertIn("EXPERIMENT", WeightedAverageUefa(exp).description)

    def test_availability_experiment(self):
        cfg = WeightedAverageConfig(k=5, uefa_beta=0, availability_scaling=True, availability_smoothing=2)
        r = row(apps=2, points_known_apps=2, points_avg_known=3.0, team_matches_played_before=4)
        self.assertAlmostEqual(predict_row(r, cfg, PRIOR)[0], 3.0 * (2 + 2 * 0.5) / (4 + 2))


class MatchupFactorTest(unittest.TestCase):
    cfg = WeightedAverageConfig(k=5, uefa_beta=0.2, uefa_scale=10, max_adjustment=0.25)

    def test_hand_case_and_bounds(self):
        f, ok = matchup_factor(row(), {"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False}, self.cfg)
        self.assertTrue(ok)
        self.assertAlmostEqual(f, 1 + 0.2 * (30 - 10) / (30 + 10 + 10))  # 1.08
        strong = WeightedAverageConfig(uefa_beta=1.0, max_adjustment=0.25)
        self.assertEqual(matchup_factor(row(team_weighted_strength=100.0), {"opp_weighted_strength": 0.0, "opp_uefa_missing_ranking": False}, strong)[0], 1.25)

    def test_genuine_zero_is_used_but_missing_ranking_is_neutral(self):
        f, ok = matchup_factor(row(team_weighted_strength=0.0), {"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False}, self.cfg)
        self.assertTrue(ok)
        self.assertAlmostEqual(f, 1 + 0.2 * (-10 / 20))  # 0.9
        self.assertEqual(matchup_factor(row(team_weighted_strength=0.0, team_uefa_missing_ranking=True),
                                        {"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False}, self.cfg), (1.0, False))
        self.assertEqual(matchup_factor(row(), {"opp_weighted_strength": 0.0, "opp_uefa_missing_ranking": True}, self.cfg), (1.0, False))
        self.assertEqual(matchup_factor(row(team_weighted_strength=None, team_uefa_missing_ranking=None),
                                        {"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False}, self.cfg), (1.0, False))

    def test_multiple_fixtures_are_summed(self):
        r = row(apps=2, points_known_apps=2, points_avg_known=3.0, prev_apps=2, prev_points_known_apps=2, prev_points_avg_known=3.0,
                fixtures=[{"opp_weighted_strength": 10.0, "opp_uefa_missing_ranking": False},
                          {"opp_weighted_strength": 0.0, "opp_uefa_missing_ranking": True}])
        self.assertAlmostEqual(predict_row(r, self.cfg, PRIOR)[0], 3.0 * 1.08 + 3.0 * 1.0)


class PriorsTest(unittest.TestCase):
    def test_prior_uses_exact_appearance_targets_only(self):
        targets = [
            {"in_feature_universe": True, "appeared": True, "target_quality": "official", "target_points": 2, "matches_played": 1},
            {"in_feature_universe": True, "appeared": True, "target_quality": "reconstructed_rules_unverified", "target_points": 6, "matches_played": 2},
            {"in_feature_universe": True, "appeared": True, "target_quality": "provisional_assumed_position", "target_points": None, "matches_played": 1},
            {"in_feature_universe": True, "appeared": False, "target_quality": "no_appearance", "target_points": 0, "matches_played": 0},
            {"in_feature_universe": False, "appeared": True, "target_quality": "reconstructed_validated_rules", "target_points": 10, "matches_played": 1},
        ]
        p = population_priors(TrainingData(datetime(2026, 1, 1), (), (), freeze(targets)))
        self.assertAlmostEqual(p.points_per_appearance, (2 + 3 + 10) / 3)  # 6 points over 2 matches = 3 per appearance
        self.assertAlmostEqual(p.appearance_rate, 3 / 4)


class WalkForwardTest(unittest.TestCase):
    def test_later_results_do_not_change_earlier_predictions(self):
        models = {"wa": MODELS["wa_uefa"], "cal": MODELS["wa_uefa_calibrated"]}
        base = run_backtest(inputs(), models)
        data = inputs()
        data.targets = [dict(t, target_points=40) if t["round_index"] == 3 else t for t in data.targets]
        changed = run_backtest(data, models)
        for md_a, md_b in zip(base["matchdays"][:2], changed["matchdays"][:2]):
            self.assertEqual(md_a["models"], md_b["models"])

    def test_calibration_uses_only_earlier_matchdays_and_is_reproducible(self):
        a = run_backtest(inputs(), {"cal": MODELS["wa_uefa_calibrated"]})
        b = run_backtest(inputs(), {"cal": MODELS["wa_uefa_calibrated"]})
        self.assertEqual(a["report_fingerprint"], b["report_fingerprint"])
        summaries = a["models"][0]["fit_summaries"]
        self.assertEqual([s["inner_matchdays"] for s in summaries], [0, 1, 2])  # matchday r sees r-1 earlier matchdays

    def test_outputs_are_finite_and_nonnegative(self):
        data = inputs()
        for f in data.features:
            f.update(points_known_apps=f["apps"], points_avg_known=-2.0 if f["player_id"] == 1 else 4.0,
                     team_weighted_strength=0.0, team_uefa_missing_ranking=False, fixtures=[{"opp_weighted_strength": 50.0, "opp_uefa_missing_ranking": False}])
        model = WeightedAverageUefa()
        model.fit(TrainingData(CUTOFFS[3], (), (), freeze(data.targets)))
        out = model.predict(freeze(data.features))
        self.assertTrue(all(v is None or (math.isfinite(v) and v >= 0) for v in out.values()))

    def test_version_tracks_parameters(self):
        self.assertEqual(WeightedAverageUefa().version, WeightedAverageUefa(WeightedAverageConfig()).version)
        self.assertNotEqual(WeightedAverageUefa().version, WeightedAverageUefa(WeightedAverageConfig(k=3)).version)
        with self.assertRaises(ValueError):
            WeightedAverageConfig(k=-1)
        with self.assertRaises(ValueError):
            WeightedAverageConfig(max_adjustment=1.5)


if __name__ == "__main__":
    unittest.main()
