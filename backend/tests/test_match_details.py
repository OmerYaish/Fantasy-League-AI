import unittest
from datetime import datetime

from app.models.fantasy import Fixture
from app.scoring import Position, rules
from app.services.match_details import build_match_detail, goals_from_points

FIXTURE = Fixture(
    id=7, round_id=1, team_a_id=100, team_b_id=200, kickoff=datetime(2026, 9, 16, 22, 0), ended_at=None,
    status_code=6, is_finished=True, team_a_goals=2, team_b_goals=1, team_a_shootout_goals=None,
    team_b_shootout_goals=None, skip_points_calculation=False,
)


def row(player_id, team_id, position_code=4, started=True, minutes=90, status="verified", **components):
    base = {"Goals": 0, "OwnGoals": 0, "Assists": 0, "YellowCards": 0, "RedCards": 0, "PenaltiesMissed": 0, "PenaltiesStopped": 0}
    return {
        "player_id": player_id, "team_id": team_id, "position_code": position_code, "started": started,
        "minutes": minutes, "components": {**base, **components}, "appearance_status": status,
    }


class GoalsFromPointsTest(unittest.TestCase):
    def test_inverts_goal_points_for_every_position_and_count(self):
        for position in Position:
            for goals in range(5):
                with self.subTest(position=position, goals=goals):
                    self.assertEqual(goals_from_points(rules.goal_points(goals, position), int(position)), goals)

    def test_unknown_position_or_inconsistent_points_give_none(self):
        self.assertIsNone(goals_from_points(None, 4))
        self.assertIsNone(goals_from_points(4, 7))  # unknown position code
        self.assertIsNone(goals_from_points(5, 4))  # not a forward's goal total
        self.assertEqual(goals_from_points(0, None), 0)


class BuildMatchDetailTest(unittest.TestCase):
    def test_counts_and_score_check(self):
        rows = [
            row(1, 100, Assists=3, YellowCards=-1, Goals=rules.goal_points(2, Position.FWD)),
            row(2, 200, position_code=2, OwnGoals=-3, RedCards=-3, minutes=40),
            row(3, 200, started=False, minutes=20, Goals=rules.goal_points(1, Position.MID), position_code=3),
            row(4, 200, started=False, minutes=0, status="rejected"),
        ]
        # Team A: two goals by player 1; team B: one goal by player 3 and an own goal by player 2 for team A.
        detail = build_match_detail(FIXTURE, rows, {})
        by_id = {p.player_id: p for p in detail.players}
        self.assertNotIn(4, by_id)  # Sport5 says player 4 did not play
        self.assertEqual((by_id[1].goals, by_id[1].assists, by_id[1].yellow_cards), (2, 1, 1))
        self.assertEqual((by_id[2].own_goals, by_id[2].red_cards), (1, 1))
        self.assertEqual(by_id[3].goals, 1)
        # Recovered: team A 2 + 1 own goal = 3, but the score says 2.
        self.assertFalse(detail.goals_match_score)

    def test_score_check_passes_when_goals_add_up(self):
        rows = [row(1, 100, Goals=rules.goal_points(2, Position.FWD)), row(3, 200, Goals=rules.goal_points(1, Position.FWD))]
        detail = build_match_detail(FIXTURE, rows, {})
        self.assertTrue(detail.goals_match_score)
        self.assertEqual([p.started for p in detail.players], [True, True])

    def test_no_rows_means_no_lineups(self):
        detail = build_match_detail(FIXTURE, [], {})
        self.assertEqual((detail.lineups_available, detail.players, detail.goals_match_score), (False, [], None))


if __name__ == "__main__":
    unittest.main()
