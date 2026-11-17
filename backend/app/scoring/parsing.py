"""Parse Sport5 `Leagues/Get` game records into Match models. No network access."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .models import DataIssue, GameEvent, Match, Substitution, TeamLineup

DEFAULT_TOTAL_MINUTES = 90
EXPECTED_STARTERS = 11


def _load(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _lineup(raw: Mapping[str, Any] | None, team_id: int) -> TeamLineup:
    raw = raw or {}
    return TeamLineup(team_id, tuple(raw.get("Play") or ()), tuple(raw.get("Bench") or ()))


def parse_game(game: Mapping[str, Any]) -> Match | None:
    """Parse one `data.games[]` item. Returns None when the game has no result data (not finished)."""
    result = _load(game.get("resultData"))
    if not result:
        return None
    composition = result.get("GameCompositionModel") or {}
    issues: list[DataIssue] = []
    if not composition.get("Team1") or not composition.get("Team2"):
        issues.append(DataIssue.MISSING_LINEUP)
    team_a = _lineup(composition.get("Team1"), game["teamAId"])
    team_b = _lineup(composition.get("Team2"), game["teamBId"])
    if DataIssue.MISSING_LINEUP not in issues and any(len(t.starters) != EXPECTED_STARTERS for t in (team_a, team_b)):
        issues.append(DataIssue.INCOMPLETE_LINEUP)
    events = tuple(
        GameEvent(
            event_type=e["EventType"],
            minute=e["EventTime"],
            extra_minute=e.get("EventExtraTime"),
            player_id=e["PlayerId"],
            team_id=e["TeamId"],
            is_own_goal=bool(e.get("IsOwnGoal")),
        )
        for e in result.get("GameEvents") or ()
    )
    substitutions = tuple(
        Substitution(s["PlayerOut"], s["PlayerIn"], s["EventTime"], s.get("EventExtraTime"))
        for s in composition.get("Subs") or ()
    )
    return Match(
        match_id=game["id"],
        round_id=game["roundId"],
        team_a=team_a,
        team_b=team_b,
        total_minutes=result.get("TotalMinutes") or DEFAULT_TOTAL_MINUTES,
        events=events,
        substitutions=substitutions,
        team_a_goals=result.get("HostGoals"),
        team_b_goals=result.get("GuestGoals"),
        issues=tuple(issues),
    )


def parse_games(games: list[Mapping[str, Any]]) -> list[Match]:
    """Parse every finished game; unfinished games (no resultData) are skipped."""
    return [m for m in (parse_game(g) for g in games) if m is not None]
