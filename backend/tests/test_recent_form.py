"""Algorithm 2 (Recent Form + UEFA): EWMA, decay, sparse history, fixtures, leakage, versions."""
import math
import unittest
from datetime import datetime, timedelta

from app.prediction.appearance import AppearanceEstimator
from app.prediction.backtest import run_backtest
from app.prediction.interface import MatchdayRef, TrainingData, freeze
from app.prediction.recent_form import (
    EXPERIMENTS,
    HALF_LIFE_GRID,
    Appearance,
    RecentFormConfig,
    RecentFormUefa,
    _State,
    build_history,
    ewma,
    form_points_given_appearance,
)
from app.prediction.registry import MODELS
from app.prediction.weighted_average import Priors
from app.prediction.weighted_average_v11 import WeightedAverageV11Config, points_given_appearance
from tests.test_backtest import inputs

PRIOR = Priors(points_per_appearance=2.0, appearance_rate=0.6, exact_appearances=50)
S = 12


def apps(*points, season=S):
    """Appearances oldest first; None = appearance with unreliable points."""
    return [Appearance(i, season, p) for i, p in enumerate(points)]


def row(**kw):
    base = {"season_id": S, "round_id": 1, "player_id": 7, "apps": 1, "prev_apps": 0, "prev_points_known_apps": 0,
            "prev_points_avg_known": None, "team_weighted_strength": 20.0, "team_uefa_missing_ranking": False,
            "fixtures": [{"opp_weighted_strength": 20.0, "opp_uefa_missing_ranking": False}]}
    base.update(kw)
    return base


class EwmaTest(unittest.TestCase):
    def test_hand_calculated(self):
        # oldest -> newest: 2, 4, 10 with half-life 1: weights 0.25, 0.5, 1
        w, m = ewma(apps(2, 4, 10), 1.0)
        self.assertAlmostEqual(w, 1.75)
        self.assertAlmostEqual(m, (0.25 * 2 + 0.5 * 4 + 1 * 10) / 1.75)  # 7.4286

    def test_decay_rates(self):
        h2 = ewma(apps(2, 4, 10), 2.0)
        self.assertAlmostEqual(h2[0], 1 + 2 ** -0.5 + 0.5)
        self.assertAlmostEqual(h2[1], (0.5 * 2 + 2 ** -0.5 * 4 + 10) / h2[0])
        means = [ewma(apps(2, 4, 10), h)[1] for h in (0.5, 1, 2, 8, None)]
        self.assertEqual(means, sorted(means, reverse=True))  # faster decay -> closer to the latest (10)
        self.assertAlmostEqual(ewma(apps(2, 4, 10), None)[1], 16 / 3)  # equal weights = season average

    def test_unreliable_appearances_age_but_do_not_count(self):
        # newest appearance has unknown points: the 10 is one appearance old
        w, m = ewma(apps(2, 10, None), 1.0)
        self.assertAlmostEqual(w, 0.25 + 0.5)
        self.assertAlmostEqual(m, (0.25 * 2 + 0.5 * 10) / 0.75)
        self.assertEqual(ewma(apps(None, None), 1.0), (0.0, None))
        self.assertEqual(ewma([], 1.0), (0.0, None))


class PointsGivenAppearanceTest(unittest.TestCase):
    cfg = RecentFormConfig(half_life=1.0, k=5, k_prev=5)

    def test_shrinkage_toward_previous_anchor(self):
        r = row(apps=3, prev_apps=4, prev_points_known_apps=4, prev_points_avg_known=6.0)
        anchor = (4 * 6 + 5 * 2) / 9
        w, m = 1.75, (0.25 * 2 + 0.5 * 4 + 10) / 1.75
        self.assertAlmostEqual(form_points_given_appearance(r, apps(2, 4, 10), self.cfg, 1.0, PRIOR)[0], (w * m + 5 * anchor) / (w + 5))

    def test_infinite_half_life_equals_algorithm_1_v11(self):
        r = row(apps=3, points_known_apps=3, points_avg_known=16 / 3, prev_apps=4, prev_points_known_apps=4, prev_points_avg_known=6.0)
        v11 = points_given_appearance(r, WeightedAverageV11Config(), PRIOR)[0]
        self.assertAlmostEqual(form_points_given_appearance(r, apps(2, 4, 10), RecentFormConfig(half_life=None), None, PRIOR)[0], v11)

    def test_sparse_missing_and_zero_history(self):
        cfg = self.cfg
        self.assertEqual(form_points_given_appearance(row(apps=0), [], cfg, 1.0, PRIOR), (None, "abstain_no_player_history"))
        self.assertEqual(form_points_given_appearance(row(apps=2), apps(None, None), cfg, 1.0, PRIOR), (2.0, "population_prior"))
        self.assertEqual(form_points_given_appearance(row(apps=2), apps(None), cfg, 1.0, Priors(None, None, 0)), (None, "abstain_no_prior"))
        self.assertEqual(form_points_given_appearance(row(apps=1), apps(8), cfg, 1.0, Priors(None, None, 0)), (8.0, "recent_form_only"))
        # previous-season appearances are ignored by the current-season EWMA
        old = apps(9, 9, season=8)
        self.assertEqual(form_points_given_appearance(row(apps=0, prev_apps=2), old, cfg, 1.0, PRIOR)[1], "population_prior")

    def test_cross_season_experiment(self):
        cfg = RecentFormConfig(half_life=1.0, cross_season=True)
        hist = apps(4, season=8) + [Appearance(5, S, 8.0)]
        w, m = 1.5, (0.5 * 4 + 8) / 1.5
        self.assertAlmostEqual(form_points_given_appearance(row(), hist, cfg, 1.0, PRIOR)[0], (w * m + 5 * 2.0) / (w + 5))


