"""Legal squad optimization: rules by stage, exact optimality (brute force), determinism and bonus-free scoring."""
import copy
import itertools
import math
import random
import unittest

from app.core.canonical import canonical_sha256
from app.prediction.squad_evaluation import compare_squads
from app.prediction.squad_optimizer import (
    CLUB_LIMITS, POSITIONS, STARTER_LINES, Candidate, Outcome, SquadInfeasible, SquadRulesUnavailable, Stage,
    check_squad, expected_substitute_contribution, formation_name, formation_scan, hindsight_optimum,
    legal_formations, optimize_squad, resolve_round_rules, rules_for_round, rules_for_stage, score_squad,
)

M = 1_000_000


def pool(spec):
    """spec: list of (position, price in M, club, predicted); ids are 1.."""
    return [Candidate(i + 1, pos, int(price * M), club, float(pred)) for i, (pos, price, club, pred) in enumerate(spec)]


def basic_pool(extra=()):
    spec = [("GK", 5, 10 + i, 5 - i) for i in range(3)] + [("DEF", 5, 20 + i, 6 - i * 0.5) for i in range(7)] \
        + [("MID", 6, 30 + i, 7 - i * 0.5) for i in range(7)] + [("FWD", 7, 40 + i, 8 - i) for i in range(4)]
    return pool(list(spec) + list(extra))


def brute_force(cands, rules, formation=None):
    """Lexicographic (XI, bench) optimum by enumerating every squad and bench (optionally with a fixed
    (DEF, MID, FWD) formation); None if infeasible."""
    best = None
    by_id = {c.player_id: c for c in cands}
    for squad in itertools.combinations(cands, 15):
        if sum(c.price for c in squad) > rules.budget:
            continue
        clubs = {}
        for c in squad:
            clubs[c.club_id] = clubs.get(c.club_id, 0) + 1
        if max(clubs.values()) > rules.max_per_club:
            continue
        per = {p: [c for c in squad if c.position == p] for p in POSITIONS}
        if any(not per[p] for p in POSITIONS):
            continue
        for bench in itertools.product(*(per[p] for p in POSITIONS)):
            counts = {p: len(per[p]) - 1 for p in POSITIONS}
            if not all(STARTER_LINES[p][0] <= counts[p] <= STARTER_LINES[p][1] for p in POSITIONS):
                continue
            if formation is not None and (counts["DEF"], counts["MID"], counts["FWD"]) != tuple(formation):
                continue
            bench_ids = {c.player_id for c in bench}
            xi = sum(c.predicted for c in squad if c.player_id not in bench_ids)
            bv = sum(by_id[i].predicted for i in bench_ids)
            key = (round(xi, 9), round(bv, 9))
            if best is None or key > best:
                best = key
    return best


def outcome_map(played: dict[int, int | None], absent=()):
    out = {pid: Outcome(True, pts) for pid, pts in played.items()}
    out.update({pid: Outcome(False, None) for pid in absent})
    return out


