"""Private, read-only historical squads. Current editable lineups are never loaded.

The fixture deadline, observed locks and an immutable entry's database commit time must all support
disclosure. Missing scoring data never prevents viewing an eligible squad and never becomes zero.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from app.models.fantasy import Season
from app.repositories.fantasy import FantasyRepository
from app.repositories.leagues import LeagueError, LeagueStore
from app.repositories.observed_locks import ObservedLocks
from app.repositories.scoring import RESULTS
from app.repositories.teams import SAVED, TEAMS, TeamRecord
from app.services.deadlines import DeadlineUnverifiable
from app.services.league_standings import result_points
from app.services.round_entries import LockedSquad, moved_after_lock, squad_for_round
from app.services.squad_rules import SquadIn
from app.services.squad_window import FeedDeadline, MatchdayTimes, matchday_schedule

log = logging.getLogger(__name__)
TEAM_FIELDS = {key: 1 for key in ("name", "season_id", "version", "created_at", "updated_at", "committed_at", "rounds")}
RESULT_FIELDS = {key: 1 for key in ("team_id", "entry", "status", "total", "players")}


class EntryEvidence(BaseModel):
    model_config = ConfigDict(strict=True)
    squad: SquadIn
    version: StrictInt = Field(gt=0)
    committed_at: datetime
    deadline: datetime
    source: Literal["save", "migration"] = "save"


async def _locked_context(repo: FantasyRepository, db: Any, season_id: int, round_id: int,
                          now: datetime) -> tuple[Season, list[MatchdayTimes], MatchdayTimes]:
    docs = await repo.documents("seasons", {"id": season_id})
    if len(docs) != 1:
        raise LeagueError("squad_unavailable")
    try:
        season = Season.model_validate({**docs[0], "rounds": await repo.documents("rounds", {"season_id": season_id})})
        if round_id not in {r.id for r in season.rounds}:
            raise LeagueError("round_not_found")
        matchdays, _ = matchday_schedule(season.rounds, await repo.fixtures(season_id), now, FeedDeadline.of_season(season))
        target = next((m for m in matchdays if m.round_id == round_id), None)
        try:
            seen = await ObservedLocks(db).observed(season_id)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            log.warning("league squad observed-lock evidence cannot be verified")
            raise LeagueError("squad_unavailable") from exc
        if target is None or any(seen[m.round_id] <= target.locks_at
                                 for m in moved_after_lock(matchdays, seen, now)):
            raise LeagueError("squad_unavailable")
        if target.locks_at > now:
            raise LeagueError("round_unlocked")
    except (ValidationError, DeadlineUnverifiable) as exc:
        log.warning("league squad schedule cannot be verified")
        raise LeagueError("squad_unavailable") from exc
    return season, matchdays, target


def _historical_team(doc: dict[str, Any], season: Season) -> TeamRecord:
    try:
        entries = doc.get("rounds") or {}
        if not isinstance(entries, dict) or not entries or any(str(int(key)) != key for key in entries):
            raise ValueError("invalid round entries")
        for value in entries.values():
            EntryEvidence.model_validate(value)
        # TeamRecord's resolver only uses round entries. The editable squad was excluded by projection.
        team = TeamRecord.from_doc({**doc, "squad": {}})
        if set(team.rounds) - {r.id for r in season.rounds}:
            raise ValueError("entry outside the league season")
        for entry in team.rounds.values():
            if entry.committed_at >= entry.deadline:
                raise ValueError("entry committed after its own protected deadline")
        return team
    except (ValidationError, KeyError, TypeError, ValueError, AttributeError) as exc:
        log.warning("league squad entry metadata cannot be verified")
        raise LeagueError("squad_unavailable") from exc


def _squad(locked: LockedSquad) -> SquadIn:
    try:
        squad = SquadIn.model_validate(locked.squad)
        ids = squad.player_ids()
        starters = squad.starter_ids()
        # Historical structure only: never revalidate old players against today's pool, prices or clubs.
        if (len(ids) != 15 or len(set(ids)) != 15 or any(pid <= 0 for pid in ids)
                or len(squad.starters.GK) != 1 or squad.formation() is None
                or squad.captain_id not in starters or squad.vice_captain_id not in starters
                or squad.captain_id == squad.vice_captain_id):
            raise ValueError("invalid historical squad structure")
        return squad
    except (ValidationError, TypeError, ValueError) as exc:
        log.warning("league historical squad structure cannot be verified")
        raise LeagueError("squad_unavailable") from exc


def _points(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _result(doc: dict[str, Any] | None, team_id: Any, locked: LockedSquad, squad: SquadIn) -> dict[str, Any]:
    if doc is None:
        return {"state": "not_scored", "total_points": None, "players": []}
    if not isinstance(doc.get("entry"), dict):
        log.warning("league historical result has invalid entry evidence")
        return {"state": "unavailable", "total_points": None, "players": []}
    state, total = result_points(doc, team_id, locked)
    if state == "unavailable":
        return {"state": state, "total_points": None, "players": []}
    lines = doc.get("players") or []
    ids = set(squad.player_ids())
    if (not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines)
            or any(_points(line.get("player_id")) not in ids for line in lines)
            or any(line.get(key) is not None and _points(line[key]) is None
                   for line in lines for key in ("official_points", "contribution"))
            or len({line.get("player_id") for line in lines}) != len(lines)):
        log.warning("league historical result has invalid player references")
        return {"state": "unavailable", "total_points": None, "players": []}
    return {"state": state, "total_points": total, "players": [
        {"player_id": line["player_id"], "official_points": _points(line.get("official_points")),
         "contribution": _points(line.get("contribution"))} for line in lines]}


async def member_squad(store: LeagueStore, league_id: Any, user_id: Any, member_id: Any,
                       season_id: int, round_id: int, now: datetime) -> dict[str, Any]:
    league = await store.authorized(league_id, user_id)
    if league["season_id"] != season_id:
        raise LeagueError("round_not_found")
    query = {"_id": member_id, "league_id": league_id, "season_id": season_id, "state": "active"}
    member = await store.members.find_one(query)
    if member is None:
        raise LeagueError("member_not_found")
    db, repo = store.db, FantasyRepository(store.db)
    season, matchdays, target = await _locked_context(repo, db, season_id, round_id, now)
    docs = await db[TEAMS].find({"user_id": member["user_id"], "season_id": season_id, **SAVED}, TEAM_FIELDS).to_list()
    if not docs:
        raise LeagueError("squad_not_entered")
    if len(docs) != 1:
        raise LeagueError("squad_unavailable")
    team = _historical_team(docs[0], season)
    locked = squad_for_round(team, matchdays, round_id)
    if locked is None:
        raise LeagueError("squad_not_entered")
    source = team.rounds[locked.entry_round_id]
    if source.deadline is None or source.deadline > now:
        raise LeagueError("squad_unavailable")
    squad = _squad(locked)
    players = await repo.players_by_id(season_id, squad.player_ids())
    clubs = await repo.teams(season_id)
    profiles = await db["users"].find({"_id": member["user_id"]}, {"display_name": 1}).to_list()
    results = await db[RESULTS].find({"user_id": member["user_id"], "season_id": season_id, "round_id": round_id},
                                   RESULT_FIELDS).to_list()
    if len(results) > 1:
        raise LeagueError("squad_unavailable")
    result = _result(results[0] if results else None, docs[0]["_id"], locked, squad)
    # Recheck the disclosure boundary after I/O: a moved deadline or revoked membership cannot publish stale data.
    _, checked, _ = await _locked_context(repo, db, season_id, round_id, now)
    if [(m.round_id, m.index, m.locks_at) for m in checked] != [(m.round_id, m.index, m.locks_at) for m in matchdays]:
        raise LeagueError("squad_unavailable")
    current = await store.authorized(league_id, user_id)
    if await store.members.find_one(query) is None:
        raise LeagueError("member_not_found")
    if current["revision"] != league["revision"]:
        raise LeagueError("membership_conflict")
    club_ids = {p.team_id for p in players.values()}
    return {
        "league_id": str(league_id), "member_id": str(member_id), "season_id": season_id, "round_id": round_id,
        "round_index": target.index, "server_time": now.isoformat(), "locked_at": target.locks_at.isoformat(),
        "carried_from_round_id": None if locked.entry_round_id == round_id else locked.entry_round_id,
        "team_name": team.name, "manager_name": profiles[0].get("display_name") if profiles else None,
        "is_current_user": member["user_id"] == user_id, "formation": squad.formation(), "squad": squad.canonical(),
        "players": [
            {"id": pid, "name": players[pid].name if pid in players else None,
             "team_id": players[pid].team_id if pid in players else None,
             "image_url": players[pid].image_url if pid in players else None,
             "portrait_url": players[pid].portrait_url if pid in players else None,
             "metadata_available": pid in players} for pid in squad.player_ids()],
        "clubs": [club.model_dump(include={"id", "name", "logo_url", "shirt_url"}) for club in clubs if club.id in club_ids],
        "result": result,
    }
