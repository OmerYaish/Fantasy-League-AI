"""In-memory stand-in for the subset of PyMongo's async API the repository uses.

Documents and filters are round-tripped through BSON, so values behave as they would in MongoDB
(non-string keys fail, datetimes lose microseconds and tzinfo). Unique indexes are enforced.
Supported filters: equality, {"$ne": value}, {"$in": [...]}, {"$gt": value}, {"$lt": value},
{"$exists": bool} and {"$expr": {"$lt": ["$$NOW", value]}} (the database clock, FakeDatabase.clock).
Supported updates: $set and $setOnInsert (also through find_one_and_update with upsert), and update
pipelines of $set stages whose values may be "$$NOW" or {"$literal": value}.
Failures can be injected for every operation (FakeDatabase.failure) or for one collection method
(FakeDatabase.fail_on["players.bulk_write"] = error).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable

import bson
from pymongo.errors import DuplicateKeyError, PyMongoError


def _bson(value: dict[str, Any]) -> dict[str, Any]:
    return bson.decode(bson.encode(value))


def _db_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


_CLOCK: list[Callable[[], datetime]] = [_db_now]  # the database clock of the collection being queried


def _expr(condition: dict[str, Any]) -> bool:
    [(op, (left, right))] = condition.items()
    if op != "$lt" or left != "$$NOW":
        raise NotImplementedError(f"fake $expr supports only $lt with $$NOW, not {condition}")
    return _CLOCK[0]() < right


def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for field, condition in query.items():
        if field == "$expr":
            if not _expr(condition):
                return False
            continue
        value = doc.get(field)
        if isinstance(condition, dict) and "$exists" in condition:
            if (field in doc) != bool(condition["$exists"]):
                return False
        elif isinstance(condition, dict) and "$ne" in condition:
            if value == condition["$ne"]:
                return False
        elif isinstance(condition, dict) and "$in" in condition:
            if value not in condition["$in"]:
                return False
        elif isinstance(condition, dict) and "$gt" in condition:
            if value is None or not value > condition["$gt"]:
                return False
        elif isinstance(condition, dict) and "$lt" in condition:
            if value is None or not value < condition["$lt"]:
                return False
        elif value != condition:
            return False
    return True


def _sort(docs: list[dict[str, Any]], sort: list[tuple[str, int]] | None) -> list[dict[str, Any]]:
    for field, direction in reversed(sort or []):
        # MongoDB orders null before any value
        docs = sorted(docs, key=lambda d: (d.get(field) is not None, d.get(field)), reverse=direction < 0)
    return docs


@dataclass
class _Result:
    upserted_count: int = 0
    matched_count: int = 0
    modified_count: int = 0
    deleted_count: int = 0


class _Cursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self._docs = docs

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        return self._docs[:length] if length else self._docs


class FakeCollection:
    def __init__(self, database: FakeDatabase, name: str):
        self._database = database
        self.name = name
        self.docs: list[dict[str, Any]] = []
        self.indexes: dict[str, dict[str, Any]] = {}
        self._next_id = 1

    async def create_indexes(self, models: list[Any]) -> list[str]:
        self._database.check(self.name, "create_indexes")
        for model in models:
            doc = model.document
            self.indexes[doc["name"]] = doc
        return [m.document["name"] for m in models]

    async def bulk_write(self, ops: list[Any], ordered: bool = True) -> _Result:
        self._database.check(self.name, "bulk_write")
        result = _Result()
        for op in ops:
            query, update, upsert = _bson(op._filter), _bson(op._doc), op._upsert
            existing = next((d for d in self.docs if _matches(d, query)), None)
            if existing is not None:
                result.matched_count += 1
                updated = {**existing, **update.get("$set", {})}
                if updated != existing:
                    result.modified_count += 1
                self._replace(existing, updated)
            elif upsert:
                result.upserted_count += 1
                new = {"_id": self._next_id, **query, **update.get("$setOnInsert", {}), **update.get("$set", {})}
                self._next_id += 1
                self._replace(None, new)
        return result

    async def update_many(self, query: dict[str, Any], update: dict[str, Any]) -> _Result:
        self._database.check(self.name, "update_many")
        query, update = _bson(query), _bson(update)
        result = _Result()
        for doc in [d for d in self.docs if _matches(d, query)]:
            result.matched_count += 1
            updated = {**doc, **update["$set"]}
            if updated != doc:
                result.modified_count += 1
            self._replace(doc, updated)
        return result

    async def delete_many(self, query: dict[str, Any]) -> _Result:
        self._database.check(self.name, "delete_many")
        query = _bson(query)
        doomed = [d for d in self.docs if _matches(d, query)]
        self.docs = [d for d in self.docs if not any(d is x for x in doomed)]
        return _Result(deleted_count=len(doomed))

    async def distinct(self, field: str, query: dict[str, Any]) -> list[Any]:
        self._database.check(self.name, "distinct")
        query = _bson(query)
        return sorted({d.get(field) for d in self.docs if _matches(d, query)})

    async def insert_one(self, doc: dict[str, Any]) -> None:
        self._database.check(self.name, "insert_one")
        self._replace(None, {"_id": self._next_id, **_bson(doc)})
        self._next_id += 1

    async def find_one(self, query: dict[str, Any], sort: list[tuple[str, int]] | None = None) -> dict[str, Any] | None:
        self._database.check(self.name, "find_one")
        docs = _sort([d for d in self.docs if _matches(d, _bson(query))], sort)
        return copy.deepcopy(docs[0]) if docs else None

    async def find_one_and_update(self, query: dict[str, Any], update: dict[str, Any], upsert: bool = False,
                                  return_document: Any = False) -> dict[str, Any] | None:
        """return_document: pymongo.ReturnDocument.AFTER (True) or BEFORE (False)."""
        self._database.check(self.name, "find_one_and_update")
        _CLOCK[0] = self._database.clock
        query = _bson(query)
        update = {"$set": self._pipeline(update)} if isinstance(update, list) else _bson(update)
        existing = next((d for d in self.docs if _matches(d, query)), None)
        if existing is not None:
            updated = {**existing, **update.get("$set", {})}
            self._replace(existing, updated)
            return copy.deepcopy(updated if return_document else existing)
        if not upsert:
            return None
        plain = {k: v for k, v in query.items() if not isinstance(v, dict) and not k.startswith("$")}
        new = {"_id": self._next_id, **plain, **update.get("$setOnInsert", {}), **update.get("$set", {})}
        self._replace(None, new)
        self._next_id += 1
        return copy.deepcopy(_bson(new)) if return_document else None

    async def find_one_and_delete(self, query: dict[str, Any]) -> dict[str, Any] | None:
        self._database.check(self.name, "find_one_and_delete")
        query = _bson(query)
        doc = next((d for d in self.docs if _matches(d, query)), None)
        if doc is not None:
            self.docs = [d for d in self.docs if d is not doc]
        return copy.deepcopy(doc)

    async def update_one(self, query: dict[str, Any], update: dict[str, Any]) -> _Result:
        self._database.check(self.name, "update_one")
        query, update = _bson(query), _bson(update)
        doc = next((d for d in self.docs if _matches(d, query)), None)
        if doc is None:
            return _Result()
        updated = {**doc, **update.get("$set", {})}
        self._replace(doc, updated)
        return _Result(matched_count=1, modified_count=int(updated != doc))

    async def delete_one(self, query: dict[str, Any]) -> _Result:
        self._database.check(self.name, "delete_one")
        query = _bson(query)
        doc = next((d for d in self.docs if _matches(d, query)), None)
        if doc is None:
            return _Result()
        self.docs = [d for d in self.docs if d is not doc]
        return _Result(deleted_count=1)

    def find(self, query: dict[str, Any], sort: list[tuple[str, int]] | None = None) -> _Cursor:
        self._database.check(self.name, "find")
        return _Cursor(copy.deepcopy(_sort([d for d in self.docs if _matches(d, _bson(query))], sort)))

    def _pipeline(self, stages: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for stage in stages:
            [(op, fields)] = stage.items()
            if op != "$set":
                raise NotImplementedError(f"fake pipelines support only $set, not {op}")
            for key, value in fields.items():
                if value == "$$NOW":
                    out[key] = self._database.clock()
                elif isinstance(value, dict) and set(value) == {"$literal"}:
                    out[key] = value["$literal"]
                elif isinstance(value, str) and value.startswith("$") or isinstance(value, dict):
                    raise NotImplementedError(f"fake pipelines do not evaluate {value!r}; wrap literals in $literal")
                else:
                    out[key] = value
        return _bson(out)

    def _replace(self, old: dict[str, Any] | None, new: dict[str, Any]) -> None:
        new = _bson(new)
        for index in self.indexes.values():
            if not index.get("unique"):
                continue
            key = [new.get(f) for f in index["key"]]
            if any(d is not old and [d.get(f) for f in index["key"]] == key for d in self.docs):
                raise DuplicateKeyError(f"E11000 duplicate key error index: {index['name']}")
        if old is None:
            self.docs.append(new)
        else:
            self.docs[self.docs.index(old)] = new


class FakeDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, FakeCollection] = {}
        self.failure: PyMongoError | None = None  # set to make every operation raise
        self.fail_on: dict[str, PyMongoError] = {}  # "collection.method" -> error
        self.clock: Callable[[], datetime] = _db_now  # the database server's clock ($$NOW), naive UTC
        self.before: dict[str, Callable[[], None]] = {}  # "collection.method" -> hook run before the operation

    def check(self, collection: str = "", method: str = "") -> None:
        hook = self.before.pop(f"{collection}.{method}", None)
        if hook is not None:
            hook()  # lets a test interleave another operation (a race) right before this one
        _CLOCK[0] = self.clock
        if self.failure is not None:
            raise self.failure
        if f"{collection}.{method}" in self.fail_on:
            raise self.fail_on[f"{collection}.{method}"]

    async def command(self, name: str) -> dict[str, Any]:
        self.check("$cmd", name)
        if name != "hello":
            raise NotImplementedError(f"fake command {name}")
        return {"isWritablePrimary": True, "localTime": self.clock()}

    def __getitem__(self, name: str) -> FakeCollection:
        return self._collections.setdefault(name, FakeCollection(self, name))

    def __getattr__(self, name: str) -> FakeCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        return {name: copy.deepcopy(c.docs) for name, c in self._collections.items()}