class StageRules(unittest.TestCase):
    def test_club_limits_by_stage_exactly_as_confirmed(self):
        self.assertEqual({s.value: v for s, v in CLUB_LIMITS.items()}, {
            "league_phase": 2, "knockout_playoff": 3, "round_of_16": 4, "quarter_final": 7, "semi_final": 9, "final": 9})
        for stage in Stage:
            self.assertEqual(rules_for_stage(stage, 120 * M).max_per_club, CLUB_LIMITS[stage])

    def test_round_rules_only_for_verified_league_phase_rounds(self):
        r = rules_for_round(12, 289, 120_000_000)
        self.assertEqual((r.stage, r.budget, r.max_per_club), (Stage.LEAGUE_PHASE, 120_000_000, 2))
        with self.assertRaises(SquadRulesUnavailable):
            rules_for_round(12, 293, 120_000_000)  # stage not verified: must be explicit
        with self.assertRaises(SquadRulesUnavailable):
            rules_for_round(12, 289, None)  # budget is never guessed
        with self.assertRaises(SquadRulesUnavailable):
            rules_for_stage(Stage.FINAL, 0)

    def test_resolved_rules_for_future_rounds(self):
        md6 = resolve_round_rules(12, 290, 120_000_000)  # matchday 6: verified league phase
        self.assertEqual((md6.stage, md6.budget, md6.max_per_club), (Stage.LEAGUE_PHASE, 120_000_000, 2))
        with self.assertRaises(SquadRulesUnavailable):
            resolve_round_rules(12, 293, 120_000_000)  # unverified stage, nothing given
        with self.assertRaises(SquadRulesUnavailable):
            resolve_round_rules(12, 293, 120_000_000, Stage.ROUND_OF_16)  # knockout budget never guessed
        with self.assertRaises(SquadRulesUnavailable):
            resolve_round_rules(12, 290, 120_000_000, Stage.FINAL, 120_000_000)  # contradicts verified league phase
        for stage in Stage:
            if stage == Stage.LEAGUE_PHASE:
                continue
            r = resolve_round_rules(12, 293, 120_000_000, stage, 130_000_000)
            self.assertEqual((r.stage, r.budget, r.max_per_club), (stage, 130_000_000, CLUB_LIMITS[stage]))

    def test_every_stage_transition_changes_the_binding_club_limit(self):
        # Club 1 has 11 very cheap, high-scoring players covering every slot; the optimizer takes exactly the limit.
        star = [("GK", 4, 1, 20), ("GK", 4, 1, 19)] + [("DEF", 4, 1, 20)] * 3 + [("MID", 4, 1, 20)] * 4 + [("FWD", 4, 1, 20)] * 2
        cands = basic_pool(star)
        previous = None
        for stage in Stage:
            squad = optimize_squad(cands, rules_for_stage(stage, 120 * M))
            self.assertEqual(check_squad(squad, {c.player_id: c for c in cands}), [])
            self.assertEqual(squad.club_counts.get(1, 0), CLUB_LIMITS[stage], stage)
            if previous is not None and CLUB_LIMITS[stage] > previous[0]:
                self.assertGreater(squad.predicted_starting_xi + squad.predicted_bench, previous[1])
            previous = (CLUB_LIMITS[stage], squad.predicted_starting_xi + squad.predicted_bench)


