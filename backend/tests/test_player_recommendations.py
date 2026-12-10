"""Eligibility and ranking of recommended players (app/services/player_recommendations.py): synthetic data only."""
import unittest
from collections import Counter

from app.services.player_recommendations import (Candidate, Slot, SquadInputError, check_draft, formations,
                                                 legal_candidates, min_completion_cost, rank)
from app.services.squad_rules import SquadIn, SquadRules

M = 1_000_000
LINES = {"GK": (1, 1), "DEF": (3, 5), "MID": (3, 5), "FWD": (1, 3)}


def rules(budget=120 * M, max_per_club=2):
    return SquadRules(11, dict(LINES), budget, max_per_club)


def pool_of(*rows):
    return {i: Candidate(i, pos, price, club) for i, pos, price, club in rows}


def big_pool():
    """Plenty of cheap players on distinct clubs for every position, plus a few named ones."""
    rows, pid = [], 1000
    for pos, n in (("GK", 4), ("DEF", 12), ("MID", 12), ("FWD", 8)):
        for k in range(n):
            rows.append((pid, pos, 4 * M + k * M // 2, 100 + pid))
            pid += 1
    return rows


def squad(starters=None, bench=None):
    s = {"GK": [], "DEF": [], "MID": [], "FWD": []}
    s.update(starters or {})
    b = {"GK": None, "DEF": None, "MID": None, "FWD": None}
    b.update(bench or {})
    return SquadIn(starters=s, bench=b, captain_id=None, vice_captain_id=None)


class FormationsTest(unittest.TestCase):
    def test_the_seven_formations_follow_from_the_line_limits(self):
        got = sorted("-".join(str(f[p]) for p in ("DEF", "MID", "FWD")) for f in formations(rules()))
        self.assertEqual(got, ["3-4-3", "3-5-2", "4-3-3", "4-4-2", "4-5-1", "5-3-2", "5-4-1"])


class LegalityTest(unittest.TestCase):
    def test_only_the_slot_position_and_not_players_already_selected(self):
        pool = pool_of(*big_pool(), (1, "FWD", 9 * M, 1), (2, "FWD", 9 * M, 2), (3, "MID", 9 * M, 3))
        legal, reasons = legal_candidates(squad({"FWD": [1]}), Slot("starter", "FWD"), pool, rules())
        self.assertNotIn(1, legal)
        self.assertIn(2, legal)
        self.assertNotIn(3, legal)
        self.assertEqual(reasons["already_in_squad"], 1)

    def test_budget_uses_the_remaining_money(self):
        pool = pool_of(*big_pool(), (1, "GK", 110 * M, 1), (2, "FWD", 11 * M, 2), (3, "FWD", 10 * M, 3))
        legal, reasons = legal_candidates(squad({"GK": [1]}), Slot("starter", "FWD"), pool, rules())
        self.assertNotIn(2, legal)  # 110 + 11 > 120
        self.assertGreaterEqual(reasons["budget"], 1)

    def test_club_limit_follows_the_stage_rules(self):
        clubmates = [(1, "DEF", 5 * M, 9), (2, "DEF", 5 * M, 9), (3, "MID", 5 * M, 9), (4, "FWD", 5 * M, 9)]
        pool = pool_of(*big_pool(), *clubmates)
        draft = squad({"DEF": [1, 2], "MID": [3]})
        for limit, allowed in ((2, False), (3, False), (4, True), (7, True), (9, True)):
            legal, _ = legal_candidates(draft, Slot("starter", "FWD"), pool, rules(max_per_club=limit))
            self.assertEqual(4 in legal, allowed, f"club limit {limit}")

    def test_a_partial_squad_must_stay_completable_within_the_budget(self):
        # 10 slots open after the pick; the cheapest completion costs 10 x 4M+ -> a 75M forward leaves too little.
        pool = pool_of(*big_pool(), (1, "FWD", 75 * M, 1), (2, "FWD", 30 * M, 2))
        draft = squad({"GK": [1000]}, {"GK": 1001, "DEF": 1004, "MID": 1016})
        legal, reasons = legal_candidates(draft, Slot("starter", "FWD"), pool, rules())
        self.assertNotIn(1, legal)
        self.assertIn(2, legal)
        self.assertGreaterEqual(reasons["completion_infeasible"], 1)

    def test_completion_respects_club_limits(self):
        # Everything is filled except one forward and the bench goalkeeper; the only goalkeepers left are from club 9,
        # which already has one player. A club-9 forward would use club 9's last place and leave no goalkeeper.
        xi = {"GK": [1], "DEF": [1004, 1005, 1006, 1007], "MID": [1016, 1017, 1018, 1019], "FWD": [1028]}
        bench = {"DEF": 1008, "MID": 1020, "FWD": 1029}
        pool = pool_of(*[r for r in big_pool() if r[1] != "GK"], (1, "GK", 5 * M, 9), (2, "GK", 4 * M, 9),
                       (3, "FWD", 5 * M, 9), (4, "FWD", 5 * M, 5))
        legal, reasons = legal_candidates(squad(xi, bench), Slot("starter", "FWD"), pool, rules())
        self.assertNotIn(3, legal)
        self.assertIn(4, legal)
        self.assertEqual(reasons["completion_infeasible"], 1)
        self.assertIsNone(min_completion_cost(Counter({"GK": 1}), {1, 3}, Counter({9: 2}), list(pool.values()), 2))
        self.assertEqual(min_completion_cost(Counter({"GK": 1}), {1}, Counter({9: 1}), list(pool.values()), 2), 4 * M)

    def test_bench_slot_takes_its_own_position_only_when_empty(self):
        pool = pool_of(*big_pool())
        legal, reasons = legal_candidates(squad(bench={"MID": 1016}), Slot("bench", "MID"), pool, rules())
        self.assertEqual((legal, reasons["bench_slot_taken"]), ([], 1))
        legal, _ = legal_candidates(squad(), Slot("bench", "GK"), pool, rules())
        self.assertTrue(legal and all(pool[i].position == "GK" for i in legal))

    def test_a_full_line_or_full_xi_has_no_candidates(self):
        pool = pool_of(*big_pool())
        legal, reasons = legal_candidates(squad({"FWD": [1028, 1029, 1030]}), Slot("starter", "FWD"), pool, rules())
        self.assertEqual((legal, reasons["line_full"]), ([], 1))
        xi = {"GK": [1000], "DEF": [1004, 1005, 1006, 1007], "MID": [1016, 1017, 1018, 1019], "FWD": [1028, 1029]}
        legal, reasons = legal_candidates(squad(xi), Slot("starter", "MID"), pool, rules())
        self.assertEqual((legal, reasons["starters_full"]), ([], 1))

    def test_a_line_that_would_block_every_formation_is_refused(self):
        pool = pool_of(*big_pool())
        five_mid = {"GK": [1000], "DEF": [1004, 1005, 1006], "MID": [1016, 1017, 1018, 1019, 1020]}
        legal, reasons = legal_candidates(squad(five_mid), Slot("starter", "DEF"), pool, rules())
        self.assertTrue(legal)  # 4-5-1 is still reachable
        five_mid["DEF"].append(1007)
        legal, reasons = legal_candidates(squad(five_mid), Slot("starter", "DEF"), pool, rules())
        self.assertEqual((legal, reasons["lineup_not_completable"]), ([], 1))  # 5-5-0 has no forward

    def test_a_saved_player_no_longer_offered_still_counts_for_budget_and_clubs(self):
        pool = pool_of(*big_pool(), (2, "FWD", 9 * M, 9))
        known = {**pool, 1: Candidate(1, "FWD", 9 * M, 9), 3: Candidate(3, "MID", 5 * M, 9)}
        legal, _ = legal_candidates(squad({"FWD": [1], "MID": [3]}), Slot("starter", "FWD"), pool, rules(), known)
        self.assertNotIn(2, legal)  # club 9 already has two


class DraftCheckTest(unittest.TestCase):
    def test_client_claims_are_checked_against_stored_positions(self):
        pool = pool_of(*big_pool())
        with self.assertRaises(SquadInputError):
            check_draft(squad({"FWD": [1000]}), pool, rules())  # a goalkeeper placed up front
        with self.assertRaises(SquadInputError):
            check_draft(squad({"FWD": [1028]}, {"FWD": 1028}), pool, rules())  # the same player twice
        check_draft(squad({"FWD": [1028]}), pool, rules())


class RankTest(unittest.TestCase):
    def test_highest_expected_points_first_ties_by_id_and_at_most_five(self):
        values = {1: 3.0, 2: 7.5, 3: 7.5, 4: 1.0, 5: 4.0, 6: 2.0, 7: 9.0}
        self.assertEqual(rank(values, [1, 2, 3, 4, 5, 6, 7]), [7, 2, 3, 5, 1])

    def test_fewer_than_five_and_players_without_a_prediction_are_left_out(self):
        self.assertEqual(rank({1: 2.0, 2: None}, [1, 2, 3]), [1])
        self.assertEqual(rank({}, [1, 2]), [])
