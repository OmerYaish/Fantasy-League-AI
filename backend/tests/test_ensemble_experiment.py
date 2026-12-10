import copy
import inspect
import json
import os
import random
import unittest

from app.core.canonical import canonical_sha256
from app.prediction import ensemble_experiment as ee

FZ = os.environ.get("FANTASY_FREEZES_DIR", "C:/Users/omery/Documents/פרויקטים/Fantasy League AI/freezes")
WF = os.path.join(FZ, "walk_forward_s12_20261210b")
# Research-only modules that reuse the unchanged ensemble definitions; none is imported by the application.
RESEARCH_USERS = ("population_comparison.py", "feature_audit.py", "final_feature_evaluation.py", "event_v4_research.py",
                  "recommendation_tables.py")
PRIVATE = os.path.isdir(WF) and all(os.path.exists(os.path.join(FZ, n)) for n, _ in ee.FREEZES.values())


def synthetic(n_per_pos=8, seed=1):
    rng = random.Random(seed)
    preds, reference, results = {m: {} for m in ee.MODELS}, {}, {}
    pid = 1
    for code in (1, 2, 3, 4):
        for k in range(n_per_pos):
            reference[pid] = {"position_code": code, "price": 4_000_000 + 500_000 * (k % 6), "team_id": 100 + pid % 13}
            for m in ee.MODELS:
                preds[m][pid] = round(rng.uniform(0, 6), 3)
            appeared = rng.random() > 0.2
            results[pid] = {"appeared": appeared, "target_points": rng.randint(-1, 12) if appeared else 0,
                            "target_quality": "official"}
            pid += 1
    return preds, reference, results


class AggregationTests(unittest.TestCase):
    def test_equal_weights(self):
        preds = {"gb_v4": {1: 3.0}, "gb_v4_two_stage": {1: 6.0}, "event_v3": {1: 0.0}}
        self.assertAlmostEqual(ee.equal_ensemble(preds)[1], 3.0)
        # each member moves the result by exactly a third of its change
        preds["event_v3"][1] = 3.0
        self.assertAlmostEqual(ee.equal_ensemble(preds)[1], 4.0)

    def test_missing_member_prediction_excluded_never_imputed(self):
        preds = {"gb_v4": {1: 1.0, 2: 2.0}, "gb_v4_two_stage": {1: 1.0, 2: 2.0}, "event_v3": {1: 1.0}}
        self.assertEqual(set(ee.equal_ensemble(preds)), {1})
        with self.assertRaises(ValueError):
            ee.equal_ensemble(preds, population=[1, 2])

    def test_model_coverage(self):
        preds = {"wa_uefa_v1_1": {1: 1}, "gb_v4": {1: 1, 2: 1}, "gb_v4_two_stage": {1: 1, 2: 1, 3: 1}, "event_v3": {1: 1, 2: 1}}
        self.assertEqual(ee.covered(preds), {1, 2})
        self.assertEqual(ee.covered(preds, ee.MODELS), {1})

    def test_deterministic_and_input_order_independent(self):
        preds, ref, res = synthetic()
        shuffled = {}
        for m in reversed(list(preds)):
            items = list(preds[m].items())
            random.Random(5).shuffle(items)
            shuffled[m] = dict(items)
        a, b = ee.equal_ensemble(preds), ee.equal_ensemble(shuffled)
        self.assertEqual(a, b)
        self.assertEqual(ee.equal_ensemble(preds), a)
        ids = sorted(a)
        self.assertEqual(ee.consensus(preds, ids), ee.consensus(shuffled, list(reversed(ids))))
        s1 = ee.select_squad(a, ids, ref, res)
        s2 = ee.select_squad(b, list(reversed(ids)), ref, res)
        self.assertEqual((s1["players"], s1["starters"]), (s2["players"], s2["starters"]))

    def test_no_outcome_based_weighting(self):
        for fn in (ee.equal_ensemble, ee.consensus, ee.covered):
            params = set(inspect.signature(fn).parameters)
            self.assertFalse(params & {"results", "outcomes", "actual", "targets"}, fn.__name__)
        preds, ref, res = synthetic()
        before = ee.equal_ensemble(preds)
        res2 = {k: {**v, "target_points": 0} for k, v in res.items()}  # outcomes cannot reach the aggregation
        self.assertEqual(before, ee.equal_ensemble(preds))
        self.assertEqual(ee.prediction_metrics(before, res2, sorted(before), {i: "MID" for i in before})["n"], len(before))

    def test_consensus_percentiles(self):
        self.assertEqual(ee.percentiles({1: 5.0, 2: 1.0, 3: 1.0}), {1: 1.0, 2: 0.25, 3: 0.25})
        preds = {"gb_v4": {1: 3, 2: 1}, "gb_v4_two_stage": {1: 1, 2: 3}, "event_v3": {1: 5, 2: 0}}
        c = ee.consensus(preds, [1, 2])
        self.assertAlmostEqual(c[1], 2 / 3)
        self.assertAlmostEqual(c[2], 1 / 3)


