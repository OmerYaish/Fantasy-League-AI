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
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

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

    async def get(self, repo, key: SourceKey, deadline: RoundDeadline, now: datetime) -> PredictionTable:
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
            try:
                payload = await self._builder(repo, deadline, now)
                self._table = table_from_payload(payload, key, now)
            except Exception as exc:  # never served from another model or an old table
                self._table = None
                reason = exc.reason if isinstance(exc, PredictionsUnavailable) else "inference_failed"
                log.warning("recommendation predictions failed (%s): %s: %s", reason, type(exc).__name__, exc)
                self._failure = (key, now, reason)
                raise PredictionsUnavailable(reason, type(exc).__name__) from exc
            self._failure = None
            return self._table

    def _raise_recent_failure(self, key: SourceKey, now: datetime) -> None:
        if self._failure is not None:
            failed_key, at, reason = self._failure
            if failed_key == key and now - at < FAILURE_HOLD:
                raise PredictionsUnavailable(reason, "recent failure")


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
