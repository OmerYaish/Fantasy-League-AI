"""A fake Google: a local RSA key, signed ID tokens, and mocked token / JWKS endpoints over httpx."""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import parse_qs

import httpx
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from app.auth.oidc import JWKS_URI, TOKEN_ENDPOINT, GoogleOIDC

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-client-secret"
REDIRECT_URI = "http://localhost:3000/api/auth/google/callback"
SUB = "109876543210987654321"


def make_key(kid: str = "google-1") -> RSAKey:
    return RSAKey.generate_key(2048, {"kid": kid, "use": "sig", "alg": "RS256"})


def claims(nonce: str, **overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base = {
        "iss": "https://accounts.google.com", "aud": CLIENT_ID, "azp": CLIENT_ID, "sub": SUB,
        "email": "Player@Example.com", "email_verified": True, "name": "Lionel Tester",
        "picture": "https://lh3.googleusercontent.com/a/test", "iat": now, "exp": now + 3600, "nonce": nonce,
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def sign(payload: dict[str, Any], key: RSAKey) -> str:
    return jwt.encode({"alg": "RS256", "kid": key.kid}, payload, key)


class FakeGoogle:
    """Answers the token endpoint with an ID token built by `self.token_for(nonce)`."""

    def __init__(self) -> None:
        self.key = make_key()
        self.published = KeySet([self.key])
        self.nonce: str | None = None
        self.overrides: dict[str, Any] = {}
        self.signing_key: RSAKey = self.key
        self.token_status = 200
        self.used_codes: set[str] = set()
        self.token_requests: list[dict[str, list[str]]] = []
        self.raw_token: str | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == JWKS_URI:
            return httpx.Response(200, json=self.published.as_dict(private=False))
        if url == TOKEN_ENDPOINT:
            form = parse_qs(request.content.decode())
            self.token_requests.append(form)
            code = form.get("code", [""])[0]
            if self.token_status != 200 or code in self.used_codes:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.used_codes.add(code)
            token = self.raw_token or sign(claims(self.nonce or "", **self.overrides), self.signing_key)
            return httpx.Response(200, content=json.dumps({"id_token": token, "access_token": "ya29.unused"}),
                                  headers={"content-type": "application/json"})
        return httpx.Response(404)

    def oidc(self) -> GoogleOIDC:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return GoogleOIDC(CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, http=client)
