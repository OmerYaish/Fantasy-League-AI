"""Experimental selection policy availability_gate_v1: classification, leakage guard, legality, determinism and an
unchanged baseline."""
import copy
import unittest

from app.core.canonical import canonical_sha256
from app.prediction.availability_gate import (
    AVAILABLE, NOT_SELECTABLE, POLICY, UNAVAILABLE, UNKNOWN, UNRECOGNIZED, AvailabilityLeak, classify, starter_exclusions,
)
from app.prediction.squad_evaluation import compare_policies, compare_squads, frozen_pool
from app.prediction.squad_optimizer import (
    POLICY_VERSION, Candidate, SquadInfeasible, check_squad, optimize_squad, rules_for_round, score_squad,
)
from tests.test_squad_optimizer import SEVEN, basic_pool, synthetic_payload

PRE = "pool_snapshot_before_cutoff"
RULES = rules_for_round(12, 289, 120_000_000)


def row(injured=0, expelled=0, missing=0, source=PRE):
    return {"injured_status_code": injured, "expelled_status_code": expelled, "missing_status_code": missing,
            "availability_source": source}


def gated_payload():
    """Synthetic freeze with a pre-deadline snapshot. Ids: GK 1-3, DEF 4-10, MID 11-17, FWD 18-21 (lower id = higher
    prediction within a line). 18 injured, 11 expelled, 12 missing (all gated); 4 has no value (unknown) and 13 an
    unrecognized code: neither is gated."""
    payload, targets = synthetic_payload()
    for r in payload["population"]["eligible_rows"]:
        r.update(row())
    flags = {18: {"injured_status_code": 1}, 11: {"expelled_status_code": 1}, 12: {"missing_status_code": 1},
             4: {"injured_status_code": None}, 13: {"injured_status_code": 3}}
    for r in payload["population"]["eligible_rows"]:
        r.update(flags.get(r["player_id"], {}))
    payload["snapshot"] = {"captured_at": "2026-11-24T08:04:47+00:00"}
    payload["deadline"] = {"deadline": "2026-11-24T19:15:00+02:00"}
    return payload, targets


class Classification(unittest.TestCase):
    def test_sport5_codes(self):
        self.assertEqual(classify(row())["category"], AVAILABLE)
        self.assertEqual(classify(row(injured=1)), {"category": UNAVAILABLE, "reasons": ["injured"]})
        self.assertEqual(classify(row(expelled=1)), {"category": UNAVAILABLE, "reasons": ["expelled"]})
        self.assertEqual(classify(row(missing=1)), {"category": UNAVAILABLE, "reasons": ["missing"]})
        self.assertEqual(classify(row(injured=1, expelled=1))["reasons"], ["injured", "expelled"])

    def test_selectability_codes_are_not_filtered_twice(self):
        self.assertEqual(classify(row(missing=2)), {"category": NOT_SELECTABLE, "reasons": ["not_in_roster"]})
        self.assertEqual(classify(row(missing=10))["category"], NOT_SELECTABLE)

    def test_unknown_and_unrecognized_are_not_unavailable(self):
        self.assertEqual(classify(row(injured=None))["category"], UNKNOWN)
        self.assertEqual(classify({})["category"], UNKNOWN)
        # a code Sport5 does not define (for example a future "doubtful" value) is never treated as unavailable
        self.assertEqual(classify(row(injured=2))["category"], UNRECOGNIZED)
        self.assertEqual(classify(row(missing=3))["category"], UNRECOGNIZED)

    def test_only_the_pre_deadline_snapshot_counts(self):
        late = row(injured=1, source="not_captured_before_cutoff")
        self.assertEqual(classify(late), {"category": UNKNOWN, "reasons": ["no_pre_deadline_snapshot"]})