class Optimization(unittest.TestCase):
    def test_legal_squad_shape(self):
        cands = basic_pool()
        squad = optimize_squad(cands, rules_for_stage(Stage.LEAGUE_PHASE, 120 * M))
        self.assertEqual(check_squad(squad, {c.player_id: c for c in cands}), [])
        self.assertEqual(len(squad.player_ids()), 15)
        self.assertEqual(sum(len(v) for v in squad.starters.values()), 11)
        self.assertEqual(set(squad.bench), set(POSITIONS))
        self.assertLessEqual(squad.cost, 120 * M)
        self.assertEqual(squad.formation, "-".join(str(len(squad.starters[p])) for p in ("DEF", "MID", "FWD")))

    def test_budget_binds(self):
        cands = basic_pool([("FWD", 30, 99, 100), ("MID", 30, 98, 100)])
        squad = optimize_squad(cands, rules_for_stage(Stage.LEAGUE_PHASE, 120 * M))
        self.assertLessEqual(squad.cost, 120 * M)
        self.assertFalse({22, 23} <= set(squad.player_ids()))  # both stars together cannot fit
        self.assertTrue({22, 23} & set(squad.player_ids()))  # but one of them is worth it

    def test_matches_brute_force_on_small_random_instances(self):
        rng = random.Random(7)
        checked = 0
        for trial in range(25):
            spec = [("GK", rng.randint(4, 6), rng.randint(1, 6), rng.uniform(-1, 6)) for _ in range(3)] \
                + [(p, rng.randint(4, 10), rng.randint(1, 6), rng.uniform(-2, 9)) for p in ("DEF",) * 5 + ("MID",) * 5 + ("FWD",) * 4]
            cands = pool(spec)
            stage = rng.choice(list(Stage))
            rules = rules_for_stage(stage, rng.randint(85, 110) * M)
            expected = brute_force(cands, rules)
            if expected is None:
                with self.assertRaises(SquadInfeasible):
                    optimize_squad(cands, rules)
                continue
            squad = optimize_squad(cands, rules)
            self.assertEqual(check_squad(squad, {c.player_id: c for c in cands}), [])
            self.assertAlmostEqual(squad.predicted_starting_xi, expected[0], places=5, msg=trial)
            self.assertAlmostEqual(squad.predicted_bench, expected[1], places=5, msg=trial)
            checked += 1
        self.assertGreater(checked, 10)  # the comparison is not vacuous

    def test_deterministic_and_order_independent_with_ties(self):
        spec = [("GK", 5, 10 + i, 3) for i in range(4)] + [("DEF", 5, 20 + i, 4) for i in range(8)] \
            + [("MID", 6, 30 + i, 4) for i in range(8)] + [("FWD", 7, 40 + i, 4) for i in range(5)]
        cands = pool(spec)
        rules = rules_for_stage(Stage.LEAGUE_PHASE, 120 * M)
        first = optimize_squad(cands, rules).as_dict()
        shuffled = cands[:]
        random.Random(3).shuffle(shuffled)
        for _ in range(3):
            again = optimize_squad(shuffled, rules).as_dict()
            self.assertEqual((again["starters"], again["bench"], again["captain_id"]), (first["starters"], first["bench"], first["captain_id"]))

    def test_missing_predictions_are_rejected_not_zero(self):
        rules = rules_for_stage(Stage.LEAGUE_PHASE, 120 * M)
        for bad in (None, math.nan, math.inf):
            cands = basic_pool()
            cands[0] = Candidate(1, "GK", 5 * M, 10, bad)
            with self.assertRaises(ValueError):
                optimize_squad(cands, rules)
        with self.assertRaises(ValueError):
            optimize_squad(basic_pool() + [basic_pool()[0]], rules)  # duplicate id

    def test_negative_predictions_are_avoided_when_possible(self):
        cands = basic_pool([("DEF", 4, 77, -3)])
        squad = optimize_squad(cands, rules_for_stage(Stage.LEAGUE_PHASE, 120 * M))
        self.assertNotIn(22, squad.player_ids())

    def test_infeasible_cases_are_reported(self):
        rules = rules_for_stage(Stage.LEAGUE_PHASE, 120 * M)
        only_one_gk = [c for c in basic_pool() if not (c.position == "GK" and c.player_id > 1)]
        with self.assertRaises(SquadInfeasible):
            optimize_squad(only_one_gk, rules)
        with self.assertRaises(SquadInfeasible):
            optimize_squad(basic_pool(), rules_for_stage(Stage.LEAGUE_PHASE, 50 * M))
        same_club = [Candidate(c.player_id, c.position, c.price, 1, c.predicted) for c in basic_pool()]
        with self.assertRaises(SquadInfeasible):
            optimize_squad(same_club, rules)

    def test_captain_is_metadata_only(self):
        cands = basic_pool()
        squad = optimize_squad(cands, rules_for_stage(Stage.LEAGUE_PHASE, 120 * M))
        starters = [c for c in cands if c.player_id in {p for v in squad.starters.values() for p in v}]
        top = sorted(starters, key=lambda c: (-c.predicted, c.player_id))
        self.assertEqual((squad.captain_id, squad.vice_captain_id), (top[0].player_id, top[1].player_id))
        self.assertAlmostEqual(squad.predicted_starting_xi, sum(c.predicted for c in starters))  # not doubled
        played = {pid: 5 for pid in squad.player_ids()}
        score = score_squad(squad, outcome_map(played))
        self.assertEqual(score["actual_bonus_free_squad_points"], 55)
        self.assertFalse(score["captain_multiplier_applied"])


