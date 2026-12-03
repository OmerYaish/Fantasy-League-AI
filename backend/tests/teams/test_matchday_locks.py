"""Matchday squad snapshots, lock/save race safety and transfer enforcement (Step 17D).

A synthetic four-matchday season (data.LEAGUE) on an in-memory MongoDB whose clock ($$NOW) is controlled by
the test, so the application clock and the database clock can be moved independently.
"""
import asyncio
import unittest
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from pymongo.errors import ConnectionFailure, OperationFailure

from app.api.auth import get_now, get_settings
from app.auth.config import AuthConfig
from app.auth.oidc import GoogleIdentity
from app.auth.store import AuthStore
from app.main import app
from app.repositories.squad_locks import LockStore
from app.repositories.teams import TeamStore, TeamWriteRefused
from app.services.deadlines import DeadlineUnverifiable
from app.services.matchday_locks import run_locks
from app.services.squad_window import matchday_schedule
from app.services.transfers import TransferPolicy, transfer_status
from tests.db.fake_mongo import FakeDatabase
from tests.teams.data import LEAGUE, SEASON_ID, fixture, league_fixtures, league_players, league_rounds, seed, squad, swap
from tests.teams.test_teams_api import SAME_ORIGIN, settings

IL = ZoneInfo("Asia/Jerusalem")
R1, R2, R3, R4 = LEAGUE
BEFORE = datetime(2026, 9, 1, 12, 0, tzinfo=IL)  # before matchday 1 locks


def lock(i: int) -> datetime:
    """Matchday i+1 locks at 19:15, Sport5's deadline half an hour before its 19:45 kickoff."""
    return datetime.combine(date(2026, 9, 16) + timedelta(days=14 * i), time(19, 15), tzinfo=IL)


def between(i: int) -> datetime:
    """Two days after matchday i+1 locked: past its 08:00 reopening, before the next lock."""
    return lock(i) + timedelta(days=2)


def three_transfers(sq=None):
    sq = sq or squad()
    return swap(swap(swap(sq, 14, 15), 24, 26), 32, 33)


