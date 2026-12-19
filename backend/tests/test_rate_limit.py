"""Shared rate limits (app/api/rate_limit.py), deployment defaults and API response headers."""
import asyncio
import json
import unittest
from pathlib import Path
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError

from app.api import rate_limit
from app.api.rate_limit import AUTH_START, LEAGUE_JOIN, RECOMMENDATIONS, Limit, RateLimited, RateLimiter, client_ip, enforce
from app.core.config import Settings
from app.main import SECURITY_HEADERS, app as main_app

SECRET = "s" * 40


class CounterCollection:
    """Just enough of a MongoDB collection for the limiter: atomic $inc upserts keyed by _id."""

    def __init__(self, fail: bool = False, race: int = 0):
        self.docs: dict[str, dict[str, Any]] = {}
        self.indexes: list[Any] = []
        self.fail = fail
        self.race = race  # how many upserts lose a race to a concurrent insert first

    async def create_indexes(self, models):
        if self.fail:
            raise ServerSelectionTimeoutError("down")
        self.indexes.extend(models)

    async def find_one_and_update(self, query, update, upsert=False, return_document=None):
        if self.fail:
            raise ServerSelectionTimeoutError("down")
        key = query["_id"]
        if key not in self.docs:
            if self.race:
                self.race -= 1
                self.docs[key] = {"_id": key, "count": 0, **update["$setOnInsert"]}
                raise DuplicateKeyError("E11000")
            self.docs[key] = {"_id": key, "count": 0, **update["$setOnInsert"]}
        self.docs[key]["count"] += update["$inc"]["count"]
        return dict(self.docs[key])


class AcceptingCollection:
    """Any other collection, for routes whose own storage is irrelevant to the limit (sign-in attempts)."""

    async def create_indexes(self, models):
        return []

    async def insert_one(self, doc):
        return None


class UnreachableCollection:
    def __getattr__(self, name):
        async def fail(*args, **kwargs):
            raise ServerSelectionTimeoutError("unreachable in this fixture")
        return fail


class Database:
    def __init__(self, collection: CounterCollection, others: bool = False):
        self.collection = collection
        self.others = others

    def __getitem__(self, name):
        if name == rate_limit.COLLECTION:
            return self.collection
        if self.others:
            return AcceptingCollection()
        return UnreachableCollection()

    def __getattr__(self, name):
        return self[name]


def vercel(**overrides) -> Settings:
    return Settings(_env_file=None, vercel="1", session_secret=SECRET, **overrides)


class LimiterTests(unittest.TestCase):
    def setUp(self):
        rate_limit._indexes_ready = False

    def test_window_allowance_then_retry_after(self):
        collection = CounterCollection()
        limiter = RateLimiter(Database(collection), vercel())
        limit = Limit("t", 3, timedelta(minutes=10))
        now = datetime(2026, 12, 19, 12, 3, 20, tzinfo=UTC)
        for _ in range(3):
            asyncio.run(limiter.hit(limit, "ip:1", now))
        with self.assertRaises(RateLimited) as caught:
            asyncio.run(limiter.hit(limit, "ip:1", now))
        self.assertEqual(caught.exception.retry_after, 6 * 60 + 40)  # until 12:10:00
        asyncio.run(limiter.hit(limit, "ip:2", now))  # other callers are counted separately
        asyncio.run(limiter.hit(limit, "ip:1", now + timedelta(minutes=7)))  # a new window starts afresh

    def test_documents_expire_and_never_store_the_caller_in_the_clear(self):
        collection = CounterCollection()
        limiter = RateLimiter(Database(collection), vercel())
        now = datetime(2026, 12, 19, 12, 3, 20, tzinfo=UTC)
        asyncio.run(limiter.hit(Limit("t", 3, timedelta(minutes=10)), "ip:203.0.113.9", now))
        (doc,) = collection.docs.values()
        self.assertNotIn("203.0.113.9", repr(doc))
        self.assertEqual(doc["expires_at"], datetime(2026, 12, 19, 12, 10, tzinfo=UTC))
        asyncio.run(limiter.ensure_indexes())
        self.assertEqual(collection.indexes[0].document["expireAfterSeconds"], 0)

    def test_concurrent_first_requests_of_a_window_are_both_counted(self):
        collection = CounterCollection(race=1)
        limiter = RateLimiter(Database(collection), vercel())
        asyncio.run(limiter.hit(Limit("t", 3, timedelta(minutes=1)), "ip:1", datetime.now(UTC)))
        self.assertEqual(next(iter(collection.docs.values()))["count"], 1)

    def test_limits_shipped_for_the_abuse_prone_endpoints(self):
        self.assertEqual((AUTH_START.requests, AUTH_START.window), (20, timedelta(minutes=10)))
        self.assertEqual((RECOMMENDATIONS.requests, RECOMMENDATIONS.window), (30, timedelta(minutes=1)))
        self.assertEqual((LEAGUE_JOIN.requests, LEAGUE_JOIN.window), (10, timedelta(minutes=10)))


