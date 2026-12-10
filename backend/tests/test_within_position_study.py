import os
import unittest

from app.prediction import within_position_study as wp
from app.prediction.squad_optimizer import POSITIONS, Candidate, Outcome, check_squad


class RankingMetricTests(unittest.TestCase):
    def test_pairwise_accuracy_skips_actual_ties_and_halves_predicted_ties(self):
        acc, n = wp.pairwise_accuracy([3, 2, 2], [5, 5, 1])
        # pairs: (0,1) actual tie -> skipped
        self.assertEqual((acc, n), (0.75, 2))  # (0,2) correct, (1,2) predicted tie
        acc, n = wp.pairwise_accuracy([2, 2], [1, 4])
        self.assertEqual((acc, n), (0.5, 1))
        self.assertEqual(wp.pairwise_accuracy([1, 2], [3, 3]), (None, 0))

    def test_rank_corr_undefined_on_constant_input(self):
        self.assertEqual(wp.rank_corr([1, 1, 1], [1, 2, 3])["spearman"], None)
        r = wp.rank_corr([1, 2, 3, 4], [1, 2, 3, 4])
        self.assertAlmostEqual(r["spearman"], 1.0)
        self.assertAlmostEqual(r["kendall_tau_b"], 1.0)

    def test_top_k_hindsight_set_includes_ties(self):
        pred = {1: 9, 2: 8, 3: 7, 4: 1}
        actual = {1: 2, 2: 6, 3: 6, 4: 6}
        q = wp.top_k_quality(pred, actual, 2)
        # threshold = 6: players 2, 3, 4 all count; model picks 1 and 2 -> one hit
        self.assertEqual(q["precision"], 0.5)
        self.assertEqual((q["actual_points"], q["best_points"]), (8, 12))
        self.assertIsNone(wp.top_k_quality(pred, actual, 5))

    def test_plausibility_classes(self):
        self.assertEqual(wp.plausibility(-0.3), "near_tie")
        self.assertEqual(wp.plausibility(-1.5), "plausible_disagreement")
        self.assertEqual(wp.plausibility(-2.5), "clearly_inferior_pre_matchday")


def synthetic_round():
    """Enough players per position and club for a legal 15-man squad with slack."""
    preds, results, reference = {m: {} for m in wp.MODELS}, {}, {}
    pid = 1
    for code, pos in ((1, "GK"), (2, "DEF"), (3, "MID"), (4, "FWD")):
        for k in range(8):
            reference[pid] = {"player_id": pid, "position_code": code, "price": 4_000_000 + 500_000 * (k % 5), "team_id": 100 + pid % 11}
            for m in wp.MODELS:
                preds[m][pid] = {"expected_points": 1.0 + (pid * 7 % 13) / 3, "appearance_probability": 0.8}
            results[pid] = {"appeared": pid % 6 != 0, "target_points": (pid * 5 % 11) if pid % 6 else 0}
            pid += 1
    return {"round_id": 285, "source": "synthetic", "predictions": preds, "results": results}, reference


class CounterfactualTests(unittest.TestCase):
    def setUp(self):
        rnd, ref = synthetic_round()
        self.ctx = wp.RoundContext(rnd, ref, "event_v3")

    def test_forced_exclusion_and_inclusion_are_legal_and_reported_with_original_values(self):
        base = self.ctx.base
        s = base["starters"][0]
        out = self.ctx.solve(exclude=(s,))
        self.assertNotIn(s, out["players"])
        self.assertLessEqual(out["predicted_xi"], base["predicted_xi"] + 1e-9)
        outsider = min((i for i in self.ctx.ids if i not in base["players"]), key=lambda i: self.ctx.pred[i])
        forced = self.ctx.solve(include=outsider)
        self.assertTrue(forced["forced_started"])
        self.assertIn(outsider, forced["starters"])
        # the forcing constant never leaks into the reported objective
        self.assertLess(forced["predicted_xi"], wp.FORCE)
        self.assertLessEqual(forced["predicted_xi"], base["predicted_xi"] + 1e-9)
        self.assertEqual(check_squad(self.ctx._last_squad, {i: c for i, c in self.ctx.candidates.items()}), [])
        self.assertLessEqual(forced["cost"], wp.BUDGET)
        self.assertTrue(all(n <= 2 for n in forced["clubs"].values()))

    def test_selection_diagnostics_shapes(self):
        d = wp.selection_diagnostics(self.ctx, alternatives=2)
        self.assertEqual(len(d["starters"]), 11)
        for s in d["starters"]:
            self.assertGreaterEqual(len(s["swaps"]), 2)
            for sw in s["swaps"]:
                self.assertEqual(sw["position"], s["position"])
                self.assertLessEqual(sw["predicted_cost"], 1e-9)  # baseline is optimal under the original predictions
        self.assertTrue(all(h["actual"] >= wp.HIGH[0] for h in d["high_scorers"]))

    def test_regret_is_nonnegative_and_cap_reduces_hindsight(self):
        full, capped = wp.regret(self.ctx, None), wp.regret(self.ctx, 7)
        self.assertGreaterEqual(full["regret"], 0)
        self.assertLessEqual(capped["hindsight"], full["hindsight"])


class IsolationTests(unittest.TestCase):
    def test_no_application_module_imports_the_study(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f != "within_position_study.py":
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("within_position_study", fh.read(), f)


if __name__ == "__main__":
    unittest.main()