class LockTestCase(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.fixtures = league_fixtures()
        seed(self.db, fixtures=self.fixtures, players=league_players(), season_rounds=league_rounds())
        self.now = BEFORE
        self.db_now = None  # None: the database clock equals the application clock
        self.db.clock = lambda: (self.db_now or self.now).astimezone(UTC).replace(tzinfo=None)
        self.settings = settings()
        previous_db = getattr(app.state, "db", None)
        app.state.db = self.db
        for flag in ("auth_indexes_ready", "team_indexes_ready", "lock_indexes_ready"):
            setattr(app.state, flag, False)
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_now] = lambda: self.now
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(setattr, app.state, "db", previous_db)
        self.config = AuthConfig.from_settings(self.settings)
        self.alice = self.sign_in("sub-alice", "alice@example.com")
        self.bob = self.sign_in("sub-bob", "bob@example.com")

    def sign_in(self, sub, email):
        store = AuthStore(self.db, self.config.session_secret)
        now = BEFORE.astimezone(UTC)

        async def go():
            await store.ensure_indexes()
            user = await store.upsert_google_user(GoogleIdentity(sub, email, True, sub, None), now)
            return user, await store.create_session(user.key, now, timedelta(days=400))

        user, token = asyncio.run(go())
        client = TestClient(app)
        client.cookies.set("fl_session", token)
        client.user = user
        return client

    # --- helpers --------------------------------------------------------------------------------------
    def save(self, client, sq, version):
        return client.put("/api/me/team", json={"squad": sq, "expected_version": version}, headers=SAME_ORIGIN)

    def saved(self, client, sq, version):
        res = self.save(client, sq, version)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def load(self, client):
        res = client.get("/api/me/team")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def run_job(self, at=None, round_id=None, dry_run=False):
        if at is not None:
            self.now = at  # the database clock follows unless db_now is set
        now = self.now
        matchdays, _ = matchday_schedule(league_rounds(), self.fixtures, now)
        return asyncio.run(run_locks(matchdays, SEASON_ID, TeamStore(self.db), LockStore(self.db), now,
                                     round_id=round_id, dry_run=dry_run))

    def outcomes(self, reports):
        return {r.round_id: r.outcome for r in reports}

    def snapshots(self):
        return self.db["squad_locks"].docs

    def snapshot(self, client, round_id):
        return next((d for d in self.snapshots() if d["user_id"] == client.user.key and d["round_id"] == round_id), None)

    def team_doc(self, client):
        return next(d for d in self.db["fantasy_teams"].docs if d["user_id"] == client.user.key)

    def lock_first_matchday(self, sq=None):
        """Alice saves before matchday 1, it locks and the job captures it; the clock moves to the next window."""
        self.saved(self.alice, sq or squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.assertEqual(self.outcomes(self.run_job()), {R1: "complete", R2: "not_due", R3: "not_due", R4: "not_due"})
        self.now = between(0)


class SnapshotTest(LockTestCase):
    def test_first_eligible_snapshot(self):
        self.lock_first_matchday()
        [snap] = self.snapshots()
        self.assertEqual(snap["user_id"], self.alice.user.key)
        self.assertEqual((snap["season_id"], snap["round_id"], snap["round_index"], snap["team_version"]), (SEASON_ID, R1, 1, 1))
        self.assertEqual(snap["squad"], squad())  # players, lines, bench slots, captain and vice-captain
        self.assertEqual(snap["locked_at"], lock(0).astimezone(UTC).replace(tzinfo=None))
        self.assertIsNone(snap["baseline_round_id"])
        self.assertIsNone(snap["transfers_used"])  # first locked squad: nothing to count against
        self.assertNotIn("alice@example.com", str(snap))
        [record] = self.db["matchday_locks"].docs
        self.assertEqual((record["round_id"], record["status"]), (R1, "complete"))
        self.assertEqual(record["counts"], {"teams": 1, "created": 1, "existing": 0, "not_eligible": 0, "invalid": 0, "errors": 0})
        self.assertEqual(set(self.db["squad_locks"].indexes), {"user_season_round_unique", "user_season_locked_at"})
        self.assertTrue(self.db["squad_locks"].indexes["user_season_round_unique"]["unique"])

    def test_repeated_runs_are_harmless_and_never_duplicate(self):
        self.lock_first_matchday()
        before = self.db.snapshot()["squad_locks"]
        self.assertEqual(self.outcomes(self.run_job(at=lock(0) + timedelta(hours=5)))[R1], "already_complete")
        self.assertEqual(self.db.snapshot()["squad_locks"], before)
        dup = asyncio.run(LockStore(self.db).insert_snapshot({**before[0], "_id": 999, "squad": squad(captain_id=31)}))
        self.assertFalse(dup)
        self.assertEqual(self.db.snapshot()["squad_locks"], before)

    def test_snapshots_are_immutable_after_later_saves(self):
        self.lock_first_matchday()
        before = self.snapshot(self.alice, R1)
        self.saved(self.alice, three_transfers(), 1)
        self.saved(self.alice, squad(captain_id=31), 2)
        self.db["matchday_locks"].docs[0]["status"] = "pending"  # even a forced re-run keeps the original
        self.run_job(at=self.now, round_id=R1)
        self.assertEqual(self.snapshot(self.alice, R1), before)

    def test_job_is_not_due_until_the_grace_after_the_lock(self):
        self.saved(self.alice, squad(), None)
        for at in (lock(0) - timedelta(seconds=1), lock(0), lock(0) + timedelta(seconds=119)):
            with self.subTest(at=at):
                self.assertEqual(self.outcomes(self.run_job(at=at))[R1], "not_due")
        self.assertEqual(self.snapshots(), [])
        self.assertEqual(self.db["matchday_locks"].docs, [])

    def test_dry_run_writes_nothing(self):
        self.saved(self.alice, squad(), None)
        [report] = [r for r in self.run_job(at=lock(0) + timedelta(minutes=5), dry_run=True) if r.round_id == R1]
        self.assertEqual((report.outcome, report.counts["created"]), ("dry_run", 1))
        self.assertEqual((self.snapshots(), self.db["matchday_locks"].docs), ([], []))
        self.assertNotIn("fenced_round_id", self.team_doc(self.alice))

    def test_no_saved_squad_means_no_participation(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.run_job()
        self.assertIsNone(self.snapshot(self.bob, R1))  # Bob never saved: no empty or invented squad
        self.assertEqual(len(self.snapshots()), 1)

    def test_rounds_locked_before_any_team_existed_are_never_snapshotted(self):
        # The season is under way: the first team is saved after matchdays 1 and 2 locked.
        self.now = between(1)
        self.saved(self.alice, squad(), None)
        reports = self.outcomes(self.run_job())
        self.assertEqual((reports[R1], reports[R2], reports[R3]), ("before_tracking", "before_tracking", "not_due"))
        self.assertEqual((self.snapshots(), self.db["matchday_locks"].docs), ([], []))
        self.assertEqual(self.load(self.alice)["transfers"]["mode"], "initial")
        self.assertEqual(self.load(self.alice)["window"]["state"], "open")
        self.assertEqual(self.alice.get("/api/me/locks").json()["locks"], [])
        # Its first genuine snapshot is the next lock.
        self.now = lock(2) + timedelta(minutes=3)
        self.assertEqual(self.outcomes(self.run_job())[R3], "complete")
        self.assertEqual([d["round_id"] for d in self.snapshots()], [R3])


class RaceTest(LockTestCase):
    def test_deadline_boundary(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) - timedelta(seconds=1)
        self.saved(self.alice, squad(captain_id=31), 1)  # the last second still counts
        self.now = lock(0)
        self.assertEqual(self.save(self.alice, squad(captain_id=21), 2).status_code, 423)
        self.now = lock(0) + timedelta(minutes=3)
        self.run_job()
        self.assertEqual(self.snapshot(self.alice, R1)["squad"]["captain_id"], 31)

    def test_save_admitted_before_the_deadline_but_committed_after_is_refused(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) - timedelta(seconds=1)  # the request passes the window check ...
        self.db_now = lock(0) + timedelta(milliseconds=10)  # ... but reaches the database after the lock
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "deadline_passed"))
        self.assertRegex(res.json()["detail"]["message"], "[א-ת]")
        self.assertEqual((self.team_doc(self.alice)["version"], self.team_doc(self.alice)["squad"]["captain_id"]), (1, 30))
        # A first save in the same situation never becomes a team: only an invisible, squad-less placeholder.
        res = self.save(self.bob, squad(), None)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "deadline_passed"))
        [placeholder] = [d for d in self.db["fantasy_teams"].docs if d["user_id"] == self.bob.user.key]
        self.assertEqual((placeholder["version"], placeholder["squad"]), (0, None))
        self.db_now, self.now = None, lock(0) + timedelta(minutes=3)
        self.assertIsNone(self.load(self.bob)["team"])
        [report] = [r for r in self.run_job() if r.round_id == R1]
        self.assertEqual(report.counts["teams"], 1)  # the placeholder is not a team
        self.assertEqual(self.snapshot(self.alice, R1)["squad"]["captain_id"], 30)
        self.assertIsNone(self.snapshot(self.bob, R1))

    def test_refused_first_save_is_never_visible_and_a_later_save_activates_it(self):
        self.now = lock(0) - timedelta(seconds=1)
        self.db_now = lock(0) + timedelta(seconds=1)
        self.assertEqual(self.save(self.alice, squad(), None).status_code, 423)
        # Between the reservation and the refused activation nothing readable ever held a squad:
        self.assertEqual([d["squad"] for d in self.db["fantasy_teams"].docs], [None])
        self.assertIsNone(asyncio.run(TeamStore(self.db).earliest_created_at(SEASON_ID)))  # no tracking from it
        self.assertEqual(self.alice.get("/api/me/locks").json()["locks"], [])
        # After the matchday, the next first save reuses the placeholder: still one document, now version 1.
        self.db_now, self.now = None, between(0)
        body = self.saved(self.alice, squad(captain_id=31), None)
        self.assertEqual((body["team"]["version"], body["transfers"]["mode"]), (1, "initial"))
        self.assertEqual(len(self.db["fantasy_teams"].docs), 1)
        self.assertEqual(self.save(self.alice, squad(), None).json()["detail"]["code"], "version_conflict")

    def test_concurrent_first_saves_create_exactly_one_team(self):
        store, user = TeamStore(self.db), self.alice.user.key

        async def race():
            await store.ensure_indexes()
            return await asyncio.gather(store.create(user, SEASON_ID, squad(), None, self.now, deadline=lock(0)),
                                        store.create(user, SEASON_ID, squad(captain_id=31), None, self.now, deadline=lock(0)),
                                        return_exceptions=True)

        results = asyncio.run(race())
        self.assertEqual(sum(isinstance(r, Exception) for r in results), 1, results)
        [doc] = self.db["fantasy_teams"].docs
        self.assertEqual(doc["version"], 1)

    def test_the_job_waits_for_the_database_clock(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=10)
        self.db_now = lock(0) + timedelta(minutes=1)  # MongoDB's clock is behind: saves could still commit
        self.assertEqual(self.outcomes(self.run_job())[R1], "not_due")
        self.assertEqual((self.snapshots(), self.db["matchday_locks"].docs), ([], []))
        self.db_now = lock(0) + timedelta(minutes=3)
        self.assertEqual(self.outcomes(self.run_job())[R1], "complete")

    def test_a_commit_the_job_missed_on_first_read_is_captured_consistently(self):
        self.saved(self.alice, squad(), None)

        def late_visible_save():  # a save committed before the lock becomes visible between read and fence
            doc = self.team_doc(self.alice)
            committed = (lock(0) - timedelta(seconds=1)).astimezone(UTC).replace(tzinfo=None)
            doc.update(squad=squad(captain_id=31), version=2, committed_at=committed)

        self.db.before["fantasy_teams.find_one_and_update"] = late_visible_save
        self.now = lock(0) + timedelta(minutes=3)
        self.run_job()
        snap = self.snapshot(self.alice, R1)
        self.assertEqual((snap["team_version"], snap["squad"]["captain_id"]), (2, 31))
        self.assertEqual(self.team_doc(self.alice)["fenced_version"], 2)

    def test_a_fenced_team_cannot_be_overwritten_for_that_window(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.run_job()
        store = TeamStore(self.db)
        self.db_now = lock(0) - timedelta(minutes=1)  # even with a lagging database clock
        with self.assertRaises(TeamWriteRefused):
            asyncio.run(store.update(self.alice.user.key, SEASON_ID, 1, squad(captain_id=31), None, self.now,
                                     deadline=lock(0), window_round_id=R1))
        self.assertEqual(self.team_doc(self.alice)["version"], 1)
        self.assertEqual(self.snapshot(self.alice, R1)["squad"], squad())

    def test_a_squad_committed_after_the_lock_is_not_eligible(self):
        self.saved(self.alice, squad(), None)
        self.team_doc(self.alice)["committed_at"] = lock(0).astimezone(UTC).replace(tzinfo=None)
        self.now = lock(0) + timedelta(minutes=3)
        [report] = [r for r in self.run_job() if r.round_id == R1]
        self.assertEqual((report.outcome, report.counts["not_eligible"]), ("complete", 1))
        self.assertEqual(self.snapshots(), [])

    def test_crash_mid_job_keeps_saving_closed_and_a_retry_completes(self):
        self.saved(self.alice, squad(), None)
        self.saved(self.bob, squad(captain_id=31), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.db.fail_on["squad_locks.insert_one"] = ConnectionFailure("db host unreachable")
        with self.assertRaises(ConnectionFailure):
            self.run_job()
        self.assertEqual(self.db["matchday_locks"].docs[0]["status"], "pending")
        self.assertEqual(self.team_doc(self.alice)["fenced_round_id"], R1)  # fenced, not yet captured
        self.db.fail_on.clear()
        self.now = between(0)  # the reopening time has passed, but the lock is not complete
        window = self.load(self.alice)["window"]
        self.assertEqual((window["state"], window["reason"], window["editable"]), ("locked", "lock_pending", False))
        res = self.save(self.alice, three_transfers(), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "squad_locked"))
        self.run_job()
        self.assertEqual({d["round_id"] for d in self.snapshots()}, {R1})
        self.assertEqual(len(self.snapshots()), 2)
        self.assertEqual(self.load(self.alice)["window"]["state"], "open")
        self.saved(self.alice, three_transfers(), 1)

    def test_a_job_that_never_ran_is_visible_and_blocks_saving(self):
        self.saved(self.alice, squad(), None)
        self.now = between(0)
        body = self.load(self.alice)
        self.assertEqual(body["window"]["reason"], "lock_pending")
        self.assertEqual(self.alice.get("/api/transfer-window").json()["window"]["reason"], "lock_pending")
        self.assertEqual(body["transfers"]["mode"], "initial")  # no snapshot yet; but saving is closed meanwhile
        self.assertEqual(self.save(self.alice, three_transfers(three_transfers()), 1).status_code, 423)
        self.run_job()
        self.assertEqual(self.load(self.alice)["transfers"]["mode"], "transfers")

    def test_unreliable_fixture_data_fails_closed(self):
        self.lock_first_matchday()
        broken = self.fixtures[:-1] + [fixture(8031, R4, None)]
        with self.assertRaises(DeadlineUnverifiable):
            matchday_schedule(league_rounds(), broken, self.now)
        seed(self.db, fixtures=broken, players=league_players(), season_rounds=league_rounds())
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))

    def test_a_schedule_moved_after_its_lock_fails_closed(self):
        self.lock_first_matchday()
        moved = [fixture(f.id, f.round_id, f.kickoff + timedelta(days=7) if f.round_id == R1 else f.kickoff, None)
                 if f.round_id == R1 else f for f in self.fixtures]
        seed(self.db, fixtures=moved, players=league_players(), season_rounds=league_rounds())
        window = self.load(self.alice)["window"]
        self.assertEqual((window["state"], window["editable"]), ("unavailable", False))
        res = self.save(self.alice, three_transfers(), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))

    def test_a_retry_keeps_the_recorded_lock_time(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.db.fail_on["squad_locks.insert_one"] = ConnectionFailure("db host unreachable")
        with self.assertRaises(ConnectionFailure):
            self.run_job()
        self.db.fail_on.clear()
        # The feed now reports an earlier first kickoff for the matchday; the retry keeps the original lock.
        earlier = [fixture(f.id, f.round_id, f.kickoff - timedelta(hours=1), f.ended_at) if f.round_id == R1 else f
                   for f in self.fixtures]
        self.fixtures = earlier
        self.run_job()
        snap = self.snapshot(self.alice, R1)
        self.assertEqual(snap["locked_at"], lock(0).astimezone(UTC).replace(tzinfo=None))

    def test_postponed_match_keeps_the_squad_locked(self):
        self.fixtures = league_fixtures(postponed=0)
        seed(self.db, fixtures=self.fixtures, players=league_players(), season_rounds=league_rounds())
        self.lock_first_matchday()
        self.assertEqual(self.load(self.alice)["window"]["reason"], "matchday_in_progress")
        self.assertEqual(self.save(self.alice, squad(captain_id=31), 1).status_code, 423)
        self.assertEqual(len(self.snapshots()), 1)  # the snapshot itself does not wait for results


class TransferTest(LockTestCase):
    def test_initial_creation_is_unlimited(self):
        self.saved(self.alice, squad(), None)
        many = swap(swap(swap(swap(swap(squad(), 14, 15), 24, 26), 32, 33), 2, 3), 13, 16)
        body = self.saved(self.alice, many, 1)
        self.assertEqual(body["transfers"]["mode"], "initial")
        self.assertEqual((body["transfers"]["limit"], body["transfers"]["remaining"], body["transfers"]["baseline"]), (None, None, None))

    def test_exactly_three_transfers_then_a_fourth_is_refused(self):
        self.lock_first_matchday()
        body = self.saved(self.alice, three_transfers(), 1)
        t = body["transfers"]
        self.assertEqual((t["mode"], t["used"], t["remaining"], t["limit"]), ("transfers", 3, 0, 3))
        self.assertEqual((t["players_in"], t["players_out"]), ([15, 26, 33], [14, 24, 32]))
        self.assertEqual((t["baseline"]["round_id"], t["baseline"]["round_index"]), (R1, 1))
        res = self.save(self.alice, swap(three_transfers(), 2, 3), 2)
        self.assertEqual(res.status_code, 422)
        detail = res.json()["detail"]
        self.assertEqual((detail["code"], detail["transfers"]["used"]), ("transfer_limit_exceeded", 4))
        self.assertIn("3", detail["message"])
        self.assertRegex(detail["message"], "[א-ת]")
        self.assertEqual(self.team_doc(self.alice)["version"], 2)

    def test_restoring_a_baseline_player_restores_the_allowance(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)
        restored = swap(three_transfers(), 15, 14)  # 14 was in the locked squad
        body = self.saved(self.alice, swap(restored, 2, 3), 2)
        self.assertEqual((body["transfers"]["used"], body["transfers"]["remaining"]), (3, 0))
        back = self.saved(self.alice, squad(), 3)
        self.assertEqual(back["transfers"]["used"], 0)

    def test_captain_and_lineup_changes_are_free(self):
        self.lock_first_matchday()
        # Bench and starters swapped (GK and a defender), new captain and vice-captain: same 15 players.
        moved = squad(starters={"GK": [2], "DEF": [10, 11, 12, 14], "MID": [20, 21, 22, 23], "FWD": [30, 31]},
                      bench={"GK": 1, "DEF": 13, "MID": 24, "FWD": 32}, captain_id=21, vice_captain_id=10)
        body = self.saved(self.alice, moved, 1)
        self.assertEqual((body["transfers"]["used"], body["transfers"]["remaining"]), (0, 3))
        self.assertEqual(self.saved(self.alice, squad(captain_id=31, vice_captain_id=30), 2)["transfers"]["used"], 0)

    def test_repeated_saves_do_not_reset_the_count(self):
        self.lock_first_matchday()
        one = self.saved(self.alice, swap(squad(), 14, 15), 1)["transfers"]["used"]
        two = self.saved(self.alice, swap(swap(squad(), 14, 15), 24, 26), 2)["transfers"]["used"]
        same = self.saved(self.alice, swap(swap(squad(captain_id=31), 14, 15), 24, 26), 3)["transfers"]["used"]
        three = self.saved(self.alice, three_transfers(), 4)["transfers"]["used"]
        self.assertEqual((one, two, same, three), (1, 2, 2, 3))
        self.assertEqual(self.load(self.alice)["transfers"]["used"], 3)  # after a refresh too
        self.assertEqual(self.save(self.alice, swap(three_transfers(), 2, 3), 5).status_code, 422)

    def test_next_window_counts_against_the_new_lock(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)
        self.now = lock(1) + timedelta(minutes=3)
        self.run_job()
        snap = self.snapshot(self.alice, R2)
        self.assertEqual((snap["baseline_round_id"], snap["transfers_used"]), (R1, 3))
        self.now = between(1)
        t = self.load(self.alice)["transfers"]
        self.assertEqual((t["used"], t["remaining"], t["baseline"]["round_id"]), (0, 3, R2))
        self.saved(self.alice, swap(swap(swap(three_transfers(), 2, 3), 13, 16), 23, 27), 2)  # three new vs matchday 2

    def test_missed_matchday_keeps_the_last_genuine_squad_as_baseline(self):
        self.lock_first_matchday()
        # At matchday 2's lock Alice's stored squad is unusable, so she has no matchday 2 squad.
        good = self.team_doc(self.alice)["squad"]
        self.team_doc(self.alice)["squad"] = {"starters": {}, "bench": {}}
        self.now = lock(1) + timedelta(minutes=3)
        [r2] = [r for r in self.run_job() if r.round_id == R2]
        self.assertEqual((r2.outcome, r2.counts["invalid"]), ("complete", 1))
        self.assertIsNone(self.snapshot(self.alice, R2))
        self.team_doc(self.alice)["squad"] = good
        self.now = between(1)
        t = self.load(self.alice)["transfers"]
        self.assertEqual((t["mode"], t["baseline"]["round_id"], t["remaining"]), ("transfers", R1, 3))  # not a free reset
        self.assertEqual(self.save(self.alice, swap(three_transfers(), 2, 3), 1).status_code, 422)  # no rollover
        self.saved(self.alice, three_transfers(), 1)
        self.now = lock(2) + timedelta(minutes=3)
        self.run_job()
        snap = self.snapshot(self.alice, R3)
        self.assertEqual((snap["baseline_round_id"], snap["transfers_used"]), (R1, 3))

    def test_late_registration_starts_in_initial_mode(self):
        self.lock_first_matchday()
        self.saved(self.bob, squad(captain_id=31), None)
        many = swap(swap(swap(swap(squad(captain_id=31), 14, 15), 24, 26), 32, 33), 2, 3)
        self.assertEqual(self.saved(self.bob, many, 1)["transfers"]["mode"], "initial")
        self.now = lock(1) + timedelta(minutes=3)
        self.run_job()
        bob = self.snapshot(self.bob, R2)
        self.assertEqual((bob["baseline_round_id"], bob["transfers_used"], bob["squad"]), (None, None, many))
        self.now = between(1)
        self.assertEqual(self.load(self.bob)["transfers"]["baseline"]["round_id"], R2)

    def test_client_transfer_fields_are_rejected(self):
        self.lock_first_matchday()
        res = self.alice.put("/api/me/team", json={"squad": three_transfers(), "expected_version": 1, "transfers_used": 0},
                             headers=SAME_ORIGIN)
        self.assertEqual(res.status_code, 422)

    def test_transfer_status_is_a_set_difference(self):
        self.lock_first_matchday()
        base = LockStore(self.db)
        snap = asyncio.run(base.latest_snapshot(self.alice.user.key, SEASON_ID))
        policy = TransferPolicy(3)
        self.assertEqual(transfer_status(swap(swap(squad(), 14, 15), 15, 14), snap, policy).used, 0)
        self.assertEqual(transfer_status(squad(captain_id=31, vice_captain_id=21), snap, policy).used, 0)
        self.assertEqual(transfer_status(None, None, policy).mode, "initial")


class OwnershipTest(LockTestCase):
    def test_locks_are_private_to_their_owner(self):
        self.saved(self.bob, squad(captain_id=31), None)
        self.lock_first_matchday()
        alice = self.alice.get("/api/me/locks").json()["locks"]
        self.assertEqual([(s["round_id"], s["squad"]["captain_id"]) for s in alice], [(R1, 30)])
        self.assertNotIn("user_id", alice[0])
        forged = self.alice.get(f"/api/me/locks?user_id={self.bob.user.id}").json()["locks"]
        self.assertEqual(forged, alice)
        self.assertEqual(TestClient(app).get("/api/me/locks").status_code, 401)
        self.assertEqual(self.load(self.bob)["transfers"]["baseline"]["squad"]["captain_id"], 31)

    def test_database_errors_are_safe(self):
        self.lock_first_matchday()
        for err, status in ((OperationFailure("boom: internal detail"), 500), (ConnectionFailure("db host unreachable"), 503)):
            with self.subTest(error=type(err).__name__):
                self.db.fail_on["squad_locks.find_one"] = err
                for res in (self.alice.get("/api/me/team"), self.save(self.alice, three_transfers(), 1)):
                    self.assertEqual(res.status_code, status)
                    self.assertNotIn("internal detail", res.text)
                    self.assertNotIn("unreachable", res.text)
        self.db.fail_on.clear()
        self.assertEqual(self.team_doc(self.alice)["version"], 1)


if __name__ == "__main__":
    unittest.main()
