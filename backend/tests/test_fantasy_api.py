import unittest

from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from app.main import app
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import approve_selection, sync_fake
from tests.ingestion.payloads import SEASON_ID, TEAM_A, TEAM_B, TEAM_C


class FantasyApiTest(unittest.TestCase):
    def use(self, db: FakeDatabase | None) -> TestClient:
        previous = getattr(app.state, "db", None)
        app.state.db = db
        self.addCleanup(setattr, app.state, "db", previous)
        return TestClient(app)

    def setUp(self):
        self.db = FakeDatabase()
        sync_fake(self.db)
        approve_selection(self.db)
        self.api = self.use(self.db)

    def test_current_season(self):
        body = self.api.get("/api/seasons/current").json()
        self.assertEqual(body["id"], SEASON_ID)
        self.assertEqual(set(body), {
            "id", "league_id", "name", "is_current", "total_rounds", "current_round_id", "transfer_window_start",
            "transfer_window_end", "next_transfer_window_start", "next_transfer_window_end", "rules", "rounds",
        })
        self.assertEqual(body["rules"]["bonus_types"], {"1": "TripleCaptain", "4": "BenchScore"})
        self.assertEqual(len(body["rounds"]), 3)

    def test_teams(self):
        body = self.api.get("/api/teams").json()
        self.assertEqual(body[0], {"id": 100, "name": "Team 100", "logo_url": None, "shirt_url": "shirt.png", "page_url": ""})

    def test_players(self):
        body = self.api.get("/api/players").json()
        self.assertEqual([p["id"] for p in body], [10, 11, 12, 20])
        self.assertEqual(body[0]["position"], "FWD")
        self.assertEqual(body[0]["official_stats"]["MinutesPlayed"], {"count": 90, "points": 2})
        self.assertNotIn("season_id", body[0])
        self.assertNotIn("_id", body[0])
        self.assertEqual([p["id"] for p in self.api.get("/api/players", params={"position": "GK"}).json()], [11])

    def test_squad_players_are_the_full_pool_without_statistics(self):
        everyone = self.api.get("/api/players", params={"include_unavailable": "true"}).json()
        response = self.api.get("/api/squad-players")
        self.assertEqual(response.status_code, 200)
        fields = {"id", "team_id", "name", "position", "price", "image_url", "official_points", "portrait_url",
                  "selectable", "selection_status"}
        self.assertEqual(response.json(), [{k: p[k] for k in fields} for p in everyone])
        self.assertTrue(everyone)

    def test_squad_players_without_an_approved_selection_are_never_selectable(self):
        self.db["sport5_selection"].docs.clear()
        everyone = self.api.get("/api/players", params={"include_unavailable": "true"}).json()
        body = self.api.get("/api/squad-players").json()
        self.assertEqual([p["id"] for p in body], [p["id"] for p in everyone])
        self.assertEqual({(p["selectable"], p["selection_status"]) for p in body}, {(False, "no_sport5_snapshot")})

    def test_squad_players_follow_a_pool_change_at_once(self):
        self.db["players"].docs[0]["price"] = 12.5  # nothing is cached: a new value is served by the next request
        gone = self.db["players"].docs[1]
        gone["in_pool"] = False
        body = {p["id"]: p for p in self.api.get("/api/squad-players").json()}
        self.assertEqual(body[self.db["players"].docs[0]["id"]]["price"], 12.5)
        self.assertNotIn(gone["id"], body)

    def test_players_rejects_unknown_position_filter(self):
        self.assertEqual(self.api.get("/api/players", params={"position": "STRIKER"}).status_code, 422)

    def test_player_detail_from_synced_data(self):
        body = self.api.get("/api/players/10").json()
        self.assertEqual(set(body), {"player", "statistics", "upcoming_fixtures"})
        stats = body["statistics"]
        self.assertEqual(stats["official_points"], 7)
        self.assertEqual(stats["rounds"], [{
            "round_id": 2, "round_index": 1, "official_points": 7, "reported_season_points": None,
            "official_stats": {
                "MinutesPlayed": {"count": 90, "points": 2}, "OpenLineup": {"count": 1, "points": 0},
                "SubstituteIn": {"count": 0, "points": 0}, "Goals": {"count": 0, "points": 0},
                "CleanGames": {"count": 0, "points": 0},
            },
            "reconstructed_points": 7, "matches_played": 1, "minutes": 90, "reconstruction_status": "ok",
        }])
        self.assertEqual((stats["appearances"], stats["average_points"]), (1, 7.0))
        [match] = stats["matches"]
        self.assertEqual((match["fixture_id"], match["opponent_team_id"], match["started"], match["minutes"]), (1, TEAM_B, True, 90))
        self.assertEqual((match["reconstructed_points"], match["reconstruction_status"], match["has_played"]), (7, "ok", None))
        self.assertEqual(match["reconstructed_components"]["FailedForPenalty"], 2)
        self.assertEqual(body["player"]["season_stats"]["reconstruction_matches_official"], True)
        upcoming = body["upcoming_fixtures"]
        self.assertEqual([(u["fixture"]["id"], u["opponent_team_id"], u["is_home"]) for u in upcoming],
                         [(3, TEAM_C, False), (6, TEAM_C, True)])

    def test_zero_appearances_have_no_average(self):
        stats = self.api.get("/api/players/11").json()["statistics"]
        self.assertEqual((stats["official_points"], stats["appearances"], stats["average_points"]), (0, 0, None))
        self.assertEqual(stats["matches"], [])

    def test_unresolved_reconstruction_is_marked(self):
        # Player 1001 scored but is outside the player pool (no position), so the goal value is unknown.
        row = next(d for d in self.db.player_match_stats.docs if d["player_id"] == 1001)
        self.assertEqual((row["status"], row["points"], row["components"]["Goals"]), ("unresolved", None, None))
        self.assertIn("position_unknown", row["issues"])

    def test_players_list_includes_season_stats(self):
        body = {p["id"]: p for p in self.api.get("/api/players").json()}
        self.assertEqual(body[10]["season_stats"]["appearances"], 1)
        self.assertEqual(body[10]["season_stats"]["average_points"], 7.0)
        self.assertEqual(body[12]["season_stats"]["minutes"], 30)  # came on at minute 60
        self.assertIsNone(body[12]["season_stats"]["official_points"])
        self.assertIsNone(body[12]["season_stats"]["average_points"])  # no official total to average
        self.assertEqual(body[20]["season_stats"]["reconstructed_points"], 1)

    def test_unknown_player_is_404(self):
        self.assertEqual(self.api.get("/api/players/999").status_code, 404)

    def test_fixtures(self):
        body = self.api.get("/api/fixtures", params={"upcoming": "true"}).json()
        self.assertEqual([f["id"] for f in body], [2, 3, 6])
        self.assertIsNone(body[0]["team_a_goals"])
        self.assertEqual([f["id"] for f in self.api.get("/api/fixtures", params={"team_id": TEAM_A}).json()], [1, 3, 6])

    def test_match_detail_of_finished_match(self):
        body = self.api.get("/api/fixtures/1").json()
        self.assertEqual(set(body), {"fixture", "lineups_available", "players", "goals_match_score"})
        self.assertEqual((body["fixture"]["team_a_goals"], body["fixture"]["team_b_goals"]), (2, 0))
        self.assertTrue(body["lineups_available"])
        players = {p["player_id"]: p for p in body["players"]}
        # 11 starters per team plus player 12, who came on; player 11 never left the bench and is not stored.
        self.assertEqual(len(players), 23)
        self.assertNotIn(11, players)
        self.assertEqual(sum(p["started"] for p in players.values()), 22)
        scorer = players[10]
        self.assertEqual((scorer["name"], scorer["position"], scorer["started"], scorer["minutes"]), ("Player 10", "FWD", True, 90))
        self.assertEqual((scorer["goals"], scorer["yellow_cards"], scorer["assists"], scorer["red_cards"]), (1, 1, 0, 0))
        sub = players[12]
        self.assertEqual((sub["started"], sub["minutes"], sub["goals"]), (False, 30, 0))
        # Player 1001 scored, but is outside the pool: no name and no recoverable goal count.
        unknown = players[1001]
        self.assertEqual((unknown["name"], unknown["goals"], unknown["team_id"]), (None, None, TEAM_A))
        self.assertFalse(body["goals_match_score"])
        # Starters come first; substitutes after.
        self.assertFalse(body["players"][-1]["started"])

    def test_match_detail_of_upcoming_match_has_no_lineups(self):
        body = self.api.get("/api/fixtures/2").json()
        self.assertEqual((body["lineups_available"], body["players"], body["goals_match_score"]), (False, [], None))

    def test_unknown_fixture_is_404(self):
        self.assertEqual(self.api.get("/api/fixtures/999").status_code, 404)


