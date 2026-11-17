"""Previous-season reconstruction (season 8) and its isolation from the current season (12)."""
import asyncio
import json
import unittest
from datetime import datetime

from fastapi.testclient import TestClient

from app.main import app
from app.repositories.fantasy import FantasyRepository
from app.services.fantasy_data import FantasyDataService
from app.services.history import HistorySyncError, fetch_historical_season, reconstruct_history, sync_history
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import T1, T2, sync_fake
from tests.ingestion.payloads import SEASON_ID, TEAM_A, TEAM_B, TEAM_C, FakeSport5, envelope, finished_result, game, league_round, team

HISTORY_SEASON = 8
T3 = datetime(2026, 11, 6, 10, tzinfo=T1.tzinfo)


def history_round() -> dict:
    """Season 8: one finished match (the shared Team A 2-0 Team B fixture) and one never-finished match."""
    payload = league_round()
    payload.update(id=41, seasonId=HISTORY_SEASON)
    payload["season"] = {**payload["season"], "id": HISTORY_SEASON, "name": "Season 25-26", "isCurrentSeason": False}
    payload["games"] = [game(18, 40, TEAM_A, TEAM_B, finished_result()), game(19, 41, TEAM_B, TEAM_C)]
    payload["teams"] = [team(TEAM_A), team(TEAM_B), team(TEAM_C)]
    payload["allRounds"] = [
        {"id": 40, "roundType": 0, "stageId": 8, "roundIndex": 1, "startDate": "2025-09-16T19:45:00"},
        {"id": 41, "roundType": 0, "stageId": 8, "roundIndex": 2, "startDate": "2025-09-30T19:45:00"},
    ]
    return payload


def fake_sport5(history: dict | None = None) -> FakeSport5:
    by_season = {str(SEASON_ID): league_round(), str(HISTORY_SEASON): history or history_round()}
    return FakeSport5(Leagues__Get=lambda request: envelope(by_season[request.url.params["seasonId"]]))


def run_history(db: FakeDatabase | None, fake: FakeSport5 | None = None, synced_at=T2, season_id=HISTORY_SEASON):
    client = (fake or fake_sport5()).client()
    history = FantasyDataService(client, league_id=5, season_id=season_id, cache_ttl_seconds=600)
    current = FantasyDataService(client, league_id=5, cache_ttl_seconds=600)
    return asyncio.run(sync_history(history, current, FantasyRepository(db) if db is not None else None, synced_at))


def season_docs(db: FakeDatabase, season_id: int) -> dict[str, list[dict]]:
    return {
        name: sorted((d for d in c.docs if d.get("season_id", d.get("id")) == season_id), key=lambda d: d["_id"])
        for name, c in db._collections.items()
    }


