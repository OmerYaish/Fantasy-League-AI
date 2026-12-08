import asyncio
import unittest
from datetime import UTC, datetime

import httpx
from pymongo.errors import ServerSelectionTimeoutError

from app.ingestion.client import Sport5ResponseError, Sport5UnavailableError
from app.repositories.fantasy import FantasyRepository
from app.services.fantasy_data import FantasyDataService
from app.services.sync import SyncValidationError, fetch_season_data, sync, validate
from tests.db.fake_mongo import FakeDatabase
from tests.ingestion.payloads import (
    CURRENT_ROUND,
    NEXT_ROUND,
    PREVIOUS_ROUND,
    SEASON_ID,
    FakeSport5,
    envelope,
    league_round,
    player,
    team,
    teams_and_players,
)

T1 = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)
T2 = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


# The fixture round's transfer deadline is 2026-10-12 19:15 Israel time; existing tests sync before it.
BEFORE_DEADLINE = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)


def sync_fake(db: FakeDatabase, fake: FakeSport5 | None = None, synced_at: datetime = T1, max_detail_requests: int = 20,
              clock=lambda: BEFORE_DEADLINE):
    source = FantasyDataService((fake or FakeSport5()).client(), league_id=5, cache_ttl_seconds=600)
    return asyncio.run(sync(source, FantasyRepository(db), synced_at, max_detail_requests, detail_delay=0, clock=clock))


def approve_selection(db: FakeDatabase, captured_at: datetime = T1) -> dict:
    """Test stand-in for an applied manual selection refresh: approve Sport5's rule over the synced pool."""
    from app.services.sport5_selection import SELECTION, snapshot_document
    season = db["seasons"].docs[-1]
    doc = snapshot_document(season["id"], season["current_round_id"], captured_at,
                            [d for d in db["players"].docs if d.get("in_pool")], db["fixtures"].docs, "test", "test")
    db[SELECTION].docs[:] = [{"_id": "approved", **doc}]
    return doc


