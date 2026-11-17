import unittest

from app.scoring import DataIssue, EventType, ResultStatus, parse_game, score_match
from tests.scoring.fixtures import POSITIONS, TEAM_A, TEAM_B, event, game, sub

G, A, SUBST, RED, YEL = EventType.GOAL, EventType.ASSIST, EventType.SUBSTITUTION, EventType.RED_CARD, EventType.YELLOW_CARD


def score(raw, positions=POSITIONS):
    result = score_match(parse_game(raw), positions)
    return {p.player_id: p for p in result.players}, result


class BasicMatchTest(unittest.TestCase):
    def test_goalless_draw(self):
        players, result = score(game())
        self.assertEqual(len(players), 22)  # unused substitutes do not appear
        self.assertNotIn(12, players)
        self.assertEqual(players[1].points, 6)  # GK: 2 minutes + 4 clean sheet
        self.assertEqual(players[2].points, 6)  # DEF
        self.assertEqual(players[6].points, 2)  # MID: no clean-sheet points
        self.assertEqual(players[10].points, 2)
        self.assertTrue(all(p.status is ResultStatus.OK for p in players.values()))
        self.assertEqual(result.issues, ())


class GoalsAndAssistsTest(unittest.TestCase):
    def test_brace_with_assists(self):
        players, _ = score(game([event(G, 10, 10, TEAM_A), event(A, 10, 6, TEAM_A),
                                 event(G, 20, 10, TEAM_A), event(A, 20, 6, TEAM_A)]))
        self.assertEqual(players[10].components["Goals"], 9)  # 2 x 4 + 1 brace bonus
        self.assertEqual(players[10].points, 11)
        self.assertEqual(players[6].components["Assists"], 6)
        self.assertEqual(players[6].points, 8)
        self.assertEqual(players[21].goals_conceded, 2)
        self.assertEqual(players[21].points, 1)  # 2 minutes, no clean sheet, -1 for second goal
        self.assertEqual(players[1].points, 6)

    def test_goal_by_defender_and_goalkeeper(self):
        players, _ = score(game([event(G, 5, 2, TEAM_A), event(G, 50, 1, TEAM_A)]))
        self.assertEqual(players[2].components["Goals"], 6)
        self.assertEqual(players[1].components["Goals"], 7)

    def test_own_goal(self):
        # Own-goal events carry the scorer's own team id; that team concedes.
        players, _ = score(game([event(G, 30, 22, TEAM_B, own_goal=True)]))
        self.assertEqual(players[22].components["OwnGoals"], -3)
        self.assertEqual(players[22].components["Goals"], 0)
        self.assertEqual(players[22].points, -1)
        self.assertEqual(players[21].goals_conceded, 1)
        self.assertEqual(players[21].points, 2)
        self.assertEqual(players[1].points, 6)  # team A keeps its clean sheet


class DisciplineTest(unittest.TestCase):
    def test_yellow_card(self):
        players, _ = score(game([event(YEL, 20, 7, TEAM_A)]))
        self.assertEqual(players[7].components["YellowCards"], -1)
        self.assertEqual(players[7].points, 1)
        self.assertIs(players[7].status, ResultStatus.OK)

    def test_red_card_ends_minutes_and_conceded_window(self):
        players, _ = score(game([event(RED, 50, 3, TEAM_A), event(G, 70, 30, TEAM_B)]))
        p3 = players[3]
        self.assertEqual(p3.minutes, 50)
        self.assertEqual(p3.goals_conceded, 0)  # conceded after he left
        self.assertEqual(p3.components["CleanGames"], 0)  # under 60 minutes
        self.assertEqual(p3.points, 1 - 3)
        self.assertEqual(players[2].goals_conceded, 1)
        self.assertEqual(players[2].points, 2)

    def test_two_yellows_flagged_unverified(self):
        players, _ = score(game([event(YEL, 20, 7, TEAM_A), event(YEL, 40, 7, TEAM_A)]))
        self.assertIs(players[7].status, ResultStatus.UNCERTAIN)
        self.assertIn(DataIssue.MULTIPLE_CARDS_UNVERIFIED, players[7].issues)
        self.assertEqual(players[7].points, 0)  # per-event rules; the -3 combination rule is not applied

    def test_yellow_then_red_flagged_unverified(self):
        players, _ = score(game([event(YEL, 20, 7, TEAM_A), event(RED, 40, 7, TEAM_A)]))
        self.assertIs(players[7].status, ResultStatus.UNCERTAIN)
        self.assertEqual(players[7].minutes, 40)
        self.assertEqual(players[7].points, 1 - 1 - 3)