class Leakage(unittest.TestCase):
    def test_post_deadline_snapshot_is_refused(self):
        payload, targets = gated_payload()
        payload["snapshot"]["captured_at"] = "2026-11-24T17:20:00+00:00"  # 19:20 Israel time, after the deadline
        with self.assertRaises(AvailabilityLeak):
            starter_exclusions(payload, frozen_pool(payload)[0])
        with self.assertRaises(AvailabilityLeak):
            compare_squads(payload, targets, RULES, policy=POLICY)

    def test_missing_times_are_refused(self):
        payload, _ = gated_payload()
        del payload["snapshot"]
        with self.assertRaises(AvailabilityLeak):
            starter_exclusions(payload, frozen_pool(payload)[0])

    def test_outcomes_never_change_the_gate_or_the_squads(self):
        payload, targets = gated_payload()
        flipped = {pid: {"appeared": not t["appeared"], "target_points": 20 - t["target_points"]} for pid, t in targets.items()}
        a = compare_squads(payload, targets, RULES, policy=POLICY)
        b = compare_squads(payload, flipped, RULES, policy=POLICY)
        self.assertEqual(a["availability_gate"], b["availability_gate"])
        for name in ("a", "b"):
            self.assertEqual(a["populations"]["common"]["models"][name]["squad"]["starters"],
                             b["populations"]["common"]["models"][name]["squad"]["starters"])


class GatedSelection(unittest.TestCase):
    def setUp(self):
        self.payload, self.targets = gated_payload()
        self.before = canonical_sha256(self.payload)
        self.report = compare_policies(self.payload, self.targets, RULES)

    def test_inputs_are_immutable(self):
        self.assertEqual(canonical_sha256(self.payload), self.before)

    def test_gate_report(self):
        gate = self.report["experimental"]["availability_gate"]
        self.assertEqual([b["player_id"] for b in gate["barred"]], [11, 12, 18])
        self.assertEqual(gate["reasons"], {"expelled": 1, "missing": 1, "injured": 1})
        self.assertEqual(gate["categories"], {AVAILABLE: 16, UNAVAILABLE: 3, UNKNOWN: 1, UNRECOGNIZED: 1})
        self.assertEqual(self.report["experimental"]["selection_policy"], f"{POLICY_VERSION}+{POLICY}")
        self.assertEqual(self.report["baseline"]["selection_policy"], POLICY_VERSION)

    def test_barred_players_never_start_and_squads_stay_legal(self):
        pool = {c.player_id: c for c in basic_pool()}
        for scope in ("common", "own"):
            for name, m in self.report["experimental"]["populations"][scope]["models"].items():
                self.assertEqual(m["status"], "ok")
                starters = {p["player_id"] for p in m["players"] if p["role"] == "starter"}
                self.assertFalse(starters & {11, 12, 18}, name)
                self.assertEqual(len(m["players"]), 15)
                self.assertEqual(m["squad"]["policy"], f"{POLICY_VERSION}+{POLICY}")
                self.assertLessEqual(m["squad"]["cost"], RULES.budget)
                self.assertLessEqual(max(m["squad"]["club_counts"].values()), RULES.max_per_club)
                fv = m["formation_validation"]
                self.assertEqual(sorted(r["formation"] for r in fv["formations"]), SEVEN)
                self.assertTrue(fv["consistent"])
                for r in fv["formations"]:
                    if r["squad"] is not None:
                        xi = {p["player_id"] for p in r["players"] if p["role"] == "starter"}
                        self.assertFalse(xi & {11, 12, 18})
        # unknown (4) and unrecognized (13) flags are not gated: both still start when the objective wants them
        a = self.report["experimental"]["populations"]["own"]["models"]["a"]
        starters = {p["player_id"] for p in a["players"] if p["role"] == "starter"}
        self.assertIn(4, starters)
        self.assertIn(13, starters)

    def test_baseline_is_exactly_unchanged(self):
        self.assertEqual(self.report["baseline"], compare_squads(copy.deepcopy(self.payload), self.targets, RULES))
        base = self.report["baseline"]["populations"]["own"]["models"]["a"]
        starters = {p["player_id"] for p in base["players"] if p["role"] == "starter"}
        self.assertTrue({11, 18} <= starters)  # the baseline does start the flagged top players
        self.assertIsNone(self.report["baseline"]["availability_gate"])

    def test_difference_report(self):
        d = self.report["difference"]["own"]["a"]
        self.assertGreaterEqual(d["barred_starters_avoided"], 2)
        out_ids = {x["player_id"] for x in d["starters_out"]}
        self.assertTrue({11, 18} <= out_ids)
        self.assertLessEqual(d["delta_predicted_starting_xi"], 0)
        self.assertEqual(d["experimental"]["actual_bonus_free_squad_points"] - d["baseline"]["actual_bonus_free_squad_points"],
                         d["delta_actual_bonus_free_squad_points"])

    def test_deterministic(self):
        again = compare_policies(copy.deepcopy(self.payload), self.targets, RULES)
        self.assertEqual(again, self.report)

    def test_no_captain_or_chip_multipliers(self):
        for m in self.report["experimental"]["populations"]["common"]["models"].values():
            self.assertEqual(m["actual_bonus_free_squad_points"], m["actual_starting_xi"] + m["actual_substitute_contribution"])


