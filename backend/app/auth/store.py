"""MongoDB storage for users, sessions and in-flight sign-in attempts.

These collections are separate from the football and prediction data, which they never touch.
- users: one per Google account, keyed by Google's stable `sub` (never by email).
- sessions: only an HMAC of each session token is stored; documents expire through a TTL index.
- auth_transactions: one per sign-in attempt (state, nonce, PKCE verifier), single-use and short-lived.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.auth.oidc import GoogleIdentity

USERS = "users"
SESSIONS = "sessions"
TRANSACTIONS = "auth_transactions"
TOUCH_INTERVAL = timedelta(minutes=5)
DISPLAY_NAME_MAX = 60

AUTH_INDEXES: dict[str, list[IndexModel]] = {
    USERS: [IndexModel([("google_sub", ASCENDING)], unique=True, name="google_sub_unique")],
    SESSIONS: [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="token_hash_unique"),
        IndexModel([("user_id", ASCENDING)], name="user_id"),  # revoking a user's sessions (account deletion)
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl"),
    ],
    TRANSACTIONS: [
        IndexModel([("state_hash", ASCENDING)], unique=True, name="state_hash_unique"),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl"),
    ],
}


def new_token() -> str:
    """256 bits from the OS random source, URL-safe."""
    return secrets.token_urlsafe(32)


def _utc(value: datetime) -> datetime:
    """MongoDB returns naive datetimes that are UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


@dataclass(frozen=True)
class User:
    key: Any  # the MongoDB _id: owner key for sessions and, later, squads; clients only see `id`
    id: str
    google_sub: str
    email: str | None
    display_name: str
    avatar_url: str | None

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> User:
        return User(key=doc["_id"], id=str(doc["_id"]), google_sub=doc["google_sub"], email=doc.get("email"),
                    display_name=doc.get("display_name") or "שחקן", avatar_url=doc.get("avatar_url"))


@dataclass(frozen=True)
class Transaction:
    nonce: str
    code_verifier: str
    binding_hash: str
    next_path: str


def display_name_for(identity: GoogleIdentity) -> str:
    """Google's name, else the email's local part, else a neutral default; trimmed and bounded."""
    name = (identity.name or "").strip() or (identity.email or "").split("@")[0].strip() or "שחקן"
    name = " ".join(name.split())  # collapse whitespace and drop control characters
    return name[:DISPLAY_NAME_MAX]


class AuthStore:
    def __init__(self, db: Any, session_secret: bytes):
        self._db = db
        self._secret = session_secret

    def hash_token(self, token: str) -> str:
        """Keyed hash, so a leaked sessions collection cannot be replayed as cookies."""
        return hmac.new(self._secret, token.encode(), hashlib.sha256).hexdigest()

    async def ensure_indexes(self) -> None:
        for name, indexes in AUTH_INDEXES.items():
            await self._db[name].create_indexes(indexes)

    # --- sign-in attempts -------------------------------------------------------------------------
    async def create_transaction(self, state: str, nonce: str, code_verifier: str, binding: str, next_path: str,
                                 now: datetime, ttl: timedelta) -> None:
        await self._db[TRANSACTIONS].insert_one({
            "state_hash": self.hash_token(state), "nonce": nonce, "code_verifier": code_verifier,
            "binding_hash": self.hash_token(binding), "next_path": next_path,
            "created_at": now, "expires_at": now + ttl,
        })

    async def consume_transaction(self, state: str, now: datetime) -> Transaction | None:
        """Atomically removes the attempt: a state can be redeemed once, and only before it expires."""
        doc = await self._db[TRANSACTIONS].find_one_and_delete(
            {"state_hash": self.hash_token(state), "expires_at": {"$gt": now}})
        if doc is None:
            return None
        return Transaction(nonce=doc["nonce"], code_verifier=doc["code_verifier"],
                           binding_hash=doc["binding_hash"], next_path=doc["next_path"])

    # --- users ------------------------------------------------------------------------------------
    async def upsert_google_user(self, identity: GoogleIdentity, now: datetime) -> User:
        """Finds the user by Google `sub` or creates it; concurrent first sign-ins resolve to one user."""
        update = {
            "$set": {"email": identity.email, "email_verified": identity.email_verified,
                     "avatar_url": identity.picture, "last_login_at": now},
            "$setOnInsert": {"google_sub": identity.sub, "display_name": display_name_for(identity), "created_at": now},
        }
        for _ in range(2):
            try:
                doc = await self._db[USERS].find_one_and_update(
                    {"google_sub": identity.sub}, update, upsert=True, return_document=ReturnDocument.AFTER)
                return User.from_doc(doc)
            except DuplicateKeyError:
                continue  # another request created the user first; the retry updates that document
        raise RuntimeError("could not create or load the user")

    async def get_user(self, user_id: Any) -> User | None:
        doc = await self._db[USERS].find_one({"_id": user_id})
        return None if doc is None else User.from_doc(doc)

    # --- sessions ---------------------------------------------------------------------------------
    async def create_session(self, user_id: Any, now: datetime, ttl: timedelta) -> str:
        token = new_token()
        await self._db[SESSIONS].insert_one({
            "token_hash": self.hash_token(token), "user_id": user_id,
            "created_at": now, "expires_at": now + ttl, "last_seen_at": now,
        })
        return token

    async def session_user(self, token: str, now: datetime, *, touch: bool = True) -> User | None:
        """The session's user, if the session exists and has not expired (TTL cleanup is not relied on)."""
        session = await self._db[SESSIONS].find_one({"token_hash": self.hash_token(token), "expires_at": {"$gt": now}})
        if session is None:
            return None
        if touch and now - _utc(session["last_seen_at"]) > TOUCH_INTERVAL:
            await self._db[SESSIONS].update_one({"_id": session["_id"]}, {"$set": {"last_seen_at": now}})
        return await self.get_user(session["user_id"])

    async def delete_session(self, token: str) -> None:
        await self._db[SESSIONS].delete_one({"token_hash": self.hash_token(token)})