def _training():
    mds = (MatchdayRef(S, 101, 1, datetime(2026, 9, 8), datetime(2026, 9, 9)), MatchdayRef(S, 102, 2, datetime(2026, 9, 15), datetime(2026, 9, 16)))
    targets = [
        {"season_id": S, "round_id": 102, "player_id": 7, "appeared": True, "target_quality": "official", "target_points": 6, "matches_played": 2,
         "in_feature_universe": True},
        {"season_id": S, "round_id": 101, "player_id": 7, "appeared": True, "target_quality": "provisional_assumed_position",
         "target_points": None, "matches_played": 1, "in_feature_universe": True},
        {"season_id": S, "round_id": 101, "player_id": 8, "appeared": False, "target_quality": "no_appearance", "target_points": 0,
         "matches_played": 0, "in_feature_universe": True},
    ]
    return TrainingData(datetime(2026, 9, 22), mds, (), freeze(targets))


class HistoryAndModelTest(unittest.TestCase):
    def test_history_is_chronological_reliable_only_and_per_match(self):
        h = build_history(_training())
        self.assertEqual(h[7], [Appearance(0, S, None), Appearance(1, S, 3.0)])  # provisional kept as unreliable
        self.assertNotIn(8, h)  # no appearance

    def test_multiple_fixtures_and_nonnegative(self):
        state = _State(_training(), RecentFormConfig(appearance=False))
        r = row(apps=2, fixtures=[{"opp_weighted_strength": 1.0, "opp_uefa_missing_ranking": False}] * 2)
        ppa = form_points_given_appearance(r, state.history[7], RecentFormConfig(), 4.0, state.priors)[0]
        self.assertAlmostEqual(state.expected(r, RecentFormConfig(appearance=False), 4.0, 0.0), 2 * ppa)
        bad = build_history(_training())
        bad[7] = apps(-9, -9)
        state.history = bad
        # k=0: no shrinkage toward the positive prior, so the negative form must be clamped at 0
        self.assertEqual(state.expected(r, RecentFormConfig(appearance=False, k=0), 1.0, 0.0), 0.0)

    def test_same_appearance_model_as_algorithm_1_v11(self):
        data = inputs()
        rf = run_backtest(data, {"rf": MODELS["rf_v2_no_uefa"], "v11": MODELS["wa11_improved_no_uefa"]})
        for md in rf["matchdays"]:
            self.assertEqual(md["models"]["rf"]["appearance"], md["models"]["v11"]["appearance"])

    def test_outputs_finite_and_nonnegative_in_a_backtest(self):
        report = run_backtest(inputs(), {n: MODELS[n] for n in EXPERIMENTS})
        for md in report["matchdays"]:
            for name, m in md["models"].items():
                g = m["groups"]["verified"]
                self.assertTrue(g["mae"] is None or math.isfinite(g["mae"]))


class LeakageAndVersionTest(unittest.TestCase):
    def test_later_results_do_not_change_earlier_predictions_or_selection(self):
        models = {n: MODELS[n] for n in ("rf_uefa_v2_0", "rf_v2_fixed_h1")}
        base = run_backtest(inputs(), models)
        data = inputs()
        data.targets = [dict(t, target_points=40, appeared=True) if t["round_index"] == 3 else t for t in data.targets]
        changed = run_backtest(data, models)
        for a, b in zip(base["matchdays"][:2], changed["matchdays"][:2]):
            self.assertEqual(a["models"], b["models"])
        self.assertEqual(base["models"][0]["fit_summaries"][:2], changed["models"][0]["fit_summaries"][:2])

    def test_selection_only_sees_earlier_matchdays(self):
        report = run_backtest(inputs(), {"rf": MODELS["rf_uefa_v2_0"]})
        self.assertEqual([s["selection"]["inner_matchdays"] for s in report["models"][0]["fit_summaries"]], [0, 1, 2])
        self.assertEqual(report["models"][0]["fit_summaries"][0]["half_life"], HALF_LIFE_GRID[0])  # no evidence: most conservative

    def test_versions_reproducible_and_distinct_and_v1_unchanged(self):
        self.assertEqual(MODELS["wa_uefa_v1_1"]().version, "1.1+faf3261f52")
        self.assertEqual(MODELS["wa_uefa"]().version, "1.0+01808b2382")
        versions = {n: MODELS[n]().version for n in EXPERIMENTS}
        self.assertEqual(versions, {n: MODELS[n]().version for n in EXPERIMENTS})
        self.assertEqual(len(set(versions.values())), len(versions))
        self.assertTrue(all(v.startswith("2.0+") for v in versions.values()))
        self.assertEqual(RecentFormUefa(RecentFormConfig()).version, RecentFormUefa(RecentFormConfig()).version)
        for bad in (dict(half_life=0), dict(half_life_grid=()), dict(uefa_beta_grid=(-1,))):
            with self.assertRaises(ValueError):
                RecentFormConfig(**bad)

    def test_reproducible_report(self):
        a = run_backtest(inputs(), {"rf": MODELS["rf_uefa_v2_0"]})
        b = run_backtest(inputs(), {"rf": MODELS["rf_uefa_v2_0"]})
        self.assertEqual(a["report_fingerprint"], b["report_fingerprint"])


if __name__ == "__main__":
    unittest.main()