class PenaltiesTest(unittest.TestCase):
    def test_penalty_events(self):
        players, _ = score(game([
            event(EventType.PENALTY_WON, 10, 26, TEAM_B), event(EventType.PENALTY_CAUSED, 10, 4, TEAM_A),
            event(EventType.PENALTY_MISSED, 11, 30, TEAM_B), event(EventType.PENALTY_SAVED, 11, 1, TEAM_A),
        ]))
        self.assertEqual(players[26].components["FailedForPenalty"], 2)
        self.assertEqual(players[26].points, 4)
        self.assertEqual(players[4].components["CausedPenalty"], -3)
        self.assertEqual(players[4].points, 2 - 3 + 4)
        self.assertEqual(players[30].components["PenaltiesMissed"], -2)
        self.assertEqual(players[30].points, 0)
        self.assertEqual(players[1].components["PenaltiesStopped"], 4)
        self.assertEqual(players[1].points, 2 + 4 + 4)


class SubstitutionTest(unittest.TestCase):
    def test_sub_minutes(self):
        players, _ = score(game(subs=[sub(10, 15, 70)]))
        self.assertEqual(players[10].minutes, 70)
        self.assertEqual(players[10].components["MinutesPlayed"], 2)
        self.assertEqual(players[15].minutes, 20)
        self.assertFalse(players[15].started)
        self.assertEqual(players[15].components["MinutesPlayed"], 1)

    def test_sub_at_final_minute_is_an_appearance(self):
        players, _ = score(game(subs=[sub(10, 15, 90)]))
        self.assertEqual(players[15].minutes, 0)
        self.assertEqual(players[15].points, 1)

    def test_clean_sheet_only_counts_goals_while_on_pitch(self):
        players, _ = score(game([event(G, 20, 30, TEAM_B)], subs=[sub(2, 13, 30)]))
        self.assertEqual(players[2].goals_conceded, 1)
        self.assertEqual(players[13].goals_conceded, 0)
        self.assertEqual(players[13].minutes, 60)
        self.assertEqual(players[13].points, 6)

    def test_goal_at_substitution_minute_counts_for_both(self):
        players, _ = score(game([event(G, 30, 30, TEAM_B)], subs=[sub(2, 13, 30)]))
        self.assertEqual(players[2].goals_conceded, 1)
        self.assertEqual(players[13].goals_conceded, 1)
        self.assertEqual(players[13].components["CleanGames"], 0)

    def test_added_time_is_ignored(self):
        players, _ = score(game(subs=[{"PlayerOut": 10, "PlayerIn": 15, "EventTime": 45, "EventExtraTime": 3}]))
        self.assertEqual(players[10].minutes, 45)


class ExtraTimeAndShootoutTest(unittest.TestCase):
    def test_extra_time_minutes(self):
        players, _ = score(game(subs=[sub(10, 15, 100)], total_minutes=120))
        self.assertEqual(players[1].minutes, 120)
        self.assertEqual(players[10].minutes, 100)
        self.assertEqual(players[15].minutes, 20)
        self.assertEqual(players[15].points, 1)
        self.assertEqual(players[1].points, 6)

    def test_extra_time_goal_counts(self):
        players, _ = score(game([event(G, 110, 10, TEAM_A)], total_minutes=120))
        self.assertEqual(players[10].components["Goals"], 4)
        self.assertEqual(players[21].goals_conceded, 1)

    def test_shootout_events_ignored(self):
        shootout = [event(EventType.SHOOTOUT_SCORED, 200, 10, TEAM_A), event(EventType.SHOOTOUT_MISSED, 201, 26, TEAM_B),
                    event(EventType.SHOOTOUT_SCORED, 202, 1, TEAM_A)]
        with_shootout, result = score(game(shootout, total_minutes=120))
        baseline, _ = score(game(total_minutes=120))
        for pid in (10, 26, 1, 21):
            self.assertEqual(with_shootout[pid].points, baseline[pid].points)
            self.assertEqual(with_shootout[pid].goals_conceded, 0)
            self.assertIs(with_shootout[pid].status, ResultStatus.OK)
        self.assertEqual(result.issues, ())

    def test_unknown_event_type_flagged(self):
        players, _ = score(game([event(99, 30, 10, TEAM_A)]))
        self.assertIn(DataIssue.UNKNOWN_EVENT_TYPE, players[10].issues)
        self.assertIs(players[10].status, ResultStatus.UNCERTAIN)
        self.assertEqual(players[10].points, 2)


