import unittest

from app.scoring import DataIssue, PointsSource, aggregate_season, parse_game, parse_games, score_match
from app.scoring.models import EventType
from tests.scoring.fixtures import POSITIONS, TEAM_A, TEAM_B, event, game


class ParsingTest(unittest.TestCase):
    def test_unfinished_game_is_skipped(self):
        unfinished = {"id": 9, "roundId": 11, "teamAId": 1, "teamBId": 2, "gameStatus": 1, "resultData": None}
        self.assertIsNone(parse_game(unfinished))
        self.assertEqual(len(parse_games([unfinished, game()])), 1)

    def test_accepts_decoded_result_data_and_defaults_minutes(self):
        raw = game(encode=False)
        del raw["resultData"]["TotalMinutes"]
        match = parse_game(raw)
        self.assertEqual(match.total_minutes, 90)
        self.assertEqual(match.team_a.team_id, TEAM_A)
        self.assertEqual(len(match.team_a.starters), 11)

    def test_missing_lineup_flagged(self):
        raw = game(encode=False)
        raw["resultData"]["GameCompositionModel"] = {"Subs": []}
        match = parse_game(raw)
        self.assertIn(DataIssue.MISSING_LINEUP, match.issues)
        self.assertEqual(score_match(match, POSITIONS).players, [])


class AggregationTest(unittest.TestCase):
    def results(self, positions=POSITIONS):
        m1 = parse_game(game([event(EventType.GOAL, 10, 10, TEAM_A), event(EventType.GOAL, 20, 10, TEAM_A)], game_id=1, round_id=10))
        # Team A concedes in match 2, so a clean sheet is impossible and points do not depend on position.
        m2 = parse_game(game([event(EventType.GOAL, 50, 30, TEAM_B)], game_id=2, round_id=11))
        return [score_match(m1, positions), score_match(m2, positions)]

    def test_season_totals_and_average(self):
        s = aggregate_season(self.results())[10]
        self.assertEqual(s.appearances, 2)
        self.assertEqual([m.points for m in s.matches], [11, 2])
        self.assertEqual(s.points, 13)
        self.assertEqual(s.average_points, 6.5)
        self.assertIs(s.source, PointsSource.RECONSTRUCTED)

    def test_zero_appearances(self):
        s = aggregate_season(self.results(), include_players=[12])[12]
        self.assertEqual(s.appearances, 0)
        self.assertEqual(s.points, 0)
        self.assertIsNone(s.average_points)

    def test_unresolved_match_blocks_total(self):
        positions = {k: v for k, v in POSITIONS.items() if k != 10}
        s = aggregate_season(self.results(positions))[10]
        self.assertEqual(s.appearances, 2)
        self.assertEqual(s.unresolved_matches, 1)  # match 1: goal points need a position
        self.assertIsNone(s.points)
        self.assertIsNone(s.average_points)
        self.assertEqual(s.resolved_points, 2)

    def test_official_points_kept_separate(self):
        s = aggregate_season(self.results(), official_points={10: 99})[10]
        self.assertEqual(s.official_points, 99)
        self.assertEqual(s.points, 13)


if __name__ == "__main__":
    unittest.main()
