"""Pre-deadline expected points of the selected model for the upcoming matchday, for ranking recommendations only.

Model: `gb_v4_two_stage_historical_labels_v1` (app/prediction/historical_labels.py), and only that model: there is
no fallback to another model. Predictions are made exactly like a prospective freeze (app/prediction/freeze.py
`build_freeze`): the round's latest pool capture before its deadline, features built in memory from data before the
round's cutoff, training on matchdays completed before the prediction time, the approved Sport5 selection. The
payload is built in memory and kept in this process only: nothing is written to MongoDB or to `freezes/`.

Validity. A table is used only while all of these still hold, else it is rebuilt (or the request is refused):
  - it is for Sport5's current round, whose deadline (from the stored schedule, the one the squad window uses) has
    not passed; after the deadline no prediction is made or served (no post-deadline information);
  - the round's latest pool capture and the approved selection snapshot are the ones it was built from;
  - it is at most MAX_AGE old (training data can change between deadlines, e.g. official corrections);
  - its model block is the selected model: registry name, `+historical_labels_v1` version, the registered Two-Stage
    configuration fingerprint, label policy historical_labels_v1 and no feature policy.
A build takes about 30 seconds; one build runs at a time and concurrent requests wait for it. A failed build is
remembered for FAILURE_HOLD for the same inputs: requests during that time (including those that were waiting for the
failed build) are told "unavailable" at once instead of each starting another 30-second build.

Shared tables (optional, `recommendations_shared_cache`). On serverless hosting every new instance starts with an
empty process, so each would repeat the build. With the shared cache on, a built table is also published to MongoDB
(collection `recommendation_prediction_cache`, one document per inputs) and any instance whose own table is missing
or stale first looks there. The table is squad-independent (player id -> expected points of the selected model), so
sharing it changes no recommendation: every request still filters and ranks its own draft. A shared table is used
only under exactly the validity rules above (same inputs, model block, at most MAX_AGE old, before the deadline). A
lease document makes one instance build while the others wait for its result; a failed build is shared as a failure
for FAILURE_HOLD. Database errors in the shared cache never block a request: the instance builds on its own.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pymongo import ASCENDING, IndexModel
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.prediction.gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS
from app.prediction.historical_labels import BASE_MODEL, LABEL_POLICY, MODEL_ID
from app.services.deadlines import RoundDeadline, from_mongo_utc

log = logging.getLogger(__name__)
MAX_AGE = timedelta(hours=6)
FAILURE_HOLD = timedelta(minutes=5)


class PredictionsUnavailable(Exception):
    """No valid predictions of the selected model for the upcoming matchday (the reason is a short code)."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True)
class SourceKey:
    season_id: int
    round_id: int
    deadline: datetime
    capture_id: str | None
    selection_id: str | None


@dataclass(frozen=True)
class PredictionTable:
    key: SourceKey
    built_at: datetime
    model_id: str
    model_version: str
    config_fingerprint: str
    inputs_sha256: str
    values: dict[int, float] = field(repr=False)  # player id -> expected points (server-side only)

    def fresh(self, key: SourceKey, now: datetime) -> bool:
        return self.key == key and now - self.built_at <= MAX_AGE and now < key.deadline


def expected_version() -> tuple[str, str]:
    """(version suffix, config fingerprint) the selected model must report."""
    return f"+{LABEL_POLICY}", GB_EXPERIMENTS[BASE_MODEL].fingerprint


def table_from_payload(payload: dict[str, Any], key: SourceKey, built_at: datetime) -> PredictionTable:
    """Checks the freeze-shaped payload is the selected model's, for the expected round, then keeps its values."""
    if (payload.get("season_id"), payload.get("round_id")) != (key.season_id, key.round_id):
        raise PredictionsUnavailable("wrong_round", f"payload for {payload.get('round_id')}, expected {key.round_id}")
    block = (payload.get("models") or {}).get(MODEL_ID)
    if block is None or block.get("name") != MODEL_ID:
        raise PredictionsUnavailable("model_missing", MODEL_ID)
    suffix, fingerprint = expected_version()
    summary = block.get("fit_summary") or {}
    if (not str(block.get("version", "")).endswith(suffix) or block.get("config_fingerprint") != fingerprint
            or summary.get("label_policy") != LABEL_POLICY or summary.get("feature_policy") is not None):
        raise PredictionsUnavailable("model_mismatch", f"{block.get('version')} / {block.get('config_fingerprint')}")
    values = {int(r["player_id"]): float(r["expected_points"]) for r in block.get("predictions") or []
              if not r.get("abstained") and r.get("expected_points") is not None}
    if not values:
        raise PredictionsUnavailable("no_predictions")
    return PredictionTable(key, built_at, MODEL_ID, block["version"], block["config_fingerprint"],
                           (payload.get("fingerprints") or {}).get("inputs_sha256", ""), values)


