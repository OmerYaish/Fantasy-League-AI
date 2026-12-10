"""event_v4_research: goal-label recovery, audit metrics and isolation from the production model."""
import math
import os
import unittest
from dataclasses import replace

from app.prediction import event_v4_research as ev4
from app.prediction.event_based import EXPERIMENTS, RELEASE_CONFIG, EventBased
from app.prediction.event_history import prepare_event_history
from app.prediction.interface import freeze, row_key
from app.prediction.registry import MODELS
from tests.test_event_based import S, candidates, sources, training


def components_only_training():
    """The synthetic history with raw streams removed and goals carried only in Sport5 component points
    (player 4 is a FWD scoring 2 per fixture: 2 * 4 + 1 = 9 goal points) - the season-12 situation."""
    fixtures, apps, _, _ = sources()
    for a in apps:
        a["components"] = {"Goals": 9 if a["player_id"] == 4 else 0, "Assists": 0, "YellowCards": 0}
    fxs, appearances = prepare_event_history(fixtures, apps, [])
    base = training()
    stats = [{**a, "source": "reconstructed"} for a in apps]
    return replace(base, appearances=freeze([a for a in appearances if a["round_id"] < 4])), stats


class RecoveryTest(unittest.TestCase):
    def test_exact_inversion_only_for_verified_seasons_and_valid_rows(self):
        stats = [
            {"season_id": 12, "fixture_id": 1, "player_id": 1, "position_code": 4, "components": {"Goals": 9},
             "source": "reconstructed", "appearance_status": "verified"},      # FWD brace: 2
            {"season_id": 12, "fixture_id": 1, "player_id": 2, "position_code": 3, "components": {"Goals": 0},
             "source": "reconstructed", "appearance_status": "verified"},      # 0
            {"season_id": 12, "fixture_id": 1, "player_id": 3, "position_code": 2, "components": {"Goals": 5},
             "source": "reconstructed", "appearance_status": "verified"},      # not invertible for DEF
            {"season_id": 12, "fixture_id": 1, "player_id": 4, "position_code": None, "components": {"Goals": 4},
             "source": "reconstructed", "appearance_status": "verified"},      # no position
            {"season_id": 12, "fixture_id": 1, "player_id": 5, "position_code": 4, "components": {"Goals": 4},
             "source": "reconstructed", "appearance_status": "rejected"},      # rejected
            {"season_id": 8, "fixture_id": 1, "player_id": 6, "position_code": 4, "components": {"Goals": 4},
             "source": "reconstructed", "appearance_status": "verified"},      # unverified season
            {"season_id": 12, "fixture_id": 1, "player_id": 7, "position_code": 4, "points": 4,
             "source": "official"},                                            # not a reconstructed row
        ]
        self.assertEqual(ev4.recovered_goal_table(stats), {(12, 1, 1): 2, (12, 1, 2): 0})

    def test_only_components_only_unknown_goals_are_filled(self):
        apps = [
            {"season_id": 12, "fixture_id": 1, "player_id": 1, "events": {"goals": None, "goals_quality": "position_independent_components_only"}},
            {"season_id": 12, "fixture_id": 1, "player_id": 2, "events": {"goals": 0, "goals_quality": "position_independent_components_only"}},
            {"season_id": 12, "fixture_id": 1, "player_id": 3, "events": {"goals": None, "goals_quality": "incomplete_or_unvalidated_goal_stream"}},
            {"season_id": 12, "fixture_id": 1, "player_id": 4, "events": {"goals": None, "goals_quality": "position_independent_components_only"}},
        ]
        table = {(12, 1, 1): 2, (12, 1, 2): 5, (12, 1, 3): 1}
        out, counts = ev4.with_recovered_goals(apps, table)
        self.assertEqual([a["events"]["goals"] for a in out], [2, 0, None, None])
        self.assertEqual(out[0]["events"]["goals_quality"], ev4.RECOVERED_QUALITY)
        self.assertEqual(counts, {"recovered": 1, "recovered_positive": 1, "unchanged": 1, "still_unknown": 2})
        self.assertIsNone(apps[0]["events"]["goals"])  # input untouched

    def test_identical_to_event_v3_when_no_label_is_censored(self):
        base, v4 = EventBased(EXPERIMENTS["event_v3"]), ev4.EventRecoveredGoals({(S, 1, 4): 99})
        base.fit(training())
        v4.fit(training())
        self.assertEqual(v4.fit_summary["goal_recovery"]["recovered"], 0)
        self.assertEqual(base.predict(candidates()), v4.predict(candidates()))

    def test_recovery_restores_the_scorer_and_is_deterministic(self):
        tr, stats = components_only_training()
        censored = [a for a in tr.appearances if a["player_id"] == 4]
        self.assertTrue(censored and all(a["events"]["goals"] is None for a in censored))
        table = ev4.recovered_goal_table(stats)
        base = EventBased(EXPERIMENTS["event_v3"])
        base.fit(tr)
        runs = []
        for _ in range(2):
            m = ev4.EventRecoveredGoals(table)
            m.fit(tr)
            runs.append(m.predict(candidates()))
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(m.fit_summary["goal_recovery"]["recovered_positive"], 3)
        key = next(row_key(r) for r in candidates() if r["player_id"] == 4)
        v3 = base.predict(candidates())
        self.assertGreater(runs[0][key], v3[key])
        self.assertGreater(m.rate((next(r for r in candidates() if r["player_id"] == 4)), "goals"),
                           base.rate((next(r for r in candidates() if r["player_id"] == 4)), "goals"))
        self.assertTrue(all(a["events"]["goals"] is None for a in tr.appearances if a["player_id"] == 4))


