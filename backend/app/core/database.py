"""MongoDB connection management (PyMongo async API)."""
from __future__ import annotations

from pymongo import AsyncMongoClient

from app.core.config import Settings


class DatabaseNotConfiguredError(Exception):
    """MONGODB_URI is not set."""


def create_client(settings: Settings) -> AsyncMongoClient | None:
    """A lazily connecting client, or None when no connection string is configured."""
    if settings.mongodb_uri is None:
        return None
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(),
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
        appname="fantasy-league-optimizer",
    )