class Scoring(unittest.TestCase):
    def setUp(self):
        self.cands = basic_pool()
        self.squad = optimize_squad(self.cands, rules_for_stage(Stage.LEAGUE_PHASE, 120 * M))
        self.xi = [pid for p in POSITIONS for pid in self.squad.starters[p]]

    def everyone(self, points=2):
        return {pid: points for pid in self.squad.player_ids()}

    def test_zero_point_appearance_is_not_a_non_appearance(self):
        played = self.everyone()
        played[self.squad.starters["DEF"][0]] = 0
        s = score_squad(self.squad, outcome_map(played))
        self.assertEqual(s["substitutions"], [])
        self.assertEqual(s["actual_starting_xi"], 20)
        self.assertEqual(s["actual_substitute_contribution"], 0)

    def test_non_appearance_activates_same_position_substitute(self):
        played = self.everyone()
        out = self.squad.starters["DEF"][0]
        del played[out]
        played[self.squad.bench["DEF"]] = 7
        s = score_squad(self.squad, outcome_map(played, absent=[out]))
        self.assertEqual(s["substitutions"], [{"position": "DEF", "out": out, "in": self.squad.bench["DEF"]}])
        self.assertEqual((s["actual_starting_xi"], s["actual_substitute_contribution"], s["actual_bonus_free_squad_points"]), (20, 7, 27))

    def test_substitute_counts_only_when_activated_and_played(self):
        played = self.everyone()
        played.update({self.squad.bench[p]: 9 for p in POSITIONS})
        s = score_squad(self.squad, outcome_map(played))
        self.assertEqual(s["actual_bonus_free_squad_points"], 22)  # unused bench adds nothing
        out = self.squad.starters["MID"][0]
        played = self.everyone()
        del played[out], played[self.squad.bench["MID"]]
        s = score_squad(self.squad, outcome_map(played, absent=[out, self.squad.bench["MID"]]))
        self.assertEqual((s["actual_bonus_free_squad_points"], s["substitutions"]), (20, []))

    def test_no_cross_position_substitution(self):
        played = self.everyone()
        out = self.squad.starters["DEF"][0]
        del played[out], played[self.squad.bench["DEF"]]
        played[self.squad.bench["MID"]] = 9
        s = score_squad(self.squad, outcome_map(played, absent=[out, self.squad.bench["DEF"]]))
        self.assertEqual((s["actual_bonus_free_squad_points"], s["substitutions"]), (20, []))

    def test_one_substitution_per_position_first_absent_starter(self):
        played = self.everyone()
        a, b = self.squad.starters["DEF"][0], self.squad.starters["DEF"][1]
        del played[a], played[b]
        s = score_squad(self.squad, outcome_map(played, absent=[a, b]))
        self.assertEqual(s["substitutions"], [{"position": "DEF", "out": a, "in": self.squad.bench["DEF"]}])
        self.assertEqual(s["actual_bonus_free_squad_points"], 20)

    def test_unknown_outcomes_make_the_score_incomplete_not_zero(self):
        played = self.everyone()
        del played[self.xi[0]]
        s = score_squad(self.squad, outcome_map(played))
        self.assertEqual(s["status"], "incomplete")
        self.assertIsNone(s["actual_bonus_free_squad_points"])
        played = self.everyone()
        played[self.xi[0]] = None  # appeared, points unknown
        self.assertIsNone(score_squad(self.squad, outcome_map(played))["actual_bonus_free_squad_points"])

    def test_negative_points_count(self):
        played = self.everyone()
        played[self.xi[0]] = -2
        self.assertEqual(score_squad(self.squad, outcome_map(played))["actual_bonus_free_squad_points"], 18)

    def test_expected_substitute_contribution_needs_probabilities(self):
        probs = {pid: (1.0, 3.0) for pid in self.squad.player_ids()}
        self.assertEqual(expected_substitute_contribution(self.squad, probs), 0.0)  # starters always play
        probs[self.squad.starters["GK"][0]] = (0.5, 3.0)
        probs[self.squad.bench["GK"]] = (0.4, 2.0)
        self.assertAlmostEqual(expected_substitute_contribution(self.squad, probs), 0.5 * 0.4 * 2.0)
        probs[self.squad.bench["FWD"]] = (None, None)
        self.assertIsNone(expected_substitute_contribution(self.squad, probs))


