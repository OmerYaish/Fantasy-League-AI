"""Per-round squad entries saved atomically with the team (Step 17D.5), replacing scheduled snapshots.

A synthetic four-matchday season (data.LEAGUE) on an in-memory MongoDB whose clock ($$NOW) is controlled by
the test, so the application clock and the database clock can be moved independently. Matchday i+1 locks
at lock(i) (19:15, Sport5's deadline half an hour before its 19:45 kickoff) and reopens at 08:00 two days
later; between(i) is inside the following window.
"""
import asyncio
import contextlib
import io
import unittest
from datetime import UTC, date, datetime, time, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from pymongo.errors import ConnectionFailure, OperationFailure

from app import cli
from app.api.auth import get_now, get_settings
from app.auth.config import AuthConfig
from app.auth.oidc import GoogleIdentity
from app.auth.store import AuthStore
from app.main import app
from app.repositories.teams import TeamRecord, TeamStore, TeamWriteRefused
from app.services import entry_migration
from app.services.round_entries import LockedSquad, squad_for_round, transfer_baseline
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


def db_time(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(tzinfo=None)


def three_transfers(sq=None):
    sq = sq or squad()
    return swap(swap(swap(sq, 14, 15), 24, 26), 32, 33)


class FakeClient:
    def __init__(self, db):
        self.db = db

    def __getitem__(self, name):
        return self.db

    async def close(self):
        pass


class EntryTestCase(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.fixtures = league_fixtures()
        seed(self.db, fixtures=self.fixtures, players=league_players(), season_rounds=league_rounds())
        self.now = BEFORE
        self.db_now = None  # None: the database clock equals the application clock
        self.db.clock = lambda: db_time(self.db_now or self.now)
        self.settings = settings()
        previous_db = getattr(app.state, "db", None)
        app.state.db = self.db
        for flag in ("auth_indexes_ready", "team_indexes_ready", "observed_indexes_ready"):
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
        body = {"squad": sq, "expected_version": version}
        if version is None:
            body["name"] = "קבוצת בדיקה"
        return client.put("/api/me/team", json=body, headers=SAME_ORIGIN)

    def saved(self, client, sq, version):
        res = self.save(client, sq, version)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def load(self, client):
        res = client.get("/api/me/team")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def locks(self, client):
        res = client.get("/api/me/locks")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["locks"]

    def team_doc(self, client):
        return next(d for d in self.db["fantasy_teams"].docs if d["user_id"] == client.user.key)

    def entries(self, client):
        return self.team_doc(client).get("rounds", {})

    def matchdays(self, fixtures=None):
        return matchday_schedule(league_rounds(), fixtures or self.fixtures, self.now)[0]

    def lock_first_matchday(self, sq=None):
        """Alice saves before matchday 1; it locks (a page load observes it); the clock moves to the next window."""
        self.saved(self.alice, sq or squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.load(self.alice)
        self.now = between(0)


class SaveEntryTest(EntryTestCase):
    def test_a_save_writes_the_squad_and_its_round_entry_in_one_write(self):
        body = self.saved(self.alice, squad(), None)
        doc = self.team_doc(self.alice)
        self.assertEqual(list(doc["rounds"]), [str(R1)])  # the window of matchday 1
        entry = doc["rounds"][str(R1)]
        self.assertEqual(entry["squad"], squad())  # players, lines, bench slots, captain and vice-captain
        self.assertEqual((entry["version"], entry["source"]), (1, "save"))
        self.assertEqual(entry["committed_at"], doc["committed_at"])  # one write, one database stamp
        self.assertEqual(entry["committed_at"], db_time(BEFORE))
        self.assertEqual(entry["deadline"], db_time(lock(0)))
        self.assertEqual((doc["squad"], doc["version"], body["team"]["version"]), (squad(), 1, 1))
        self.assertNotIn("alice@example.com", str(doc))
        self.assertEqual(self.db["squad_locks"].docs, [])  # no snapshot collection is written any more
        self.assertEqual(self.db["matchday_locks"].docs, [])

    def test_repeated_saves_before_the_deadline_replace_the_same_entry(self):
        self.saved(self.alice, squad(), None)
        self.now = BEFORE + timedelta(hours=1)
        self.saved(self.alice, squad(captain_id=31), 1)
        self.now = lock(0) - timedelta(minutes=5)
        self.saved(self.alice, three_transfers(), 2)
        entries = self.entries(self.alice)
        self.assertEqual(list(entries), [str(R1)])
        self.assertEqual((entries[str(R1)]["version"], entries[str(R1)]["squad"]), (3, three_transfers()))
        self.assertEqual(entries[str(R1)]["committed_at"], db_time(lock(0) - timedelta(minutes=5)))

    def test_deadline_boundary(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) - timedelta(seconds=1)
        self.saved(self.alice, squad(captain_id=31), 1)  # 19:14:59 still counts
        self.now = lock(0)
        res = self.save(self.alice, squad(captain_id=21), 2)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "squad_locked"))
        self.assertEqual(self.entries(self.alice)[str(R1)]["squad"]["captain_id"], 31)
        [locked] = self.locks(self.alice)
        self.assertEqual((locked["round_id"], locked["squad"]["captain_id"], locked["locked_at"]),
                         (R1, 31, lock(0).isoformat()))

    def test_save_admitted_before_the_deadline_but_committed_after_is_refused(self):
        self.saved(self.alice, squad(), None)
        before = self.team_doc(self.alice)
        self.now = lock(0) - timedelta(seconds=1)  # the request passes the window check ...
        self.db_now = lock(0) + timedelta(milliseconds=10)  # ... but reaches the database after the lock
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "deadline_passed"))
        self.assertRegex(res.json()["detail"]["message"], "[א-ת]")
        self.assertEqual(self.team_doc(self.alice), before)  # neither the squad nor the entry changed
        # A first save in the same situation never becomes a team: only an invisible placeholder, no entry.
        res = self.save(self.bob, squad(), None)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "deadline_passed"))
        placeholder = self.team_doc(self.bob)
        self.assertEqual((placeholder["version"], placeholder["squad"], placeholder.get("rounds")), (0, None, None))
        self.db_now, self.now = None, lock(0) + timedelta(minutes=3)
        self.assertIsNone(self.load(self.bob)["team"])
        self.assertEqual(self.locks(self.bob), [])

    def test_a_lagging_database_clock_still_decides(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) - timedelta(seconds=30)
        self.db_now = lock(0) - timedelta(minutes=2)  # MongoDB's clock is behind: the save is still before its lock
        self.saved(self.alice, squad(captain_id=31), 1)
        self.assertEqual(self.entries(self.alice)[str(R1)]["committed_at"], db_time(lock(0) - timedelta(minutes=2)))
        self.now = lock(0) + timedelta(seconds=1)  # the server says locked: refused before any write
        self.assertEqual(self.save(self.alice, squad(captain_id=21), 2).status_code, 423)

    def test_refused_first_save_is_never_visible_and_a_later_save_activates_it(self):
        self.now = lock(0) - timedelta(seconds=1)
        self.db_now = lock(0) + timedelta(seconds=1)
        self.assertEqual(self.save(self.alice, squad(), None).status_code, 423)
        self.assertEqual([(d["squad"], d.get("rounds")) for d in self.db["fantasy_teams"].docs], [(None, None)])
        self.db_now, self.now = None, between(0)
        body = self.saved(self.alice, squad(captain_id=31), None)
        self.assertEqual((body["team"]["version"], body["transfers"]["mode"]), (1, "initial"))
        self.assertEqual(list(self.entries(self.alice)), [str(R2)])  # the window it was saved in, nothing earlier
        self.assertEqual(len(self.db["fantasy_teams"].docs), 1)
        self.assertEqual(self.save(self.alice, squad(), None).json()["detail"]["code"], "version_conflict")

    def test_concurrent_first_saves_create_exactly_one_team_and_entry(self):
        store, user = TeamStore(self.db), self.alice.user.key

        async def race():
            await store.ensure_indexes()
            return await asyncio.gather(
                store.create(user, SEASON_ID, squad(), None, self.now, deadline=lock(0), round_id=R1),
                store.create(user, SEASON_ID, squad(captain_id=31), None, self.now, deadline=lock(0), round_id=R1),
                return_exceptions=True)

        results = asyncio.run(race())
        self.assertEqual(sum(isinstance(r, Exception) for r in results), 1, results)
        [doc] = self.db["fantasy_teams"].docs
        winner = next(r for r in results if not isinstance(r, Exception))
        self.assertEqual((doc["version"], doc["rounds"][str(R1)]["squad"]), (1, winner.squad))

    def test_two_tabs_cannot_overwrite_each_other(self):
        self.saved(self.alice, squad(), None)
        self.saved(self.alice, squad(captain_id=31), 1)  # tab A
        res = self.save(self.alice, squad(captain_id=21), 1)  # tab B, stale
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (409, "version_conflict"))
        self.assertEqual(res.json()["detail"]["current"]["squad"]["captain_id"], 31)
        entry = self.entries(self.alice)[str(R1)]
        self.assertEqual((entry["version"], entry["squad"]["captain_id"]), (2, 31))

    def test_a_save_needs_a_deadline_and_a_round(self):
        store = TeamStore(self.db)
        for kwargs in ({"deadline": None, "round_id": R1}, {"deadline": lock(0), "round_id": None}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                asyncio.run(store.create(self.alice.user.key, SEASON_ID, squad(), None, self.now, **kwargs))
        self.assertEqual(self.db["fantasy_teams"].docs, [])


class ImmutabilityTest(EntryTestCase):
    def test_later_saves_never_touch_a_locked_entry(self):
        self.lock_first_matchday()
        r1 = self.entries(self.alice)[str(R1)]
        self.saved(self.alice, three_transfers(), 1)
        self.saved(self.alice, three_transfers(squad(captain_id=31)), 2)
        entries = self.entries(self.alice)
        self.assertEqual(entries[str(R1)], r1)
        self.assertEqual((sorted(entries), entries[str(R2)]["version"]), (sorted([str(R1), str(R2)]), 3))

    def test_the_database_refuses_to_rewrite_an_entry_after_its_own_deadline(self):
        """Even a write admitted with a later (wrong or moved) deadline for a locked round is refused."""
        self.lock_first_matchday()
        r1 = self.entries(self.alice)[str(R1)]
        with self.assertRaises(TeamWriteRefused):
            asyncio.run(TeamStore(self.db).update(self.alice.user.key, SEASON_ID, 1, squad(captain_id=31), None, self.now,
                                                  deadline=self.now + timedelta(days=7), round_id=R1))
        self.assertEqual((self.team_doc(self.alice)["version"], self.entries(self.alice)[str(R1)]), (1, r1))

    def test_a_schedule_moved_after_an_observed_lock_fails_closed(self):
        self.lock_first_matchday()
        self.assertEqual([d["round_id"] for d in self.db["observed_round_locks"].docs], [R1])
        moved = [fixture(f.id, f.round_id, f.kickoff + timedelta(days=7), None) if f.round_id == R1 else f
                 for f in self.fixtures]
        seed(self.db, fixtures=moved, players=league_players(), season_rounds=league_rounds())
        window = self.load(self.alice)["window"]
        self.assertEqual((window["state"], window["editable"]), ("unavailable", False))
        for client, version in ((self.alice, 1), (self.bob, None)):  # with or without an entry for that round
            res = self.save(client, three_transfers(), version)
            self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))
        self.assertEqual(list(self.entries(self.alice)), [str(R1)])

    def test_an_unobserved_move_still_cannot_reopen_a_saved_entry(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(hours=1)  # nobody loaded a page since the lock; then the match moves
        moved = [fixture(f.id, f.round_id, f.kickoff + timedelta(days=7), None) if f.round_id == R1 else f
                 for f in self.fixtures]
        seed(self.db, fixtures=moved, players=league_players(), season_rounds=league_rounds())
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "deadline_passed"))
        self.assertEqual(self.entries(self.alice)[str(R1)]["squad"]["captain_id"], 30)

    def test_sport5_still_stating_the_original_deadline_closes_saving_for_everyone(self):
        season = self.db["seasons"].docs[0]
        season["current_round_id"], season["transfer_window_end"] = R1, lock(0).replace(tzinfo=None)
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(hours=1)
        moved = [fixture(f.id, f.round_id, f.kickoff + timedelta(days=7), None) if f.round_id == R1 else f
                 for f in self.fixtures]
        seed(self.db, fixtures=moved, players=league_players(), season_rounds=league_rounds())
        season = self.db["seasons"].docs[0]
        season["current_round_id"], season["transfer_window_end"] = R1, lock(0).replace(tzinfo=None)
        res = self.save(self.bob, squad(), None)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))

    def test_unreliable_fixture_data_fails_closed(self):
        self.lock_first_matchday()
        broken = self.fixtures[:-1] + [fixture(8031, R4, None)]
        seed(self.db, fixtures=broken, players=league_players(), season_rounds=league_rounds())
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))
        self.assertEqual(self.locks(self.alice), [])  # unverifiable: nothing is resolved either

    def test_postponed_match_keeps_the_squad_locked(self):
        self.fixtures = league_fixtures(postponed=0)
        seed(self.db, fixtures=self.fixtures, players=league_players(), season_rounds=league_rounds())
        self.lock_first_matchday()
        self.assertEqual(self.load(self.alice)["window"]["reason"], "matchday_in_progress")
        self.assertEqual(self.save(self.alice, squad(captain_id=31), 1).status_code, 423)


