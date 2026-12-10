import json
import os
import unittest

from app.prediction import population_comparison as pc
from tests.test_ensemble_experiment import FZ, PRIVATE, WF, synthetic


class PopulationTests(unittest.TestCase):
    def setUp(self):
        self.preds, self.ref, self.res = synthetic(n_per_pos=20)
        # WA abstains on half the players; one player lacks a member prediction; one lacks a price.
        self.preds["wa_uefa_v1_1"] = {k: v for k, v in self.preds["wa_uefa_v1_1"].items() if k % 2}
        del self.preds["event_v3"][3]
        self.ref[5] = {**self.ref[5], "price": None}

    def test_population_definitions(self):
        pops = pc.populations(self.preds, self.ref, self.res)
        self.assertTrue(set(pops["A"]) <= set(pops["B"]))
        self.assertTrue(all(i % 2 for i in pops["A"]))  # WA constrains A only
        self.assertIn(2, pops["B"])
        self.assertNotIn(3, pops["B"])  # missing member prediction: excluded, never imputed
        self.assertIn(3, pops["C:gb_v4"])
        self.assertNotIn(5, pops["B"])  # invalid candidate (no price) never enters any population
        self.assertNotIn(5, pops["C:gb_v4"])

    def test_methods_use_unchanged_definitions(self):
        ids = pc.populations(self.preds, self.ref, self.res)["B"]
        eq = pc.method_values(self.preds, ids, "ensemble_equal_v1")
        pid = ids[0]
        self.assertAlmostEqual(eq[pid], sum(self.preds[m][pid] for m in pc.MEMBERS) / 3)
        self.assertEqual(pc.method_values(self.preds, ids, "gb_v4"), {i: self.preds["gb_v4"][i] for i in ids})

    def test_round_bookkeeping_and_legality(self):
        rnd = {"round_id": 285, "source": "synthetic", "predictions": self.preds, "results": self.res}
        out = pc.evaluate_round(rnd, self.ref)
        pops = pc.populations(self.preds, self.ref, self.res)
        self.assertEqual(set(out["added"]), set(pops["B"]) - set(pops["A"]))
        for pop in ("A", "B", "C"):
            for s in out["squads"][pop].values():
                self.assertEqual(len(s["players"]), 15)
                self.assertLessEqual(s["cost"], pc.select_squad.__globals__["BUDGET"])
                self.assertLessEqual(s["max_per_club"], 2)
        for m, c in out["compare"].items():
            self.assertEqual(c["population_effect"], c["actual_B"] - c["actual_A"])
            self.assertTrue(set(c["new_candidates_in_squad"]) <= set(out["added"]))


@unittest.skipUnless(PRIVATE, "private walk-forward outputs and freezes not available")
class PrivateDataTests(unittest.TestCase):
    def test_population_a_reproduces_published_results(self):
        report = pc.run(WF, FZ)
        a, b = report["summary"]["A"]["scores"], report["summary"]["B"]["totals"]
        self.assertEqual(a, {"wa_uefa_v1_1": [16, 33, 36, 47, 34, 30], "gb_v4": [36, 49, 35, 40, 45, 38],
                             "gb_v4_two_stage": [48, 37, 38, 35, 47, 30], "event_v3": [47, 33, 32, 68, 49, 32],
                             "ensemble_equal_v1": [48, 47, 33, 38, 47, 37], "ensemble_consensus_v1": [38, 46, 47, 32, 63, 41]})
        self.assertEqual(b, {"gb_v4": 245, "gb_v4_two_stage": 235, "event_v3": 262, "ensemble_equal_v1": 252,
                             "ensemble_consensus_v1": 266})
        for r in report["rounds"]:
            self.assertTrue(all(r["c_equals_b"].values()))


class IsolationTests(unittest.TestCase):
    def test_not_imported_by_application(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f != "population_comparison.py":
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("population_comparison", fh.read(), f)


if __name__ == "__main__":
    unittest.main()
