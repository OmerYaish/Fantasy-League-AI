"""Match details from the stored per-match rows (read-only).

Synchronization keeps, per participant of a finished match, the starter flag, the minutes and the
points of each scoring component, not the raw Sport5 events. Every event-based component is a fixed
number of points per event (app.scoring.rules), so counts are recovered exactly by dividing back;
goals add a multi-goal bonus and depend on the position. A count that does not divide back cleanly,
or depends on an unknown position, is None rather than a guess.
"""
from __future__ import annotations

from typing import Any

from app.models.fantasy import Fixture, MatchDetail, MatchPlayer, Player
from app.scoring import Position
from app.scoring import rules

_POSITION_ORDER = {"GK": 0, "DEF": 1, "MID": 2, "FWD": 3}


def _per_event(points: Any, per_event: int) -> int | None:
    if not isinstance(points, int) or points % per_event:
        return None
    count = points // per_event
    return count if count >= 0 else None


def goals_from_points(points: Any, position_code: int | None) -> int | None:
    """Inverse of rules.goal_points: g goals give g * value + (g - 1) points, i.e. g * (value + 1) - 1."""
    if points == 0:
        return 0
    try:
        value = rules.GOAL_POINTS[Position(position_code)]
    except (ValueError, TypeError):
        return None
    if not isinstance(points, int) or points <= 0 or (points + 1) % (value + 1):
        return None
    return (points + 1) // (value + 1)


def match_player(row: dict[str, Any], player: Player | None) -> MatchPlayer:
    c = row.get("components") or {}
    return MatchPlayer(
        player_id=row["player_id"],
        team_id=row.get("team_id"),
        name=player.name if player else None,
        position=player.position if player else None,
        shirt_number=player.shirt_number if player else None,
        image_url=player.image_url if player else None,
        started=bool(row.get("started")),
        minutes=row.get("minutes"),
        goals=goals_from_points(c.get("Goals"), row.get("position_code")),
        own_goals=_per_event(c.get("OwnGoals"), rules.OWN_GOAL_POINTS),
        assists=_per_event(c.get("Assists"), rules.ASSIST_POINTS),
        yellow_cards=_per_event(c.get("YellowCards"), rules.YELLOW_CARD_POINTS),
        red_cards=_per_event(c.get("RedCards"), rules.RED_CARD_POINTS),
        penalties_missed=_per_event(c.get("PenaltiesMissed"), rules.PENALTY_MISSED_POINTS),
        penalties_saved=_per_event(c.get("PenaltiesStopped"), rules.PENALTY_SAVED_POINTS),
        appearance_status=row.get("appearance_status"),
    )


def _goals_match_score(fixture: Fixture, players: list[MatchPlayer]) -> bool | None:
    if not players or fixture.team_a_goals is None or fixture.team_b_goals is None:
        return None
    totals = {fixture.team_a_id: 0, fixture.team_b_id: 0}
    other = {fixture.team_a_id: fixture.team_b_id, fixture.team_b_id: fixture.team_a_id}
    for p in players:
        if p.team_id not in totals or p.goals is None or p.own_goals is None:
            return False
        totals[p.team_id] += p.goals
        totals[other[p.team_id]] += p.own_goals
    return (totals[fixture.team_a_id], totals[fixture.team_b_id]) == (fixture.team_a_goals, fixture.team_b_goals)


def build_match_detail(fixture: Fixture, rows: list[dict[str, Any]], players: dict[int, Player]) -> MatchDetail:
    # A match the per-player endpoint says the player did not play is not an appearance.
    participants = [
        match_player(r, players.get(r["player_id"])) for r in rows if r.get("appearance_status") != "rejected"
    ]
    participants.sort(key=lambda p: (not p.started, _POSITION_ORDER.get(p.position or "", 4), p.player_id))
    return MatchDetail(
        fixture=fixture,
        lineups_available=bool(participants),
        players=participants,
        goals_match_score=_goals_match_score(fixture, participants),
    )