class SquadTests(unittest.TestCase):
    def test_legal_squad_constraints(self):
        preds, ref, res = synthetic()
        values = ee.equal_ensemble(preds)
        s = ee.select_squad(values, sorted(values), ref, res)
        self.assertEqual(len(set(s["players"])), 15)
        self.assertEqual(len(s["starters"]), 11)
        self.assertEqual(len(s["bench"]), 4)
        self.assertLessEqual(s["cost"], ee.BUDGET)
        self.assertLessEqual(s["max_per_club"], 2)
        self.assertIn(s["formation"], {"3-4-3", "3-5-2", "4-3-3", "4-4-2", "4-5-1", "5-3-2", "5-4-1"})
        self.assertEqual(s["actual"], s["actual_starting_xi"] + s["substitute_points"])

    def test_robustness_bookkeeping(self):
        r = ee.robustness({"a": [3, 1, 2], "b": [1, 1, 5]}, "a")["b"]
        self.assertEqual((r["wins"], r["losses"], r["ties"], r["total_diff"], r["median_diff"]), (1, 1, 1, -1, 0))
        self.assertEqual(r["leave_one_out_total_diff"], [-3, -1, 2])


class IntegrityTests(unittest.TestCase):
    def replay(self):
        return {"cutoff_local": "2026-11-03T19:45:00", "simulated_prediction_time_local": "2026-11-03T19:15:00",
                "season_id": 12, "round_index": 4,
                "training": {"last_training_matchday_kickoff": "2026-10-21 22:00:00", "matchdays": [[8, 1], [12, 1], [12, 2], [12, 3]]},
                "population": {"availability_sources": {"not_captured_before_cutoff": 10}}}

    def test_replay_leakage_audit(self):
        ee.verify_replay(self.replay())
        bad = self.replay(); bad["simulated_prediction_time_local"] = "2026-11-03T19:50:00"
        self.assertRaises(ee.IntegrityError, ee.verify_replay, bad)
        bad = self.replay(); bad["training"]["matchdays"].append([12, 4])
        self.assertRaises(ee.IntegrityError, ee.verify_replay, bad)
        bad = self.replay(); bad["training"]["last_training_matchday_kickoff"] = "2026-11-03 16:00:00"
        self.assertRaises(ee.IntegrityError, ee.verify_replay, bad)
        bad = self.replay(); bad["population"]["availability_sources"] = {"pool_snapshot_after_cutoff": 1}
        self.assertRaises(ee.IntegrityError, ee.verify_replay, bad)

    def test_freeze_handling_refuses_any_change(self):
        payload = {"predicted_at": "2026-11-24T10:00:00+02:00", "deadline": {"deadline": "2026-11-24T19:15:00+02:00"},
                   "models": {"gb_v4": {"predictions": []}}}
        sha = canonical_sha256(payload)
        doc = {"payload": payload, "payload_sha256": sha}
        self.assertIs(ee.verify_freeze(doc, sha), payload)
        tampered = copy.deepcopy(doc); tampered["payload"]["models"]["gb_v4"]["predictions"].append({"x": 1})
        self.assertRaises(ee.IntegrityError, ee.verify_freeze, tampered, sha)
        late = {"predicted_at": "2026-11-24T19:20:00+02:00", "deadline": payload["deadline"], "models": {}}
        self.assertRaises(ee.IntegrityError, ee.verify_freeze, {"payload": late, "payload_sha256": canonical_sha256(late)},
                          canonical_sha256(late))

    def test_not_imported_by_application(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in ("ensemble_experiment.py", *RESEARCH_USERS):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("ensemble_experiment", fh.read(), f)


@unittest.skipUnless(PRIVATE, "private walk-forward outputs and freezes not available")
class PrivateDataTests(unittest.TestCase):
    EXPECTED = {"wa_uefa_v1_1": [16, 33, 36, 47, 34, 30], "gb_v4": [36, 49, 35, 40, 45, 38],
                "gb_v4_two_stage": [48, 37, 38, 35, 47, 30], "event_v3": [47, 33, 32, 68, 49, 32]}

    def test_baseline_reproduction_and_immutable_freezes(self):
        with open(os.path.join(WF, "player_reference.json"), encoding="utf-8") as f:
            reference = {r["player_id"]: r for r in json.load(f)["rows"]}
        got = {m: [] for m in ee.MODELS}
        for r in ee.ROUNDS:
            rnd = ee.load_round(WF, FZ, r)  # verifies the freeze hash (MD5/MD6) or the replay provenance (MD1-MD4)
            ids = sorted(i for i in ee.covered(rnd["predictions"], ee.MODELS) if i in rnd["results"] and i in reference)
            for m in ee.MODELS:
                got[m].append(ee.select_squad({i: rnd["predictions"][m][i] for i in ids}, ids, reference, rnd["results"])["actual"])
        self.assertEqual(got, self.EXPECTED)


if __name__ == "__main__":
    unittest.main()