async def source_key(db, season_id: int, deadline: RoundDeadline, selection_id: str | None) -> SourceKey:
    """Cheap identity of the inputs: the round's latest valid-looking pool capture before the deadline."""
    capture_id = None
    cursor = db["pool_captures"].find({"season_id": season_id, "round_id": deadline.round_id},
                                      {"capture_id": 1, "captured_at": 1, "_id": 0})
    best = None
    for c in await cursor.to_list():
        at = from_mongo_utc(c.get("captured_at"))
        if at is not None and at < deadline.deadline and (best is None or (at, c["capture_id"]) > best):
            best = (at, c["capture_id"])
    if best is not None:
        capture_id = best[1]
    return SourceKey(season_id, deadline.round_id, deadline.deadline, capture_id, selection_id)


class PredictionCache:
    """One table per process; rebuilt when its inputs change. `builder(repo, deadline, now) -> payload`."""

    def __init__(self, builder):
        self._builder = builder
        self._table: PredictionTable | None = None
        self._failure: tuple[SourceKey, datetime, str] | None = None  # (inputs, when, reason) of the last failed build
        self._lock = asyncio.Lock()

    @property
    def table(self) -> PredictionTable | None:
        return self._table

    async def get(self, repo, key: SourceKey, deadline: RoundDeadline, now: datetime,
                  shared: SharedPredictions | None = None) -> PredictionTable:
        if deadline.passed(now):
            raise PredictionsUnavailable("deadline_passed")
        table = self._table
        if table is not None and table.fresh(key, now):
            return table
        self._raise_recent_failure(key, now)
        async with self._lock:
            table = self._table
            if table is not None and table.fresh(key, now):
                return table
            self._raise_recent_failure(key, now)  # the build this request waited for failed
            if shared is not None:
                table = await shared.wait_or_claim(key, now)  # another instance's table, or None: build it here
                if table is not None:
                    self._table, self._failure = table, None
                    return table
            try:
                payload = await self._builder(repo, deadline, now)
                self._table = table_from_payload(payload, key, now)
            except Exception as exc:  # never served from another model or an old table
                self._table = None
                reason = exc.reason if isinstance(exc, PredictionsUnavailable) else "inference_failed"
                log.warning("recommendation predictions failed (%s): %s: %s", reason, type(exc).__name__, exc)
                self._failure = (key, now, reason)
                if shared is not None:
                    await shared.fail(key, reason)
                raise PredictionsUnavailable(reason, type(exc).__name__) from exc
            self._failure = None
            if shared is not None:
                await shared.publish(self._table)
            return self._table

    def _raise_recent_failure(self, key: SourceKey, now: datetime) -> None:
        if self._failure is not None:
            failed_key, at, reason = self._failure
            if failed_key == key and now - at < FAILURE_HOLD:
                raise PredictionsUnavailable(reason, "recent failure")


