"""Recommendation benchmark: legality, completion feasibility, ranking, metrics, scenarios and isolation."""
import itertools
import json
import os
import random
import unittest
from collections import Counter

from app.prediction import recommendation_benchmark as rb
from app.prediction.ensemble_experiment import FREEZES, verify_freeze
from app.prediction.registry import MODELS
from app.prediction.squad_optimizer import POSITIONS

P, S = rb.Player, rb.Slot
M = 1_000_000
FZ = os.path.join(os.path.dirname(__file__), "..", "..", "..", "Fantasy League AI", "freezes")


def league(n_per_pos=12, clubs=8, seed=3):
    rng = random.Random(seed)
    players, pid = {}, 1
    for pos in POSITIONS:
        for _ in range(n_per_pos):
            players[pid] = P(pid, pos, rng.randrange(4, 13) * M, rng.randrange(clubs))
            pid += 1
    return players


def full_squad(players):
    """A legal 3-4-3 squad of the cheapest players with club limits respected."""
    slots = [S("GK", "starter")] + [S("DEF", "starter")] * 3 + [S("MID", "starter")] * 4 + [S("FWD", "starter")] * 3 \
        + [S(p, "bench") for p in POSITIONS]
    chosen, clubs = {}, Counter()
    for slot in slots:
        p = min((p for p in players.values() if p.position == slot.position and p.id not in chosen
                 and clubs[p.club] < rb.MAX_PER_CLUB), key=lambda p: (p.price, p.id))
        chosen[p.id] = slot
        clubs[p.club] += 1
    return chosen


class LegalityTest(unittest.TestCase):
    def setUp(self):
        self.players = {1: P(1, "DEF", 5 * M, 10), 2: P(2, "DEF", 5 * M, 10), 3: P(3, "DEF", 6 * M, 11),
                        4: P(4, "MID", 6 * M, 12), 5: P(5, "DEF", 9 * M, 13), 6: P(6, "DEF", 4 * M, 10)}
        self.target = S("DEF", "starter")

    def check(self, squad, pid, budget):
        return rb.immediate_error(squad, self.players[pid], self.target, self.players, budget)

    def test_position_owned_budget_and_club(self):
        self.assertEqual(self.check((1,), 4, 100 * M), "wrong_position")
        self.assertEqual(self.check((1,), 1, 100 * M), "already_in_squad")
        self.assertEqual(self.check((1,), 5, 13 * M), "budget")       # 13 - 5 = 8 left < 9
        self.assertIsNone(self.check((1,), 5, 14 * M))                 # 9 <= 9
        self.assertEqual(self.check((1, 2), 6, 100 * M), "club_limit")  # club 10 already twice
        self.assertIsNone(self.check((1, 2), 3, 100 * M))

    def test_outgoing_player_is_removed_before_checks(self):
        """Replacing player 2 (club 10, 5M) frees both its club place and its price."""
        sc = rb.Scenario("x", 1, "replacement", "t", (1, 4), (self.target,), self.target, 2)
        pool = list(self.players.values())
        legal, reasons = rb.legal_candidates(sc, pool, self.players, budget=5 * M + 6 * M + 5 * M)
        self.assertEqual(legal, [6])                 # club 10 has one player after removing 2; 4M <= 5M left
        self.assertEqual(reasons["outgoing_player"], 1)  # 2 itself is not a replacement
        self.assertEqual(reasons["budget"], 2)       # players 3 (6M) and 5 (9M) exceed the freed 5M
        self.assertFalse(rb.validate_recommendation(sc, 2, pool, self.players, budget=16 * M))
        with_2 = rb.Scenario("z", 1, "replacement", "t", (1, 2, 4), (self.target,), self.target, 7)
        self.assertEqual(rb.immediate_error(with_2.squad, self.players[6], self.target, self.players), "club_limit")

    def test_empty_slot_has_no_outgoing_and_requires_completion(self):
        players = {10: P(10, "GK", 4 * M, 1), 11: P(11, "GK", 5 * M, 2), 20: P(20, "FWD", 9 * M, 3),
                   21: P(21, "FWD", 3 * M, 4), 22: P(22, "FWD", 8 * M, 5)}
        pool = list(players.values())
        slots = (S("FWD", "starter"), S("GK", "bench"))
        sc = rb.Scenario("y", 1, "empty_slot", "t", (), slots, S("FWD", "starter"), None)
        legal, reasons = rb.legal_candidates(sc, pool, players, budget=12 * M)
        # 20 (9M) is individually affordable but leaves 3M, below the cheapest GK (4M): completion infeasible.
        self.assertEqual(sorted(legal), [21, 22])
        self.assertEqual(reasons["completion_infeasible"], 1)
        self.assertFalse(rb.validate_recommendation(sc, 20, pool, players, budget=12 * M))
        self.assertTrue(rb.validate_recommendation(sc, 22, pool, players, budget=12 * M))


