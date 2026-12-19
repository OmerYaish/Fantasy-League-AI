"""Google sign-in routes, the current-user dependency and the same-origin guard.

Flow: /api/auth/google/start creates a single-use sign-in attempt (state, nonce, PKCE verifier) bound to
this browser by a short-lived cookie, then redirects to Google. /api/auth/google/callback redeems the
attempt once, exchanges the code, verifies the ID token, finds or creates the user by Google `sub`, and
issues a fresh application session cookie. Errors redirect to /login with a short code only.
"""
from __future__ import annotations

import hmac
import logging
import secrets
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from pymongo.errors import PyMongoError

from app.api.rate_limit import AUTH_START, enforce, limit_settings
from app.auth.config import (
    LOGIN_BINDING_COOKIE,
    LOGIN_BINDING_PATH,
    SESSION_COOKIE,
    TRANSACTION_TTL,
    AuthConfig,
    AuthNotConfiguredError,
)
from app.auth.oidc import GoogleOIDC, OIDCError
from app.auth.store import AuthStore, User, new_token
from app.core.config import Settings, settings as app_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# Pages a sign-in may return to. Anything else (absolute URLs, //host, unknown paths) falls back to "/".
RETURN_PATHS = frozenset({"/", "/matches", "/leagues", "/rules"})
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"}


def safe_next(value: str | None) -> str:
    return value if value in RETURN_PATHS else "/"


# --- dependencies -------------------------------------------------------------------------------------
def get_settings() -> Settings:
    return app_settings


def get_now() -> datetime:
    return datetime.now(UTC)


def get_auth_config(settings: Annotated[Settings, Depends(get_settings)]) -> AuthConfig | None:
    try:
        return AuthConfig.from_settings(settings)
    except AuthNotConfiguredError as exc:
        log.warning("Google sign-in disabled: %s", exc)
        return None


def get_oidc(request: Request, config: Annotated[AuthConfig | None, Depends(get_auth_config)]) -> GoogleOIDC | None:
    if config is None:
        return None
    cached = getattr(request.app.state, "google_oidc", None)
    if cached is None or getattr(request.app.state, "google_oidc_client", None) != config.client_id:
        cached = GoogleOIDC(config.client_id, config.client_secret, config.redirect_uri)
        request.app.state.google_oidc, request.app.state.google_oidc_client = cached, config.client_id
    return cached


async def get_store(request: Request, config: Annotated[AuthConfig | None, Depends(get_auth_config)]) -> AuthStore | None:
    db = getattr(request.app.state, "db", None)
    if config is None or db is None:
        return None
    store = AuthStore(db, config.session_secret)
    if not getattr(request.state, "read_only_session", False) and not getattr(request.app.state, "auth_indexes_ready", False):
        await store.ensure_indexes()  # idempotent; the unique google_sub index makes account creation race-safe
        request.app.state.auth_indexes_ready = True
    return store


Config = Annotated[AuthConfig | None, Depends(get_auth_config)]
Store = Annotated[AuthStore | None, Depends(get_store)]
Now = Annotated[datetime, Depends(get_now)]


async def get_optional_user(request: Request, store: Store, now: Now) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or store is None:
        return None
    if getattr(request.state, "read_only_session", False):
        return await store.session_user(token, now, touch=False)
    return await store.session_user(token, now)


def read_only_session(request: Request) -> None:
    """Authenticate without index initialization or session timestamp writes."""
    request.state.read_only_session = True


async def get_current_user(user: Annotated[User | None, Depends(get_optional_user)]) -> User:
    """For protected endpoints: the signed-in user, or 401. Ownership always comes from here."""
    if user is None:
        raise HTTPException(status_code=401, detail="not_authenticated", headers=NO_STORE)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_same_origin(request: Request, config: Config) -> None:
    """CSRF guard for state-changing requests: the Origin (or, failing that, Referer) must be the app."""
    if config is None:
        raise HTTPException(status_code=503, detail="auth_not_configured")
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source:
        raise HTTPException(status_code=403, detail="cross_origin_request")
    parts = urlsplit(source)
    if f"{parts.scheme}://{parts.netloc}" != config.app_origin:
        raise HTTPException(status_code=403, detail="cross_origin_request")


SameOrigin = Annotated[None, Depends(require_same_origin)]


# --- responses ----------------------------------------------------------------------------------------
def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303, headers=NO_STORE)


def _login_error(config: AuthConfig | None, code: str) -> RedirectResponse:
    base = config.app_origin if config is not None else ""
    response = _redirect(f"{base}/login?error={code}")
    if config is not None:
        response.delete_cookie(LOGIN_BINDING_COOKIE, path=LOGIN_BINDING_PATH, secure=config.cookie_secure,
                               httponly=True, samesite="lax")
    return response


def _set_session_cookie(response: Response, token: str, config: AuthConfig) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=int(config.session_ttl.total_seconds()), path="/",
                        httponly=True, secure=config.cookie_secure, samesite="lax")