class Hindsight(unittest.TestCase):
    def test_hindsight_is_exact_and_beats_every_squad_on_small_instances(self):
        rng = random.Random(11)
        for trial in range(15):
            spec = [("GK", rng.randint(4, 6), rng.randint(1, 8), 0) for _ in range(3)] \
                + [(p, rng.randint(4, 9), rng.randint(1, 8), 0) for p in ("DEF",) * 5 + ("MID",) * 5 + ("FWD",) * 4]
            cands = pool(spec)
            outcomes = {c.player_id: (Outcome(True, rng.randint(-1, 12)) if rng.random() < 0.7 else Outcome(False, None)) for c in cands}
            rules = rules_for_stage(Stage.ROUND_OF_16, 110 * M)
            real = [Candidate(c.player_id, c.position, c.price, c.club_id, float(outcomes[c.player_id].points or 0)) for c in cands]
            expected = brute_force(real, rules)
            if expected is None:
                continue
            squad, info = hindsight_optimum(cands, outcomes, rules)
            self.assertAlmostEqual(info["upper_bound"], expected[0], places=6)
            if info["exact"]:
                self.assertEqual(info["score"]["actual_bonus_free_squad_points"], expected[0])
            # a model squad built from noisy predictions never beats the hindsight bound
            noisy = [Candidate(c.player_id, c.position, c.price, c.club_id, rng.uniform(0, 10)) for c in cands]
            model = score_squad(optimize_squad(noisy, rules), outcomes)["actual_bonus_free_squad_points"]
            self.assertLessEqual(model, info["upper_bound"] + 1e-9)


def synthetic_payload():
    cands = basic_pool()
    rows = [{"player_id": c.player_id, "position_code": {"GK": 1, "DEF": 2, "MID": 3, "FWD": 4}[c.position],
             "price": float(c.price), "team_id": c.club_id, "injured_status_code": 0, "expelled_status_code": 0} for c in cands]
    rows.append({"player_id": 500, "position_code": None, "price": 5e6, "team_id": 1})  # no position: dropped
    models = {}
    for name, shift in (("a", 0.0), ("b", 1.0)):
        preds = [{"player_id": c.player_id, "expected_points": c.predicted + shift * (c.player_id % 3), "abstained": False,
                  "appearance_probability": 0.8, "points_given_appearance": c.predicted} for c in cands]
        models[name] = {"predictions": preds}
    models["b"]["predictions"][3] = {"player_id": 4, "expected_points": None, "abstained": True}  # missing in b
    targets = {c.player_id: {"appeared": c.player_id % 4 != 0, "target_points": c.player_id % 5} for c in cands}
    return {"season_id": 12, "round_id": 289, "round_index": 5, "population": {"eligible_rows": rows}, "models": models}, targets