class MissingPositionTest(unittest.TestCase):
    def positions_without(self, *pids):
        return {k: v for k, v in POSITIONS.items() if k not in pids}

    def test_scorer_without_position_is_unresolved(self):
        players, _ = score(game([event(G, 10, 10, TEAM_A)]), self.positions_without(10))
        p = players[10]
        self.assertIsNone(p.position)
        self.assertIsNone(p.components["Goals"])
        self.assertIsNone(p.points)
        self.assertIs(p.status, ResultStatus.UNRESOLVED)
        self.assertIn(DataIssue.POSITION_UNKNOWN, p.issues)

    def test_possible_clean_sheet_without_position_is_unresolved(self):
        players, _ = score(game(), self.positions_without(6))
        self.assertIsNone(players[6].components["CleanGames"])  # would be 4 for GK/DEF, 0 otherwise
        self.assertIs(players[6].status, ResultStatus.UNRESOLVED)

    def test_position_independent_result_is_resolved(self):
        # Team B conceded once and the player did not score: every position gives the same points.
        players, _ = score(game([event(G, 10, 10, TEAM_A)]), self.positions_without(26))
        p = players[26]
        self.assertEqual(p.components["Goals"], 0)
        self.assertEqual(p.components["CleanGames"], 0)
        self.assertEqual(p.components["GoalsAbsorbed"], 0)
        self.assertEqual(p.points, 2)
        self.assertIs(p.status, ResultStatus.OK)
        self.assertIn(DataIssue.POSITION_UNKNOWN, p.issues)


class ContradictoryLineupTest(unittest.TestCase):
    def test_bench_player_subbed_off_treated_as_starter(self):
        players, _ = score(game([event(G, 12, 13, TEAM_A)], subs=[sub(13, 14, 77)]))
        p = players[13]
        self.assertTrue(p.started)
        self.assertEqual(p.minutes, 77)
        self.assertEqual(p.team_id, TEAM_A)
        self.assertEqual(p.components["Goals"], 6)
        self.assertIn(DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP, p.issues)
        self.assertIs(p.status, ResultStatus.UNCERTAIN)
        self.assertEqual(players[14].minutes, 13)

    def test_starter_also_subbed_in_stays_starter(self):
        players, _ = score(game(subs=[sub(4, 5, 46)]))
        self.assertEqual(players[5].minutes, 90)
        self.assertTrue(players[5].started)
        self.assertIn(DataIssue.STARTER_ALSO_SUBBED_IN, players[5].issues)
        self.assertIs(players[5].status, ResultStatus.UNCERTAIN)
        self.assertEqual(players[4].minutes, 46)

    def test_unordered_substitutions_are_sorted(self):
        # Listed out of order: 14 leaves at 82 before coming on at 27.
        players, result = score(game(subs=[sub(14, 15, 82), sub(6, 14, 27)]))
        self.assertEqual(players[14].minutes, 55)
        self.assertEqual(players[14].components["MinutesPlayed"], 1)
        self.assertFalse(players[14].started)
        self.assertEqual(players[15].minutes, 8)
        self.assertIn(DataIssue.SUBSTITUTIONS_UNORDERED, result.issues)

    def test_incomplete_lineup_flags_match(self):
        players, result = score(game(a_starters=A_TEN))
        self.assertIn(DataIssue.INCOMPLETE_LINEUP, result.issues)
        self.assertTrue(all(p.status is ResultStatus.UNCERTAIN for p in players.values()))
        self.assertEqual(len(players), 21)

    def test_event_for_non_participant(self):
        players, result = score(game([event(G, 10, 12, TEAM_A)]))  # 12 is an unused substitute
        self.assertNotIn(12, players)
        self.assertIn(DataIssue.EVENT_FOR_NON_PARTICIPANT, result.issues)
        self.assertEqual(players[21].goals_conceded, 1)  # the goal still counts against team B


A_TEN = list(range(1, 11))

if __name__ == "__main__":
    unittest.main()
