import asyncio
import time
import unittest
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError

from app.api.auth import CurrentUser, SameOrigin, get_now, get_oidc, get_settings, router as auth_router
from app.auth.config import AuthConfig, AuthNotConfiguredError
from app.auth.oidc import GoogleIdentity
from app.auth.store import AuthStore
from app.core.config import Settings
from app.main import app
from tests.auth.google_fake import CLIENT_ID, CLIENT_SECRET, SUB, FakeGoogle, claims, make_key, sign
from tests.db.fake_mongo import FakeDatabase

APP = "http://localhost:3000"
SECRET = "s" * 48


def test_settings(**overrides) -> Settings:
    values = dict(_env_file=None, mongodb_uri=None, google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET,
                  session_secret=SECRET, app_base_url=APP)
    values.update(overrides)
    return Settings(**values)


class Clock:
    def __init__(self):
        self.now = datetime.now(UTC).replace(microsecond=0)

    def advance(self, **delta):
        self.now += timedelta(**delta)


class AuthFlowTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.google = FakeGoogle()
        self.clock = Clock()
        self.settings = test_settings()
        oidc = self.google.oidc()
        previous_db = getattr(app.state, "db", None)
        app.state.db = self.db
        app.state.auth_indexes_ready = False
        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_oidc] = lambda: oidc
        app.dependency_overrides[get_now] = lambda: self.clock.now
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(setattr, app.state, "db", previous_db)
        self.client = TestClient(app)

    # --- helpers --------------------------------------------------------------------------------------
    def start(self, client=None, next_path="/matches"):
        client = client or self.client
        res = client.get("/api/auth/google/start", params={"next": next_path}, follow_redirects=False)
        query = {k: v[0] for k, v in parse_qs(urlsplit(res.headers["location"]).query).items()}
        self.google.nonce = query.get("nonce")
        return res, query

    def callback(self, state, code="code-1", client=None, **extra):
        client = client or self.client
        return client.get("/api/auth/google/callback", params={"state": state, "code": code, **extra}, follow_redirects=False)

    def sign_in(self, client=None, next_path="/matches", code="code-1"):
        _, query = self.start(client, next_path)
        return self.callback(query["state"], code=code, client=client)

    def login_error(self, res):
        self.assertEqual(res.status_code, 303)
        location = res.headers["location"]
        self.assertTrue(location.startswith(f"{APP}/login?error="), location)
        return location.split("=", 1)[1]

    def users(self):
        return self.db["users"].docs

    def sessions(self):
        return self.db["sessions"].docs

    # --- start ----------------------------------------------------------------------------------------
    def test_start_redirects_to_google_with_bound_single_use_attempt(self):
        res, query = self.start()
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
        self.assertEqual(res.headers["cache-control"], "no-store")
        self.assertEqual(res.headers["referrer-policy"], "no-referrer")
        self.assertEqual(query["scope"], "openid email profile")
        self.assertEqual(query["code_challenge_method"], "S256")
        cookie = res.headers["set-cookie"]
        for attribute in ("fl_login=", "HttpOnly", "Path=/api/auth/google", "SameSite=lax", "Max-Age=600"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Secure", cookie)  # plain http on localhost
        [tx] = self.db["auth_transactions"].docs
        self.assertNotEqual(tx["state_hash"], query["state"])  # stored keyed-hashed, never raw
        self.assertEqual(tx["next_path"], "/matches")
        self.assertEqual(set(self.db["auth_transactions"].indexes), {"state_hash_unique", "expires_at_ttl"})

    def test_unsafe_return_paths_fall_back_to_home(self):
        for unsafe in ["https://evil.example.com", "//evil.example.com", "/../admin", "javascript:alert(1)", "/unknown"]:
            self.db["auth_transactions"].docs.clear()
            self.start(next_path=unsafe)
            self.assertEqual(self.db["auth_transactions"].docs[0]["next_path"], "/", unsafe)

    def test_start_without_configuration_fails_safe(self):
        self.settings = test_settings(google_client_secret=None)
        res = self.client.get("/api/auth/google/start", follow_redirects=False)
        self.assertEqual(res.status_code, 303)
        self.assertEqual(res.headers["location"], "/login?error=unavailable")
        self.assertEqual(self.db["auth_transactions"].docs, [])

    # --- first and returning sign-in -------------------------------------------------------------------
    def test_first_sign_in_creates_user_and_session(self):
        res = self.sign_in()
        self.assertEqual(res.status_code, 303)
        self.assertEqual(res.headers["location"], f"{APP}/matches")
        cookies = res.headers.get_list("set-cookie")
        session_cookie = next(c for c in cookies if c.startswith("fl_session="))
        for attribute in ("HttpOnly", "Path=/", "SameSite=lax", f"Max-Age={30 * 86400}"):
            self.assertIn(attribute, session_cookie)
        self.assertTrue(any(c.startswith('fl_login=""') or "fl_login=;" in c or "fl_login=" in c and "Max-Age=0" in c
                            for c in cookies))  # the binding cookie is cleared
        [user] = self.users()
        self.assertEqual(user["google_sub"], SUB)
        self.assertEqual(user["email"], "player@example.com")
        self.assertEqual(user["display_name"], "Lionel Tester")
        self.assertTrue(user["email_verified"])
        self.assertNotIn("password", " ".join(user))
        token = session_cookie.split(";")[0].split("=", 1)[1]
        [session] = self.sessions()
        self.assertNotEqual(session["token_hash"], token)
        self.assertEqual(session["user_id"], user["_id"])
        self.assertEqual(self.db["auth_transactions"].docs, [])  # consumed
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json(), {"id": str(user["_id"]), "display_name": "Lionel Tester",
                                     "email": "player@example.com", "avatar_url": "https://lh3.googleusercontent.com/a/test"})
        self.assertEqual(me.headers["cache-control"], "no-store")

    def test_returning_sign_in_reuses_the_user(self):
        self.sign_in()
        first_id = self.users()[0]["_id"]
        self.users()[0]["display_name"] = "שם שבחר המשתמש"
        self.clock.advance(days=2)
        self.google.overrides = {"name": "Changed On Google", "email": "new@example.com"}
        self.sign_in(code="code-2")
        [user] = self.users()
        self.assertEqual(user["_id"], first_id)
        self.assertEqual(user["display_name"], "שם שבחר המשתמש")  # not overwritten on later sign-ins
        self.assertEqual(user["email"], "new@example.com")  # contact metadata follows Google
        self.assertEqual(user["last_login_at"], self.clock.now.replace(tzinfo=None))

    def test_same_email_different_google_account_is_a_different_user(self):
        self.sign_in()
        self.google.overrides = {"sub": "2222"}
        self.sign_in(client=TestClient(app), code="code-2")
        self.assertEqual(len(self.users()), 2)

    def test_missing_name_falls_back_to_email(self):
        self.google.overrides = {"name": None, "picture": None}
        self.sign_in()
        [user] = self.users()
        self.assertEqual(user["display_name"], "player")
        self.assertIsNone(user["avatar_url"])

    # --- rejected callbacks ---------------------------------------------------------------------------
    def test_unknown_or_missing_state(self):
        self.start()
        self.assertEqual(self.login_error(self.callback("forged-state")), "expired")
        res = self.client.get("/api/auth/google/callback", params={"code": "c"}, follow_redirects=False)
        self.assertEqual(self.login_error(res), "invalid")
        self.assertEqual(self.users(), [])

    def test_state_is_single_use(self):
        _, query = self.start()
        self.assertEqual(self.callback(query["state"]).status_code, 303)
        self.assertEqual(self.login_error(self.callback(query["state"], code="code-2")), "expired")
        self.assertEqual(len(self.sessions()), 1)

    def test_expired_attempt(self):
        _, query = self.start()
        self.clock.advance(minutes=11)
        self.assertEqual(self.login_error(self.callback(query["state"])), "expired")

    def test_callback_from_another_browser_is_rejected(self):
        _, query = self.start()
        stranger = TestClient(app)  # no binding cookie: e.g. a link planted to log the victim in
        self.assertEqual(self.login_error(self.callback(query["state"], client=stranger)), "invalid")
        self.assertEqual(self.users(), [])

    def test_user_cancelled(self):
        _, query = self.start()
        res = self.client.get("/api/auth/google/callback", params={"state": query["state"], "error": "access_denied"},
                              follow_redirects=False)
        self.assertEqual(self.login_error(res), "cancelled")
        self.assertEqual(self.db["auth_transactions"].docs, [])

    def test_code_reuse_is_rejected(self):
        self.sign_in(code="same-code")
        self.assertEqual(self.login_error(self.sign_in(code="same-code")), "failed")

    def test_invalid_id_tokens_create_nothing(self):
        cases = {
            "signature": lambda nonce: sign(claims(nonce), make_key(self.google.key.kid)),
            "issuer": lambda nonce: sign(claims(nonce, iss="https://evil.example.com"), self.google.key),
            "audience": lambda nonce: sign(claims(nonce, aud="other.apps.googleusercontent.com"), self.google.key),
            "expired": lambda nonce: sign(claims(nonce, iat=int(time.time()) - 7200, exp=int(time.time()) - 3600),
                                          self.google.key),
            "nonce": lambda nonce: sign(claims("not-" + str(nonce)), self.google.key),
        }
        for name, build in cases.items():
            _, query = self.start()
            self.google.raw_token = build(query["nonce"])
            with self.assertLogs("app.api.auth", level="WARNING") as logs:
                res = self.callback(query["state"], code=f"code-{name}")
            self.assertEqual(self.login_error(res), "failed", name)
            self.assertNotIn(self.google.raw_token, " ".join(logs.output))
            self.assertNotIn(f"code-{name}", res.headers["location"])
        self.assertEqual(self.users(), [])
        self.assertEqual(self.sessions(), [])

    def test_unverified_google_email(self):
        self.google.overrides = {"email_verified": False}
        self.assertEqual(self.login_error(self.sign_in()), "unverified")
        self.assertEqual(self.users(), [])

    def test_database_failure_during_sign_in_is_safe(self):
        from pymongo.errors import ServerSelectionTimeoutError

        _, query = self.start()
        self.db.fail_on["users.find_one_and_update"] = ServerSelectionTimeoutError("down")
        self.assertEqual(self.login_error(self.callback(query["state"])), "unavailable")

    # --- sessions -------------------------------------------------------------------------------------
    def test_me_without_session(self):
        res = self.client.get("/api/auth/me")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json(), {"detail": "not_authenticated"})

    def test_session_endpoint_for_guests_and_members(self):
        guest = self.client.get("/api/auth/session")
        self.assertEqual((guest.status_code, guest.json()), (200, {"user": None}))
        self.assertEqual(guest.headers["cache-control"], "no-store")
        self.sign_in()
        member = self.client.get("/api/auth/session").json()["user"]
        self.assertEqual(member["display_name"], "Lionel Tester")
        self.assertEqual(set(member), {"id", "display_name", "email", "avatar_url"})  # no sub, tokens or hashes

    def test_session_expires(self):
        self.sign_in()
        self.clock.advance(days=30, seconds=1)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_forged_cookie(self):
        self.client.cookies.set("fl_session", "made-up-token")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_new_sign_in_replaces_existing_session(self):
        self.sign_in()
        old = self.client.cookies.get("fl_session")
        self.sign_in(code="code-2")
        new = self.client.cookies.get("fl_session")
        self.assertNotEqual(old, new)
        self.assertEqual(len(self.sessions()), 1)  # the previous session was revoked
        probe = TestClient(app)
        probe.cookies.set("fl_session", old)
        self.assertEqual(probe.get("/api/auth/me").status_code, 401)

    def test_logout_revokes_session_and_clears_cookie(self):
        self.sign_in()
        token = self.client.cookies.get("fl_session")
        res = self.client.post("/api/auth/logout", headers={"Origin": APP})
        self.assertEqual(res.status_code, 204)
        self.assertIn("fl_session=", res.headers["set-cookie"])
        self.assertIn("Max-Age=0", res.headers["set-cookie"])
        self.assertEqual(self.sessions(), [])
        probe = TestClient(app)
        probe.cookies.set("fl_session", token)
        self.assertEqual(probe.get("/api/auth/me").status_code, 401)

    def test_logout_requires_same_origin(self):
        self.sign_in()
        for headers in ({"Origin": "https://evil.example.com"}, {}, {"Referer": "https://evil.example.com/page"}):
            res = self.client.post("/api/auth/logout", headers=headers)
            self.assertEqual(res.status_code, 403, headers)
        self.assertEqual(len(self.sessions()), 1)
        self.assertEqual(self.client.post("/api/auth/logout", headers={"Referer": f"{APP}/rules"}).status_code, 204)

    def test_logout_without_session_is_harmless(self):
        self.assertEqual(self.client.post("/api/auth/logout", headers={"Origin": APP}).status_code, 204)


