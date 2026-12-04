import asyncio
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from fastapi.testclient import TestClient

from app import player_cleanup as cleanup_cli
from app.main import app
from app.services.player_cleanup import read_backup, restore_backup
from app.services.player_eligibility import (
    CONFLICTING_EVIDENCE,
    ELIGIBILITY,
    NOT_VERIFIED,
    VERIFIED_NOT_REGISTERED,
    VERIFIED_REGISTERED,
    Eligibility,
    EligibilityError,
    EligibilityPlan,
    apply_plan,
    build_plan,
    load_eligibility,
    read_revert,
    revert,
    status_for,
    write_revert,
)
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import approve_selection, docs, sync_fake
from tests.ingestion.payloads import SEASON_ID

SEASON = 12
CLUB = 143
URL = "https://www.uefa.com/uefachampionsleague/clubs/50051/squad/"
OFFICIAL = {"retrieved_at": "2026-12-03T18:12:39+00:00", "squads": {"50051": {"sport5_team_id": CLUB, "club": "Real Madrid", "url": URL, "players": [
    {"uefa_id": "250076574", "name": "Kylian Mbappé", "list": "A"},
    {"uefa_id": "250201112", "name": "Tim Binder", "list": "B"},
    {"uefa_id": "250225023", "name": "Allan Elias", "list": "A"},
]}}}
S365_HE = {"squads": {"131": {"club": "ריאל מדריד", "athletes": [
    {"id": 1, "name": "קיליאן אמבפה", "position_id": 4, "jersey": 10},
    {"id": 5, "name": "פרלאן מנדי", "position_id": 2, "jersey": 23}]}}}
S365_EN = {"squads": {"131": {"athletes": [
    {"id": 1, "name_en": "Kylian Mbappé", "position_id": 4, "jersey": 10},
    {"id": 5, "name_en": "Ferland Mendy", "position_id": 2, "jersey": 23}]}}}
PORTRAIT = {"portraits": {"1440": {"uefa_player_id": "250076574", "confidence": "name_and_stats"}}}
PLAYERS = [(1440, "קיליאן אמבפה", 9), (7327, "טים בינדר", 40), (938, "פרלאן מנדי", 23), (300, "שחקן לא קיים", 50),
           (7275, "אלאן לואיס", 30), (7597, "אלאן אליאס", 30)]


def seeded_db() -> FakeDatabase:
    db = FakeDatabase()
    db.teams.docs.append({"_id": 1, "season_id": SEASON, "id": CLUB, "name": "ריאל מדריד"})
    for i, (pid, name, shirt) in enumerate(PLAYERS):
        db.players.docs.append({"_id": 100 + i, "season_id": SEASON, "id": pid, "team_id": CLUB, "name": name, "shirt_number": shirt,
                                "official_points": 0, "in_pool": True})
        db.player_season_stats.docs.append({"_id": 200 + i, "season_id": SEASON, "player_id": pid, "appearances": 0})
    db.player_match_stats.docs.append({"_id": 300, "season_id": SEASON, "player_id": 300, "minutes": 20, "points": 1, "started": False})
    db.player_exclusions.docs.append({"_id": 500, "season_id": SEASON, "player_id": 9999})  # the earlier deletion
    db.fantasy_teams.docs.append({"_id": 600, "season_id": SEASON, "version": 5, "name": "קבוצה",
                                  "rounds": {"290": {"version": 4, "squad": {"starters": {"MID": [7597]}}}},
                                  "squad": {"starters": {"FWD": [1440]}, "bench": {"DEF": 300}, "captain_id": 1440, "vice_captain_id": 300}})
    return db


class PlanTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.paths = []
        for name, data in (("official.json", OFFICIAL), ("he.json", S365_HE), ("en.json", S365_EN), ("portrait.json", PORTRAIT)):
            (self.dir / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self.paths.append(self.dir / name)
        self.db = seeded_db()
        self.plan = self.build()

    def build(self) -> EligibilityPlan:
        plan = asyncio.run(build_plan(self.db, SEASON, *self.paths))
        plan.revert_file = str(self.dir / f"{plan.refresh_id}_revert.json")
        previous = self.db[ELIGIBILITY].docs
        plan.revert_sha256 = write_revert(Path(plan.revert_file), SEASON, plan.refresh_id, [dict(d) for d in previous])
        return plan

    def statuses(self) -> dict[int, str]:
        return {r["player_id"]: r["status"] for r in self.plan.records}


class StatusTest(PlanTestBase):
    def test_list_a_and_list_b_players_are_selectable(self):
        recs = {r["player_id"]: r for r in self.plan.records}
        self.assertEqual((recs[1440]["status"], recs[1440]["selectable"], recs[1440]["official_list"]), (VERIFIED_REGISTERED, True, "A"))
        self.assertEqual((recs[7327]["status"], recs[7327]["selectable"], recs[7327]["official_list"]), (VERIFIED_REGISTERED, True, "B"))
        self.assertEqual(recs[1440]["uefa_player_id"], "250076574")
        self.assertEqual((recs[1440]["method"], recs[1440]["confidence"]), ("uefa_id", "high"))
        self.assertEqual(recs[1440]["evidence_snapshot_date"], "2026-12-03T18:12:39+00:00")

    def test_unverified_not_registered_and_conflicting_are_not_selectable(self):
        s = self.statuses()
        self.assertEqual(s[300], NOT_VERIFIED)
        self.assertEqual(s[938], VERIFIED_NOT_REGISTERED)
        self.assertEqual({s[7275], s[7597]}, {CONFLICTING_EVIDENCE})
        self.assertFalse(any(r["selectable"] for r in self.plan.records if r["status"] != VERIFIED_REGISTERED))

    def test_status_mapping(self):
        self.assertEqual(status_for("KEEP", "registered"), VERIFIED_REGISTERED)
        self.assertEqual(status_for("DELETE_CANDIDATE", "duplicate_record"), NOT_VERIFIED)
        self.assertEqual(status_for("DELETE_CANDIDATE", "unresolved_identity"), NOT_VERIFIED)
        self.assertEqual(status_for("DELETE_CANDIDATE", "conflicting_evidence"), CONFLICTING_EVIDENCE)

    def test_plan_reports_squads_and_impact_and_is_deterministic(self):
        [squad] = self.plan.squads
        self.assertEqual((squad["current_squad_unavailable"], squad["round_entries_only_unavailable"]), ([300], [7597]))
        self.assertEqual(self.plan.impact["api_players_now"], 6)  # unrestricted before the first refresh
        self.assertEqual(self.plan.impact["api_players_after"], 2)
        self.assertEqual(self.plan.impact["unavailable_with_match_history"], [300])
        self.assertEqual(self.plan.changes["becoming_unavailable"], [300, 938, 7275, 7597])
        self.assertEqual(self.plan.existing_exclusions, [9999])
        self.assertEqual(self.build().records_sha256, self.plan.records_sha256)

    def test_eligibility_reads(self):
        unrestricted = Eligibility(SEASON, {})
        self.assertTrue(unrestricted.is_registered(1) and unrestricted.status(1) is None)
        e = Eligibility(SEASON, {1: {"status": VERIFIED_REGISTERED, "selectable": True},
                                 2: {"status": CONFLICTING_EVIDENCE, "selectable": False},
                                 3: {"status": NOT_VERIFIED, "selectable": True}})  # an inconsistent flag never makes a player selectable
        self.assertEqual(e.registered_ids([1, 2, 3, 4]), [1])
        self.assertEqual(e.status(4), NOT_VERIFIED)  # no decision yet: unavailable by default


class ApplyTest(PlanTestBase):
    def snapshot(self):
        names = ("players", "player_season_stats", "player_match_stats", "fantasy_teams", "player_exclusions")
        return {n: json.dumps(self.db[n].docs, sort_keys=True, default=str) for n in names}

    def test_apply_writes_only_eligibility_and_an_audit_entry(self):
        before = self.snapshot()
        result = asyncio.run(apply_plan(self.db, self.plan))
        self.assertTrue(result["validation"]["ok"], result)
        self.assertEqual(self.snapshot(), before)  # no player, stat, squad or exclusion touched or deleted
        e = asyncio.run(load_eligibility(self.db, SEASON))
        self.assertEqual(e.registered_ids([p for p, _, _ in PLAYERS]), [1440, 7327])
        [log] = self.db.maintenance_log.docs
        self.assertEqual((log["action"], log["refresh_id"]), ("player_eligibility_apply", self.plan.refresh_id))

    def test_new_player_after_the_dry_run_stays_unavailable(self):
        self.db.players.docs.append({"_id": 999, "season_id": SEASON, "id": 555, "team_id": CLUB, "name": "חדש", "in_pool": True})
        result = asyncio.run(apply_plan(self.db, self.plan))
        self.assertEqual(result["new_players_default_unavailable"], [555])
        self.assertFalse(asyncio.run(load_eligibility(self.db, SEASON)).is_registered(555))

    def test_apply_refuses_changed_identity_inputs_or_eligibility(self):
        self.db.players.docs[0]["team_id"] = 999
        with self.assertRaises(EligibilityError):
            asyncio.run(apply_plan(self.db, self.plan))
        self.db.players.docs[0]["team_id"] = CLUB
        self.db[ELIGIBILITY].docs.append({"_id": 1, "season_id": SEASON, "player_id": 1, "status": VERIFIED_REGISTERED, "selectable": True})
        with self.assertRaises(EligibilityError):
            asyncio.run(apply_plan(self.db, self.plan))
        self.db[ELIGIBILITY].docs.clear()
        self.paths[0].write_text("{}", encoding="utf-8")
        with self.assertRaises(EligibilityError):
            asyncio.run(apply_plan(self.db, self.plan))
        self.assertEqual(self.db.maintenance_log.docs, [])

    def test_tampered_plan_is_refused(self):
        self.plan.records[3]["selectable"] = True
        with self.assertRaises(EligibilityError):
            asyncio.run(apply_plan(self.db, self.plan))

    def test_revert_restores_the_previous_state(self):
        asyncio.run(apply_plan(self.db, self.plan))
        asyncio.run(revert(self.db, read_revert(Path(self.plan.revert_file)), apply=True))
        self.assertEqual(self.db[ELIGIBILITY].docs, [])  # unrestricted again, as before the refresh
        self.assertEqual(len(self.db.players.docs), len(PLAYERS))

    def test_second_refresh_reports_changes_against_the_first(self):
        asyncio.run(apply_plan(self.db, self.plan))
        again = self.build()
        self.assertEqual((again.changes["becoming_available"], again.changes["becoming_unavailable"]), ([], []))
        self.assertEqual(again.impact["api_players_now"], 2)


def eligibility_doc(i, pid, status=VERIFIED_REGISTERED):
    return {"_id": i, "season_id": SEASON_ID, "player_id": pid, "status": status, "selectable": status == VERIFIED_REGISTERED}


class SyncTest(unittest.TestCase):
    def test_sync_updates_every_player_but_never_uefa_evidence(self):
        db = FakeDatabase()
        db[ELIGIBILITY].docs += [eligibility_doc(1, 10), eligibility_doc(2, 11, NOT_VERIFIED)]
        before = [dict(d) for d in db[ELIGIBILITY].docs]
        summary = sync_fake(db)
        self.assertEqual(sorted(p["id"] for p in docs(db, "players")), [10, 11, 12, 20])  # raw Sport5 data still stored
        self.assertEqual(db[ELIGIBILITY].docs, before)  # UEFA evidence is never overwritten by a sync
        self.assertTrue(all(not {"selectable", "selection_status", "uefa_registration_status"} & set(p)
                            for p in docs(db, "players")))
        approve_selection(db)
        summary = sync_fake(db)
        self.assertEqual(summary.uefa_unregistered_selectable, 3)  # reported only: Sport5 decides selectability
        self.assertEqual(asyncio.run(load_eligibility(db, SEASON_ID)).registered_ids([10, 11, 12, 20]), [10])

    def test_excluded_player_is_not_brought_back(self):
        db = FakeDatabase()
        db.player_exclusions.docs.append({"_id": 1, "season_id": SEASON_ID, "player_id": 12})
        summary = sync_fake(db)
        self.assertNotIn(12, [p["id"] for p in docs(db, "players")])
        self.assertNotIn(12, [s["player_id"] for s in docs(db, "player_season_stats")])
        self.assertEqual(summary.excluded_players, 1)

    def test_eligibility_is_season_specific(self):
        db = FakeDatabase()
        db[ELIGIBILITY].docs.append({**eligibility_doc(1, 10), "season_id": SEASON_ID + 1})
        summary = sync_fake(db)
        self.assertEqual(summary.uefa_unregistered_selectable, 0)
        self.assertTrue(asyncio.run(load_eligibility(db, SEASON_ID)).is_registered(20))


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        sync_fake(self.db)
        approve_selection(self.db)
        previous = getattr(app.state, "db", None)
        app.state.db = self.db
        self.addCleanup(setattr, app.state, "db", previous)
        self.api = TestClient(app)

    def test_without_uefa_records_the_evidence_is_empty(self):
        body = self.api.get("/api/players").json()
        self.assertEqual([p["id"] for p in body], [10, 11, 12, 20])
        self.assertEqual({(p["selectable"], p["selection_status"], p["uefa_registration_status"]) for p in body},
                         {(True, "selectable", None)})

    def test_uefa_evidence_is_informational_and_never_filters(self):
        self.db[ELIGIBILITY].docs += [eligibility_doc(1, 10), eligibility_doc(2, 11, CONFLICTING_EVIDENCE)]
        body = self.api.get("/api/players").json()
        self.assertEqual([p["id"] for p in body], [10, 11, 12, 20])  # Sport5 offers all four
        self.assertEqual({p["id"]: p["uefa_registration_status"] for p in body},
                         {10: VERIFIED_REGISTERED, 11: CONFLICTING_EVIDENCE, 12: NOT_VERIFIED, 20: NOT_VERIFIED})
        self.assertTrue(all(p["selectable"] for p in body))
        detail = self.api.get("/api/players/11").json()
        self.assertEqual((detail["player"]["selectable"], detail["player"]["uefa_registration_status"]),
                         (True, CONFLICTING_EVIDENCE))


class DeprecatedCleanupTest(unittest.TestCase):
    def test_deletion_commands_are_refused(self):
        err = StringIO()
        with redirect_stderr(err):
            self.assertEqual(cleanup_cli.main([]), 2)
            self.assertEqual(cleanup_cli.main(["--plan", "x.json", "--apply"]), 2)
        self.assertIn("app.player_eligibility", err.getvalue())

    def test_restore_never_touches_eligibility(self):
        db = FakeDatabase()
        db.player_exclusions.docs.append({"_id": 1, "season_id": SEASON, "player_id": 77})
        db[ELIGIBILITY].docs.append({"_id": 1, "season_id": SEASON, "player_id": 1, "status": VERIFIED_REGISTERED, "selectable": True})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.json"
            path.write_text(json.dumps({"kind": "player_cleanup_backup", "season_id": SEASON, "candidate_ids": [77], "collections": {
                "players": [{"_id": 5, "season_id": SEASON, "id": 77, "team_id": CLUB, "name": "x"}], "player_season_stats": [],
                ELIGIBILITY: []}}), encoding="utf-8")
            asyncio.run(restore_backup(db, read_backup(path), apply=True))
        self.assertEqual([p["id"] for p in db.players.docs], [77])
        self.assertEqual(db.player_exclusions.docs, [])
        self.assertEqual(len(db[ELIGIBILITY].docs), 1)  # UEFA evidence untouched: the restored player has no record
        self.assertFalse(asyncio.run(load_eligibility(db, SEASON)).is_registered(77))


if __name__ == "__main__":
    unittest.main()
