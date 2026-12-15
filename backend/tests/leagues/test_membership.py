import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest import mock
from uuid import uuid4

from bson import ObjectId
from pymongo.errors import ConnectionFailure, DuplicateKeyError, OperationFailure

from app.repositories.leagues import CODE_ALPHABET, LeagueError, LeagueStore
from tests.leagues.base import LeagueCase
from tests.teams.data import SEASON_ID
from tests.teams.test_teams_api import SAME_ORIGIN


class MembershipTest(LeagueCase):
    def setUp(self):
        super().setUp()
        for client in (self.alice, self.bob, self.carol):
            self.saved_team(client)

    def test_create_idempotency_multiple_leagues_and_private_dtos(self):
        before = {name: docs for name, docs in self.db.snapshot().items()
                  if name not in ("private_leagues", "league_memberships")}
        key = str(uuid4())
        league = self.created(key=key, name="  Friends   league  ", description="  Two   words ")
        retry = self.create(key=key, name="Friends league", description="Two words")
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json()["league"], league)
        self.assertEqual(self.create(key=key, name="Different league").status_code, 409)
        self.created()
        self.assertEqual(len(self.alice.get("/api/me/leagues").json()["leagues"]), 2)
        code = league["invite_code"]
        self.assertEqual(len(code), 12)
        self.assertTrue(set(code) <= set(CODE_ALPHABET))
        after = {name: docs for name, docs in self.db.snapshot().items()
                 if name not in ("private_leagues", "league_memberships")}
        self.assertEqual(before, after)
        self.assert_consistent()

    def test_join_normalizes_code_is_idempotent_and_does_not_expose_invite_or_accounts(self):
        league = self.created()
        code = league["invite_code"]
        response = self.join(self.bob, f" {code[:6].lower()}-{code[6:].lower()} ")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("invite_code", response.json()["league"])
        self.assertEqual(self.join(self.bob, code).status_code, 200)
        response = self.bob.get(f"/api/leagues/{league['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["members"]), 2)
        for forbidden in ("invite_code", "email", "google_sub", "owner_id", "user_id", "token", "squad"):
            self.assertNotIn(forbidden, response.text)
        self.assertNotIn("invite_code", self.bob.get("/api/me/leagues").text)
        self.assert_consistent()

    def test_leave_rejoin_remove_and_no_removed_access(self):
        league = self.created()
        lid, code = league["id"], league["invite_code"]
        self.assertEqual(self.join(self.bob, code).status_code, 200)
        member_id = str(self.member(self.bob, lid)["_id"])
        self.assertEqual(self.leave(self.bob, lid).status_code, 204)
        self.assertEqual(self.leave(self.bob, lid).status_code, 204)
        self.assertEqual(self.bob.get(f"/api/leagues/{lid}").status_code, 404)
        self.assertEqual(self.join(self.bob, code).status_code, 200)
        self.assertEqual(str(self.member(self.bob, lid)["_id"]), member_id)
        url = f"/api/leagues/{lid}/members/{member_id}"
        self.assertEqual(self.bob.delete(url, headers=SAME_ORIGIN).status_code, 403)
        self.assertEqual(self.alice.delete(url, headers=SAME_ORIGIN).status_code, 204)
        self.assertEqual(self.alice.delete(url, headers=SAME_ORIGIN).status_code, 204)
        self.assertEqual(self.join(self.bob, code).status_code, 403)
        self.assertEqual(self.bob.get(f"/api/leagues/{lid}").status_code, 404)
        self.assertEqual(self.bob.get("/api/me/leagues").json()["leagues"], [])
        self.assert_consistent()

    def test_admin_departure_closure_and_cross_league_removal(self):
        first = self.created()
        second = self.created()
        lid = first["id"]
        self.join(self.bob, first["invite_code"])
        self.assertEqual(self.leave(self.alice, lid).status_code, 409)
        owner = str(self.member(self.alice, lid)["_id"])
        self.assertEqual(self.alice.delete(f"/api/leagues/{lid}/members/{owner}", headers=SAME_ORIGIN).status_code, 409)
        foreign_member = str(self.member(self.alice, second["id"])["_id"])
        self.assertEqual(self.alice.delete(f"/api/leagues/{lid}/members/{foreign_member}",
                                          headers=SAME_ORIGIN).status_code, 404)
        self.leave(self.bob, lid)
        self.assertEqual(self.leave(self.alice, lid).status_code, 204)
        self.assertEqual(self.leave(self.alice, lid).status_code, 204)
        self.assertEqual(self.join(self.carol, first["invite_code"]).status_code, 404)
        self.assertEqual(self.alice.get(f"/api/leagues/{lid}").status_code, 404)
        self.assert_consistent()

    def test_auth_csrf_and_foreign_league_authorization(self):
        league = self.created()
        lid = league["id"]
        for url in ("/api/me/leagues", f"/api/leagues/{lid}"):
            self.assertEqual(self.guest.get(url).status_code, 401)
        self.assertEqual(self.carol.get(f"/api/leagues/{lid}").status_code, 404)
        self.assertEqual(self.alice.get("/api/leagues/invalid").status_code, 404)
        for headers in ({}, {"Origin": "https://foreign.example"}):
            self.assertEqual(self.alice.post("/api/leagues/join", json={"code": league["invite_code"]},
                                             headers=headers).status_code, 403)
            self.assertEqual(self.alice.delete(f"/api/leagues/{lid}/members/me", headers=headers).status_code, 403)
            self.assertEqual(self.alice.post("/api/leagues", json={"name": "Valid name"},
                                             headers={**headers, "Idempotency-Key": str(uuid4())}).status_code, 403)

    def test_input_validation_and_no_role_assignment(self):
        for body in ({"name": "ab"}, {"name": "!!!"}, {"name": "a\u202eb"}, {"name": "x" * 41},
                     {"name": "Valid name", "type": "public"}, {"name": "Valid name", "owner_id": str(ObjectId())},
                     {"name": "Valid name", "description": "x" * 201}):
            response = self.alice.post("/api/leagues", json=body,
                                       headers={**SAME_ORIGIN, "Idempotency-Key": str(uuid4())})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.alice.post("/api/leagues", json={"name": "Valid name"},
                                        headers=SAME_ORIGIN).status_code, 422)
        for code in ("", "A" * 200, "ZZZZ", "!!!!!!??????"):
            self.assertEqual(self.join(self.bob, code).status_code, 422)
        self.assertEqual(self.join(self.bob, "Z" * 12).status_code, 404)

    def test_saved_team_current_season_and_placeholder_required(self):
        self.db["fantasy_teams"].docs[:] = []
        self.assertEqual(self.create().json()["detail"]["code"], "team_required")
        self.db["fantasy_teams"].docs.append({"_id": ObjectId(), "user_id": self.alice.user.key,
                                             "season_id": SEASON_ID, "version": 0, "squad": None})
        self.assertEqual(self.create().status_code, 409)
        self.saved_team(self.alice, season_id=SEASON_ID - 1)
        self.assertEqual(self.create().status_code, 409)
        self.saved_team(self.alice)
        league = self.created()
        self.assertEqual(self.join(self.bob, league["invite_code"]).json()["detail"]["code"], "team_required")
        self.db["seasons"].docs[0]["is_current"] = False
        self.assertEqual(self.create().status_code, 503)
        self.db["seasons"].docs[0]["is_current"] = True
        self.db["private_leagues"].docs[0]["season_id"] -= 1
        self.saved_team(self.bob)
        self.assertEqual(self.join(self.bob, league["invite_code"]).status_code, 409)
        self.assertEqual(self.bob.get(f"/api/me/leagues?season_id={SEASON_ID - 1}").json()["leagues"], [])

    def test_read_only_auth_skips_session_touch_and_all_index_creation(self):
        league = self.created()
        self.now += timedelta(minutes=10)
        before = self.db.snapshot()
        self.db.reject_writes = True
        for url in ("/api/me/leagues", f"/api/leagues/{league['id']}"):
            response = self.alice.get(url)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertFalse(app_auth_indexes_ready())
        self.assertEqual(before, self.db.snapshot())

    def test_transaction_rolls_back_creation_join_removal_and_close(self):
        self.db.fail_on["league_memberships.insert_one"] = ConnectionFailure("isolated test failure")
        self.assertEqual(self.create().status_code, 503)
        self.assertEqual(self.db["private_leagues"].docs, [])
        self.assertEqual(self.db["league_memberships"].docs, [])
        self.db.fail_on.clear()
        league = self.created()
        self.db.commit_failure = ConnectionFailure("isolated commit failure")
        before = self.db.snapshot()
        self.assertEqual(self.join(self.bob, league["invite_code"]).status_code, 503)
        self.assertEqual(self.leave(self.alice, league["id"]).status_code, 503)
        self.assertEqual(before, self.db.snapshot())
        self.db.commit_failure = None
        self.join(self.bob, league["invite_code"])
        before = self.db.snapshot()
        self.db.fail_on["private_leagues.update_one"] = ConnectionFailure("isolated update failure")
        member_id = str(self.member(self.bob, league["id"])["_id"])
        response = self.alice.delete(f"/api/leagues/{league['id']}/members/{member_id}", headers=SAME_ORIGIN)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(before, self.db.snapshot())
        self.assert_consistent()

    def test_transient_transaction_retries_and_unsupported_server_fails_closed(self):
        def fail_once():
            raise OperationFailure("isolated transient failure", code=112,
                                   details={"errorLabels": ["TransientTransactionError"]})

        self.db.before["league_memberships.insert_one"] = fail_once
        self.created()
        self.assertEqual(self.db.transaction_attempts, 2)
        self.assertEqual(len(self.db["private_leagues"].docs), 1)
        options = self.db.transaction_options[0]
        self.assertEqual(options["read_concern"].document, {"level": "snapshot"})
        self.assertEqual(options["write_concern"].document, {"w": "majority"})
        self.db.unsupported_transactions = True
        self.assertEqual(self.create().json()["detail"]["code"], "transactions_unavailable")
        self.assert_consistent()

    def test_invite_collision_retries_without_partial_league(self):
        with mock.patch("app.repositories.leagues.new_code", side_effect=["A" * 12, "A" * 12, "B" * 12]):
            self.created()
            self.created()
        self.assertEqual(len(self.db["private_leagues"].docs), 2)
        self.assertEqual(len(self.db["league_memberships"].docs), 2)
        self.assert_consistent()

    def test_non_transient_duplicate_join_is_retried(self):
        league = self.created()

        def duplicate_once():
            raise DuplicateKeyError("isolated concurrent insert")

        self.db.before["league_memberships.insert_one"] = duplicate_once
        self.assertEqual(self.join(self.bob, league["invite_code"]).status_code, 200)
        self.assertEqual(len(self.db["league_memberships"].docs), 2)
        self.assert_consistent()

    def test_exhausted_code_collisions_fail_without_an_orphan(self):
        with mock.patch("app.repositories.leagues.new_code", return_value="A" * 12):
            self.created()
            self.assertEqual(self.create().status_code, 503)
        self.assertEqual(len(self.db["private_leagues"].docs), 1)
        self.assertEqual(len(self.db["league_memberships"].docs), 1)
        self.assert_consistent()

    def test_concurrent_retries_and_membership_consistency_in_transaction_double(self):
        store = LeagueStore(self.db)
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: asyncio.run(store.create(
                self.alice.user.key, SEASON_ID, "Same intent", None, key, self.now)), range(8)))
        self.assertEqual(sum(created for _, created in outcomes), 1)
        league = outcomes[0][0]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: asyncio.run(store.join(self.bob.user.key, SEASON_ID,
                                                           league["invite_code"], self.now)), range(8)))
        self.assertEqual(len(self.db["league_memberships"].docs), 2)
        self.assert_consistent()

    def test_join_racing_sole_admin_close_does_not_orphan_members(self):
        store = LeagueStore(self.db)
        for _ in range(4):
            league = self.created()

            def operation(join):
                try:
                    if join:
                        asyncio.run(store.join(self.bob.user.key, SEASON_ID, league["invite_code"], self.now))
                    else:
                        asyncio.run(store.leave(ObjectId(league["id"]), self.alice.user.key, self.now))
                except LeagueError as exc:
                    self.assertIn(exc.code, ("league_not_found", "admin_cannot_leave"))

            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(operation, (True, False)))
            self.assert_consistent()


def app_auth_indexes_ready():
    from app.main import app
    return app.state.auth_indexes_ready