class CompletionTest(unittest.TestCase):
    def brute(self, squad, slots, pool, players):
        need = Counter(s.position for s in slots)
        free = [p for p in pool if p.id not in squad]
        best = None
        for combo in itertools.combinations(free, sum(need.values())):
            if Counter(p.position for p in combo) != need:
                continue
            clubs = rb.club_counts(squad, players) + Counter(p.club for p in combo)
            if max(clubs.values()) > rb.MAX_PER_CLUB:
                continue
            cost = sum(p.price for p in combo)
            best = cost if best is None else min(best, cost)
        return best

    def test_exact_against_brute_force_including_binding_club_limits(self):
        rng = random.Random(7)
        for trial in range(60):
            players = {i: P(i, rng.choice(("DEF", "MID")), rng.randrange(4, 9) * M, rng.randrange(3)) for i in range(1, 11)}
            pool = list(players.values())
            squad = tuple(rng.sample(sorted(players), 2))
            slots = [S(rng.choice(("DEF", "MID")), "starter") for _ in range(rng.randint(1, 3))]
            self.assertEqual(rb.min_completion_cost(squad, slots, pool, players), self.brute(squad, slots, pool, players), trial)

    def test_no_slots_costs_nothing(self):
        self.assertEqual(rb.min_completion_cost((), [], [], {}), 0)


class RankingTest(unittest.TestCase):
    def test_deterministic_order_ties_and_fewer_than_k(self):
        values = {5: 2.0, 3: 2.0, 9: 1.0, 1: None}
        self.assertEqual(rb.recommend(values, [9, 5, 3, 1]), [3, 5, 9])  # tie -> lower id first; None never ranked
        self.assertEqual(rb.recommend(values, [9]), [9])
        self.assertEqual(rb.recommend({i: float(i) for i in range(10)}, range(10)), [9, 8, 7, 6, 5])

    def test_metrics_and_ties(self):
        self.assertEqual(rb.pairwise_accuracy([1, 2, 3], [1, 2, 3]), 1.0)
        self.assertEqual(rb.pairwise_accuracy([1, 1], [0, 5]), 0.5)  # predicted tie counts half
        self.assertIsNone(rb.pairwise_accuracy([1, 2], [3, 3]))      # no informative pair
        self.assertAlmostEqual(rb.ndcg([3, 0], [3, 0, 1], 2), 3 / (3 + 1 / 1.584962500721156))
        self.assertIsNone(rb.ndcg([0], [0, 0], 1))
        legal = [1, 2, 3, 4, 5, 6]
        points = {1: 2, 2: 12, 3: 0, 4: 6, 5: 1, 6: -1}
        values = {1: 6.0, 2: 5.0, 3: 4.0, 4: 3.0, 5: 2.0, 6: 1.0}
        m = rb.scenario_metrics(rb.recommend(values, legal), legal, values, points, outgoing_points=3)
        self.assertEqual((m["top1"], m["top5_best"], m["regret"], m["replacement_gain"]), (2, 12, 10, -1))
        self.assertEqual((m["high_scorers_eligible"], m["high_scorer_recall5"], m["high_scorer_hit5"]), (1, 1.0, True))
        self.assertAlmostEqual(m["top3_mean"], (2 + 12 + 0) / 3)

    def test_summary_weights_rounds_equally(self):
        rows = [{"method": "a", "round_id": 285, "top1": 10}, {"method": "a", "round_id": 285, "top1": 0},
                {"method": "a", "round_id": 286, "top1": 2}]
        s = rb.summarize(rows)["a"]["top1"]
        self.assertEqual(s["per_round"], {1: 5, 2: 2})
        self.assertEqual(s["mean_of_rounds"], 3.5)