def _clear_session_cookie(response: Response, config: AuthConfig | None) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax",
                           secure=config.cookie_secure if config is not None else False)


# --- routes -------------------------------------------------------------------------------------------
@router.get("/google/start", include_in_schema=False)
async def google_start(request: Request, config: Config, store: Store,
                       oidc: Annotated[GoogleOIDC | None, Depends(get_oidc)], now: Now,
                       limits: Annotated[Settings, Depends(limit_settings)],
                       next: Annotated[str | None, Query(max_length=100)] = None) -> RedirectResponse:
    if config is None or store is None or oidc is None:
        return _login_error(config, "unavailable")
    try:
        await enforce(request, AUTH_START, limits)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        return _login_error(config, "rate_limited")
    state, nonce, binding = new_token(), new_token(), new_token()
    code_verifier = secrets.token_urlsafe(64)  # 86 characters, within PKCE's 43-128
    try:
        await store.create_transaction(state, nonce, code_verifier, binding, safe_next(next), now, TRANSACTION_TTL)
    except PyMongoError:
        log.exception("could not store the sign-in attempt")
        return _login_error(config, "unavailable")
    response = RedirectResponse(oidc.authorization_url(state, nonce, code_verifier), status_code=302, headers=NO_STORE)
    response.set_cookie(LOGIN_BINDING_COOKIE, binding, max_age=int(TRANSACTION_TTL.total_seconds()),
                        path=LOGIN_BINDING_PATH, httponly=True, secure=config.cookie_secure, samesite="lax")
    return response


@router.get("/google/callback", include_in_schema=False)
async def google_callback(request: Request, config: Config, store: Store,
                          oidc: Annotated[GoogleOIDC | None, Depends(get_oidc)], now: Now,
                          state: Annotated[str | None, Query(max_length=200)] = None,
                          code: Annotated[str | None, Query(max_length=2048)] = None,
                          error: Annotated[str | None, Query(max_length=200)] = None) -> RedirectResponse:
    if config is None or store is None or oidc is None:
        return _login_error(config, "unavailable")
    if not state:
        return _login_error(config, "invalid")
    try:
        transaction = await store.consume_transaction(state, now)  # single use, even when it then fails
    except PyMongoError:
        log.exception("could not load the sign-in attempt")
        return _login_error(config, "unavailable")
    if transaction is None:
        return _login_error(config, "expired")  # unknown, already used or older than ten minutes
    binding = request.cookies.get(LOGIN_BINDING_COOKIE, "")
    if not binding or not hmac.compare_digest(store.hash_token(binding), transaction.binding_hash):
        return _login_error(config, "invalid")  # the callback did not come back to the browser that started it
    if error:
        return _login_error(config, "cancelled" if error == "access_denied" else "failed")
    if not code:
        return _login_error(config, "invalid")
    try:
        id_token = await oidc.exchange_code(code, transaction.code_verifier)
        identity = await oidc.verify_id_token(id_token, transaction.nonce)
    except OIDCError as exc:
        log.warning("Google sign-in rejected: %s", exc)  # reason only; never codes or tokens
        return _login_error(config, exc.code)
    try:
        user = await store.upsert_google_user(identity, now)
        previous = request.cookies.get(SESSION_COOKIE)
        if previous:
            await store.delete_session(previous)  # a new session on every sign-in: no fixation
        token = await store.create_session(user.key, now, config.session_ttl)
    except PyMongoError:
        log.exception("could not create the user session")
        return _login_error(config, "unavailable")
    response = _redirect(f"{config.app_origin}{transaction.next_path}")
    response.delete_cookie(LOGIN_BINDING_COOKIE, path=LOGIN_BINDING_PATH, secure=config.cookie_secure,
                           httponly=True, samesite="lax")
    _set_session_cookie(response, token, config)
    return response


class PublicUser(BaseModel):
    id: str
    display_name: str
    email: str | None
    avatar_url: str | None


@router.get("/me")
async def me(user: Annotated[User | None, Depends(get_optional_user)]) -> JSONResponse:
    if user is None:
        return JSONResponse({"detail": "not_authenticated"}, status_code=401, headers=NO_STORE)
    body = PublicUser(id=user.id, display_name=user.display_name, email=user.email, avatar_url=user.avatar_url)
    return JSONResponse(body.model_dump(), headers=NO_STORE)


@router.get("/session")
async def session(user: Annotated[User | None, Depends(get_optional_user)]) -> JSONResponse:
    """For page chrome: always 200, with `user: null` for guests (no console noise on every page load)."""
    body = None if user is None else PublicUser(id=user.id, display_name=user.display_name, email=user.email,
                                                 avatar_url=user.avatar_url).model_dump()
    return JSONResponse({"user": body}, headers=NO_STORE)


@router.post("/logout", status_code=204)
async def logout(request: Request, _: SameOrigin, config: Config, store: Store) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token and store is not None:
        await store.delete_session(token)
    response = Response(status_code=204, headers=NO_STORE)
    _clear_session_cookie(response, config)
    return response
