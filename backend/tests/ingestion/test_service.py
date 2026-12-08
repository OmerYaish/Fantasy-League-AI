import unittest

from app.ingestion import normalize
from app.ingestion.client import Sport5ResponseError
from app.services.fantasy_data import FantasyDataService
from tests.ingestion.payloads import (
    CURRENT_ROUND,
    NEXT_ROUND,
    PREVIOUS_ROUND,
    SEASON_ID,
    TEAM_A,
    TEAM_B,
    TEAM_C,
    FakeSport5,
    envelope,
    league_round,
)


def service(fake: FakeSport5, **kwargs) -> FantasyDataService:
    return FantasyDataService(fake.client(), league_id=5, **kwargs)


class PositionTest(unittest.TestCase):
    def test_known_codes(self):
        self.assertEqual([normalize.position_name(c) for c in (1, 2, 3, 4)], ["GK", "DEF", "MID", "FWD"])

    def test_unknown_or_missing_codes(self):
        self.assertIsNone(normalize.position_name(7))
        self.assertIsNone(normalize.position_name(None))


class SeasonTest(unittest.TestCase):
    def test_current_season_comes_from_league_list(self):
        fake = FakeSport5()
        season = service(fake).season()
        self.assertEqual(season.id, SEASON_ID)
        self.assertEqual(fake.requests[1].url.params["seasonId"], str(SEASON_ID))

    def test_season_follows_a_new_current_season(self):
        fake = FakeSport5(Leagues__GetLeagues=envelope([{"id": 5, "currentSeasonId": 15}]))
        service(fake).season()
        self.assertEqual(fake.requests[1].url.params["seasonId"], "15")

    def test_configured_season_skips_league_lookup(self):
        fake = FakeSport5()
        service(fake, season_id=99).teams()
        self.assertEqual(fake.paths(), ["Players/GetTeams"])
        self.assertEqual(fake.requests[0].url.params["seasonId"], "99")

    def test_missing_league_is_an_error(self):
        fake = FakeSport5(Leagues__GetLeagues=envelope([{"id": 4, "currentSeasonId": 10}]))
        with self.assertRaises(Sport5ResponseError):
            service(fake).season()

    def test_rules_rounds_and_unknown_position_codes(self):
        season = service(FakeSport5()).season()
        self.assertEqual(season.current_round_id, CURRENT_ROUND)
        self.assertEqual([(r.id, r.is_current) for r in season.rounds], [(PREVIOUS_ROUND, False), (CURRENT_ROUND, True), (NEXT_ROUND, False)])
        self.assertIsNone(season.rounds[1].start)
        rules = season.rules
        self.assertEqual((rules.starters, rules.reserves, rules.max_players_per_team), (11, 4, 2))
        self.assertEqual([(p.position, p.position_code) for p in rules.positions], [("GK", 1), ("FWD", 4), (None, 9)])
        self.assertIsNone(rules.positions[2].min_reserves)
        self.assertEqual(rules.bonus_types, {1: "TripleCaptain", 4: "BenchScore"})
        self.assertIsNone(season.next_transfer_window_start)

    def test_missing_optional_sections(self):
        payload = league_round()
        for key in ("sportTypeBasicConfig", "games", "allRounds"):
            payload[key] = None
        svc = service(FakeSport5(Leagues__Get=envelope(payload)))
        season = svc.season()
        self.assertEqual((season.rules.positions, season.rules.starters, season.rounds), ([], None, []))
        self.assertEqual(svc.fixtures(), [])


class FixturesTest(unittest.TestCase):
    def setUp(self):
        self.svc = service(FakeSport5())

    def test_finished_and_scheduled_fixtures(self):
        fixtures = self.svc.fixtures()
        self.assertEqual([f.id for f in fixtures], [1, 2, 3, 6, 8])  # sorted by kickoff
        finished, scheduled, in_progress = fixtures[0], fixtures[2], fixtures[3]
        self.assertTrue(finished.is_finished)
        self.assertEqual((finished.team_a_goals, finished.team_b_goals, finished.team_a_shootout_goals), (2, 0, 0))
        self.assertFalse(scheduled.is_finished)
        self.assertIsNone(scheduled.team_a_goals)
        # Live result data alone does not make a match finished.
        self.assertFalse(in_progress.is_finished)
        self.assertEqual(in_progress.team_a_goals, 2)

    def test_completed_games_exclude_in_progress_and_skipped(self):
        self.assertEqual([g.id for g in self.svc.completed_games()], [1])

    def test_filters(self):
        self.assertEqual([f.id for f in self.svc.fixtures(team_id=TEAM_A)], [1, 3, 6])
        self.assertEqual([f.id for f in self.svc.fixtures(upcoming=True)], [2, 3, 6])
        self.assertEqual([f.id for f in self.svc.fixtures(upcoming=False)], [1, 8])
        self.assertEqual([f.id for f in self.svc.fixtures(round_id=NEXT_ROUND)], [3])