class CarryForwardTest(EntryTestCase):
    def test_missed_matchdays_carry_the_last_saved_squad_forward(self):
        self.lock_first_matchday()
        self.now = between(2)  # matchdays 2 and 3 locked without a save
        locks = self.locks(self.alice)
        self.assertEqual([(s["round_id"], s["carried_from_round_id"]) for s in locks], [(R1, None), (R2, R1), (R3, R1)])
        self.assertTrue(all(s["squad"] == squad() for s in locks))
        t = self.load(self.alice)["transfers"]
        self.assertEqual((t["mode"], t["baseline"]["round_id"], t["remaining"]), ("transfers", R3, 3))  # not a free reset
        self.assertEqual(self.save(self.alice, swap(three_transfers(), 2, 3), 1).status_code, 422)  # no rollover
        self.saved(self.alice, three_transfers(), 1)
        self.assertEqual(list(self.entries(self.alice)), [str(R1), str(R4)])

    def test_a_user_joining_later_never_takes_part_in_earlier_matchdays(self):
        self.now = between(1)  # the season is under way: matchdays 1 and 2 locked
        body = self.saved(self.bob, squad(), None)
        self.assertEqual(body["transfers"]["mode"], "initial")
        self.assertEqual(list(self.entries(self.bob)), [str(R3)])
        self.assertEqual(self.locks(self.bob), [])
        md = self.matchdays()
        team = TeamRecord.from_doc(self.team_doc(self.bob))
        self.assertEqual([squad_for_round(team, md, r) for r in (R1, R2)], [None, None])
        self.now = between(2)
        self.assertEqual([s["round_id"] for s in self.locks(self.bob)], [R3])
        self.assertEqual(self.load(self.bob)["transfers"]["baseline"]["round_id"], R3)

    def test_an_entry_committed_at_or_after_a_lock_is_not_used_for_it(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)
        doc = self.team_doc(self.alice)
        doc["rounds"][str(R2)]["committed_at"] = db_time(lock(1))  # e.g. forged or clock-skewed: not eligible
        self.now = between(1)
        [r1, r2] = self.locks(self.alice)
        self.assertEqual((r2["round_id"], r2["carried_from_round_id"], r2["squad"]), (R2, R1, squad()))


    def test_a_reordered_schedule_never_replaces_a_matchday_s_own_entry(self):
        """Matchday 1 is moved after matchday 2: its own locked entry still applies, not the later save."""
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)  # matchday 2's entry, saved after matchday 1 locked
        moved = [fixture(f.id, f.round_id, f.kickoff + timedelta(days=21), None) if f.round_id == R1 else f
                 for f in self.fixtures]
        md = matchday_schedule(league_rounds(), moved, self.now)[0]
        team = TeamRecord.from_doc(self.team_doc(self.alice))
        r1 = squad_for_round(team, md, R1)
        self.assertEqual((r1.entry_round_id, r1.squad), (R1, squad()))

    def test_today_s_squad_is_never_assigned_to_a_completed_matchday(self):
        self.saved(self.alice, squad(), None)
        self.now = between(2)  # matchdays 1-3 locked and complete; the user saves today
        self.saved(self.alice, three_transfers(), 1)
        locks = self.locks(self.alice)
        self.assertEqual([(s["round_id"], s["squad"]) for s in locks], [(R1, squad()), (R2, squad()), (R3, squad())])
        self.assertEqual(list(self.entries(self.alice)), [str(R1), str(R4)])

    def test_no_changes_keep_the_last_eligible_squad_and_the_prior_locked_round_is_the_baseline(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)  # matchday 2
        for i in (2, 3):  # no saves before matchdays 3 and 4
            self.now = between(i - 1)
            baseline = transfer_baseline(TeamRecord.from_doc(self.team_doc(self.alice)), self.matchdays(), self.now)
            self.assertEqual((baseline.round_id, baseline.entry_round_id, baseline.squad), (LEAGUE[i - 1], R2, three_transfers()))
        self.now = between(3)
        self.assertEqual([(s["round_id"], s["carried_from_round_id"]) for s in self.locks(self.alice)],
                         [(R1, None), (R2, None), (R3, R2), (R4, R2)])