class CurrentUserDependencyTest(unittest.TestCase):
    """The dependency future endpoints will use: ownership comes from the session, never the request body."""

    def test_protected_route(self):
        db, google, clock = FakeDatabase(), FakeGoogle(), Clock()
        mini = FastAPI()
        mini.include_router(auth_router, prefix="/api")

        @mini.post("/api/mine")
        async def mine(user: CurrentUser, _: SameOrigin) -> dict:
            return {"owner": user.id}

        mini.state.db = db
        oidc = google.oidc()
        mini.dependency_overrides[get_settings] = lambda: test_settings()
        mini.dependency_overrides[get_oidc] = lambda: oidc
        mini.dependency_overrides[get_now] = lambda: clock.now
        client = TestClient(mini)
        self.assertEqual(client.post("/api/mine", headers={"Origin": APP}).status_code, 401)
        res = client.get("/api/auth/google/start", follow_redirects=False)
        query = {k: v[0] for k, v in parse_qs(urlsplit(res.headers["location"]).query).items()}
        google.nonce = query["nonce"]
        client.get("/api/auth/google/callback", params={"state": query["state"], "code": "c"}, follow_redirects=False)
        res = client.post("/api/mine", headers={"Origin": APP})
        self.assertEqual(res.json(), {"owner": str(db["users"].docs[0]["_id"])})
        self.assertEqual(client.post("/api/mine", headers={"Origin": "https://evil.example.com"}).status_code, 403)