class PlayersTest(unittest.TestCase):
    def setUp(self):
        self.svc = service(FakeSport5())

    def test_list_normalizes_players(self):
        players = {p.id: p for p in self.svc.players()}
        self.assertEqual(set(players), {10, 11, 12, 20})
        forward = players[10]
        self.assertEqual((forward.position, forward.position_code, forward.official_points), ("FWD", 4, 7))
        self.assertEqual(forward.official_stats["MinutesPlayed"].count, 90)
        self.assertEqual(forward.official_stats["CleanGames"].points, 0)  # keys outside Sport5's name list kept
        self.assertEqual(forward.last_round.round_id, PREVIOUS_ROUND)
        self.assertEqual(forward.missing_status_code, 0)
        self.assertIsNone(forward.shirt_number)

    def test_zero_points_differs_from_missing_stats(self):
        players = {p.id: p for p in self.svc.players()}
        self.assertEqual(players[11].official_points, 0)
        self.assertIsNone(players[20].official_points)
        self.assertIsNone(players[20].official_stats)
        self.assertIsNone(players[20].last_round)

    def test_unknown_position_code_is_preserved(self):
        unknown = next(p for p in self.svc.players() if p.id == 12)
        self.assertEqual((unknown.position, unknown.position_code), (None, 7))

    def test_filters(self):
        self.assertEqual([p.id for p in self.svc.players(team_id=TEAM_B)], [20])
        self.assertEqual([p.id for p in self.svc.players(position="GK")], [11])


class PlayerDetailTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSport5()
        self.svc = service(self.fake)

    def test_appearances_use_has_played(self):
        stats = self.svc.player(10).statistics
        self.assertEqual(stats.appearances, 2)
        self.assertEqual(stats.official_points, 7)
        self.assertEqual(stats.average_points, 3.5)
        self.assertEqual(stats.official_average_points, 3.5)
        self.assertEqual(stats.times_selected, 1660)

    def test_round_and_match_history(self):
        stats = self.svc.player(10).statistics
        self.assertEqual([(r.round_id, r.official_points) for r in stats.rounds], [(PREVIOUS_ROUND, 6), (CURRENT_ROUND, 1)])
        self.assertEqual(
            [(m.fixture_id, m.round_id, m.has_played, m.official_points, m.opponent_team_id) for m in stats.matches],
            [(4, 1, False, 0, TEAM_C), (1, PREVIOUS_ROUND, True, 6, TEAM_B), (5, CURRENT_ROUND, True, 1, TEAM_B)],
        )
        self.assertEqual(stats.matches[1].official_stats["MinutesPlayed"].count, 90)

    def test_round_categories_survive_normalization_and_legacy_storage(self):
        from app.services.reconstruction import official_detail_documents

        player = self.svc.player(10)
        self.assertEqual(player.statistics.rounds[0].official_stats["Goals"].count, 1)
        _, rows = official_detail_documents([player], SEASON_ID)
        previous = next(r for r in rows if r["round_id"] == PREVIOUS_ROUND)
        self.assertEqual(previous["stats"]["Goals"]["count"], 1)
        self.assertEqual(previous["stats"]["MinutesPlayed"]["count"], 90)

    def test_upcoming_fixtures_and_opponents(self):
        upcoming = self.svc.player(10).upcoming_fixtures
        self.assertEqual([(u.fixture.id, u.opponent_team_id, u.is_home) for u in upcoming], [(3, TEAM_C, False), (7, TEAM_C, True)])

    def test_zero_appearances_have_no_average(self):
        detail = self.svc.player(11)
        self.assertEqual(detail.statistics.appearances, 0)
        self.assertEqual(detail.statistics.official_points, 0)
        self.assertIsNone(detail.statistics.average_points)
        self.assertEqual(detail.statistics.official_average_points, 0.0)
        self.assertEqual(detail.upcoming_fixtures, [])

    def test_player_record_comes_from_the_list(self):
        # GetPlayerData's own player copy has no season stats; the list record does.
        self.assertEqual(self.svc.player(10).player.official_points, 7)

    def test_unknown_player_returns_none_without_detail_request(self):
        self.assertIsNone(self.svc.player(999))
        self.assertNotIn("Players/GetPlayerData", self.fake.paths())


class CacheTest(unittest.TestCase):
    def test_responses_are_reused_within_ttl(self):
        now = [0.0]
        fake = FakeSport5()
        svc = service(fake, cache_ttl_seconds=60, clock=lambda: now[0])
        svc.players()
        svc.players()
        self.assertEqual(fake.paths(), ["Leagues/GetLeagues", "Players/GetTeamsAndPlayers"])
        now[0] = 61
        svc.players()
        self.assertEqual(fake.paths().count("Players/GetTeamsAndPlayers"), 2)

    def test_no_caching_by_default(self):
        fake = FakeSport5()
        svc = service(fake)
        svc.teams()
        svc.teams()
        self.assertEqual(fake.paths().count("Players/GetTeams"), 2)


if __name__ == "__main__":
    unittest.main()
