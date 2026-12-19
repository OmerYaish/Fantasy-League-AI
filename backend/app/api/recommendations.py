"""Recommended players for one empty slot of the Add Player panel ("שחקנים מומלצים").

POST /api/recommendations  {"squad": <the current draft, SquadIn>, "slot": {"kind": "starter"|"bench", "position"}}

Public (a guest builds a draft too) and read-only: nothing is stored, no user id is taken. POST only because the
draft is a body. The response carries what the cards show and nothing about the model's values:

    {"status": "ok", "round_id": 291, "players": [{"player_id", "name", "team_id", "club", "position", "price"}...]}
    {"status": "unavailable", "reason": "<code>", "players": []}

Players are listed best first (the selected model's expected points, app/services/recommendation_predictions.py),
up to five, only if adding them is legal and keeps the squad completable (app/services/player_recommendations.py).
Choosing one goes through the client's normal add action and, on save, the server's full validation.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.auth import NO_STORE, Now
from app.api.rate_limit import RECOMMENDATIONS, enforce, limit_settings
from app.api.teams import Repo, current_season, feed_deadline
from app.core.config import Settings
from app.models.fantasy import PositionName
from app.services.deadlines import DeadlineUnverifiable, RoundDeadline, season_round_deadline
from app.services.player_recommendations import (MAX_RECOMMENDATIONS, Slot, SquadInputError, candidates_from,
                                                 check_draft, legal_candidates, rank)
from app.services.recommendation_predictions import (InputStamps, PredictionCache, PredictionsUnavailable,
                                                     SharedPredictions, build_predictions, source_key)
from app.services.squad_rules import SquadIn, SquadRules
from app.services.squad_window import squad_window

router = APIRouter(tags=["recommendations"])
log = logging.getLogger(__name__)


class SlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["starter", "bench"]
    position: PositionName


class RecommendationsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    squad: SquadIn
    slot: SlotIn


def prediction_cache(request: Request) -> PredictionCache:
    cache = getattr(request.app.state, "recommendation_predictions", None)
    if cache is None:
        cache = request.app.state.recommendation_predictions = PredictionCache(build_predictions,
                                                                               InputStamps(request.app.state.db))
    return cache


def unavailable(reason: str) -> JSONResponse:
    return JSONResponse({"status": "unavailable", "reason": reason, "players": []}, headers=NO_STORE)


class NotOpen(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def open_round(season, fixtures, now) -> RoundDeadline:
    """The upcoming matchday's deadline while squads can be edited for it, else NotOpen(reason). The endpoint and
    the start-up warm-up use the same gate, so nothing is built for a matchday no request could use."""
    window = squad_window(season.rounds, fixtures, now, feed_deadline(season))
    if not window.editable or window.next_matchday is None:
        raise NotOpen("window_locked")
    try:
        deadline = season_round_deadline(season, fixtures)
    except DeadlineUnverifiable:
        raise NotOpen("deadline_unverifiable") from None
    if deadline.round_id != window.next_matchday.round_id or deadline.passed(now):
        raise NotOpen("round_mismatch")
    return deadline


@router.post("/recommendations")
async def recommendations(body: RecommendationsIn, request: Request, repo: Repo, now: Now,
                          limits: Annotated[Settings, Depends(limit_settings)]) -> JSONResponse:
    await enforce(request, RECOMMENDATIONS, limits)
    season = await current_season(repo)
    try:
        deadline = open_round(season, await repo.fixtures(season.id), now)
    except NotOpen as exc:
        return unavailable(exc.reason)

    rules = SquadRules.from_season(season.rules)
    # Independent reads, concurrently (one round trip's wait instead of three).
    players, selection, teams = await asyncio.gather(repo.players(season.id), repo.selection(season),
                                                     repo.teams(season.id))
    if not selection.available:
        return unavailable("selection_unavailable")
    known = candidates_from(players, {p.id for p in players})  # every pool player, for budget and club counts
    pool = candidates_from(players, set(selection.selectable_ids(p.id for p in players)))
    try:
        check_draft(body.squad, known, rules)
    except SquadInputError as exc:
        return JSONResponse({"detail": {"code": "invalid_squad", "message": str(exc)}}, status_code=422, headers=NO_STORE)

    slot = Slot(body.slot.kind, body.slot.position)
    legal, _ = legal_candidates(body.squad, slot, pool, rules, known)
    if not legal:
        return JSONResponse({"status": "ok", "round_id": deadline.round_id, "players": []}, headers=NO_STORE)
    cache = prediction_cache(request)
    try:
        key = await source_key(request.app.state.db, season.id, deadline, (selection.meta() or {}).get("snapshot_id"))
        db = request.app.state.db
        shared = SharedPredictions(db, inputs=InputStamps(db)) if limits.recommendations_shared_cache else None
        table = await cache.get(repo, key, deadline, now, shared)
    except PredictionsUnavailable as exc:
        log.info("recommendations unavailable: %s", exc)
        return unavailable(exc.reason)
    by_id = {p.id: p for p in players}
    clubs = {t.id: t.name for t in teams}
    chosen = rank(table.values, legal, MAX_RECOMMENDATIONS)
    return JSONResponse({"status": "ok", "round_id": deadline.round_id, "players": [
        {"player_id": pid, "name": by_id[pid].name, "team_id": by_id[pid].team_id, "club": clubs.get(by_id[pid].team_id),
         "position": by_id[pid].position, "price": by_id[pid].price} for pid in chosen]}, headers=NO_STORE)


WARM_UP_DELAY = 15  # seconds after start-up: the app is serving first, and a quick --reload restart builds nothing


async def warm(app, delay: float = WARM_UP_DELAY) -> None:
    """Builds the upcoming matchday's predictions in the background after start-up, so the first panel does not wait.
    Only while squads can be edited for that matchday (the endpoint's own gate); otherwise nothing is built and the
    first request after the window opens builds. Best effort: a failure is logged and never affects other endpoints."""
    from app.repositories.fantasy import FantasyRepository
    from app.services.deadlines import now_utc

    db = getattr(app.state, "db", None)
    if db is None:
        return
    try:
        await asyncio.sleep(delay)
        repo = FantasyRepository(db)
        season = await repo.latest_season()
        if season is None:
            return
        now = now_utc()
        try:
            deadline = open_round(season, await repo.fixtures(season.id), now)
        except NotOpen as exc:
            log.info("recommendation warm-up skipped: %s", exc.reason)
            return
        selection = await repo.selection(season)
        if not selection.available:
            return
        cache = app.state.recommendation_predictions = getattr(app.state, "recommendation_predictions", None) \
            or PredictionCache(build_predictions, InputStamps(db))
        await cache.get(repo, await source_key(db, season.id, deadline, selection.meta().get("snapshot_id")), deadline, now)
        log.info("recommendation predictions ready for round %s", deadline.round_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # never affects startup or other endpoints
        log.warning("recommendation warm-up skipped: %s: %s", type(exc).__name__, exc)
