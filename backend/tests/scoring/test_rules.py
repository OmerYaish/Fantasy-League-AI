import unittest

from app.scoring import Position, rules


class MinutesPointsTest(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(rules.minutes_points(0), 1)  # an appearance with 0 recorded minutes still scores 1
        self.assertEqual(rules.minutes_points(59), 1)
        self.assertEqual(rules.minutes_points(60), 2)
        self.assertEqual(rules.minutes_points(120), 2)


class GoalPointsTest(unittest.TestCase):
    def test_single_goal_by_position(self):
        expected = {Position.GK: 7, Position.DEF: 6, Position.MID: 5, Position.FWD: 4}
        for position, points in expected.items():
            self.assertEqual(rules.goal_points(1, position), points)

    def test_multi_goal_bonus(self):
        self.assertEqual([rules.multi_goal_bonus(g) for g in range(5)], [0, 0, 1, 2, 3])
        self.assertEqual(rules.goal_points(2, Position.FWD), 9)
        self.assertEqual(rules.goal_points(3, Position.FWD), 14)
        self.assertEqual(rules.goal_points(4, Position.FWD), 19)  # bonus is per match: 2 braces = 2 x 9 = 18
        self.assertEqual(rules.goal_points(0, Position.MID), 0)


class DefensivePointsTest(unittest.TestCase):
    def test_clean_sheet(self):
        self.assertEqual(rules.clean_sheet_points(90, 0, Position.GK), 4)
        self.assertEqual(rules.clean_sheet_points(60, 0, Position.DEF), 4)
        self.assertEqual(rules.clean_sheet_points(59, 0, Position.DEF), 0)
        self.assertEqual(rules.clean_sheet_points(90, 1, Position.DEF), 0)
        self.assertEqual(rules.clean_sheet_points(90, 0, Position.MID), 0)
        self.assertEqual(rules.clean_sheet_points(90, 0, Position.FWD), 0)

    def test_goals_conceded(self):
        self.assertEqual(rules.goals_conceded_points(0, Position.GK), 0)
        self.assertEqual(rules.goals_conceded_points(1, Position.DEF), 0)
        self.assertEqual(rules.goals_conceded_points(2, Position.DEF), -1)
        self.assertEqual(rules.goals_conceded_points(4, Position.GK), -3)
        self.assertEqual(rules.goals_conceded_points(4, Position.MID), 0)


if __name__ == "__main__":
    unittest.main()
