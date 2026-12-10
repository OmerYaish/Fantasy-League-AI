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

import logging
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.auth import NO_STORE, Now
from app.api.teams import Repo, current_season, feed_deadline
from app.models.fantasy import PositionName
from app.services.deadlines import DeadlineUnverifiable, season_round_deadline
from app.services.player_recommendations import (MAX_RECOMMENDATIONS, Slot, SquadInputError, candidates_from,
                                                 check_draft, legal_candidates, rank)
from app.services.recommendation_predictions import PredictionCache, PredictionsUnavailable, build_predictions, source_key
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
        cache = request.app.state.recommendation_predictions = PredictionCache(build_predictions)
    return cache


def unavailable(reason: str) -> JSONResponse:
    return JSONResponse({"status": "unavailable", "reason": reason, "players": []}, headers=NO_STORE)


@router.post("/recommendations")
async def recommendations(body: RecommendationsIn, request: Request, repo: Repo, now: Now) -> JSONResponse:
    season = await current_season(repo)
    fixtures = await repo.fixtures(season.id)
    window = squad_window(season.rounds, fixtures, now, feed_deadline(season))
    if not window.editable or window.next_matchday is None:
        return unavailable("window_locked")
    try:
        deadline = season_round_deadline(season, fixtures)
    except DeadlineUnverifiable:
        return unavailable("deadline_unverifiable")
    if deadline.round_id != window.next_matchday.round_id or deadline.passed(now):
        return unavailable("round_mismatch")

    rules = SquadRules.from_season(season.rules)
    players = await repo.players(season.id)
    selection = await repo.selection(season)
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
        table = await cache.get(repo, key, deadline, now)
    except PredictionsUnavailable as exc:
        log.info("recommendations unavailable: %s", exc)
        return unavailable(exc.reason)
    by_id = {p.id: p for p in players}
    clubs = {t.id: t.name for t in await repo.teams(season.id)}
    chosen = rank(table.values, legal, MAX_RECOMMENDATIONS)
    return JSONResponse({"status": "ok", "round_id": deadline.round_id, "players": [
        {"player_id": pid, "name": by_id[pid].name, "team_id": by_id[pid].team_id, "club": clubs.get(by_id[pid].team_id),
         "position": by_id[pid].position, "price": by_id[pid].price} for pid in chosen]}, headers=NO_STORE)


async def warm(app) -> None:
    """Builds the upcoming matchday's predictions in the background at startup, so the first panel does not wait.
    Best effort: any failure is logged and the first request simply builds (or reports unavailable)."""
    from app.repositories.fantasy import FantasyRepository
    from app.services.deadlines import now_utc

    db = getattr(app.state, "db", None)
    if db is None:
        return
    try:
        repo = FantasyRepository(db)
        season = await repo.latest_season()
        if season is None:
            return
        now = now_utc()
        deadline = season_round_deadline(season, await repo.fixtures(season.id))
        if deadline.passed(now):
            return
        selection = await repo.selection(season)
        if not selection.available:
            return
        cache = app.state.recommendation_predictions = getattr(app.state, "recommendation_predictions", None) \
            or PredictionCache(build_predictions)
        await cache.get(repo, await source_key(db, season.id, deadline, selection.meta().get("snapshot_id")), deadline, now)
        log.info("recommendation predictions ready for round %s", deadline.round_id)
    except Exception as exc:  # never affects startup or other endpoints
        log.warning("recommendation warm-up skipped: %s: %s", type(exc).__name__, exc)
