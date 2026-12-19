"""MongoDB connection management (PyMongo async API)."""
from __future__ import annotations

import logging

from pymongo import AsyncMongoClient

from app.core.config import Settings


log = logging.getLogger(__name__)


class DatabaseNotConfiguredError(Exception):
    """MONGODB_URI is not set."""


def create_client(settings: Settings) -> AsyncMongoClient | None:
    """A lazily connecting client, or None when no connection string is configured or this is a Vercel deployment
    other than Production (see Settings.database_allowed)."""
    if settings.mongodb_uri is None:
        return None
    if not settings.database_allowed:
        log.warning("database disabled: Vercel environment %r is not production", settings.vercel_env)
        return None
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(),
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
        appname="fantasy-league-optimizer",
    )