class TransferTest(EntryTestCase):
    def test_initial_creation_is_unlimited(self):
        self.saved(self.alice, squad(), None)
        many = swap(swap(swap(swap(swap(squad(), 14, 15), 24, 26), 32, 33), 2, 3), 13, 16)
        body = self.saved(self.alice, many, 1)
        self.assertEqual(body["transfers"]["mode"], "initial")
        self.assertEqual((body["transfers"]["limit"], body["transfers"]["remaining"], body["transfers"]["baseline"]), (None, None, None))

    def test_exactly_three_transfers_then_a_fourth_is_refused(self):
        self.lock_first_matchday()
        t = self.saved(self.alice, three_transfers(), 1)["transfers"]
        self.assertEqual((t["mode"], t["used"], t["remaining"], t["limit"]), ("transfers", 3, 0, 3))
        self.assertEqual((t["players_in"], t["players_out"]), ([15, 26, 33], [14, 24, 32]))
        self.assertEqual((t["baseline"]["round_id"], t["baseline"]["round_index"]), (R1, 1))
        res = self.save(self.alice, swap(three_transfers(), 2, 3), 2)
        detail = res.json()["detail"]
        self.assertEqual((res.status_code, detail["code"], detail["transfers"]["used"]), (422, "transfer_limit_exceeded", 4))
        self.assertRegex(detail["message"], "[א-ת]")
        self.assertEqual(self.team_doc(self.alice)["version"], 2)

    def test_restoring_a_baseline_player_restores_the_allowance(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)
        body = self.saved(self.alice, swap(swap(three_transfers(), 15, 14), 2, 3), 2)
        self.assertEqual((body["transfers"]["used"], body["transfers"]["remaining"]), (3, 0))
        self.assertEqual(self.saved(self.alice, squad(), 3)["transfers"]["used"], 0)

    def test_captain_and_lineup_changes_are_free(self):
        self.lock_first_matchday()
        moved = squad(starters={"GK": [2], "DEF": [10, 11, 12, 14], "MID": [20, 21, 22, 23], "FWD": [30, 31]},
                      bench={"GK": 1, "DEF": 13, "MID": 24, "FWD": 32}, captain_id=21, vice_captain_id=10)
        self.assertEqual(self.saved(self.alice, moved, 1)["transfers"]["used"], 0)

    def test_repeated_saves_do_not_reset_the_count(self):
        self.lock_first_matchday()
        one = self.saved(self.alice, swap(squad(), 14, 15), 1)["transfers"]["used"]
        two = self.saved(self.alice, swap(swap(squad(), 14, 15), 24, 26), 2)["transfers"]["used"]
        three = self.saved(self.alice, three_transfers(), 3)["transfers"]["used"]
        self.assertEqual((one, two, three, self.load(self.alice)["transfers"]["used"]), (1, 2, 3, 3))
        self.assertEqual(self.save(self.alice, swap(three_transfers(), 2, 3), 4).status_code, 422)

    def test_next_window_counts_against_the_new_lock(self):
        self.lock_first_matchday()
        self.saved(self.alice, three_transfers(), 1)
        self.now = between(1)
        t = self.load(self.alice)["transfers"]
        self.assertEqual((t["used"], t["remaining"], t["baseline"]["round_id"], t["baseline"]["squad"]),
                         (0, 3, R2, three_transfers()))
        self.saved(self.alice, swap(swap(swap(three_transfers(), 2, 3), 13, 16), 23, 27), 2)  # three new vs matchday 2

    def test_client_transfer_fields_are_rejected(self):
        self.lock_first_matchday()
        res = self.alice.put("/api/me/team", json={"squad": three_transfers(), "expected_version": 1, "transfers_used": 0},
                             headers=SAME_ORIGIN)
        self.assertEqual(res.status_code, 422)

    def test_transfer_status_is_a_set_difference(self):
        base = LockedSquad(R1, 1, lock(0), squad(), 1, lock(0) - timedelta(days=1), R1)
        policy = TransferPolicy(3)
        self.assertEqual(transfer_status(swap(swap(squad(), 14, 15), 15, 14), base, policy).used, 0)
        self.assertEqual(transfer_status(squad(captain_id=31, vice_captain_id=21), base, policy).used, 0)
        self.assertEqual(transfer_status(None, None, policy).mode, "initial")