class AuthConfigTest(unittest.TestCase):
    def test_complete_local_configuration(self):
        config = AuthConfig.from_settings(test_settings())
        self.assertEqual(config.redirect_uri, f"{APP}/api/auth/google/callback")
        self.assertFalse(config.cookie_secure)

    def test_https_uses_secure_cookies(self):
        config = AuthConfig.from_settings(test_settings(app_base_url="https://fantasy.example.org"))
        self.assertTrue(config.cookie_secure)
        with self.assertRaises(AuthNotConfiguredError):
            AuthConfig.from_settings(test_settings(app_base_url="https://fantasy.example.org", cookie_secure=False))

    def test_rejects_incomplete_or_unsafe_configuration(self):
        for overrides in ({"google_client_id": None}, {"google_client_secret": None}, {"session_secret": None},
                          {"session_secret": "short"}, {"app_base_url": "localhost:3000"},
                          {"google_redirect_uri": "http://localhost:8000/api/auth/google/callback"},
                          {"google_redirect_uri": f"{APP}/somewhere-else"}):
            with self.assertRaises(AuthNotConfiguredError, msg=str(overrides)):
                AuthConfig.from_settings(test_settings(**overrides))


class UserRaceTest(unittest.TestCase):
    def test_concurrent_first_sign_in_resolves_to_one_user(self):
        db = FakeDatabase()
        store = AuthStore(db, SECRET.encode())
        asyncio.run(store.ensure_indexes())
        identity = GoogleIdentity(sub=SUB, email="p@example.com", email_verified=True, name="P", picture=None)
        collection = db["users"]
        original = collection.find_one_and_update
        calls = {"n": 0}

        async def racing(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:  # another request inserts the same Google account first
                await collection.insert_one({"google_sub": SUB, "display_name": "P", "created_at": datetime.now(UTC)})
                raise DuplicateKeyError("E11000 duplicate key error index: google_sub_unique")
            return await original(*args, **kwargs)

        collection.find_one_and_update = racing
        user = asyncio.run(store.upsert_google_user(identity, datetime.now(UTC)))
        self.assertEqual(len(collection.docs), 1)
        self.assertEqual(user.id, str(collection.docs[0]["_id"]))


if __name__ == "__main__":
    unittest.main()
