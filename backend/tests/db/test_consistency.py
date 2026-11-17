"""Uncertain appearances (official corrections) and reconciliation of stale reconstructed records."""
import asyncio
import json
import unittest
from datetime import datetime
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure

from app.ingestion.client import Sport5UnavailableError
from app.main import app
from app.services import sync as sync_module
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import T1, T2, docs, sync_fake
from tests.ingestion.payloads import PREVIOUS_ROUND, FakeSport5, envelope, league_round

T3 = datetime(2026, 11, 6, 10, tzinfo=T1.tzinfo)


def phantom_appearance_round() -> dict:
    """Upstream lists bench player 11 as subbed off (for starter 1009) at minute 30. The validated
    repair treats 11 as a starter, so reconstruction counts an appearance Sport5 says never happened."""
    payload = league_round()
    game = next(g for g in payload["games"] if g["id"] == 1)
    result = json.loads(game["resultData"])
    result["GameCompositionModel"]["Subs"].append({"PlayerOut": 11, "PlayerIn": 1009, "EventTime": 30, "EventExtraTime": None})
    game["resultData"] = json.dumps(result)
    return payload


def without_player_12() -> dict:
    """Upstream correction: player 12 never came on (the substitution is removed)."""
    payload = league_round()
    game = next(g for g in payload["games"] if g["id"] == 1)
    result = json.loads(game["resultData"])
    result["GameCompositionModel"]["Subs"] = []
    result["GameCompositionModel"]["Team1"]["Bench"] = [11]
    game["resultData"] = json.dumps(result)
    return payload


def phantom() -> FakeSport5:
    return FakeSport5(Leagues__Get=envelope(phantom_appearance_round()))


def rows(db, collection, **match):
    return [d for d in docs(db, collection) if all(d.get(k) == v for k, v in match.items())]


# A phantom appearance makes player 11's reconstructed total (1) differ from the official 0. With only
# two comparable players in the fixture data that is 50%, so the agreement guard is relaxed here.
relaxed_guard = mock.patch.object(sync_module, "MIN_RECONSTRUCTION_MATCH_RATE", 0.0)


@relaxed_guard
class UncertainAppearanceTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()

    def test_conflicting_appearance_is_corrected_from_official_detail(self):
        fake = phantom()
        summary = sync_fake(self.db, fake)
        self.assertEqual(fake.paths().count("Players/GetPlayerData"), 1)  # only the conflicting player
        [match] = rows(self.db, "player_match_stats", player_id=11, source="reconstructed")
        self.assertEqual((match["appearance_status"], match["minutes"]), ("rejected", 30))
        [official] = rows(self.db, "player_match_stats", player_id=11, source="official")
        self.assertEqual((official["fixture_id"], official["has_played"]), (1, False))
        self.assertEqual(rows(self.db, "player_round_stats", player_id=11, source="reconstructed"), [])
        [stats] = rows(self.db, "player_season_stats", player_id=11)
        self.assertEqual(
            (stats["appearances"], stats["appearances_source"], stats["reconstructed_appearances"], stats["appearances_agree"]),
            (0, "official", 0, True),
        )
        self.assertIsNone(stats["average_points"])
        self.assertFalse(stats["reconstruction_matches_official"])  # the engine's own total stays visible
        self.assertIn("fetched for [11]", summary.format())

    def test_without_official_detail_the_appearance_stays_uncertain(self):
        fake = phantom()
        summary = sync_fake(self.db, fake, max_detail_requests=0)
        self.assertNotIn("Players/GetPlayerData", fake.paths())
        [match] = rows(self.db, "player_match_stats", player_id=11, source="reconstructed")
        self.assertEqual(match["appearance_status"], "uncertain")
        [round_row] = rows(self.db, "player_round_stats", player_id=11, source="reconstructed")
        self.assertFalse(round_row["reliable_appearance"])
        [stats] = rows(self.db, "player_season_stats", player_id=11)
        self.assertEqual((stats["appearances"], stats["reconstructed_appearances"]), (0, 1))  # official count wins
        self.assertEqual((stats["uncertain_appearances"], stats["reliable_appearances"], stats["appearances_agree"]), (1, 0, False))
        self.assertIsNone(stats["average_points"])
        self.assertIn("not fetched (request cap): [11]", summary.format())

    def test_consistent_appearances_are_verified(self):
        sync_fake(self.db, phantom())
        [match] = rows(self.db, "player_match_stats", player_id=10, source="reconstructed")
        self.assertEqual(match["appearance_status"], "verified")
        [stats] = rows(self.db, "player_season_stats", player_id=10)
        self.assertEqual((stats["appearances"], stats["reliable_appearances"], stats["average_points"]), (1, 1, 7.0))

    def test_players_without_official_stats_are_unverified_and_get_no_average(self):
        sync_fake(self.db, phantom())
        [match] = rows(self.db, "player_match_stats", player_id=12, source="reconstructed")
        self.assertEqual(match["appearance_status"], "unverified")
        [stats] = rows(self.db, "player_season_stats", player_id=12)
        self.assertEqual((stats["appearances"], stats["appearances_source"], stats["uncertain_appearances"]), (1, "reconstructed", 1))
        self.assertIsNone(stats["average_points"])

    def test_failed_detail_request_aborts_without_writing(self):
        sync_fake(self.db)
        before = self.db.snapshot()
        fake = FakeSport5(Leagues__Get=envelope(phantom_appearance_round()), Players__GetPlayerData=httpx.ConnectError("down"))
        with self.assertRaises(Sport5UnavailableError):
            sync_fake(self.db, fake, T2)
        self.assertEqual(self.db.snapshot(), before)

    def test_official_rows_survive_later_syncs_without_detail(self):
        sync_fake(self.db, phantom())
        sync_fake(self.db, phantom(), T2, max_detail_requests=0)
        [official] = rows(self.db, "player_match_stats", player_id=11, source="official")
        self.assertEqual(official["has_played"], False)

    def test_api_marks_rejected_appearance(self):
        sync_fake(self.db, phantom())
        app.state.db = self.db
        self.addCleanup(setattr, app.state, "db", None)
        body = TestClient(app).get("/api/players/11").json()
        [match] = body["statistics"]["matches"]
        self.assertEqual((match["has_played"], match["appearance_status"], match["reconstructed_points"]), (False, "rejected", 1))
        self.assertEqual((body["statistics"]["appearances"], body["statistics"]["average_points"]), (0, None))


class StaleRecordTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        sync_fake(self.db)
        self.official_before = {
            name: [d for d in docs(self.db, name) if d.get("source") == "official"]
            for name in ("player_round_stats", "player_match_stats")
        }
        self.snapshots_before = list(docs(self.db, "player_snapshots"))

    def corrected(self, synced_at=T2, **failures):
        self.db.fail_on.update(failures)
        try:
            return sync_fake(self.db, FakeSport5(Leagues__Get=envelope(without_player_12())), synced_at)
        finally:
            self.db.fail_on.clear()

    def assert_official_and_snapshots_untouched(self):
        for name, before in self.official_before.items():
            after = [d for d in docs(self.db, name) if d.get("source") == "official"]
            self.assertEqual([(d["player_id"], d["round_id"], d["points"]) for d in after],
                             [(d["player_id"], d["round_id"], d["points"]) for d in before])
        self.assertEqual(len(docs(self.db, "player_snapshots")), len(self.snapshots_before))

    def test_lineup_correction_removes_obsolete_reconstructed_rows(self):
        self.assertEqual(len(rows(self.db, "player_match_stats", player_id=12)), 1)
        summary = self.corrected()
        self.assertEqual(rows(self.db, "player_match_stats", player_id=12), [])
        self.assertEqual(rows(self.db, "player_round_stats", player_id=12, source="reconstructed"), [])
        self.assertEqual(summary.removed["player_match_stats"], 1)
        self.assertEqual(summary.removed["player_round_stats"], 1)
        [stats] = rows(self.db, "player_season_stats", player_id=12)  # still in the pool: zero appearances
        self.assertEqual(stats["appearances"], 0)
        self.assertEqual(len(rows(self.db, "player_match_stats", player_id=10, source="reconstructed")), 1)
        self.assert_official_and_snapshots_untouched()

    def test_reconciliation_is_idempotent(self):
        self.corrected(T2)
        before = self.db.snapshot()
        summary = self.corrected(T3)
        self.assertEqual(summary.removed, {"player_match_stats": 0, "player_round_stats": 0, "player_season_stats": 0})
        self.assertEqual({k: len(v) for k, v in self.db.snapshot().items()}, {k: len(v) for k, v in before.items()})

    def test_failure_before_sweep_keeps_old_rows_and_next_sync_recovers(self):
        with self.assertRaises(OperationFailure):
            self.corrected(T2, **{"player_match_stats.delete_many": OperationFailure("interrupted")})
        self.assertEqual(len(rows(self.db, "player_match_stats", player_id=12)), 1)  # nothing lost
        with self.assertRaises(OperationFailure):
            self.corrected(T2, **{"player_match_stats.bulk_write": OperationFailure("interrupted")})
        self.assertEqual(len(rows(self.db, "player_match_stats", player_id=12)), 1)
        self.corrected(T3)  # recovery
        self.assertEqual(rows(self.db, "player_match_stats", player_id=12), [])
        self.assert_official_and_snapshots_untouched()

    @relaxed_guard  # player 10's official 7 points no longer have a completed match behind them
    def test_fixture_leaving_completed_scope_is_kept_and_reported(self):
        payload = league_round()
        next(g for g in payload["games"] if g["id"] == 1)["gameStatus"] = 3  # e.g. reopened upstream
        summary = sync_fake(self.db, FakeSport5(Leagues__Get=envelope(payload)), T2)
        self.assertEqual(len(rows(self.db, "player_match_stats", fixture_id=1, source="reconstructed")), 23)
        self.assertEqual(summary.out_of_scope_fixtures, [1])
        self.assertIn("kept reconstructed rows of fixtures no longer completed: [1]", summary.format())

    def test_other_seasons_are_never_swept(self):
        old = {"season_id": 8, "player_id": 12, "fixture_id": 1, "round_id": PREVIOUS_ROUND, "source": "reconstructed",
               "points": 3, "synced_at": T1}
        asyncio.run(self.db.player_match_stats.insert_one(old))
        asyncio.run(self.db.player_season_stats.insert_one({"season_id": 8, "player_id": 12, "synced_at": T1}))
        self.corrected()
        self.assertEqual(len(rows(self.db, "player_match_stats", season_id=8)), 1)
        self.assertEqual(len(rows(self.db, "player_season_stats", season_id=8)), 1)


if __name__ == "__main__":
    unittest.main()