class Optimizer(unittest.TestCase):
    def test_exclusions_need_a_named_policy(self):
        with self.assertRaises(ValueError):
            optimize_squad(basic_pool(), RULES, not_starters=[18])

    def test_barred_player_may_sit_on_the_bench(self):
        cands = basic_pool()
        squad = optimize_squad(cands, RULES, not_starters=[18, 19, 20], policy="test")
        self.assertNotIn(18, {pid for v in squad.starters.values() for pid in v})
        self.assertEqual(check_squad(squad, {c.player_id: c for c in cands}, [18, 19, 20]), [])
        self.assertEqual(squad.policy, "test")
        self.assertIn(squad.bench["FWD"], {18, 19, 20})  # the bench policy is unchanged and may pick a barred FWD
        score = score_squad(squad, {})
        self.assertFalse(score["captain_multiplier_applied"])
        self.assertFalse(score["chips_applied"])

    def test_infeasibility_is_reported_not_weakened(self):
        with self.assertRaises(SquadInfeasible):
            optimize_squad(basic_pool(), RULES, not_starters=[1, 2, 3], policy="test")  # no goalkeeper may start
        payload, targets = gated_payload()
        for r in payload["population"]["eligible_rows"]:
            if r.get("position_code") == 1:
                r["injured_status_code"] = 1
        report = compare_squads(payload, targets, RULES, policy=POLICY)
        for m in report["populations"]["common"]["models"].values():
            self.assertEqual(m["status"], "infeasible")
            self.assertIn("barred from the starting XI", m["reason"])

    def test_no_exclusions_reproduce_the_baseline(self):
        cands = basic_pool()
        a, b = optimize_squad(cands, RULES), optimize_squad(cands, RULES, not_starters=())
        self.assertEqual(a.as_dict(), b.as_dict())

    def test_unknown_policy_is_rejected(self):
        payload, targets = gated_payload()
        with self.assertRaises(ValueError):
            compare_squads(payload, targets, RULES, policy="something_else")



class CommandOutput(unittest.TestCase):
    def test_side_by_side_report_prints(self):
        import contextlib
        import io

        from app import cli
        payload, targets = gated_payload()
        report = compare_policies(payload, targets, RULES)
        for part in ("baseline", "experimental"):
            report[part]["freeze_payload_sha256"] = "0" * 64
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli._print_squad_report(report["baseline"], "BASELINE")
            cli._print_squad_report(report["experimental"], "EXPERIMENTAL")
        self.assertIn("[BASELINE]", buf.getvalue())
        self.assertIn("[EXPERIMENTAL]", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