def probe_app(collection: CounterCollection, settings: Settings) -> TestClient:
    app = FastAPI()
    app.state.db = Database(collection)

    @app.get("/probe")
    async def probe(request: Request):
        await enforce(request, Limit("probe", 2, timedelta(minutes=1)), settings)
        return {"ok": True}

    return TestClient(app)


class EnforceTests(unittest.TestCase):
    def setUp(self):
        rate_limit._indexes_ready = False

    def test_third_request_is_refused_with_a_hebrew_message_and_retry_after(self):
        client = probe_app(CounterCollection(), vercel())
        self.assertEqual([client.get("/probe").status_code for _ in range(2)], [200, 200])
        refused = client.get("/probe")
        self.assertEqual(refused.status_code, 429)
        self.assertEqual(refused.json()["detail"]["code"], "rate_limited")
        self.assertIn("נסו שוב", refused.json()["detail"]["message"])
        self.assertGreater(int(refused.headers["retry-after"]), 0)

    def test_disabled_locally_and_when_explicitly_off(self):
        for settings in (Settings(_env_file=None), vercel(rate_limits_enabled=False)):
            collection = CounterCollection()
            client = probe_app(collection, settings)
            self.assertEqual({client.get("/probe").status_code for _ in range(5)}, {200})
            self.assertEqual(collection.docs, {})

    def test_database_failure_fails_open(self):
        client = probe_app(CounterCollection(fail=True), vercel())
        with self.assertLogs("app.api.rate_limit", "WARNING"):
            self.assertEqual({client.get("/probe").status_code for _ in range(4)}, {200})

    def test_forwarded_addresses_are_trusted_only_on_vercel(self):
        scope = {"type": "http", "headers": [(b"x-forwarded-for", b"198.51.100.7, 10.0.0.1")], "client": ("10.0.0.1", 1)}
        request = Request(scope)
        self.assertEqual(client_ip(request, vercel()), "198.51.100.7")
        self.assertEqual(client_ip(request, Settings(_env_file=None)), "10.0.0.1")
        real = Request({**scope, "headers": [(b"x-real-ip", b"203.0.113.5")] + scope["headers"]})
        self.assertEqual(client_ip(real, vercel()), "203.0.113.5")


class RouteTests(unittest.TestCase):
    """The limits are wired into the real routes, ahead of any other work."""

    def setUp(self):
        rate_limit._indexes_ready = False
        self.collection = CounterCollection()
        self.previous = getattr(main_app.state, "db", None)
        main_app.state.db = Database(self.collection)
        main_app.dependency_overrides[rate_limit.limit_settings] = lambda: vercel()
        self.client = TestClient(main_app)

    def tearDown(self):
        main_app.dependency_overrides.clear()
        main_app.state.db = self.previous

    def test_recommendations_are_limited_per_address(self):
        base = json.loads((Path(__file__).resolve().parents[2] / "shared" / "squad-validation-cases.json")
                          .read_text(encoding="utf-8"))["base"]
        body = {"squad": {k: base[k] for k in ("starters", "bench", "captain_id", "vice_captain_id")},
                "slot": {"kind": "starter", "position": "MID"}}
        statuses = [self.client.post("/api/recommendations", json=body).status_code for _ in range(31)]
        self.assertNotIn(429, statuses[:30])
        self.assertEqual(statuses[30], 429)

    def test_sign_in_start_is_limited_per_address_and_explains_why(self):
        from app.api import auth as auth_api
        main_app.state.db = Database(self.collection, others=True)
        main_app.dependency_overrides[auth_api.get_settings] = lambda: vercel(
            app_base_url="http://localhost:3000", google_client_id="1-x.apps.googleusercontent.com",
            google_client_secret="c" * 24)
        last = None
        for _ in range(21):
            last = self.client.get("/api/auth/google/start", follow_redirects=False)
        self.assertEqual(last.status_code, 303)
        self.assertEqual(last.headers["location"], "http://localhost:3000/login?error=rate_limited")


class DeploymentDefaultTests(unittest.TestCase):
    def test_vercel_defaults_are_safe_and_local_defaults_unchanged(self):
        local, hosted = Settings(_env_file=None), vercel()
        self.assertEqual((local.on_vercel, local.portraits_enabled, local.warm_up_recommendations), (False, True, True))
        self.assertEqual((hosted.on_vercel, hosted.portraits_enabled, hosted.warm_up_recommendations), (True, True, False))  # UEFA portraits on, as locally
        self.assertFalse(vercel(uefa_portraits_enabled=False).portraits_enabled)  # an explicit value always wins

    def test_api_responses_carry_security_and_noindex_headers(self):
        response = TestClient(main_app).get("/api/health")
        for name, value in SECURITY_HEADERS.items():
            self.assertEqual(response.headers[name], value)
        self.assertEqual(response.headers["x-robots-tag"], "noindex, nofollow")


if __name__ == "__main__":
    unittest.main()
