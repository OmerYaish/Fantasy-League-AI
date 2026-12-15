import asyncio
import unittest
from datetime import UTC, timedelta
from uuid import uuid4

from bson import ObjectId
from fastapi.testclient import TestClient

from app.api.auth import get_now, get_settings
from app.auth.store import AuthStore, User
from app.main import app
from tests.leagues.db import LeagueDatabase
from tests.teams.data import LEAGUE, SEASON_ID, league_fixtures, league_rounds, seed, squad
from tests.teams.test_round_entries import BEFORE, lock
from tests.teams.test_teams_api import SAME_ORIGIN, settings


class LeagueCase(unittest.TestCase):
    def setUp(self):
        self.db = LeagueDatabase()
        seed(self.db, fixtures=league_fixtures(), season_rounds=league_rounds())
        self.now = BEFORE.astimezone(UTC)
        previous_db = getattr(app.state, "db", None)
        previous_indexes = getattr(app.state, "auth_indexes_ready", False)
        app.state.db = self.db
        app.state.auth_indexes_ready = False
        self.addCleanup(setattr, app.state, "db", previous_db)
        self.addCleanup(setattr, app.state, "auth_indexes_ready", previous_indexes)
        self.addCleanup(app.dependency_overrides.clear)
        self.settings = settings()
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_now] = lambda: self.now
        self.alice, self.bob, self.carol = [self.sign_in(name) for name in ("alice", "bob", "carol")]
        self.guest = TestClient(app)
        self.addCleanup(self.guest.close)

    def sign_in(self, name):
        user = {"_id": ObjectId(), "google_sub": f"sub-{name}", "email": f"{name}@example.com",
                "display_name": f"Manager {name}", "avatar_url": None}
        self.db["users"].docs.append(user)
        store = AuthStore(self.db, self.settings.session_secret.get_secret_value().encode())
        token = asyncio.run(store.create_session(user["_id"], self.now, timedelta(days=400)))
        client = TestClient(app)
        client.user = User.from_doc(user)
        client.cookies.set("fl_session", token)
        self.addCleanup(client.close)
        return client

    def saved_team(self, client, *, season_id=SEASON_ID, first_round=LEAGUE[0]):
        index = LEAGUE.index(first_round)
        committed = (lock(index) - timedelta(days=2)).astimezone(UTC).replace(tzinfo=None)
        team = {"_id": ObjectId(), "user_id": client.user.key, "season_id": season_id,
                "name": f"Team {client.user.display_name}", "squad": squad(), "version": 1,
                "created_at": committed, "updated_at": committed, "committed_at": committed,
                "rounds": {str(first_round): {"squad": squad(), "version": 1, "committed_at": committed,
                                              "deadline": lock(index).astimezone(UTC).replace(tzinfo=None),
                                              "source": "save"}}}
        self.db["fantasy_teams"].docs.append(team)
        return team

    def create(self, client=None, *, key=None, name="Friends league", **extra):
        return (client or self.alice).post("/api/leagues", json={"name": name, **extra},
                                           headers={**SAME_ORIGIN, "Idempotency-Key": key or str(uuid4())})

    def created(self, client=None, **kwargs):
        response = self.create(client, **kwargs)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["league"]

    def join(self, client, code):
        return client.post("/api/leagues/join", json={"code": code}, headers=SAME_ORIGIN)

    def leave(self, client, league_id):
        return client.delete(f"/api/leagues/{league_id}/members/me", headers=SAME_ORIGIN)

    def member(self, client, league_id):
        return next(m for m in self.db["league_memberships"].docs
                    if m["user_id"] == client.user.key and str(m["league_id"]) == league_id)

    def assert_consistent(self):
        for league in self.db["private_leagues"].docs:
            active = [m for m in self.db["league_memberships"].docs
                      if m["league_id"] == league["_id"] and m["state"] == "active"]
            self.assertEqual(league["member_count"], len(active))
            self.assertEqual(len({m["user_id"] for m in active}), len(active))
            if league["status"] == "active":
                self.assertIn(league["owner_id"], [m["user_id"] for m in active])
            else:
                self.assertEqual(active, [])