SHARED_COLLECTION = "recommendation_prediction_cache"
SHARED_INDEXES = [IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl")]
LEASE = timedelta(minutes=4)  # longer than a build on one vCPU, shorter than the function's 300 s limit
POLL = timedelta(seconds=2)
MAX_WAIT = timedelta(seconds=200)
_shared_indexes_ready = False


def shared_id(key: SourceKey) -> str:
    """One document per inputs and model configuration."""
    _, fingerprint = expected_version()
    return (f"{MODEL_ID}:{fingerprint}:{key.season_id}:{key.round_id}:{int(key.deadline.timestamp())}:"
            f"{key.capture_id}:{key.selection_id}")


class SharedPredictions:
    """The MongoDB side of the shared cache for one request (see the module docstring). Every method fails soft:
    a database error is logged and the caller carries on as if the cache were off."""

    def __init__(self, db, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep):
        self._collection = db[SHARED_COLLECTION]
        self._clock = clock
        self._sleep = sleep
        self._owner = uuid.uuid4().hex  # this request's lease, if it gets one

    async def _ensure_indexes(self) -> None:
        global _shared_indexes_ready
        if not _shared_indexes_ready:
            await self._collection.create_indexes(SHARED_INDEXES)
            _shared_indexes_ready = True

    async def load(self, key: SourceKey, now: datetime) -> PredictionTable | None:
        """The published table for these inputs if it is still valid by the same rules as a local one."""
        doc = await self._collection.find_one({"_id": shared_id(key)})
        if doc is None or doc.get("kind") != "table":
            return None
        suffix, fingerprint = expected_version()
        built_at = from_mongo_utc(doc.get("built_at"))
        same_inputs = ((doc.get("season_id"), doc.get("round_id"), doc.get("capture_id"), doc.get("selection_id"))
                       == (key.season_id, key.round_id, key.capture_id, key.selection_id)
                       and from_mongo_utc(doc.get("deadline")) == key.deadline)
        same_model = (doc.get("model_id") == MODEL_ID and str(doc.get("model_version", "")).endswith(suffix)
                      and doc.get("config_fingerprint") == fingerprint)
        values = {int(pid): float(v) for pid, v in doc.get("values") or []}
        if not (same_inputs and same_model and built_at is not None and values):
            return None
        table = PredictionTable(key, built_at, MODEL_ID, doc["model_version"], doc["config_fingerprint"],
                                doc.get("inputs_sha256", ""), values)
        return table if table.fresh(key, now) and built_at <= now + POLL else None

    async def _claim(self, key: SourceKey) -> tuple[bool, dict | None]:
        """Takes the build lease unless another live one exists: (True, None), or (False, that lease)."""
        lease_id, at = shared_id(key) + ":lease", self._clock()
        try:
            await self._collection.find_one_and_update(
                {"_id": lease_id, "expires_at": {"$lte": at}},
                {"$set": {"kind": "lease", "status": "building", "owner": self._owner, "expires_at": at + LEASE}},
                upsert=True)
            return True, None
        except DuplicateKeyError:  # a live lease exists (the filter missed it, so the upsert collided)
            return False, await self._collection.find_one({"_id": lease_id})

    async def wait_or_claim(self, key: SourceKey, now: datetime) -> PredictionTable | None:
        """A valid shared table (waiting while another instance builds it), or None once this request holds the lease
        and should build. Raises PredictionsUnavailable for a shared recent failure or after MAX_WAIT."""
        give_up = self._clock() + MAX_WAIT
        try:
            await self._ensure_indexes()
            while True:
                table = await self.load(key, now)
                if table is not None:
                    return table
                claimed, lease = await self._claim(key)
                if claimed:
                    return None
                if lease is not None and lease.get("status") == "failed":
                    raise PredictionsUnavailable(lease.get("reason") or "inference_failed", "shared recent failure")
                if self._clock() >= give_up:
                    raise PredictionsUnavailable("predictions_pending")
                await self._sleep(POLL.total_seconds())
        except PyMongoError as exc:
            log.warning("shared recommendation cache unavailable, building locally: %s", type(exc).__name__)
            return None

    async def publish(self, table: PredictionTable) -> None:
        """Publishes a complete table in one document write (readers never see part of it), then ends the lease."""
        key = table.key
        doc = {"kind": "table", "season_id": key.season_id, "round_id": key.round_id, "deadline": key.deadline,
               "capture_id": key.capture_id, "selection_id": key.selection_id, "model_id": table.model_id,
               "model_version": table.model_version, "config_fingerprint": table.config_fingerprint,
               "inputs_sha256": table.inputs_sha256, "built_at": table.built_at,
               "expires_at": min(table.built_at + MAX_AGE, key.deadline),
               "values": [[pid, v] for pid, v in sorted(table.values.items())]}
        try:
            await self._collection.replace_one({"_id": shared_id(key)}, doc, upsert=True)
            await self._collection.delete_one({"_id": shared_id(key) + ":lease", "owner": self._owner})
        except PyMongoError as exc:
            log.warning("could not publish recommendation predictions: %s", type(exc).__name__)

    async def fail(self, key: SourceKey, reason: str) -> None:
        """Turns this request's lease into a shared failure, so other instances wait out FAILURE_HOLD too."""
        try:
            await self._collection.update_one(
                {"_id": shared_id(key) + ":lease", "owner": self._owner},
                {"$set": {"status": "failed", "reason": reason, "expires_at": self._clock() + FAILURE_HOLD}})
        except PyMongoError as exc:
            log.warning("could not share a recommendation build failure: %s", type(exc).__name__)


async def build_predictions(repo, deadline: RoundDeadline, now: datetime) -> dict[str, Any]:
    """The production builder: the freeze pipeline in memory, for the selected model only. Fitting is CPU-bound
    (about 30 seconds), so it runs in a worker thread with its own event loop and database client; the API's event
    loop keeps serving requests meanwhile. `repo` is unused (kept for the builder signature)."""
    return await asyncio.to_thread(_build_in_thread, deadline, now)


def _build_in_thread(deadline: RoundDeadline, now: datetime) -> dict[str, Any]:
    from app.core.config import settings
    from app.core.database import create_client
    from app.prediction.freeze import FreezeError, build_freeze
    from app.repositories.fantasy import FantasyRepository

    async def run() -> dict[str, Any]:
        mongo = create_client(settings)
        if mongo is None:
            raise PredictionsUnavailable("database_unavailable")
        try:
            repo = FantasyRepository(mongo[settings.mongodb_database])
            season = await repo.latest_season()
            rnd = next((r for r in season.rounds if r.id == deadline.round_id), None) if season else None
            if rnd is None:
                raise PredictionsUnavailable("round_unknown", str(deadline.round_id))
            try:
                return await build_freeze(repo, season.id, rnd.index, [MODEL_ID], deadline, now,
                                          {"kind": "stored_schedule", "note": "in-memory recommendation predictions"})
            except FreezeError as exc:
                raise PredictionsUnavailable("predictions_unverifiable", str(exc)) from exc
        finally:
            await mongo.close()

    return asyncio.run(run())
