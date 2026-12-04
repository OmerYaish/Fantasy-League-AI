"""Sport5 team-builder selectability: the rule, the approved snapshot (no expiry, fail closed when missing or
corrupt), routine sync leaving it untouched, and the player API."""
import asyncio
import unittest
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app
from app.services.sport5_selection import (
    CLUB_NOT_IN_ROUND,
    NO_SNAPSHOT,
    NOT_IN_ROSTER,
    NOT_IN_SPORT5_POOL,
    SELECTABLE,
    SELECTION,
    SELECTION_HISTORY,
    Sport5Selection,
    decide,
    load_selection,
    snapshot_document,
    snapshot_problem,
    statuses_checksum,
)
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import approve_selection, sync_fake
from tests.ingestion.payloads import FakeSport5, envelope, player, teams_and_players
from tests.teams.data import player as model_player

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
ROUND = 290


def fx(fid, a, b, rnd=ROUND, skip=False):
    return {"id": fid, "round_id": rnd, "team_a_id": a, "team_b_id": b, "skip_points_calculation": skip}


def p(pid, team_id, position="MID", missing=0, injured=0, expelled=0):
    return model_player(pid, team_id, position, 5e6).model_copy(update={
        "missing_status_code": missing, "injured_status_code": injured, "expelled_status_code": expelled})


FIXTURES = [fx(1, 100, 200), fx(2, 300, 400, skip=True), fx(3, 500, 600, rnd=ROUND + 1)]


class RuleTest(unittest.TestCase):
    def test_exact_team_builder_rule(self):
        players = [p(1, 100), p(2, 100, missing=2), p(3, 200, missing=1), p(4, 200, injured=1, expelled=1),
                   p(5, 300), p(6, 500), p(7, 400, missing=2)]
        self.assertEqual(decide(players, FIXTURES, ROUND), {
            1: SELECTABLE,
            2: NOT_IN_ROSTER,          # missingStatus 2: hidden
            3: SELECTABLE,             # missingStatus 1 (Missing) is only a badge
            4: SELECTABLE,             # injured / expelled: badges only
            5: CLUB_NOT_IN_ROUND,      # its game does not count (skipPointsCalculation)
            6: CLUB_NOT_IN_ROUND,      # plays only in another round
            7: NOT_IN_ROSTER,          # NotInRoster wins over the club check
        })

    def test_pool_rows_and_models_give_the_same_decision(self):
        rows = [{"player_id": 1, "team_id": 100, "missing_status_code": 0}, {"player_id": 2, "team_id": 100, "missing_status_code": 2}]
        self.assertEqual(decide(rows, FIXTURES, ROUND), decide([p(1, 100), p(2, 100, missing=2)], FIXTURES, ROUND))

    def test_snapshot_counts_by_position_and_is_deterministic(self):
        players = [p(1, 100, "GK"), p(2, 100, "DEF"), p(3, 200, "DEF"), p(4, 200, "FWD", missing=2), p(5, 300, "MID")]
        doc = snapshot_document(12, ROUND, T0, players, FIXTURES, "test", "test")
        self.assertEqual(doc["selectable_ids"], [1, 2, 3])
        self.assertEqual((doc["not_in_roster_ids"], doc["club_not_in_round_ids"]), ([4], [5]))
        self.assertEqual(doc["counts"], {"pool": 5, SELECTABLE: 3, NOT_IN_ROSTER: 1, CLUB_NOT_IN_ROUND: 1,
                                         "selectable_by_position": {"DEF": 2, "GK": 1}})
        self.assertEqual(doc, snapshot_document(12, ROUND, T0, list(reversed(players)), FIXTURES, "test", "test"))
        self.assertTrue(doc["snapshot_id"].startswith("s12_r290_20261204T120000Z_"))
        self.assertIsNone(snapshot_problem(doc))


class ApprovedSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.doc = snapshot_document(12, ROUND, T0, [p(1, 100), p(2, 100, missing=2)], FIXTURES, "test", "test")

    def test_an_old_snapshot_of_another_round_stays_valid(self):
        old = {**self.doc, "captured_at": datetime(2020, 1, 1)}  # years old: age is informational only
        s = Sport5Selection(12, old, current_round_id=ROUND + 7)  # and the season has moved on
        self.assertTrue(s.available)
        self.assertEqual([s.status(i) for i in (1, 2, 3)], [SELECTABLE, NOT_IN_ROSTER, NOT_IN_SPORT5_POOL])
        self.assertEqual((s.selectable_ids([3, 2, 1]), s.unselectable_ids([3, 2, 1])), ([1], [2, 3]))
        meta = s.meta()
        self.assertEqual((meta["available"], meta["error"], meta["captured_at"]), (True, None, "2020-01-01T00:00:00+00:00"))
        self.assertNotIn("stale", meta)

    def test_missing_snapshot_fails_closed(self):
        s = Sport5Selection(12, None)
        self.assertEqual((s.available, s.problem, s.is_selectable(1), s.status(1), s.selectable_ids([1, 2])),
                         (False, "missing", False, NO_SNAPSHOT, []))

    def test_corrupt_snapshots_fail_closed_never_open(self):
        cases = {
            "checksum": {**self.doc, "selectable_ids": [1, 99]},                      # tampered decisions
            "malformed": {**self.doc, "selectable_ids": ["1"]},
            "more than one status": {**self.doc, "not_in_roster_ids": [1, 2]},
            "rule version": {**self.doc, "rule_version": "something_else"},
            "required fields": {k: v for k, v in self.doc.items() if k != "club_not_in_round_ids"},
            "no selectable": {**self.doc, "selectable_ids": []},
        }
        for reason, doc in cases.items():
            if reason in ("more than one status", "no selectable"):
                doc["statuses_sha256"] = statuses_checksum(doc) if "club_not_in_round_ids" in doc else None
            s = Sport5Selection(12, doc)
            self.assertFalse(s.available, reason)
            self.assertIn(reason, s.problem)
            self.assertEqual((s.is_selectable(1), s.status(1)), (False, NO_SNAPSHOT), reason)

    def test_loading_from_the_database(self):
        db = FakeDatabase()
        db[SELECTION].docs.append({"_id": 1, **self.doc})
        self.assertEqual(asyncio.run(load_selection(db, 12)).selectable_ids([1, 2]), [1])
        self.assertFalse(asyncio.run(load_selection(db, 13)).available)


def pool(missing_12=0, extra=None):
    teams = teams_and_players()
    a = teams[0]["players"]
    a[2] = {**a[2], "missingStatus": missing_12}
    if extra:
        teams[1]["players"] = teams[1]["players"] + [extra]
    return FakeSport5(Players__GetTeamsAndPlayers=envelope(teams))


