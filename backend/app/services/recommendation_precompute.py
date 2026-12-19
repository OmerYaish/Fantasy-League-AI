"""Prepare the recommendation predictions ahead of use (`python -m app.cli precompute-recommendations`).

The same path as the first request of the recommendations endpoint, run on purpose before an evaluation session:
the endpoint's own gate (the upcoming matchday while its transfer window is open, Sport5's approved selection), its
cache key, then PredictionCache with the shared store: take the build lease, build the selected model's table with
the production builder, publish it to `recommendation_prediction_cache`. Nothing else is written, and nothing is
written at all without `publish=True` (a dry run builds in memory and reports what would be published).

Only the squad-independent table (player id -> expected points) is prepared. Recommendations are still computed per
request from each draft and slot.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from app.services.recommendation_predictions import (MAX_AGE, InputStamps, PredictionCache, SharedPredictions,
                                                     build_predictions, shared_id, source_key)


class PrecomputeRefused(Exception):
    """Nothing to prepare (or not allowed now); `reason` is a short code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


async def precompute(db, now: datetime, publish: bool, builder=build_predictions) -> dict[str, Any]:
    from app.api.recommendations import NotOpen, open_round
    from app.repositories.fantasy import FantasyRepository

    repo = FantasyRepository(db)
    season = await repo.latest_season()
    if season is None:
        raise PrecomputeRefused("no_season")
    try:
        deadline = open_round(season, await repo.fixtures(season.id), now)
    except NotOpen as exc:
        raise PrecomputeRefused(exc.reason) from None
    selection = await repo.selection(season)
    if not selection.available:
        raise PrecomputeRefused("selection_unavailable")
    key = await source_key(db, season.id, deadline, (selection.meta() or {}).get("snapshot_id"))
    inputs = InputStamps(db)
    shared = SharedPredictions(db, inputs=inputs, verify_always=True) if publish else None
    existing = await shared.load(key, now) if shared is not None else None
    started = time.perf_counter()
    if existing is not None:
        table, built = existing, False
    else:
        table = await PredictionCache(builder, inputs).get(repo, key, deadline, now, shared)
        built = True
    stored = await shared.load(key, now) if shared is not None else None  # read back what instances will see
    if shared is not None and (stored is None or stored.values != table.values):
        raise PrecomputeRefused("publish_not_confirmed")
    return {
        "season_id": key.season_id, "round_id": key.round_id, "deadline": key.deadline.isoformat(),
        "capture_id": key.capture_id, "selection_id": key.selection_id, "document_id": shared_id(key),
        "players": len(table.values), "model_version": table.model_version, "built_at": table.built_at.isoformat(),
        "stamp": table.stamp[:12], "time_stable": table.time_stable,
        "valid_until": (key.deadline if table.time_stable and table.stamp else min(table.built_at + MAX_AGE, key.deadline)).isoformat()
        + (" (or until an input changes)" if table.time_stable and table.stamp else ""),
        "built": built, "published": publish and built, "already_published": existing is not None,
        "seconds": round(time.perf_counter() - started, 1),
    }