class HistoricalReconstructionTest(unittest.TestCase):
    """Expected values follow the documented rules (app/scoring/rules.py)."""

    def setUp(self):
        client = fake_sport5().client()
        history = FantasyDataService(client, league_id=5, season_id=HISTORY_SEASON, cache_ttl_seconds=600)
        current = FantasyDataService(client, league_id=5, cache_ttl_seconds=600)
        self.data = fetch_historical_season(history, current)
        self.rec = self.data.reconstruction
        self.rows = {hp.strict.player_id: hp for hp in self.rec.points}

    def test_only_completed_matches_are_processed(self):
        self.assertEqual(self.rec.fixture_ids(), [18])
        self.assertEqual(len(self.rec.points), 23)

    def test_position_independent_points_are_reconstructed(self):
        # Player 12: on at 60', team kept a clean sheet but < 60' -> 1 point whatever the position.
        row = self.rows[12]
        self.assertEqual((row.strict.points, row.basis, row.strict.status.value), (1, "position_independent", "ok"))
        stats = self.rec.season_stats[12]
        self.assertEqual((stats.reconstructed_points, stats.reconstructed_average_points), (1, 1.0))

    def test_position_dependent_points_are_provisional_only(self):
        # Player 10 scored: the goal's value depends on position, so only the current-season position
        # (FWD: 2 + 4 + 2 - 1 = 7) gives a total, and it is labelled as an assumption.
        row = self.rows[10]
        self.assertIsNone(row.strict.points)
        self.assertEqual((row.provisional.points, row.basis), (7, "assumed_current_position"))
        self.assertIn("position_assumed_from_current_season", row.issues())
        stats = self.rec.season_stats[10]
        self.assertEqual((stats.reconstructed_points, stats.reconstructed_average_points), (None, None))
        self.assertEqual((stats.provisional_points, stats.provisional_average_points, stats.position_assumed_matches), (7, 7.0, 1))
        # Player 20 (DEF) conceded 2 in 90': -1 for the second goal, so 2 - 1 = 1 provisionally.
        self.assertEqual((self.rows[20].strict.points, self.rows[20].provisional.points), (None, 1))

    def test_players_outside_the_pool_keep_only_id_and_team(self):
        row = self.rows[1001]  # scored, not in the current pool: no position at all
        self.assertEqual((row.strict.points, row.provisional.points, row.basis), (None, None, None))
        stats = self.rec.season_stats[1001]
        self.assertEqual((stats.in_current_pool, stats.position_code_assumed, stats.team_ids), (False, None, [TEAM_A]))
        self.assertEqual((stats.provisional_points, stats.provisional_average_points), (None, None))
        self.assertEqual(stats.unresolved_matches, 1)

    def test_unknown_position_code_in_pool_is_not_assumed(self):
        stats = self.rec.season_stats[12]  # in the pool with position code 7
        self.assertEqual((stats.in_current_pool, stats.position_code_assumed), (True, None))

    def test_average_reliability_classes(self):
        stats = self.rec.season_stats
        self.assertEqual(stats[12].average_reliability, "strict")
        self.assertEqual(stats[10].average_reliability, "provisional")
        self.assertEqual(stats[1001].average_reliability, "unavailable")
        self.assertEqual(self.rows[10].provisional_status, "ok")
        self.assertEqual(self.rows[1001].provisional_status, "unresolved")

    def test_uncertain_provisional_result_is_classified_uncertain(self):
        # Regression: with an incomplete lineup, player 10's strict result is "unresolved" (goal value
        # needs a position) while the provisional result it averages is "uncertain"; the strict-only
        # uncertain_matches count missed that.
        result = finished_result()
        result["GameCompositionModel"]["Team2"]["Play"].remove(2010)  # 10 starters
        payload = history_round()
        payload["games"][0]["resultData"] = json.dumps(result)
        client = fake_sport5(payload).client()
        rec = fetch_historical_season(
            FantasyDataService(client, league_id=5, season_id=HISTORY_SEASON), FantasyDataService(client, league_id=5)
        ).reconstruction
        row = next(hp for hp in rec.points if hp.strict.player_id == 10)
        self.assertEqual((row.strict.status.value, row.provisional_status), ("unresolved", "uncertain"))
        stats = rec.season_stats[10]
        self.assertEqual((stats.uncertain_matches, stats.provisional_uncertain_matches), (0, 1))
        self.assertEqual((stats.provisional_average_points, stats.average_reliability), (7.0, "uncertain"))
        # A position-independent total over an uncertain match is not strict either.
        self.assertEqual((rec.season_stats[12].reconstructed_average_points, rec.season_stats[12].average_reliability), (None, "uncertain"))

    def test_no_official_or_verified_values(self):
        for stats in self.rec.season_stats.values():
            self.assertEqual((stats.official_points, stats.average_points, stats.reliable_appearances), (None, None, 0))
            self.assertEqual(stats.appearances_source, "reconstructed")

    def test_score_consistency_check(self):
        self.assertEqual(self.rec.score_mismatches, [])
        result = finished_result()
        result["HostGoals"] = 3
        payload = history_round()
        payload["games"][0]["resultData"] = json.dumps(result)
        client = fake_sport5(payload).client()
        data = fetch_historical_season(
            FantasyDataService(client, league_id=5, season_id=HISTORY_SEASON), FantasyDataService(client, league_id=5)
        )
        self.assertEqual(data.reconstruction.score_mismatches, [18])


class HistorySyncTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        sync_fake(self.db, fake_sport5())  # current season first, as in Atlas
        self.current_before = season_docs(self.db, SEASON_ID)

    def test_history_is_stored_under_its_own_season(self):
        summary = run_history(self.db)
        history = season_docs(self.db, HISTORY_SEASON)
        self.assertEqual(len(history["player_match_stats"]), 23)
        self.assertEqual(len(history["player_season_stats"]), 23)
        self.assertEqual(len(history["fixtures"]), 2)
        self.assertEqual([d["id"] for d in history["seasons"]], [HISTORY_SEASON])
        self.assertTrue(all(d["source"] == "reconstructed" for d in history["player_match_stats"] + history["player_round_stats"]))
        # nothing fabricated: no players, prices, snapshots or official rows for the past season
        self.assertEqual(history.get("players", []), [])
        self.assertEqual(history.get("player_snapshots", []), [])
        row = next(d for d in history["player_match_stats"] if d["player_id"] == 10)
        self.assertEqual(row["provisional_status"], "ok")
        self.assertEqual((row["points"], row["provisional_points"], row["points_basis"], row["position_code"], row["position_code_assumed"]),
                         (None, 7, "assumed_current_position", None, 4))
        self.assertIn("participants          23: in current pool 3, not in current pool 20", summary.format())
        self.assertIn("1 in pool with unknown position code [12]", summary.format())

    def test_assumed_position_values_are_kept_apart_from_components(self):
        run_history(self.db)
        rows = {d["player_id"]: d for d in season_docs(self.db, HISTORY_SEASON)["player_match_stats"]}
        scorer = rows[10]  # goal value depends on position: unknown in `components`, assumed (FWD) in provisional
        self.assertIsNone(scorer["components"]["Goals"])
        self.assertEqual(scorer["provisional_components"]["Goals"], 4)
        unknown = rows[1001]  # not in the current pool: nothing assumed anywhere
        self.assertIsNone(unknown["components"]["Goals"])
        self.assertIsNone(unknown["provisional_components"]["Goals"])
        for doc in rows.values():
            self.assertEqual((doc["scoring_rules"], doc["scoring_rules_verified"]), ("sport5_ucl_2026-10-19", False))
        for doc in season_docs(self.db, HISTORY_SEASON)["player_round_stats"]:
            self.assertFalse(doc["scoring_rules_verified"])

    def test_raw_results_are_kept_verbatim(self):
        run_history(self.db)
        raw = season_docs(self.db, HISTORY_SEASON)["fixture_results"]
        self.assertEqual([d["fixture_id"] for d in raw], [18])  # completed matches only
        self.assertEqual(raw[0]["result_data"], finished_result())
        self.assertEqual((raw[0]["round_id"], raw[0]["team_a_id"], raw[0]["team_b_id"]), (40, TEAM_A, TEAM_B))
        self.assertNotIn("fixture_results", {k for k, v in season_docs(self.db, SEASON_ID).items() if v})

    def test_current_season_records_are_not_modified(self):
        run_history(self.db)
        self.assertEqual(season_docs(self.db, SEASON_ID), self.current_before)

    def test_api_keeps_serving_the_current_season(self):
        run_history(self.db)  # synced after the current season
        app.state.db = self.db
        self.addCleanup(setattr, app.state, "db", None)
        api = TestClient(app)
        self.assertEqual(api.get("/api/seasons/current").json()["id"], SEASON_ID)
        self.assertEqual(len(api.get("/api/fixtures").json()), 5)  # season 12's fixtures only

    def test_idempotent(self):
        run_history(self.db, synced_at=T2)
        before = {k: len(v) for k, v in season_docs(self.db, HISTORY_SEASON).items()}
        summary = run_history(self.db, synced_at=T3)
        self.assertEqual({k: len(v) for k, v in season_docs(self.db, HISTORY_SEASON).items()}, before)
        self.assertTrue(all(w.inserted == 0 for w in summary.written.values()))
        self.assertEqual(set(summary.removed.values()), {0})

    def test_current_season_is_refused(self):
        before = self.db.snapshot()
        with self.assertRaisesRegex(HistorySyncError, "is the current season"):
            run_history(self.db, season_id=SEASON_ID)
        self.assertEqual(self.db.snapshot(), before)

    def test_dry_run_writes_nothing(self):
        before = self.db.snapshot()
        summary = run_history(None)
        self.assertTrue(summary.dry_run)
        self.assertEqual(self.db.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