class ScenarioTest(unittest.TestCase):
    def test_scenarios_are_deterministic_legal_and_outcome_free(self):
        players = league()
        pool = list(players.values())
        squad = full_squad(players)
        a = rb.build_scenarios(285, [("ctx", squad)])
        b = rb.build_scenarios(285, [("ctx", squad)])
        self.assertEqual(a, b)
        counts = Counter(sc.type for sc in a)
        self.assertEqual(counts, {"replacement": 15, "empty_slot": rb.N_PARTIAL_PER_SQUAD,
                                  "near_complete": rb.N_NEAR_COMPLETE_PER_SQUAD})
        for sc in a:
            self.assertIn(sc.target, sc.open_slots)
            self.assertEqual(len(sc.squad) + len(sc.open_slots), 15)
            self.assertEqual(sc.outgoing is not None, sc.type == "replacement")
            legal, _ = rb.legal_candidates(sc, pool, players)
            for pid in rb.recommend({i: float(players[i].price) for i in legal}, legal):
                self.assertTrue(rb.validate_recommendation(sc, pid, pool, players))
        # Neither scenario generation nor ranking takes outcomes as an argument.
        import inspect
        for fn in (rb.build_scenarios, rb.build_contexts, rb.legal_candidates, rb.recommend, rb.sampled_squad):
            self.assertNotIn("results", inspect.signature(fn).parameters)

    def test_sampled_squads_are_legal_and_seeded(self):
        players = league(n_per_pos=10)
        pool = list(players.values())
        s1 = rb.sampled_squad(random.Random(5), pool, players)
        s2 = rb.sampled_squad(random.Random(5), pool, players)
        self.assertEqual(s1, s2)
        self.assertEqual(len(s1), 15)
        self.assertLessEqual(sum(players[i].price for i in s1), rb.BUDGET)
        self.assertLessEqual(max(rb.club_counts(s1, players).values()), rb.MAX_PER_CLUB)
        self.assertEqual(Counter(s for s in s1.values() if s.kind == "bench"), Counter(S(p, "bench") for p in POSITIONS))
        starters = Counter(s.position for s in s1.values() if s.kind == "starter")
        self.assertIn((starters["DEF"], starters["MID"], starters["FWD"]), rb.FORMATIONS)

    def test_common_pool_requires_every_advanced_model(self):
        ref = {i: {"player_id": i, "position_code": 1 + i % 4, "price": 5 * M, "team_id": i} for i in range(1, 6)}
        preds = {m: {str(i): 1.0 for i in range(1, 6)} for m in rb.ADVANCED}
        preds["event_v3"].pop("3")
        preds["wa_uefa_v1_1"] = {"1": 1.0}
        results = {i: {"target_points": 1} for i in range(1, 5)}
        _, _, _, pool = rb.round_inputs({"predictions": preds, "features": {}}, ref, results)
        self.assertEqual([p.id for p in pool], [1, 2, 4])  # 3 lacks event_v3, 5 lacks an outcome; WA does not restrict

    def test_baselines_omit_missing_history(self):
        players = {1: P(1, "MID", 5 * M, 1), 2: P(2, "MID", 7 * M, 2)}
        feats = {1: {"team_matches_played_before": 2, "points_known_sum": 8, "minutes": 90,
                     "form_last3_points_avg": 4.0, "appearance_rate": 0.5}, 2: {"team_matches_played_before": 0}}
        b = rb.baseline_values(feats, players, [1, 2])
        self.assertEqual(b["baseline:season_points_per_match"], {1: 4.0})
        self.assertEqual(b["baseline:form_x_reliability"], {1: 2.0})
        self.assertEqual(b["baseline:playing_time"], {1: 0.5})
        self.assertEqual(b["baseline:price"], {1: 5 * M, 2: 7 * M})


class IsolationTest(unittest.TestCase):
    def test_not_registered_or_imported_by_the_application(self):
        for name in rb.ADVANCED[3:]:
            self.assertNotIn(name, MODELS)
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in ("recommendation_benchmark.py", "recommendation_tables.py"):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        text = fh.read()
                        self.assertNotIn("recommendation_benchmark", text, f)
                        self.assertNotIn("recommendation_tables", text, f)

    @unittest.skipUnless(all(os.path.exists(os.path.join(FZ, n)) for n, _ in FREEZES.values()), "freezes not available")
    def test_original_freezes_verify(self):
        for name, sha in FREEZES.values():
            with open(os.path.join(FZ, name), encoding="utf-8") as f:
                verify_freeze(json.load(f), sha)


if __name__ == "__main__":
    unittest.main()
