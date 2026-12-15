"""Read-only league standings from stored team results, never from player-point reconstruction.

Membership join times do not limit scores. Immutable round entries determine participation; completed
eligible rounds and rounds whose results are being published determine missing coverage.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from app.core.canonical import canonical_sha256
from app.models.fantasy import Season
from app.repositories.fantasy import FantasyRepository
from app.repositories.leagues import LeagueError, LeagueStore
from app.repositories.observed_locks import ObservedLocks
from app.repositories.scoring import RESULTS
from app.repositories.teams import SAVED, TEAMS, TeamRecord
from app.services.deadlines import DeadlineUnverifiable
from app.services.round_entries import LockedSquad, moved_after_lock, squad_for_round
from app.services.squad_window import FeedDeadline, MatchdayTimes, matchday_schedule

log = logging.getLogger(__name__)
RESULT_FIELDS = {key: 1 for key in ("user_id", "team_id", "season_id", "round_id", "status", "total",
                                   "entry", "revision", "computed_at")}


def result_points(result: dict[str, Any], team_id: Any, locked: LockedSquad) -> tuple[str, int | None]:
    """Validate a stored result against its eligible round entry without recalculating points."""
    entry = result.get("entry") or {}
    if (result.get("team_id") != team_id or entry.get("round_id") != locked.entry_round_id
            or entry.get("version") != locked.team_version or entry.get("squad_hash") != canonical_sha256(locked.squad)):
        log.warning("league result does not match its eligible round entry")
        return "unavailable", None
    status, total = result.get("status"), result.get("total")
    if status == "incomplete":
        return "incomplete", None
    if status in ("final", "provisional") and isinstance(total, int) and not isinstance(total, bool):
        return "scored", total
    log.warning("league result has an invalid status or total")
    return "unavailable", None


def _rank(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    entries.sort(key=lambda e: (e["points"] is None, -(e["points"] if e["points"] is not None else 0),
                                (e["team_name"] or "").casefold(), e["member_id"]))
    frequencies = Counter(e["points"] for e in entries if e["points"] is not None)
    positions: dict[int, int] = {}
    for index, entry in enumerate(entries):
        points = entry["points"]
        if points is not None:
            positions.setdefault(points, index + 1)
        entry["rank"] = positions.get(points)
        entry["tied"] = points is not None and frequencies[points] > 1
    return entries


async def _schedule(repo: FantasyRepository, db: Any, season: Season,
                    now: datetime) -> tuple[list[MatchdayTimes], set[int]]:
    round_ids = {r.id for r in season.rounds}
    try:
        matchdays, _ = matchday_schedule(season.rounds, await repo.fixtures(season.id), now,
                                         FeedDeadline.of_season(season))
    except DeadlineUnverifiable:
        log.warning("league standings schedule unverifiable")
        matchdays = []
    try:
        seen = await ObservedLocks(db).observed(season.id)
    except (KeyError, TypeError, ValueError, AttributeError):
        log.warning("league standings observed-lock evidence unverifiable")
        return matchdays, round_ids
    unverified = (round_ids - {m.round_id for m in matchdays}) | {
        m.round_id for m in moved_after_lock(matchdays, seen, now)}
    return matchdays, unverified


def _require_locked(round_id: int, matchdays: list[MatchdayTimes], unverified: set[int], now: datetime) -> None:
    target = next((m for m in matchdays if m.round_id == round_id), None)
    if target is None or round_id in unverified:
        raise LeagueError("standings_unavailable")
    if target.locks_at > now:
        raise LeagueError("standings_locked")


async def standings(store: LeagueStore, league_id: Any, user_id: Any, now: datetime,
                    round_id: int | None = None) -> dict[str, Any]:
    league = await store.authorized(league_id, user_id)
    members = await store.roster(league)
    db, season_id = store.db, league["season_id"]
    repo = FantasyRepository(db)
    seasons = await repo.documents("seasons", {"id": season_id})
    if len(seasons) != 1:
        log.warning("league season metadata unavailable")
        raise LeagueError("standings_unavailable")
    rounds = await repo.documents("rounds", {"season_id": season_id})
    try:
        season = Season.model_validate({**seasons[0], "rounds": rounds})
    except ValidationError as exc:
        log.warning("league season metadata invalid")
        raise LeagueError("standings_unavailable") from exc
    round_ids = {r.id for r in season.rounds}
    if round_id is not None and round_id not in round_ids:
        raise LeagueError("round_not_found")
    matchdays, unverified = await _schedule(repo, db, season, now)
    if round_id is not None:
        _require_locked(round_id, matchdays, unverified, now)
    by_round = {m.round_id: m for m in matchdays}
    user_ids = [m["user_id"] for m in members]
    profiles = {u["_id"]: u for u in await db["users"].find({"_id": {"$in": user_ids}},
                                                          {"display_name": 1}).to_list()}
    team_docs = {t["user_id"]: t for t in await db[TEAMS].find(
        {"user_id": {"$in": user_ids}, "season_id": season_id, **SAVED}).to_list()}
    records = await db[RESULTS].find({"user_id": {"$in": user_ids}, "season_id": season_id},
                                    RESULT_FIELDS).to_list()
    results = {(d["user_id"], d["round_id"]): d for d in records}
    teams: dict[Any, TeamRecord] = {}
    for uid, doc in team_docs.items():
        try:
            teams[uid] = TeamRecord.from_doc(doc)
        except (KeyError, TypeError, ValueError):
            log.warning("league member round-entry metadata invalid")

    eligible: dict[tuple[Any, int], LockedSquad] = {}
    published: set[int] = set()
    for uid, team in teams.items():
        for m in matchdays:
            if m.locks_at > now or m.round_id in unverified:
                continue
            locked = squad_for_round(team, matchdays, m.round_id)
            if locked is not None:
                eligible[uid, m.round_id] = locked
                if (uid, m.round_id) in results:
                    published.add(m.round_id)

    entries = []
    ordered = sorted(season.rounds, key=lambda r: (r.index is None, r.index if r.index is not None else r.id, r.id))
    for member in members:
        uid = member["user_id"]
        team = teams.get(uid)
        eligibility_verified = team is not None and bool(team.rounds) and not (set(team.rounds) - round_ids)
        values = []
        for r in ordered:
            m = by_round.get(r.id)
            locked = eligible.get((uid, r.id))
            result = results.get((uid, r.id))
            state, points = _round_value(r.id, m, locked, result, team_docs.get(uid), now, published,
                                         unverified, eligibility_verified)
            values.append({"round_id": r.id, "round_index": r.index, "state": state, "points": points})
        scored = [v for v in values if v["state"] == "scored"]
        pending = [v for v in values if v["state"] in ("awaiting_score", "incomplete", "unavailable")]
        known = sum(v["points"] for v in scored) if scored else None
        verified = not unverified and bool(round_ids) and eligibility_verified
        complete = verified and not pending and known is not None
        total = known if complete else None
        overall_state = ("complete" if complete else "partial" if known is not None else
                         "unavailable" if not verified else "pending" if pending else "not_scored")
        selected = next((v for v in values if v["round_id"] == round_id), None)
        entries.append({
            "member_id": str(member["_id"]), "team_name": team_docs.get(uid, {}).get("name"),
            "manager_name": profiles.get(uid, {}).get("display_name"), "is_current_user": uid == user_id,
            "total_points": total, "known_total": known, "score_state": overall_state,
            "points": total if round_id is None else selected["points"],
            "coverage": {"verified": verified, "counted_rounds": len(scored),
                         "awaiting_round_ids": [v["round_id"] for v in values if v["state"] == "awaiting_score"],
                         "incomplete_round_ids": [v["round_id"] for v in values if v["state"] == "incomplete"],
                         "unavailable_round_ids": [v["round_id"] for v in values if v["state"] == "unavailable"]},
            "rounds": values,
        })
    # Do not publish stale deadlines or a stale roster after loading the bounded read set.
    checked, checked_unverified = await _schedule(repo, db, season, now)
    if round_id is not None:
        _require_locked(round_id, checked, checked_unverified, now)
    if (checked_unverified != unverified
            or [(m.round_id, m.index, m.locks_at) for m in checked] !=
            [(m.round_id, m.index, m.locks_at) for m in matchdays]):
        raise LeagueError("standings_unavailable")
    current = await store.authorized(league_id, user_id)
    if current["revision"] != league["revision"]:
        raise LeagueError("membership_conflict")
    return {"league_id": str(league_id), "season_id": season_id, "round_id": round_id,
            "server_time": now.isoformat(), "schedule_verified": not unverified and bool(round_ids),
            "coverage_verified": not unverified and bool(round_ids) and all(e["coverage"]["verified"] for e in entries),
            "available_rounds": [
                {"round_id": r.id, "round_index": r.index, "locked_at": by_round[r.id].locks_at.isoformat()}
                for r in ordered if r.id not in unverified and r.id in by_round and by_round[r.id].locks_at <= now],
            "entries": _rank(entries)}


def _round_value(round_id: int, m: MatchdayTimes | None, locked: LockedSquad | None,
                 result: dict[str, Any] | None, team_doc: dict[str, Any] | None, now: datetime,
                 published: set[int], unverified: set[int], eligibility_verified: bool) -> tuple[str, int | None]:
    if round_id in unverified or m is None:
        return "unavailable", None
    if m.locks_at > now:
        return "upcoming", None
    if not eligibility_verified:
        return "unavailable", None
    if locked is None:
        if result is not None:
            log.warning("league result ignored: no eligible squad for its round")
        return "not_entered", None
    if result is not None:
        return result_points(result, team_doc["_id"], locked)
    if m.completed_at is not None or round_id in published:
        return "awaiting_score", None
    return "in_progress", None
