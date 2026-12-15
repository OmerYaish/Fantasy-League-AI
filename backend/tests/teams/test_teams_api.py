import asyncio
import logging
import unittest
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from pymongo.errors import ConnectionFailure, OperationFailure

from app.api.auth import get_now, get_settings
from app.auth.config import AuthConfig
from app.auth.oidc import GoogleIdentity
from app.auth.store import AuthStore
from app.core.config import Settings
from app.main import app
from app.repositories.teams import TeamStore, TeamVersionConflict
from app.services.player_eligibility import squad_player_ids
from tests.db.fake_mongo import FakeDatabase
from tests.teams.data import MD2, approve, fixture, scheduled_fixtures, seed, squad

APP = "http://localhost:3000"
IL = ZoneInfo("Asia/Jerusalem")
OPEN = datetime(2026, 3, 1, 12, 0, tzinfo=IL)  # before matchday 1 locks (10 March 19:15)
SAME_ORIGIN = {"Origin": APP}


def settings() -> Settings:
    return Settings(_env_file=None, mongodb_uri=None, google_client_id="client.apps.googleusercontent.com",
                    google_client_secret="client-secret-value", session_secret="s" * 48, app_base_url=APP)


class TeamsApiTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        seed(self.db)
        self.now = OPEN
        self.db.clock = lambda: self.now.astimezone(UTC).replace(tzinfo=None)  # the database clock ($$NOW) follows the test clock
        self.settings = settings()
        previous_db = getattr(app.state, "db", None)
        app.state.db = self.db
        app.state.auth_indexes_ready = False
        app.state.team_indexes_ready = False
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_now] = lambda: self.now
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(setattr, app.state, "db", previous_db)
        self.config = AuthConfig.from_settings(self.settings)
        self.alice = self.sign_in("sub-alice", "alice@example.com")
        self.bob = self.sign_in("sub-bob", "bob@example.com")
        self.guest = TestClient(app)

    def sign_in(self, sub: str, email: str) -> TestClient:
        store = AuthStore(self.db, self.config.session_secret)
        now = self.now.astimezone(UTC)

        async def go():
            await store.ensure_indexes()
            user = await store.upsert_google_user(GoogleIdentity(sub, email, True, sub, None), now)
            return user, await store.create_session(user.key, now, self.config.session_ttl)

        user, token = asyncio.run(go())
        client = TestClient(app)
        client.cookies.set("fl_session", token)
        client.user = user
        return client

    def put(self, client, body, headers=SAME_ORIGIN):
        if body.get("expected_version") is None:
            body = {"name": "קבוצת בדיקה", **body}
        return client.put("/api/me/team", json=body, headers=headers)

    def teams(self):
        return self.db["fantasy_teams"].docs

    def create(self, client=None, **patch):
        res = self.put(client or self.alice, {"squad": squad(**patch), "expected_version": None, "name": "  הקבוצה של אליס "})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    # --- reading and creating ------------------------------------------------------------------------
    def test_no_team_yet(self):
        res = self.alice.get("/api/me/team")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIsNone(body["team"])
        self.assertEqual((body["season_id"], body["window"]["state"]), (77, "open"))
        self.assertEqual(res.headers["cache-control"], "no-store")

    def test_create_then_load_after_reauthentication_and_on_another_device(self):
        created = self.create()["team"]
        self.assertEqual((created["version"], created["formation"], created["name"]), (1, "4-4-2", "הקבוצה של אליס"))
        self.assertEqual(created["squad"], squad())
        [doc] = self.teams()
        self.assertEqual(doc["user_id"], self.alice.user.key)  # the stable user id, never the email
        self.assertEqual(set(doc), {"_id", "user_id", "season_id", "name", "squad", "version", "created_at", "updated_at", "committed_at", "rounds"})
        self.assertNotIn("alice@example.com", str(doc))
        self.assertNotIn("price", str(doc["squad"]))
        self.assertEqual(set(self.db["fantasy_teams"].indexes), {"user_season_unique"})

        other_device = self.sign_in("sub-alice", "alice@example.com")  # a new session for the same Google account
        loaded = other_device.get("/api/me/team").json()["team"]
        self.assertEqual((loaded["squad"], loaded["version"]), (squad(), 1))

    def test_update_with_the_current_version(self):
        self.create()
        res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1})
        self.assertEqual(res.status_code, 200, res.text)
        team = res.json()["team"]
        self.assertEqual((team["version"], team["squad"]["captain_id"], team["name"]), (2, 31, "הקבוצה של אליס"))
        self.assertEqual(len(self.teams()), 1)

    # --- concurrency ----------------------------------------------------------------------------------
    def test_stale_write_is_rejected_with_the_current_team(self):
        self.create()
        self.assertEqual(self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1}).status_code, 200)
        stale = self.put(self.alice, {"squad": squad(vice_captain_id=21), "expected_version": 1})  # the other tab
        self.assertEqual(stale.status_code, 409)
        detail = stale.json()["detail"]
        self.assertEqual((detail["code"], detail["current"]["version"]), ("version_conflict", 2))
        self.assertEqual(detail["current"]["squad"]["captain_id"], 31)
        self.assertEqual(self.teams()[0]["squad"]["vice_captain_id"], 20)  # nothing overwritten

    def test_second_create_is_a_conflict_not_a_duplicate(self):
        self.create()
        res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": None})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(len(self.teams()), 1)
        self.assertEqual(self.teams()[0]["squad"]["captain_id"], 30)

    def test_update_without_a_team_is_a_conflict(self):
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": 3}).json()["detail"]["code"], "version_conflict")
        self.assertEqual(self.teams(), [])

    def test_concurrent_writes_cannot_both_succeed(self):
        store, user = TeamStore(self.db), self.alice.user.key
        now = OPEN.astimezone(UTC)
        guard = {"deadline": datetime(2026, 3, 10, 19, 15, tzinfo=IL), "round_id": 701}  # matchday 1's window

        async def race():
            await store.ensure_indexes()
            first = await asyncio.gather(store.create(user, 77, squad(), None, now, **guard),
                                         store.create(user, 77, squad(captain_id=31), None, now, **guard), return_exceptions=True)
            second = await asyncio.gather(store.update(user, 77, 1, squad(captain_id=21), None, now, **guard),
                                          store.update(user, 77, 1, squad(captain_id=22), None, now, **guard), return_exceptions=True)
            return first, second

        first, second = asyncio.run(race())
        for results in (first, second):
            self.assertEqual(sum(isinstance(r, TeamVersionConflict) for r in results), 1, results)
        [doc] = self.teams()
        self.assertEqual((doc["version"], doc["squad"]["captain_id"]), (2, 21))

    # --- ownership ------------------------------------------------------------------------------------
    def test_users_are_isolated(self):
        self.create()
        self.assertIsNone(self.bob.get("/api/me/team").json()["team"])
        stolen = self.put(self.bob, {"squad": squad(captain_id=31), "expected_version": 1})  # Alice's version number
        self.assertEqual(stolen.status_code, 409)
        self.assertIsNone(stolen.json()["detail"]["current"])
        bobs = self.create(self.bob, captain_id=31)["team"]
        self.assertEqual(bobs["version"], 1)
        mine = {d["user_id"]: d["squad"]["captain_id"] for d in self.teams()}
        self.assertEqual(mine, {self.alice.user.key: 30, self.bob.user.key: 31})

    def test_forged_owner_is_refused_or_ignored(self):
        self.create()
        alice_id = self.alice.user.id
        forged = self.put(self.bob, {"squad": squad(captain_id=31), "expected_version": 1, "user_id": alice_id})
        self.assertEqual(forged.status_code, 422)
        res = self.bob.put(f"/api/me/team?user_id={alice_id}", json={"squad": squad(captain_id=31), "expected_version": None, "name": "הקבוצה של בוב"},
                           headers=SAME_ORIGIN)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.bob.get(f"/api/me/team?user_id={alice_id}").json()["team"]["squad"]["captain_id"], 31)
        alice_doc = next(d for d in self.teams() if d["user_id"] == self.alice.user.key)
        self.assertEqual((alice_doc["version"], alice_doc["squad"]["captain_id"]), (1, 30))

    # --- authentication and CSRF ----------------------------------------------------------------------
    def test_guests_cannot_read_or_write(self):
        self.assertEqual(self.guest.get("/api/me/team").status_code, 401)
        self.assertEqual(self.put(self.guest, {"squad": squad(), "expected_version": None}).status_code, 401)
        self.assertEqual(self.teams(), [])

    def test_expired_and_revoked_sessions_are_rejected(self):
        self.create()
        # In UTC: 30 days of wall-clock Israel time would cross the March DST change and fall an hour short.
        self.now = OPEN.astimezone(UTC) + self.config.session_ttl + timedelta(seconds=1)
        self.assertEqual(self.alice.get("/api/me/team").status_code, 401)
        self.assertEqual(self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1}).status_code, 401)
        self.now = OPEN
        self.assertEqual(self.alice.post("/api/auth/logout", headers=SAME_ORIGIN).status_code, 204)
        self.alice.cookies.clear()
        self.assertEqual(self.alice.get("/api/me/team").status_code, 401)
        self.assertEqual(self.teams()[0]["version"], 1)

    def test_writes_require_the_app_origin(self):
        for headers in ({}, {"Origin": "https://evil.example.com"}, {"Referer": "https://evil.example.com/x"}):
            with self.subTest(headers=headers):
                res = self.put(self.alice, {"squad": squad(), "expected_version": None}, headers=headers)
                self.assertEqual(res.status_code, 403)
        self.assertEqual(self.teams(), [])

    # --- validation -----------------------------------------------------------------------------------
    def test_invalid_squads_are_rejected_with_hebrew_reasons(self):
        cases = {
            "duplicate": (squad(bench={"GK": 2, "DEF": 14, "MID": 20, "FWD": 32}), "duplicate_player"),
            "captain on the bench": (squad(captain_id=32), "captain_invalid"),
            "unknown id": (squad(starters={"GK": [1], "DEF": [10, 11, 12, 13], "MID": [20, 21, 22, 23], "FWD": [30, 999]}), "unknown_player"),
            "club limit": (squad(starters={"GK": [1], "DEF": [10, 11, 12, 13], "MID": [20, 21, 22, 40], "FWD": [30, 31]}), "club_limit"),
            "forged position": (squad(starters={"GK": [1], "DEF": [10, 11, 12, 13], "MID": [20, 21, 22, 31], "FWD": [30, 23]}), "wrong_position"),
        }
        for name, (body, code) in cases.items():
            with self.subTest(name):
                res = self.put(self.alice, {"squad": body, "expected_version": None})
                self.assertEqual(res.status_code, 422)
                detail = res.json()["detail"]
                self.assertEqual(detail["code"], "invalid_squad")
                self.assertIn(code, [i["code"] for i in detail["issues"]])
                self.assertRegex(detail["message"], "[א-ת]")
        self.assertEqual(self.teams(), [])

    def test_client_prices_and_metadata_are_never_accepted(self):
        forged = squad()
        forged["starters"]["GK"] = [{"id": 1, "price": 1, "position": "GK"}]
        for body in ({"squad": forged, "expected_version": None},
                     {"squad": {**squad(), "budget": 10**12}, "expected_version": None},
                     {"squad": squad(), "expected_version": None, "prices": {"30": 1}}):
            self.assertEqual(self.put(self.alice, body).status_code, 422)
        self.assertEqual(self.teams(), [])

    def test_budget_uses_server_prices(self):
        self.db["players"].docs[[d["id"] for d in self.db["players"].docs].index(30)]["price"] = 60_000_000.0
        res = self.put(self.alice, {"squad": squad(), "expected_version": None})
        self.assertEqual([i["code"] for i in res.json()["detail"]["issues"]], ["over_budget"])

    def test_team_name_limits(self):
        res = self.put(self.alice, {"squad": squad(), "expected_version": None, "name": "x" * 41})
        self.assertEqual(res.status_code, 422)
        res = self.put(self.alice, {"squad": squad(), "expected_version": None, "name": "   "})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(self.teams(), [])

    def test_saved_squad_loads_even_after_player_data_changed(self):
        self.create()
        players = self.db["players"].docs
        players[[d["id"] for d in players].index(31)]["in_pool"] = False  # left the pool
        players[[d["id"] for d in players].index(30)]["price"] = 60_000_000.0  # price rise
        team = self.alice.get("/api/me/team").json()["team"]
        self.assertEqual((team["squad"], team["unavailable_player_ids"]), (squad(), [31]))
        res = self.put(self.alice, {"squad": squad(), "expected_version": 1})  # a new edit is validated fully
        self.assertEqual(sorted(i["code"] for i in res.json()["detail"]["issues"]), ["over_budget", "unknown_player"])

    # --- registration eligibility --------------------------------------------------------------------
    def set_selection(self, unselectable, **changes):
        """The Sport5 selection snapshot with `unselectable` hidden (NotInRoster); UEFA evidence says nothing here."""
        doc = self.db["sport5_selection"].docs[0]
        pool = sorted(set(doc["selectable_ids"]) | set(doc["not_in_roster_ids"]))
        doc.update(selectable_ids=[p for p in pool if p not in unselectable],
                   not_in_roster_ids=[p for p in pool if p in unselectable], **changes)
        approve(self.db)

    def test_players_sport5_does_not_offer_cannot_be_added(self):
        self.set_selection({31})
        res = self.put(self.alice, {"squad": squad(), "expected_version": None})
        self.assertEqual(res.status_code, 422)
        self.assertEqual((res.json()["detail"]["code"], res.json()["detail"]["player_ids"]), ("player_unavailable", [31]))
        self.assertEqual(self.teams(), [])

    def test_uefa_registration_never_blocks_a_sport5_selectable_player(self):
        ids = squad_player_ids(squad())
        self.db["player_eligibility"].docs[:] = [
            {"_id": pid, "season_id": 77, "player_id": pid, "status": "not_verified", "selectable": False} for pid in ids]
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": None}).status_code, 200)

    def test_saved_squad_keeps_a_player_who_became_unselectable(self):
        self.create()
        self.set_selection({31})
        body = self.alice.get("/api/me/team").json()
        team = body["team"]
        self.assertEqual((team["squad"], team["unavailable_player_ids"], team["unselectable_player_ids"]), (squad(), [], [31]))
        self.assertTrue(body["selection"]["available"])
        res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1})  # kept players may stay
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["team"]["unselectable_player_ids"], [31])
        self.assertIn(31, squad_player_ids(self.teams()[0]["squad"]))
        self.assertEqual(self.teams()[0]["squad"], squad(captain_id=31))  # stored exactly as sent

    def test_an_old_snapshot_of_an_earlier_round_stays_valid(self):
        # Approved long ago, for another round: age and round are informational only.
        self.set_selection(set(), round_id=1, captured_at=datetime(2020, 1, 1))
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": None}).status_code, 200)
        body = self.alice.get("/api/me/team").json()
        self.assertEqual((body["selection"]["available"], body["selection"]["error"]), (True, None))

    def test_missing_or_corrupt_selection_blocks_additions_only(self):
        self.create()
        swapped = squad()
        swapped["bench"]["MID"] = 25  # a new player
        doc = self.db["sport5_selection"].docs[0]
        doc["selectable_ids"] = doc["selectable_ids"] + [9999]  # tampered: checksum no longer matches
        res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1})  # no player added: allowed
        self.assertEqual(res.status_code, 200, res.text)
        res = self.put(self.alice, {"squad": swapped, "expected_version": 2})
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (503, "selection_unavailable"))
        self.assertIn("checksum", res.json()["detail"]["selection"]["error"])
        body = self.alice.get("/api/me/team").json()  # nothing is reported as unselectable on a broken selection
        self.assertEqual((body["selection"]["available"], body["team"]["unselectable_player_ids"]), (False, []))
        self.db["sport5_selection"].docs[:] = []  # no snapshot at all: fail closed
        res = self.put(self.alice, {"squad": swapped, "expected_version": 2})
        self.assertEqual((res.status_code, res.json()["detail"]["selection"]["error"]), (503, "missing"))
        self.assertEqual(self.teams()[0]["version"], 2)

    # --- lock enforcement -----------------------------------------------------------------------------
    def test_locked_squads_stay_readable_but_cannot_be_saved(self):
        self.create()
        self.now = datetime(2026, 3, 10, 19, 15, tzinfo=IL)  # matchday 1 lock
        res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1})
        self.assertEqual(res.status_code, 423)
        detail = res.json()["detail"]
        self.assertEqual((detail["code"], detail["window"]["reason"]), ("squad_locked", "matchday_in_progress"))
        self.assertRegex(detail["message"], "[א-ת]")
        body = self.alice.get("/api/me/team").json()
        self.assertEqual((body["team"]["version"], body["window"]["editable"]), (1, False))
        self.assertEqual(self.teams()[0]["squad"]["captain_id"], 30)

    def test_first_save_after_the_lock_is_refused(self):
        self.now = datetime(2026, 3, 11, 12, 0, tzinfo=IL)
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": None}).status_code, 423)
        self.assertEqual(self.teams(), [])

    def test_saving_reopens_at_08_00_after_the_matchday(self):
        seed(self.db, fixtures=scheduled_fixtures(md1_finished=True))  # last match ends 11 March 23:55
        self.now = datetime(2026, 3, 12, 7, 59, tzinfo=IL)
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": None}).status_code, 423)
        self.now = datetime(2026, 3, 12, 8, 0, tzinfo=IL)
        self.assertEqual(self.put(self.alice, {"squad": squad(), "expected_version": None}).status_code, 200)

    def test_unverifiable_schedule_fails_closed(self):
        seed(self.db, fixtures=scheduled_fixtures()[:-1] + [fixture(7201, MD2, None)])
        res = self.put(self.alice, {"squad": squad(), "expected_version": None})
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))
        self.assertEqual(self.teams(), [])

    def test_public_transfer_window(self):
        body = self.guest.get("/api/transfer-window").json()
        self.assertEqual((body["window"]["state"], body["window"]["closes_at"]), ("open", "2026-03-10T19:15:00+02:00"))
        self.now = datetime(2026, 3, 10, 19, 15, tzinfo=IL)
        self.assertFalse(self.guest.get("/api/transfer-window").json()["window"]["editable"])

    # --- server errors and privacy --------------------------------------------------------------------
    def test_database_errors_are_safe(self):
        self.create()
        for error, status in ((OperationFailure("boom: internal detail"), 500), (ConnectionFailure("db host unreachable"), 503)):
            with self.subTest(error=type(error).__name__):
                self.db.fail_on["fantasy_teams.find_one_and_update"] = error
                res = self.put(self.alice, {"squad": squad(captain_id=31), "expected_version": 1})
                self.assertEqual(res.status_code, status)
                self.assertNotIn("internal detail", res.text)
                self.assertNotIn("unreachable", res.text)
        self.db.fail_on.clear()
        self.assertEqual(self.teams()[0]["version"], 1)

    def test_no_personal_data_or_session_in_logs(self):
        records: list[logging.LogRecord] = []
        handler = logging.Handler()
        handler.emit = records.append
        root = logging.getLogger()
        root.addHandler(handler)
        previous = root.level
        root.setLevel(logging.DEBUG)
        try:
            self.create()
            self.put(self.alice, {"squad": squad(captain_id=32), "expected_version": 1})
            self.alice.get("/api/me/team")
        finally:
            root.removeHandler(handler)
            root.setLevel(previous)
        text = " ".join(r.getMessage() for r in records)
        for secret in ("alice@example.com", "sub-alice", self.alice.cookies.get("fl_session")):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