class FantasyApiErrorTest(unittest.TestCase):
    ENDPOINTS = ("/api/seasons/current", "/api/teams", "/api/players", "/api/squad-players", "/api/players/10", "/api/fixtures")

    def get_all(self, db):
        previous = getattr(app.state, "db", None)
        app.state.db = db
        self.addCleanup(setattr, app.state, "db", previous)
        api = TestClient(app)
        return [api.get(path) for path in self.ENDPOINTS]

    def test_empty_database_is_503_with_instructions(self):
        for response in self.get_all(FakeDatabase()):
            self.assertEqual(response.status_code, 503)
            self.assertIn("python -m app.cli sync", response.json()["detail"])

    def test_database_not_configured_is_503(self):
        for response in self.get_all(None):
            self.assertEqual(response.status_code, 503)
            self.assertIn("MONGODB_URI", response.json()["detail"])

    def test_database_unreachable_is_503(self):
        db = FakeDatabase()
        db.failure = ServerSelectionTimeoutError("no servers")
        for response in self.get_all(db):
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {"detail": "Database unavailable"})

    def test_other_database_errors_are_500(self):
        db = FakeDatabase()
        db.failure = OperationFailure("not authorized")
        responses = self.get_all(db)
        self.assertEqual({r.status_code for r in responses}, {500})
        self.assertNotIn("authorized", responses[0].text)

    def test_health_does_not_need_the_database(self):
        self.get_all(None)
        self.assertEqual(TestClient(app).get("/api/health").status_code, 200)


if __name__ == "__main__":
    unittest.main()
