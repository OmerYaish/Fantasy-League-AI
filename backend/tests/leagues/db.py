"""Serialized, rollback-capable transaction double, not a substitute for replica-set tests."""
from __future__ import annotations

import threading

from pymongo.errors import OperationFailure, PyMongoError

from tests.db.fake_mongo import FakeDatabase

WRITES = {"create_indexes", "insert_one", "insert_many", "update_one", "update_many",
          "find_one_and_update", "find_one_and_delete", "delete_one", "delete_many", "bulk_write"}


class Collection:
    def __init__(self, base, db):
        self.base, self.db = base, db

    def __getattr__(self, name):
        attribute = getattr(self.base, name)
        if not callable(attribute):
            return attribute

        def call(*args, session=None, **kwargs):
            if name in WRITES:
                if self.db.reject_writes:
                    raise AssertionError(f"write during read: {self.base.name}.{name}")
                if self.base.name in ("private_leagues", "league_memberships") and name != "create_indexes":
                    assert session is not None and session.active, "league write outside transaction"
            return attribute(*args, **kwargs)

        return call


class Session:
    def __init__(self, db):
        self.db = db
        self.active = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def with_transaction(self, callback, **options):
        if self.db.unsupported_transactions:
            raise OperationFailure("transactions unavailable in test", code=20)
        self.db.transaction_options.append(options)
        with self.db.transaction_lock:
            for attempt in range(3):
                snapshot = self.db.snapshot()
                self.db.transaction_attempts += 1
                self.active = True
                try:
                    result = await callback(self)
                    if self.db.commit_failure is not None:
                        raise self.db.commit_failure
                    return result
                except BaseException as exc:
                    for name, collection in self.db._collections.items():
                        collection.docs[:] = snapshot.get(name, [])
                    if not (isinstance(exc, PyMongoError) and exc.has_error_label("TransientTransactionError")
                            and attempt < 2):
                        raise
                finally:
                    self.active = False


class Client:
    def __init__(self, db):
        self.db = db

    def start_session(self):
        return Session(self.db)


class LeagueDatabase(FakeDatabase):
    def __init__(self):
        super().__init__()
        self.client = Client(self)
        self.transaction_lock = threading.Lock()
        self.transaction_attempts = 0
        self.transaction_options = []
        self.commit_failure = None
        self.unsupported_transactions = False
        self.reject_writes = False

    def __getitem__(self, name):
        return Collection(super().__getitem__(name), self)
