import asyncio
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from authlib.oauth2.rfc7636 import create_s256_code_challenge
from joserfc import jwt
from joserfc.jwk import OctKey

from app.auth.oidc import AUTHORIZATION_ENDPOINT, OIDCError
from tests.auth.google_fake import CLIENT_ID, REDIRECT_URI, SUB, FakeGoogle, claims, make_key, sign


def run(coro):
    return asyncio.run(coro)


class AuthorizationUrlTest(unittest.TestCase):
    def test_pkce_state_nonce_and_minimal_scopes(self):
        url = FakeGoogle().oidc().authorization_url("st", "nn", "v" * 64)
        parts = urlsplit(url)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}{parts.path}", AUTHORIZATION_ENDPOINT)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.assertEqual(q["response_type"], "code")
        self.assertEqual(q["client_id"], CLIENT_ID)
        self.assertEqual(q["redirect_uri"], REDIRECT_URI)
        self.assertEqual(q["scope"], "openid email profile")
        self.assertEqual((q["state"], q["nonce"]), ("st", "nn"))
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertEqual(q["code_challenge"], create_s256_code_challenge("v" * 64))
        self.assertNotIn("access_type", q)  # no offline access / refresh tokens


class VerifyIdTokenTest(unittest.TestCase):
    def setUp(self):
        self.google = FakeGoogle()
        self.oidc = self.google.oidc()

    def verify(self, token, nonce="n1"):
        return run(self.oidc.verify_id_token(token, nonce))

    def test_valid_token(self):
        identity = self.verify(sign(claims("n1"), self.google.key))
        self.assertEqual(identity.sub, SUB)
        self.assertEqual(identity.email, "player@example.com")  # normalized for display and lookup only
        self.assertTrue(identity.email_verified)
        self.assertEqual(identity.name, "Lionel Tester")

    def test_short_issuer_form_is_accepted(self):
        self.assertEqual(self.verify(sign(claims("n1", iss="accounts.google.com"), self.google.key)).sub, SUB)

    def assert_rejected(self, token, code="failed", nonce="n1"):
        with self.assertRaises(OIDCError) as ctx:
            self.verify(token, nonce)
        self.assertEqual(ctx.exception.code, code)

    def test_signature_from_another_key(self):
        forged = make_key(kid=self.google.key.kid)  # same key id, different key
        self.assert_rejected(sign(claims("n1"), forged))

    def test_unsigned_and_symmetric_tokens(self):
        payload = claims("n1")
        hs = jwt.encode({"alg": "HS256"}, payload, OctKey.import_key("x" * 32))
        self.assert_rejected(hs)
        header = "eyJhbGciOiJub25lIn0"  # {"alg":"none"}
        self.assert_rejected(header + "." + hs.split(".")[1] + ".")

    def test_wrong_issuer(self):
        self.assert_rejected(sign(claims("n1", iss="https://evil.example.com"), self.google.key))

    def test_wrong_audience(self):
        self.assert_rejected(sign(claims("n1", aud="someone-else.apps.googleusercontent.com"), self.google.key))

    def test_expired(self):
        old = int(time.time()) - 7200
        self.assert_rejected(sign(claims("n1", iat=old, exp=old + 3600), self.google.key))

    def test_nonce_mismatch_and_missing(self):
        self.assert_rejected(sign(claims("other"), self.google.key))
        self.assert_rejected(sign(claims(None), self.google.key))

    def test_unverified_or_missing_email(self):
        self.assert_rejected(sign(claims("n1", email_verified=False), self.google.key), code="unverified")
        self.assert_rejected(sign(claims("n1", email=None), self.google.key), code="unverified")

    def test_missing_subject(self):
        self.assert_rejected(sign(claims("n1", sub=None), self.google.key))

    def test_missing_optional_profile_fields(self):
        identity = self.verify(sign(claims("n1", name=None, picture=None), self.google.key))
        self.assertIsNone(identity.name)
        self.assertIsNone(identity.picture)

    def test_non_https_picture_is_dropped(self):
        self.assertIsNone(self.verify(sign(claims("n1", picture="http://insecure/p.png"), self.google.key)).picture)

    def test_garbage_token(self):
        self.assert_rejected("not-a-jwt")


class ExchangeCodeTest(unittest.TestCase):
    def test_sends_verifier_and_returns_id_token(self):
        google = FakeGoogle()
        google.nonce = "n1"
        token = run(google.oidc().exchange_code("code-1", "verifier-1"))
        self.assertTrue(token.count(".") == 2)
        form = google.token_requests[0]
        self.assertEqual(form["code_verifier"], ["verifier-1"])
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(form["redirect_uri"], [REDIRECT_URI])

    def test_reused_or_rejected_code(self):
        google = FakeGoogle()
        oidc = google.oidc()
        run(oidc.exchange_code("code-1", "v"))
        with self.assertRaises(OIDCError):
            run(oidc.exchange_code("code-1", "v"))  # Google answers invalid_grant to a reused code
