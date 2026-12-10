import random
import unittest
from datetime import UTC, datetime, timedelta

from app.prediction.backtest import BacktestInputs
from app.prediction.squad_optimizer import Candidate, optimize_squad, rules_for_stage, Stage
from app.prediction.walk_forward import (
    AVAILABILITY_FIELDS, UNKNOWN_AVAILABILITY, ReplayError, _auc, blank_availability, build_reference,
    evaluate_predictions, individual_metrics, reference_snapshot, strip_after,
)

T0 = datetime(2026, 9, 1, tzinfo=UTC)


def src(name, days, rows):
    return {"name": name, "captured_at": T0 + timedelta(days=days), "rows": rows}


def row(team=10, pos=3, price=5_000_000):
    return {"team_id": team, "position_code": pos, "price": price}


SELECTION = {"snapshot_id": "sel", "selectable_ids": [1, 2, 3, 4, 5]}


class ReferenceTests(unittest.TestCase):
    def test_consistent_values_and_late_additions(self):
        ref = build_reference(12, SELECTION, [
            src("a", 0, {1: row(), 2: row(pos=1), 9: row()}),
            src("b", 30, {1: row(), 2: row(pos=1), 3: row(team=11)}),
        ])
        self.assertEqual(sorted(ref.rows), [1, 2, 3])  # 4 and 5 absent everywhere, 9 not selectable
        self.assertEqual(ref.rows[2]["position_code"], 1)
        self.assertEqual(ref.population(T0 + timedelta(days=10)), [1, 2])  # 3 first captured later: never back-filled
        self.assertEqual(ref.population(T0 + timedelta(days=31)), [1, 2, 3])
        self.assertTrue(any("absent from every stored source" in w for w in ref.warnings))

    def test_conflicting_values_exclude_the_player(self):
        ref = build_reference(12, SELECTION, [src("a", 0, {1: row(price=5_000_000), 2: row()}),
                                              src("b", 5, {1: row(price=5_500_000), 2: row()})])
        self.assertNotIn(1, ref.rows)
        self.assertIn(1, ref.conflicts)
        self.assertEqual(ref.conflicts[1], {"price": [5000000, 5500000]})

    def test_missing_value_is_never_filled(self):
        ref = build_reference(12, SELECTION, [src("a", 0, {1: row(pos=None), 2: row()})])
        self.assertNotIn(1, ref.rows)

    def test_population_before_earliest_source_uses_earliest(self):
        ref = build_reference(12, SELECTION, [src("a", 60, {1: row()}), src("b", 90, {2: row()})])
        self.assertEqual(ref.population(T0), [1])

    def test_no_source_is_an_error(self):
        with self.assertRaises(ReplayError):
            build_reference(12, SELECTION, [])

    def test_snapshot_carries_no_availability(self):
        ref = build_reference(12, SELECTION, [src("a", 0, {1: row(), 2: row()})])
        snap = reference_snapshot(ref, [2, 1], T0)
        self.assertEqual([r["player_id"] for r in snap["rows"]], [1, 2])
        for r in snap["rows"]:
            self.assertTrue(all(r[f] is None for f in AVAILABILITY_FIELDS))


class ChronologyTests(unittest.TestCase):
    def test_blank_availability_labels_unknown(self):
        out = blank_availability({"player_id": 1, "injured_status_code": 1, "missing_status_code": 0, "expelled_status_code": 0,
                                  "price": 5, "availability_source": "pool_snapshot_before_cutoff", "provenance": {"x": 1}})
        self.assertEqual(out["availability_source"], UNKNOWN_AVAILABILITY)
        self.assertTrue(all(out[f] is None for f in AVAILABILITY_FIELDS))
        self.assertIsNone(out["price"])
        self.assertEqual(out["provenance"]["x"], 1)

    def test_strip_after_keeps_only_rounds_completed_before_cutoff(self):
        k = lambda s, r: {"season_id": s, "round_id": r, "player_id": 1}
        cutoff = datetime(2026, 10, 1, 18, 45)
        bt = BacktestInputs(
            features=[k(12, 1), k(12, 2), k(12, 3)], targets=[k(12, 1), k(12, 2), k(12, 3)],
            last_kickoff={(12, 1): cutoff - timedelta(days=7), (12, 2): cutoff - timedelta(hours=2), (12, 3): cutoff + timedelta(days=7)})
        removed = strip_after(bt, cutoff, (12, 3))
        self.assertEqual([t["round_id"] for t in bt.targets], [1])  # round 2 ended < 3 h before the cutoff
        self.assertEqual(removed, {"features_removed": 2, "targets_removed": 2})


def target(appeared, pts, quality="official"):
    return {"appeared": appeared, "target_points": pts, "target_quality": quality, "scoring_rules_verified": True}


class MetricTests(unittest.TestCase):
    def test_auc(self):
        self.assertEqual(_auc([0.1, 0.9], [False, True]), 1.0)
        self.assertEqual(_auc([0.5, 0.5], [False, True]), 0.5)
        self.assertIsNone(_auc([0.1, 0.2], [True, True]))

    def test_missing_results_are_not_zero(self):
        models = {"m": {"predictions": [
            {"player_id": 1, "expected_points": 2.0, "abstained": False, "appearance_probability": 0.8, "points_given_appearance": 2.5},
            {"player_id": 2, "expected_points": 1.0, "abstained": False, "appearance_probability": 0.5, "points_given_appearance": 2.0},
            {"player_id": 3, "expected_points": None, "abstained": True}]}}
        targets = {1: target(True, 4), 2: target(None, None, "unavailable")}
        ev = evaluate_predictions(models, targets, [1, 2, 3])
        self.assertEqual(ev["verified"], 1)
        self.assertEqual(ev["target_groups"], {"verified": 1, "excluded_unavailable": 1, "missing_target": 1})
        self.assertEqual(ev["own"]["m"]["n"], 1)
        self.assertAlmostEqual(ev["own"]["m"]["mae"], 2.0)

    def test_individual_metrics_values(self):
        preds = {i: {"expected_points": float(i), "appearance_probability": 0.5, "points_given_appearance": 2.0 * i} for i in range(1, 13)}
        targets = {i: target(i % 2 == 0, i if i % 2 == 0 else 0) for i in range(1, 13)}
        m = individual_metrics(preds, targets, range(1, 13))
        self.assertEqual(m["n"], 12)
        self.assertEqual(m["top11_did_not_appear"], 5)
        self.assertAlmostEqual(m["appearance_brier"], 0.25)
        self.assertTrue(m["decomposition"]["decomposable"])


class OrderIndependenceTests(unittest.TestCase):
    def test_solver_result_independent_of_input_order(self):
        rng = random.Random(7)
        cands = [Candidate(i, ["GK", "DEF", "MID", "FWD"][i % 4], 4_000_000 + (i % 9) * 500_000, i % 12, round(rng.random() * 6, 1))
                 for i in range(1, 121)]
        rules = rules_for_stage(Stage.LEAGUE_PHASE, 120_000_000)
        base = optimize_squad(cands, rules).player_ids()
        for seed in range(3):
            shuffled = list(cands)
            random.Random(seed).shuffle(shuffled)
            self.assertEqual(optimize_squad(shuffled, rules).player_ids(), base)


if __name__ == "__main__":
    unittest.main()