class MigrationTest(EntryTestCase):
    def legacy(self, client, saved_at, sq=None, version=5):
        """A team saved before per-round entries (and before database stamps) existed."""
        asyncio.run(TeamStore(self.db).ensure_indexes())
        self.db["fantasy_teams"].docs.append({
            "_id": len(self.db["fantasy_teams"].docs) + 100, "user_id": client.user.key, "season_id": SEASON_ID,
            "name": None, "squad": sq or squad(), "version": version, "created_at": db_time(saved_at - timedelta(minutes=2)),
            "updated_at": db_time(saved_at)})

    def plan(self):
        return entry_migration.plan(asyncio.run(TeamStore(self.db).season_team_docs(SEASON_ID)), self.matchdays(), self.now)

    def migrate(self):
        planned = self.plan()
        asyncio.run(entry_migration.apply(TeamStore(self.db), planned))
        return [item for _, item in planned]

    def test_dry_run_plans_exactly_the_next_matchday_and_writes_nothing(self):
        self.legacy(self.alice, lock(0) - timedelta(days=3))  # saved in matchday 1's window
        before = self.db.snapshot()
        [(_, item)] = self.plan()
        self.assertEqual((item.action, item.round_id, item.version, item.deadline), ("create", R1, 5, lock(0)))
        self.assertEqual(self.db.snapshot(), before)

    def test_migration_adds_only_the_entry_and_keeps_the_team_as_is(self):
        self.legacy(self.alice, between(1) - timedelta(hours=1))  # saved after matchdays 1-2 locked (like MD6)
        before = dict(self.team_doc(self.alice))
        [item] = self.migrate()
        self.assertEqual((item.action, item.round_id), ("created", R3))
        doc = self.team_doc(self.alice)
        self.assertEqual({k: v for k, v in doc.items() if k != "rounds"}, before)  # squad, version, timestamps intact
        entry = doc["rounds"][str(R3)]
        self.assertEqual((list(doc["rounds"]), entry["squad"], entry["version"], entry["source"]), ([str(R3)], squad(), 5, "migration"))
        self.assertEqual((entry["committed_at"], entry["deadline"]), (before["updated_at"], db_time(lock(2))))
        self.assertEqual([i.action for i in self.migrate()], ["exists"])  # idempotent
        # The migrated user then takes part in matchday 3 and no earlier one.
        self.now = between(2)
        self.assertEqual([s["round_id"] for s in self.locks(self.alice)], [R3])
        self.assertEqual(self.load(self.alice)["transfers"]["baseline"]["round_id"], R3)

    def test_a_matchday_that_already_locked_is_never_created(self):
        self.legacy(self.alice, lock(0) - timedelta(days=1))
        self.now = between(0)
        [item] = self.migrate()
        self.assertEqual((item.action, item.round_id), ("skip", R1))
        self.assertIn("historical", item.reason)
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def test_a_concurrent_save_wins_and_keeps_its_own_entry(self):
        self.legacy(self.alice, BEFORE - timedelta(days=1))
        planned = self.plan()
        self.saved(self.alice, squad(captain_id=31), 5)  # the user saves between the plan and the write
        asyncio.run(entry_migration.apply(TeamStore(self.db), planned))
        [(_, item)] = planned
        self.assertEqual(item.action, "changed")
        doc = self.team_doc(self.alice)
        self.assertEqual((doc["version"], doc["rounds"][str(R1)]["squad"]["captain_id"], doc["rounds"][str(R1)]["source"]),
                         (6, 31, "save"))

    def test_the_database_clock_guards_the_migration_write(self):
        self.legacy(self.alice, BEFORE - timedelta(days=1))
        planned = self.plan()
        self.db_now = lock(0) + timedelta(seconds=1)  # the deadline passed by the time the write arrives
        asyncio.run(entry_migration.apply(TeamStore(self.db), planned))
        self.assertEqual(planned[0][1].action, "changed")
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def test_invalid_squads_are_skipped(self):
        self.legacy(self.alice, BEFORE - timedelta(days=1), sq={"starters": {}, "bench": {}})
        [item] = self.migrate()
        self.assertEqual(item.action, "skip")
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def test_the_migration_write_requires_the_planned_squad(self):
        """Same version but a different stored squad (e.g. edited outside the API): nothing is written."""
        self.legacy(self.alice, BEFORE - timedelta(days=1))
        planned = self.plan()
        self.team_doc(self.alice)["squad"] = squad(captain_id=31)
        asyncio.run(entry_migration.apply(TeamStore(self.db), planned))
        self.assertEqual(planned[0][1].action, "changed")
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def test_a_placeholder_is_never_migrated(self):
        asyncio.run(TeamStore(self.db).ensure_indexes())
        self.db["fantasy_teams"].docs.append({"_id": 900, "user_id": self.alice.user.key, "season_id": SEASON_ID,
                                              "version": 0, "created_at": db_time(BEFORE), "updated_at": db_time(BEFORE)})
        self.assertEqual(self.migrate(), [])  # placeholders are not even read for planning
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(cli, "create_client", lambda _s: FakeClient(self.db)), \
                mock.patch.object(cli, "now_utc", lambda: self.now.astimezone(UTC)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(args))
        return code, out.getvalue()

    def test_cli_dry_run_then_migration(self):
        self.legacy(self.alice, BEFORE - timedelta(days=1))
        before = self.db.snapshot()
        code, out = self.run_cli("migrate-round-entries", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("dry run: nothing written", out)
        self.assertIn(f"round {R1} (matchday 1", out)
        self.assertIn(": create (", out)
        self.assertNotIn("alice", out)  # no email, name or user id: only a hashed team reference
        self.assertNotIn("user", out)
        self.assertEqual(self.db.snapshot(), before)
        code, out = self.run_cli("migrate-round-entries")
        self.assertEqual((code, self.team_doc(self.alice)["rounds"][str(R1)]["source"]), (0, "migration"), out)
        self.assertIn("created", out)

    def test_cli_refuses_an_unverifiable_schedule(self):
        self.legacy(self.alice, BEFORE - timedelta(days=1))
        season = self.db["seasons"].docs[0]
        season["current_round_id"], season["transfer_window_end"] = R1, (lock(0) - timedelta(minutes=30)).replace(tzinfo=None)
        code, out = self.run_cli("migrate-round-entries")
        self.assertEqual(code, 1)
        self.assertIn("cannot be verified", out)
        self.assertNotIn("rounds", self.team_doc(self.alice))

    def test_lock_squads_command_is_gone(self):
        with self.assertRaises(SystemExit):
            self.run_cli("lock-squads")


class ObservedMarkerTest(EntryTestCase):
    def markers(self):
        return sorted(d["round_id"] for d in self.db["observed_round_locks"].docs)

    def test_only_locked_matchdays_still_in_progress_are_recorded(self):
        self.now = between(2)  # matchdays 1-3 locked and complete: nothing to record
        self.assertEqual(self.client_get("/api/transfer-window").status_code, 200)
        self.assertEqual(self.markers(), [])
        self.now = lock(3) + timedelta(minutes=3)  # matchday 4 locked, in progress
        self.client_get("/api/transfer-window")
        self.client_get("/api/transfer-window")
        self.assertEqual(self.markers(), [R4])

    def client_get(self, path):
        return self.alice.get(path)

    def test_a_failed_marker_write_never_fails_a_read(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.db.fail_on["observed_round_locks.find_one_and_update"] = OperationFailure("write refused")
        for path in ("/api/transfer-window", "/api/me/team", "/api/me/locks"):
            self.assertEqual(self.alice.get(path).status_code, 200, path)
        self.assertEqual(self.load(self.alice)["window"]["reason"], "matchday_in_progress")
        self.assertEqual(self.markers(), [])
        self.db.fail_on.clear()
        self.load(self.alice)  # recorded on the next read
        self.assertEqual(self.markers(), [R1])

    def test_a_failed_marker_read_closes_editing_but_reads_succeed(self):
        self.saved(self.alice, squad(), None)
        self.db.fail_on["observed_round_locks.find"] = ConnectionFailure("down")
        body = self.load(self.alice)
        self.assertEqual((body["window"]["state"], body["window"]["editable"]), ("unavailable", False))
        self.assertEqual(body["team"]["squad"], squad())
        self.assertEqual(self.alice.get("/api/transfer-window").status_code, 200)

    def test_a_save_is_refused_when_markers_cannot_be_read(self):
        self.saved(self.alice, squad(), None)
        before = dict(self.team_doc(self.alice))
        self.db.fail_on["observed_round_locks.find"] = ConnectionFailure("down")
        self.assertEqual(self.save(self.alice, squad(captain_id=31), 1).status_code, 503)
        self.assertEqual(self.team_doc(self.alice), before)

    def test_missing_marker_indexes_fail_reads_open_and_saves_closed(self):
        self.db.fail_on["observed_round_locks.create_indexes"] = OperationFailure("no permission")
        self.assertEqual(self.alice.get("/api/transfer-window").status_code, 200)
        res = self.save(self.alice, squad(), None)
        self.assertEqual(res.status_code, 500)
        self.assertFalse(any(d.get("squad") for d in self.db["fantasy_teams"].docs))
        self.db.fail_on.clear()
        self.saved(self.alice, squad(), None)  # retried on the next save


class OwnershipTest(EntryTestCase):
    def test_locks_are_private_to_their_owner(self):
        self.saved(self.bob, squad(captain_id=31), None)
        self.lock_first_matchday()
        alice = self.locks(self.alice)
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
                self.db.fail_on["fantasy_teams.find_one"] = err
                for res in (self.alice.get("/api/me/team"), self.save(self.alice, three_transfers(), 1)):
                    self.assertEqual(res.status_code, status)
                    self.assertNotIn("internal detail", res.text)
                    self.assertNotIn("unreachable", res.text)
        self.db.fail_on.clear()
        self.assertEqual(self.team_doc(self.alice)["version"], 1)


if __name__ == "__main__":
    unittest.main()
