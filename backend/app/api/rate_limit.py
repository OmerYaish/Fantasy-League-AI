"""Fixed-window rate limits shared by every server instance.

Serverless hosting runs several short-lived instances, so an in-memory counter would reset with each one. The
count therefore lives in MongoDB: one document per (scope, caller, window), incremented atomically, and removed by
a TTL index once its window has passed. Callers are identified by a keyed hash, never stored in the clear.

Limits are off unless `rate_limits_enabled` is set (the default on Vercel), so local development and the existing
test fixtures behave exactly as before. A database error never blocks a request: the limit fails open and the
endpoint's own error handling applies.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, Request
from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.config import Settings, settings as app_settings

log = logging.getLogger(__name__)

COLLECTION = "rate_limits"
INDEXES = [IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl")]
MESSAGE = "נשלחו יותר מדי בקשות בזמן קצר. נסו שוב בעוד מספר דקות."


@dataclass(frozen=True)
class Limit:
    scope: str
    requests: int
    window: timedelta


AUTH_START = Limit("auth_start", 20, timedelta(minutes=10))  # per IP: each attempt stores a sign-in transaction
RECOMMENDATIONS = Limit("recommendations", 30, timedelta(minutes=1))  # per IP: about a second of CPU each
LEAGUE_JOIN = Limit("league_join", 10, timedelta(minutes=10))  # per user: invitation codes are not guessable
LEAGUE_CREATE = Limit("league_create", 10, timedelta(hours=1))  # per user


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


def enabled(settings: Settings) -> bool:
    return settings.rate_limits_enabled if settings.rate_limits_enabled is not None else settings.on_vercel


def client_ip(request: Request, settings: Settings) -> str:
    """The caller's address. Proxy headers are trusted only on Vercel, whose edge overwrites them with the real
    client address; anywhere else they could be forged, so the socket address is used."""
    if settings.on_vercel:
        real = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
        if real.strip():
            return real.strip()
    return request.client.host if request.client is not None else "unknown"


def _key(settings: Settings, limit: Limit, identity: str, window_start: int) -> str:
    secret = settings.session_secret.get_secret_value().encode() if settings.session_secret else b"rate-limit"
    digest = hmac.new(secret, f"{limit.scope}\x00{identity}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{limit.scope}:{digest}:{window_start}"


class RateLimiter:
    def __init__(self, db: Any, settings: Settings):
        self._collection = db[COLLECTION]
        self._settings = settings

    async def ensure_indexes(self) -> None:
        await self._collection.create_indexes(INDEXES)

    async def hit(self, limit: Limit, identity: str, now: datetime) -> None:
        """Counts one request; raises RateLimited once the window's allowance is used up."""
        seconds = int(limit.window.total_seconds())
        start = int(now.timestamp()) // seconds * seconds
        key = _key(self._settings, limit, identity, start)
        expires = datetime.fromtimestamp(start + seconds, UTC)
        for attempt in range(2):  # two first requests of a window can race on the upsert; the loser retries
            try:
                doc = await self._collection.find_one_and_update(
                    {"_id": key}, {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": expires}},
                    upsert=True, return_document=ReturnDocument.AFTER)
                break
            except DuplicateKeyError:
                if attempt:
                    raise
        if doc["count"] > limit.requests:
            raise RateLimited(max(1, start + seconds - int(now.timestamp())))


def limit_settings() -> Settings:
    """Dependency (overridable in tests) for the settings the limits read."""
    return app_settings


_indexes_ready = False


async def enforce(request: Request, limit: Limit, settings: Settings, identity: str | None = None) -> None:
    """Applies `limit` to `identity` (default: the caller's IP). Does nothing when limits are disabled or no
    database is configured; fails open on database errors."""
    global _indexes_ready
    db = getattr(request.app.state, "db", None)
    if not enabled(settings) or db is None:
        return
    limiter = RateLimiter(db, settings)
    try:
        if not _indexes_ready:
            await limiter.ensure_indexes()
            _indexes_ready = True
        await limiter.hit(limit, identity or f"ip:{client_ip(request, settings)}", datetime.now(UTC))
    except RateLimited as exc:
        raise HTTPException(429, detail={"code": "rate_limited", "message": MESSAGE},
                            headers={"Retry-After": str(exc.retry_after), "Cache-Control": "no-store"}) from None
    except PyMongoError as exc:
        log.warning("rate limit unavailable, allowing the request: %s", type(exc).__name__)
