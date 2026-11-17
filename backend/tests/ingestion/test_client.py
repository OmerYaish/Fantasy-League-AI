import unittest

import httpx

from app.ingestion.client import Sport5ResponseError, Sport5UnavailableError
from tests.ingestion.payloads import SEASON_ID, FakeSport5, envelope, form, league_round, player


class ClientSuccessTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSport5()
        self.client = self.fake.client()

    def test_leagues(self):
        leagues = self.client.get_leagues()
        self.assertEqual([(l.id, l.current_season_id) for l in leagues], [(4, 10), (5, SEASON_ID)])

    def test_league_round_decodes_json_result_data(self):
        data = self.client.get_league_round(SEASON_ID)
        self.assertEqual(self.fake.requests[0].url.params["seasonId"], str(SEASON_ID))
        finished = next(g for g in data.games if g.id == 1)
        self.assertEqual((finished.result_data.host_goals, finished.result_data.guest_goals), (2, 0))
        self.assertEqual(len(finished.result_data.model_extra["GameEvents"]), 4)  # unknown fields are preserved
        self.assertIsNone(next(g for g in data.games if g.id == 3).result_data)

    def test_teams_and_players_decodes_stats_and_keeps_unknown_fields(self):
        teams = self.client.get_teams_and_players(SEASON_ID)
        raw = teams[0].players[0]
        self.assertEqual(raw.last_season_player_stats.stats_data["MinutesPlayed"].count, 90)
        self.assertEqual(raw.model_extra["futureField"], "kept")
        self.assertIsNone(teams[2].players)

    def test_player_data_is_a_form_post(self):
        data = self.client.get_player_data(SEASON_ID, 10)
        request = self.fake.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(form(request), {"seasonId": str(SEASON_ID), "playerId": "10"})
        self.assertEqual(data.player.id, 10)
        self.assertEqual(len(data.game_stats), 3)


class ClientFailureTest(unittest.TestCase):
    def assert_fails(self, exc_type, **route):
        with self.assertRaises(exc_type):
            FakeSport5(**route).client().get_league_round(SEASON_ID)

    def test_html_page_with_status_200(self):
        page = httpx.Response(200, html="<!DOCTYPE html><title>Site Maintenance</title>")
        self.assert_fails(Sport5ResponseError, Leagues__Get=page)

    def test_malformed_json(self):
        bad = httpx.Response(200, content=b"{not json", headers={"content-type": "application/json"})
        self.assert_fails(Sport5ResponseError, Leagues__Get=bad)

    def test_error_envelope(self):
        self.assert_fails(Sport5ResponseError, Leagues__Get={"result": False, "error": "boom", "data": None})

    def test_missing_envelope(self):
        self.assert_fails(Sport5ResponseError, Leagues__Get=[1, 2, 3])

    def test_null_data(self):
        self.assert_fails(Sport5ResponseError, Leagues__Get=envelope(None))

    def test_unexpected_schema(self):
        payload = league_round()
        del payload["season"]
        self.assert_fails(Sport5ResponseError, Leagues__Get=envelope(payload))

    def test_invalid_json_encoded_field(self):
        payload = league_round()
        payload["games"][0]["resultData"] = "{broken"
        self.assert_fails(Sport5ResponseError, Leagues__Get=envelope(payload))

    def test_client_error_status(self):
        self.assert_fails(Sport5ResponseError, Leagues__Get=httpx.Response(404))

    def test_server_error_status(self):
        self.assert_fails(Sport5UnavailableError, Leagues__Get=httpx.Response(503))

    def test_timeout(self):
        self.assert_fails(Sport5UnavailableError, Leagues__Get=httpx.ReadTimeout("slow"))

    def test_connection_error(self):
        self.assert_fails(Sport5UnavailableError, Leagues__Get=httpx.ConnectError("down"))

    def test_invalid_stats_data_component(self):
        bad = player(10, 100, 4, 3)
        bad["lastSeasonPlayerStats"]["statsData"] = '{"Goals": {"Count": "many"}}'
        with self.assertRaises(Sport5ResponseError):
            FakeSport5(Players__GetTeamsAndPlayers=envelope([{"id": 100, "players": [bad]}])).client().get_teams_and_players(SEASON_ID)


if __name__ == "__main__":
    unittest.main()