class Evaluation(unittest.TestCase):
    def test_compare_squads_populations_and_immutability(self):
        payload, targets = synthetic_payload()
        before = canonical_sha256(payload)
        snapshot = copy.deepcopy(payload)
        report = compare_squads(payload, targets, rules_for_round(12, 289, 120_000_000))
        self.assertEqual(canonical_sha256(payload), before)
        self.assertEqual(payload, snapshot)
        self.assertEqual(report["pool"]["usable"], 21)
        self.assertEqual(report["pool"]["dropped"]["no_position"], 1)
        self.assertEqual(report["pool"]["common"], 20)  # player 4 lacks b's prediction: excluded, not zero
        common, own = report["populations"]["common"], report["populations"]["own"]
        self.assertEqual(common["models"]["a"]["candidates"], 20)
        self.assertEqual(own["models"]["a"]["candidates"], 21)
        self.assertNotIn(4, {p["player_id"] for p in common["models"]["a"]["players"]})
        for scope in (common, own):
            for m in scope["models"].values():
                self.assertEqual(m["status"], "ok")
                self.assertEqual(m["actual_bonus_free_squad_points"], m["actual_starting_xi"] + m["actual_substitute_contribution"])
                self.assertIsNotNone(m["expected_substitute_contribution_diagnostic"])
                if m["regret"] is not None:
                    self.assertGreaterEqual(m["regret"], 0)
            actuals = [r["actual_bonus_free_squad_points"] for r in scope["ranking"]]
            self.assertEqual(actuals, sorted(actuals, reverse=True))
        self.assertIn("a|b", common["overlap"])

    def test_squads_and_formations_never_depend_on_actual_outcomes(self):
        payload, targets = synthetic_payload()
        flipped = {pid: {"appeared": not t["appeared"], "target_points": 20 - t["target_points"]} for pid, t in targets.items()}
        rules = rules_for_round(12, 289, 120_000_000)
        a, b = compare_squads(payload, targets, rules), compare_squads(payload, flipped, rules)
        for scope in ("common", "own"):
            for name in ("a", "b"):
                ma, mb = a["populations"][scope]["models"][name], b["populations"][scope]["models"][name]
                self.assertEqual(ma["squad"]["starters"], mb["squad"]["starters"])
                self.assertEqual(ma["squad"]["bench"], mb["squad"]["bench"])
                fa, fb = ma["formation_validation"], mb["formation_validation"]
                self.assertEqual(fa["free_formation"], fb["free_formation"])
                self.assertEqual([(r["formation"], r["predicted_starting_xi"], r["squad"]) for r in fa["formations"]],
                                 [(r["formation"], r["predicted_starting_xi"], r["squad"]) for r in fb["formations"]])
                self.assertTrue(fa["consistent"])
                self.assertEqual(len(fa["formations"]), 7)


SEVEN = ["3-4-3", "3-5-2", "4-3-3", "4-4-2", "4-5-1", "5-3-2", "5-4-1"]


def shaped_pool(defs, mids, fwds, others=(1, 1, 1)):
    """Cheap players on distinct clubs; exactly `defs`/`mids`/`fwds` players of each outfield line score 10, the
    rest score `others`, so the formation (defs, mids, fwds) is the unique XI optimum when it is legal."""
    spec = [("GK", 5, 100 + i, 4 - i) for i in range(3)]
    for pos, top, low, count in (("DEF", defs, others[0], 7), ("MID", mids, others[1], 7), ("FWD", fwds, others[2], 5)):
        base = len(spec) + 200
        spec += [(pos, 5, base + i, 10 if i < top else low) for i in range(count)]
    return pool(spec)