class MetricsTest(unittest.TestCase):
    def test_brier_deviance_and_calibration(self):
        self.assertAlmostEqual(ev4.brier([(0.2, 1), (0.6, 0)]), (0.64 + 0.36) / 2)
        self.assertAlmostEqual(ev4.poisson_deviance([(1.0, 1)]), 0.0)
        self.assertAlmostEqual(ev4.poisson_deviance([(0.5, 0)]), 1.0)
        self.assertAlmostEqual(ev4.poisson_deviance([(1.0, 2)]), 2 * (2 * math.log(2) - 1))
        bins = ev4.calibration([(0.01, 0), (0.03, 1), (0.95, 1)])
        self.assertEqual([(b["n"], b["observed"]) for b in bins], [(2, 0.5), (1, 1)])
        self.assertEqual(ev4.count_metrics([]), {"n": 0})

    def test_squared_error_decomposition_adds_up(self):
        rows = [{"p": 0.5, "appeared": 1, "exp_minutes": 45, "minutes": 90, "min_given_app": 90, "exp_goals": 0.1,
                 "goals": g, "exp_assists": 0.1, "assists": 0, "p_score": 0.1, "p_cs": 0.2, "clean_sheet": False,
                 "exp_conceded": 1, "conceded": 1, "pred_points": {"minutes": 1.5, "goals": 0.4},
                 "real_points": {"minutes": 2, "goals": 4 * g}, "target": 2 + 4 * g} for g in (0, 1, 0)]
        a = ev4.component_audit(rows)
        direct = sum(((1.5 + 0.4) - r["target"]) ** 2 for r in rows) / 3
        self.assertAlmostEqual(a["squared_error_decomposition"]["total_mse_of_component_sum"], direct)
        self.assertEqual(a["conversion_check"]["mismatches"], 0)

    def test_robustness(self):
        r = ev4.robustness({"a": [1, 2, 3, 4, 5, 6], "b": [2, 2, 3, 4, 5, 9]}, "a")
        self.assertEqual(r["b"]["diff"], [1, 0, 0, 0, 0, 3])
        self.assertEqual(r["b"]["leave_one_round_out_diff"]["MD6"], 1)
        self.assertEqual(r["b"]["largest_single_round_share"], 0.75)
        self.assertEqual((r["b"]["md1_4"], r["b"]["md5_6"]), (11, 14))


class IsolationTest(unittest.TestCase):
    def test_not_registered_and_event_v3_unchanged(self):
        self.assertNotIn(ev4.EXPERIMENTAL, MODELS)
        self.assertIs(EXPERIMENTS["event_v3"], RELEASE_CONFIG)
        self.assertEqual(EventBased().name, "event_v3")
        self.assertNotEqual(ev4.EventRecoveredGoals({}).version, EventBased().version)

    def test_research_module_is_not_imported_by_the_application(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in ("event_v4_research.py", "recommendation_tables.py",
                                                    "recommendation_benchmark.py"):  # name as a label only
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("event_v4_research", fh.read(), f)


if __name__ == "__main__":
    unittest.main()