def docs(db: FakeDatabase, name: str) -> list[dict]:
    return db[name].docs


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()

    def test_bulk_round_categories_are_preserved_without_detail_fetches(self):
        sync_fake(self.db, max_detail_requests=0)
        row = next(d for d in docs(self.db, "player_round_stats") if d["source"] == "official" and d["player_id"] == 10)
        self.assertEqual(row["stats"]["MinutesPlayed"]["count"], 90)
        self.assertEqual(row["stats"]["Goals"]["count"], 0)

    def test_first_sync_writes_every_collection(self):
        summary = sync_fake(self.db)
        counts = {name: len(docs(self.db, name)) for name in
                  ("seasons", "rounds", "teams", "fixtures", "players", "player_round_stats", "player_match_stats",
                   "player_season_stats", "player_snapshots")}
        # 23 participants in the one completed match (fixtures 6 and 8 are in progress / skipped);
        # season stats cover the 4 pool players plus the 20 lineup players outside the pool.
        self.assertEqual(counts, {"seasons": 1, "rounds": 3, "teams": 3, "fixtures": 5, "players": 4,
                                  "player_round_stats": 2 + 23, "player_match_stats": 23,
                                  "player_season_stats": 24, "player_snapshots": 4})
        self.assertEqual((summary.season_id, summary.current_round_id), (SEASON_ID, CURRENT_ROUND))
        self.assertEqual(summary.written["players"].inserted, 4)
        self.assertTrue(all(d["season_id"] == SEASON_ID for d in docs(self.db, "players")))
        self.assertTrue(all(d["synced_at"] == T1.replace(tzinfo=None) for d in docs(self.db, "fixtures")))
        self.assertIn("players", summary.format())

    def test_uses_only_list_endpoints(self):
        fake = FakeSport5()
        sync_fake(self.db, fake)
        self.assertEqual(sorted(fake.paths()), ["Leagues/Get", "Leagues/GetLeagues", "Players/GetTeams", "Players/GetTeamsAndPlayers"])

    def test_official_round_stats(self):
        sync_fake(self.db)
        rows = sorted((d["player_id"], d["round_id"], d["points"]) for d in docs(self.db, "player_round_stats") if d["source"] == "official")
        self.assertEqual(rows, [(10, PREVIOUS_ROUND, 7), (11, PREVIOUS_ROUND, 0)])

    def test_resync_is_idempotent(self):
        sync_fake(self.db)
        before = {name: len(c) for name, c in self.db.snapshot().items()}
        summary = sync_fake(self.db, synced_at=T2)
        self.assertEqual({name: len(c) for name, c in self.db.snapshot().items()}, before)
        self.assertTrue(all(w.inserted == 0 for w in summary.written.values()))
        self.assertEqual(summary.players_left_pool, 0)

    def test_history_accumulates_across_rounds(self):
        sync_fake(self.db)
        # Next round: Sport5 moves the current round on and players' latest round stats change.
        later_round = league_round()
        later_round["id"] = NEXT_ROUND
        fixture_6 = next(g for g in later_round["games"] if g["id"] == 6)
        fixture_6["gameStatus"] = 6  # the in-progress match has now finished: another 7 points for player 10
        pool = teams_and_players()
        pool[0]["players"][0] = {**player(10, 100, 4, 14, starts=2), "price": 7500000.0}
        pool[0]["players"][0]["lastRoundPlayerStats"]["roundId"] = CURRENT_ROUND
        summary = sync_fake(self.db, FakeSport5(Leagues__Get=envelope(later_round), Players__GetTeamsAndPlayers=envelope(pool)), T2)

        rounds = sorted((d["round_id"], d["source"], d["points"]) for d in docs(self.db, "player_round_stats") if d["player_id"] == 10)
        self.assertEqual(rounds, [(PREVIOUS_ROUND, "official", 7), (PREVIOUS_ROUND, "reconstructed", 7),
                                  (CURRENT_ROUND, "official", 14), (CURRENT_ROUND, "reconstructed", 7)])
        snapshots = sorted((d["round_id"], d["price"], d["official_points"]) for d in docs(self.db, "player_snapshots") if d["player_id"] == 10)
        self.assertEqual(snapshots, [(CURRENT_ROUND, 7000000.0, 7), (NEXT_ROUND, 7500000.0, 14)])
        stats = next(d for d in docs(self.db, "player_season_stats") if d["player_id"] == 10)
        self.assertEqual((stats["appearances"], stats["official_points"], stats["average_points"]), (2, 14, 7.0))
        self.assertEqual(summary.written["player_match_stats"].inserted, 23)  # only the newly finished match
        season = docs(self.db, "seasons")
        self.assertEqual((len(season), season[0]["current_round_id"]), (1, NEXT_ROUND))

    def test_player_leaving_pool_is_flagged(self):
        sync_fake(self.db)
        pool = teams_and_players()
        pool[1]["players"] = []
        summary = sync_fake(self.db, FakeSport5(Players__GetTeamsAndPlayers=envelope(pool)), T2)
        self.assertEqual(summary.players_left_pool, 1)
        left = next(d for d in docs(self.db, "players") if d["id"] == 20)
        self.assertFalse(left["in_pool"])

    def test_upstream_failure_preserves_existing_data(self):
        sync_fake(self.db)
        before = self.db.snapshot()
        failures = [
            ("Players__GetTeamsAndPlayers", httpx.ConnectError("down"), Sport5UnavailableError),
            ("Leagues__Get", httpx.Response(200, html="<html>maintenance</html>"), Sport5ResponseError),
            ("Players__GetTeams", httpx.Response(503), Sport5UnavailableError),
        ]
        for route, failure, error in failures:
            with self.subTest(route), self.assertRaises(error):
                sync_fake(self.db, FakeSport5(**{route: failure}), T2)
            self.assertEqual(self.db.snapshot(), before)

    def test_reconstruction_disagreeing_with_official_totals_writes_nothing(self):
        pool = teams_and_players()
        pool[0]["players"][0]["lastSeasonPlayerStats"]["points"] = 99  # player 10 reconstructs to 7
        with self.assertRaisesRegex(SyncValidationError, "reconstructed totals match only 1/2"):
            sync_fake(self.db, FakeSport5(Players__GetTeamsAndPlayers=envelope(pool)))
        self.assertEqual(self.db.snapshot(), {})

    def test_resync_does_not_duplicate_reconstructed_history(self):
        sync_fake(self.db)
        before = {name: len(docs(self.db, name)) for name in ("player_match_stats", "player_round_stats", "player_season_stats")}
        summary = sync_fake(self.db, synced_at=T2)
        after = {name: len(docs(self.db, name)) for name in before}
        self.assertEqual(after, before)
        self.assertEqual(summary.written["player_match_stats"].inserted, 0)

    def test_summary_reports_reconstruction(self):
        text = sync_fake(self.db).format()
        self.assertIn("completed matches     1", text)
        self.assertIn("2/2 reconstructed exactly (100.0%)", text)

    def test_invalid_data_writes_nothing(self):
        pool = teams_and_players()
        pool[0]["players"].append(player(99, 999, 3, None))  # unknown team
        with self.assertRaises(SyncValidationError):
            sync_fake(self.db, FakeSport5(Players__GetTeamsAndPlayers=envelope(pool)))
        self.assertEqual(self.db.snapshot(), {})

    def test_database_failure_is_raised(self):
        self.db.failure = ServerSelectionTimeoutError("no servers")
        with self.assertRaises(ServerSelectionTimeoutError):
            sync_fake(self.db)

    def test_dry_run_writes_nothing(self):
        source = FantasyDataService(FakeSport5().client(), league_id=5)
        summary = asyncio.run(sync(source, None, T1))
        self.assertTrue(summary.dry_run)
        self.assertEqual(summary.fetched["players"], 4)
        self.assertEqual(summary.written, {})


class ValidationTest(unittest.TestCase):
    def data(self, **routes):
        return fetch_season_data(FantasyDataService(FakeSport5(**routes).client(), league_id=5, cache_ttl_seconds=600))

    def test_valid_data_passes(self):
        validate(self.data())

    def assert_invalid(self, message, **routes):
        with self.assertRaisesRegex(SyncValidationError, message):
            validate(self.data(**routes))

    def test_empty_player_pool(self):
        self.assert_invalid("no players", Players__GetTeamsAndPlayers=envelope([{"id": 100, "players": []}]))

    def test_duplicate_teams(self):
        self.assert_invalid("duplicate teams", Players__GetTeams=envelope([team(100), team(100), team(200), team(300)]))

    def test_fixture_with_unknown_team(self):
        self.assert_invalid("fixtures reference unknown teams", Players__GetTeams=envelope([team(100), team(200)]))

    def test_fixture_with_unknown_round(self):
        payload = league_round()
        payload["games"][0]["roundId"] = 77
        self.assert_invalid("unknown rounds", Leagues__Get=envelope(payload))


if __name__ == "__main__":
    unittest.main()