class RoutineSyncTest(unittest.TestCase):
    def test_sync_never_writes_or_changes_the_approved_selection(self):
        db = FakeDatabase()
        first = sync_fake(db, pool())
        self.assertEqual((db[SELECTION].docs, first.selection_problem), ([], "missing"))  # no approval: nothing made up
        approved = approve_selection(db)
        before = [dict(d) for d in db[SELECTION].docs]
        second = sync_fake(db, pool(missing_12=2, extra=player(21, 200, 3, None)))
        self.assertEqual(db[SELECTION].docs, before)  # routine data sync: selection untouched
        self.assertEqual(db[SELECTION_HISTORY].docs, [])
        self.assertEqual((second.selection_snapshot_id, second.selection_problem), (approved["snapshot_id"], None))
        self.assertEqual((second.pending_selectable, second.pending_unselectable), ([21], [12]))  # reported only
        self.assertIn(21, [d["id"] for d in db.players.docs])  # performance data still stored
        self.assertEqual(next(d for d in db.players.docs if d["id"] == 12)["missing_status_code"], 2)

    def test_lifted_exclusions_keep_restored_players_in_the_pool(self):
        db = FakeDatabase()
        db.player_exclusions.docs.append({"_id": 1, "season_id": 12, "player_id": 12, "lifted_at": datetime(2026, 12, 4),
                                          "lifted_by": "plan"})
        db.player_exclusions.docs.append({"_id": 2, "season_id": 12, "player_id": 20})  # still active
        summary = sync_fake(db, pool())
        stored = {d["id"]: d for d in db.players.docs}
        self.assertTrue(stored[12]["in_pool"])  # restored player synced, not flagged as having left the pool
        self.assertNotIn(20, stored)  # an active exclusion is never written back automatically
        self.assertEqual(summary.selectable_excluded, [20])  # reported for an explicit refresh
        sync_fake(db, pool(), synced_at=datetime(2026, 11, 5, tzinfo=UTC))
        self.assertTrue({d["id"]: d for d in db.players.docs}[12]["in_pool"])
        self.assertEqual(len(db.player_exclusions.docs), 2)

    def test_uefa_evidence_is_never_written_and_never_decides(self):
        db = FakeDatabase()
        db.player_eligibility.docs.append({"_id": 1, "season_id": 12, "player_id": 10, "status": "not_verified", "selectable": False})
        before = [dict(d) for d in db.player_eligibility.docs]
        sync_fake(db, pool())
        approve_selection(db)
        self.assertEqual(db.player_eligibility.docs, before)
        self.assertIn(10, db[SELECTION].docs[0]["selectable_ids"])


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        sync_fake(self.db, pool(missing_12=2))
        approve_selection(self.db, captured_at=datetime(2020, 1, 1, tzinfo=UTC))  # an old approval works
        previous = getattr(app.state, "db", None)
        app.state.db = self.db
        self.addCleanup(setattr, app.state, "db", previous)
        self.api = TestClient(app)

    def test_active_list_is_exactly_the_approved_selection(self):
        body = self.api.get("/api/players").json()
        self.assertEqual([x["id"] for x in body], [10, 11, 20])
        self.assertEqual({(x["selectable"], x["selection_status"]) for x in body}, {(True, SELECTABLE)})
        self.assertEqual([x["id"] for x in self.api.get("/api/players", params={"position": "GK"}).json()], [11])

    def test_explicit_option_exposes_the_rest(self):
        everyone = {x["id"]: (x["selectable"], x["selection_status"])
                    for x in self.api.get("/api/players", params={"include_unavailable": "true"}).json()}
        self.assertEqual(everyone[12], (False, NOT_IN_ROSTER))
        self.assertEqual(len(everyone), 4)
        self.assertEqual(self.api.get("/api/players/12").json()["player"]["selection_status"], NOT_IN_ROSTER)

    def test_selection_meta_and_fail_closed_errors(self):
        meta = self.api.get("/api/selection").json()
        self.assertEqual((meta["available"], meta["error"], meta["counts"]["selectable"]), (True, None, 3))
        self.db[SELECTION].docs[0]["selectable_ids"] = [10, 11, 20, 99]  # tampered
        res = self.api.get("/api/players")
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (503, "selection_unavailable"))
        self.assertIn("checksum", res.json()["detail"]["error"])
        self.db[SELECTION].docs[:] = []
        res = self.api.get("/api/players")
        self.assertEqual((res.status_code, res.json()["detail"]["error"]), (503, "missing"))
        self.assertEqual(self.api.get("/api/selection").json()["error"], "missing")
        # The explicit history view still lists every stored player, none of them selectable.
        everyone = self.api.get("/api/players", params={"include_unavailable": "true"}).json()
        self.assertEqual((len(everyone), any(x["selectable"] for x in everyone)), (4, False))


if __name__ == "__main__":
    unittest.main()