class FormationFreedom(unittest.TestCase):
    rules = rules_for_stage(Stage.LEAGUE_PHASE, 120 * M)

    def test_exactly_the_seven_sport5_formations_are_legal(self):
        self.assertEqual([formation_name(f) for f in legal_formations(self.rules)], SEVEN)
        for stage in Stage:  # the club limit changes by stage, the formations do not
            self.assertEqual(len(legal_formations(rules_for_stage(stage, 120 * M))), 7)

    def test_each_formation_is_chosen_when_it_is_uniquely_optimal(self):
        for name in SEVEN:  # includes 3-5-2, 4-4-2 and 5-3-2
            d, m, f = map(int, name.split("-"))
            cands = shaped_pool(d, m, f)
            squad = optimize_squad(cands, self.rules)
            self.assertEqual(squad.formation, name)
            self.assertAlmostEqual(squad.predicted_starting_xi, 4 + 100)
            scan = formation_scan(cands, self.rules)
            self.assertEqual((scan["tied_formations"], scan["verdict"], scan["consistent"]), ([name], "strict optimum", True))

    def test_343_is_not_chosen_when_it_is_not_optimal(self):
        for name in ("3-5-2", "4-4-2", "5-3-2"):
            d, m, f = map(int, name.split("-"))
            self.assertNotEqual(optimize_squad(shaped_pool(d, m, f), self.rules).formation, "3-4-3")

    def test_fixed_formations_are_legal_and_match_brute_force(self):
        rng = random.Random(21)
        checked = 0
        for trial in range(8):
            spec = [("GK", rng.randint(4, 6), rng.randint(1, 7), rng.uniform(0, 6)) for _ in range(2)] \
                + [(p, rng.randint(4, 10), rng.randint(1, 7), rng.uniform(-1, 9)) for p in ("DEF",) * 6 + ("MID",) * 6 + ("FWD",) * 3]
            cands = pool(spec)
            rules = rules_for_stage(rng.choice(list(Stage)), rng.randint(90, 115) * M)
            by_id = {c.player_id: c for c in cands}
            fixed = {}
            for f in legal_formations(rules):
                expected = brute_force(cands, rules, f)
                if expected is None:
                    with self.assertRaises(SquadInfeasible):
                        optimize_squad(cands, rules, f)
                    continue
                sq = optimize_squad(cands, rules, f)
                self.assertEqual(sq.formation, formation_name(f))
                self.assertEqual(check_squad(sq, by_id), [])  # budget, club cap, one substitute per position
                self.assertLessEqual(sq.cost, rules.budget)
                self.assertLessEqual(max(sq.club_counts.values()), rules.max_per_club)
                self.assertAlmostEqual(sq.predicted_starting_xi, expected[0], places=5)
                self.assertAlmostEqual(sq.predicted_bench, expected[1], places=5)
                fixed[formation_name(f)] = sq.predicted_starting_xi
                checked += 1
            if fixed:
                scan = formation_scan(cands, rules)
                self.assertTrue(scan["consistent"])
                self.assertAlmostEqual(scan["free"].predicted_starting_xi, max(fixed.values()), places=5)
                self.assertIn(scan["free"].formation, scan["tied_formations"])
        self.assertGreater(checked, 20)

    def test_formation_ties_are_broken_by_the_bench_policy_then_ids(self):
        # Four DEF, four MID and three FWD score 10: 3-4-3, 4-3-3 and 4-4-2 tie on the XI (100 + GK).
        # Bench policy: leftovers DEF 2, MID 1, FWD 3, so the bench is 3-4-3: 10+1+3, 4-3-3: 2+10+3, 4-4-2: 2+1+10.
        cands = shaped_pool(4, 4, 3, others=(2, 1, 3))
        scan = formation_scan(cands, self.rules)
        self.assertEqual(scan["tied_formations"], ["3-4-3", "4-3-3", "4-4-2"])
        self.assertEqual(scan["verdict"], "tied on predicted XI; chosen by the bench policy then the lowest player ids")
        self.assertEqual(scan["free"].formation, "4-3-3")
        self.assertTrue(scan["consistent"])
        for _ in range(3):
            self.assertEqual(optimize_squad(list(reversed(cands)), self.rules).as_dict()["starters"], scan["free"].as_dict()["starters"])

    def test_illegal_formation_is_refused(self):
        with self.assertRaises(ValueError):
            optimize_squad(basic_pool(), self.rules, (2, 5, 3))

    def test_input_order_does_not_change_objectives(self):
        cands = basic_pool()
        base = formation_scan(cands, self.rules)
        shuffled = cands[:]
        random.Random(5).shuffle(shuffled)
        again = formation_scan(shuffled, self.rules)
        self.assertEqual({k: v["predicted_starting_xi"] for k, v in base["formations"].items()},
                         {k: v["predicted_starting_xi"] for k, v in again["formations"].items()})
        self.assertEqual(base["free"].formation, again["free"].formation)


if __name__ == "__main__":
    unittest.main()
