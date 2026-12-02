import unittest

from pydantic import ValidationError

from app.models.fantasy import PositionRule, SeasonRules
from app.services.squad_rules import APPROVED_BUDGET, APPROVED_MAX_PER_CLUB, SquadIn, SquadRules, validate_squad
from tests.teams.data import SHARED_CASES, shared_players, shared_rules, squad


class SharedCasesTest(unittest.TestCase):
    """The same cases run in frontend/src/lib/squadShared.test.ts: both sides must agree."""

    def test_every_shared_case(self):
        players = shared_players()
        for case in SHARED_CASES["cases"]:
            with self.subTest(case["name"]):
                issues = validate_squad(SquadIn.model_validate(squad(**case["patch"])), players, shared_rules(case.get("rules")))
                self.assertEqual(not issues, case["valid"], [i.code for i in issues])
                self.assertEqual(sorted(i.code for i in issues), sorted(case["codes"]))
                self.assertTrue(all(i.message for i in issues))

    def test_formation_is_derived_from_the_starters(self):
        self.assertEqual(SquadIn.model_validate(squad()).formation(), "4-4-2")
        three_five_two = SHARED_CASES["cases"][1]["patch"]
        self.assertEqual(SquadIn.model_validate(squad(**three_five_two)).formation(), "3-5-2")
        self.assertIsNone(SquadIn.model_validate(squad(starters={"GK": [1], "DEF": [], "MID": [], "FWD": []})).formation())


class CanonicalFormatTest(unittest.TestCase):
    def test_canonical_round_trip(self):
        s = SquadIn.model_validate(squad())
        self.assertEqual(s.canonical(), squad())
        self.assertEqual(len(s.player_ids()), 15)

    def test_client_metadata_is_refused(self):
        forged = [
            {**squad(), "user_id": "someone-else"},
            {**squad(), "budget": 999_000_000},
            squad(starters={"GK": [1], "DEF": [10, 11, 12, 13], "MID": [20, 21, 22, 23], "FWD": [30, 31], "price": [1]}),
            squad(bench={"GK": 2, "DEF": 14, "MID": 24, "FWD": 32, "club": 1}),
            squad(captain_id="30"),  # strict ints only
            squad(starters={"GK": [{"id": 1, "price": 1}], "DEF": [10, 11, 12, 13], "MID": [20, 21, 22, 23], "FWD": [30, 31]}),
        ]
        for body in forged:
            with self.subTest(body=str(body)[:80]), self.assertRaises(ValidationError):
                SquadIn.model_validate(body)

    def test_oversized_lines_are_refused(self):
        with self.assertRaises(ValidationError):
            SquadIn.model_validate(squad(starters={"GK": list(range(12)), "DEF": [], "MID": [], "FWD": []}))


class AuthoritativeDataTest(unittest.TestCase):
    def test_prices_and_positions_come_from_the_server(self):
        players = shared_players()
        players[30] = players[30].model_copy(update={"price": 60_000_000.0})  # the real price, whatever the client thinks
        codes = [i.code for i in validate_squad(SquadIn.model_validate(squad()), players, shared_rules())]
        self.assertEqual(codes, ["over_budget"])
        players = shared_players()
        players[31] = players[31].model_copy(update={"position": "DEF"})
        codes = [i.code for i in validate_squad(SquadIn.model_validate(squad()), players, shared_rules())]
        self.assertIn("wrong_position", codes)


class RulesFromSeasonTest(unittest.TestCase):
    def test_season_values_are_used(self):
        rules = SeasonRules(starting_budget=100_000_000.0, starters=11, reserves=4, max_players_per_team=3,
                            substitutions_per_round=3, bonus_types={},
                            positions=[PositionRule(position="DEF", position_code=2, name=None, min_starters=4,
                                                    max_starters=5, min_reserves=1, max_reserves=1)])
        r = SquadRules.from_season(rules)
        self.assertEqual((r.budget, r.max_per_club, r.lines["DEF"], r.lines["MID"]), (100_000_000, 3, (4, 5), (3, 5)))

    def test_missing_season_values_fall_back_to_the_approved_rules(self):
        rules = SeasonRules(starting_budget=None, starters=None, reserves=None, max_players_per_team=None,
                            substitutions_per_round=None, bonus_types={}, positions=[])
        r = SquadRules.from_season(rules)
        self.assertEqual((r.starters, r.budget, r.max_per_club), (11, APPROVED_BUDGET, APPROVED_MAX_PER_CLUB))
        self.assertEqual((APPROVED_BUDGET, APPROVED_MAX_PER_CLUB), (120_000_000, 2))
