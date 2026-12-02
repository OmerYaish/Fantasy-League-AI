"""Google OpenID Connect: authorization URL (PKCE S256), code exchange and ID-token verification.

Protocol helpers come from Authlib and token verification from joserfc (both by the Authlib project);
nothing cryptographic is implemented here. Only the `openid email profile` scopes are requested, and
no Google access or refresh token is kept: the ID token is verified once and then discarded.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from authlib.oauth2.rfc6749.parameters import prepare_grant_uri
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
SCOPES = "openid email profile"
ALGORITHMS = ["RS256"]
CLOCK_LEEWAY_SECONDS = 60
JWKS_CACHE_SECONDS = 3600
JWKS_MIN_REFRESH_SECONDS = 60
HTTP_TIMEOUT_SECONDS = 10.0


class OIDCError(Exception):
    """The identity response could not be verified. The message is for logs only, never for users."""

    def __init__(self, reason: str, code: str = "failed"):
        super().__init__(reason)
        self.code = code  # a short, safe error code for the login page


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str | None
    email_verified: bool
    name: str | None
    picture: str | None


class GoogleOIDC:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, http: httpx.AsyncClient | None = None):
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http
        self._jwks: KeySet | None = None
        self._jwks_fetched_at = 0.0

    def authorization_url(self, state: str, nonce: str, code_verifier: str) -> str:
        return prepare_grant_uri(
            AUTHORIZATION_ENDPOINT,
            client_id=self._client_id,
            response_type="code",
            redirect_uri=self._redirect_uri,
            scope=SCOPES,
            state=state,
            nonce=nonce,
            code_challenge=create_s256_code_challenge(code_verifier),
            code_challenge_method="S256",
            prompt="select_account",
        )

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS)
        return self._http

    async def exchange_code(self, code: str, code_verifier: str) -> str:
        """Trades the authorization code (with the PKCE verifier) for an ID token."""
        client = await self._client()
        try:
            response = await client.post(TOKEN_ENDPOINT, data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._redirect_uri,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "code_verifier": code_verifier,
            }, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise OIDCError(f"token endpoint unreachable: {type(exc).__name__}", code="unavailable") from exc
        if response.status_code != 200:
            # Google answers invalid_grant for reused, expired or mismatched codes and verifiers.
            raise OIDCError(f"token endpoint returned {response.status_code}")
        try:
            id_token = response.json().get("id_token")
        except ValueError as exc:
            raise OIDCError("token endpoint returned malformed JSON") from exc
        if not isinstance(id_token, str) or not id_token:
            raise OIDCError("token response has no id_token")
        return id_token

    async def _keys(self, refresh: bool = False) -> KeySet:
        stale = time.monotonic() - self._jwks_fetched_at > JWKS_CACHE_SECONDS
        if self._jwks is None or stale or refresh:
            client = await self._client()
            try:
                response = await client.get(JWKS_URI)
                response.raise_for_status()
                self._jwks = KeySet.import_key_set(response.json())
            except (httpx.HTTPError, ValueError, JoseError) as exc:
                raise OIDCError(f"Google signing keys unavailable: {type(exc).__name__}", code="unavailable") from exc
            self._jwks_fetched_at = time.monotonic()
        return self._jwks

    async def verify_id_token(self, id_token: str, nonce: str, now: int | None = None) -> GoogleIdentity:
        """Signature (Google's published keys), issuer, audience, expiry, issue time and nonce."""
        keys = await self._keys()
        try:
            token = jwt.decode(id_token, keys, algorithms=ALGORITHMS)
        except JoseError as exc:
            # A key rotation can make the cached set stale: retry once with fresh keys, but at most once a
            # minute so forged tokens cannot make us hammer Google's key endpoint.
            if time.monotonic() - self._jwks_fetched_at < JWKS_MIN_REFRESH_SECONDS:
                raise OIDCError(f"ID token signature rejected: {type(exc).__name__}") from exc
            keys = await self._keys(refresh=True)
            try:
                token = jwt.decode(id_token, keys, algorithms=ALGORITHMS)
            except JoseError as retry_exc:
                raise OIDCError(f"ID token signature rejected: {type(retry_exc).__name__}") from exc
        registry = jwt.JWTClaimsRegistry(
            now=now,
            leeway=CLOCK_LEEWAY_SECONDS,
            iss={"essential": True, "values": ISSUERS},
            aud={"essential": True, "value": self._client_id},
            exp={"essential": True},
            iat={"essential": True},
            sub={"essential": True},
            nonce={"essential": True, "value": nonce},
        )
        try:
            registry.validate(token.claims)
        except JoseError as exc:
            raise OIDCError(f"ID token claims rejected: {type(exc).__name__}") from exc
        return identity_from_claims(token.claims)


def identity_from_claims(claims: dict[str, Any]) -> GoogleIdentity:
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise OIDCError("ID token has no subject")
    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    verified = claims.get("email_verified") is True or claims.get("email_verified") == "true"
    if not email or not verified:
        raise OIDCError("Google account email is missing or unverified", code="unverified")
    name = claims.get("name") if isinstance(claims.get("name"), str) else None
    picture = claims.get("picture") if isinstance(claims.get("picture"), str) else None
    if picture is not None and not picture.startswith("https://"):
        picture = None
    return GoogleIdentity(sub=sub, email=email.strip().lower(), email_verified=True, name=name, picture=picture)
