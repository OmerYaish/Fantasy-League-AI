"""Resolved sign-in configuration. Anything missing or malformed disables sign-in instead of guessing."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from app.core.config import Settings

CALLBACK_PATH = "/api/auth/google/callback"
SESSION_COOKIE = "fl_session"
LOGIN_BINDING_COOKIE = "fl_login"  # binds a sign-in attempt to the browser that started it
LOGIN_BINDING_PATH = "/api/auth/google"
TRANSACTION_TTL = timedelta(minutes=10)
MIN_SECRET_LENGTH = 32


class AuthNotConfiguredError(Exception):
    """Google sign-in is not configured (or is configured inconsistently)."""


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise AuthNotConfiguredError("app_base_url must be an absolute http(s) URL")
    return f"{parts.scheme}://{parts.netloc}"


@dataclass(frozen=True)
class AuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    session_secret: bytes
    app_origin: str
    session_ttl: timedelta
    cookie_secure: bool

    @staticmethod
    def from_settings(settings: Settings) -> AuthConfig:
        if not settings.google_client_id or settings.google_client_secret is None or settings.session_secret is None:
            raise AuthNotConfiguredError("Google sign-in needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and SESSION_SECRET")
        secret = settings.session_secret.get_secret_value()
        if len(secret) < MIN_SECRET_LENGTH:
            raise AuthNotConfiguredError(f"SESSION_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        app_origin = origin_of(settings.app_base_url)
        redirect_uri = settings.google_redirect_uri or f"{app_origin}{CALLBACK_PATH}"
        # The callback must come back through the application origin, so the session cookie lands there.
        if origin_of(redirect_uri) != app_origin or urlsplit(redirect_uri).path != CALLBACK_PATH:
            raise AuthNotConfiguredError(f"GOOGLE_REDIRECT_URI must be {app_origin}{CALLBACK_PATH}")
        secure = settings.cookie_secure if settings.cookie_secure is not None else app_origin.startswith("https://")
        if app_origin.startswith("https://") and not secure:
            raise AuthNotConfiguredError("cookies must be Secure when the application is served over https")
        return AuthConfig(
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
            redirect_uri=redirect_uri,
            session_secret=secret.encode(),
            app_origin=app_origin,
            session_ttl=timedelta(days=settings.session_ttl_days),
            cookie_secure=secure,
        )
