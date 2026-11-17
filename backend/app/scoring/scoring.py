"""Per-player match points from a parsed Match and an external player-id -> Position mapping."""
from __future__ import annotations

from collections.abc import Mapping

from . import rules
from .minutes import PlayerAppearance, reconstruct_appearances
from .models import (
    KNOWN_EVENT_TYPES,
    SHOOTOUT_EVENT_TYPES,
    DataIssue,
    EventType,
    GameEvent,
    Match,
    MatchResult,
    PlayerMatchPoints,
    Position,
    ResultStatus,
)

# Appearance repairs that produced the only season-12 mismatches (minutes points) -> results are uncertain.
_UNCERTAIN_APPEARANCE_ISSUES = frozenset({
    DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP,
    DataIssue.STARTER_ALSO_SUBBED_IN,
    DataIssue.TEAM_UNKNOWN,
})


def _opponent(match: Match, team_id: int) -> int:
    return match.team_b.team_id if team_id == match.team_a.team_id else match.team_a.team_id


def goals_conceded_while_on_pitch(match: Match, appearance: PlayerAppearance) -> int:
    """Goals against the player's team between minute_on and minute_off (both inclusive).

    For an own goal, the event's team_id is the scorer's own team, which is also the conceding team.
    """
    count = 0
    for e in match.events:
        if e.event_type != EventType.GOAL:
            continue
        conceding = e.team_id if e.is_own_goal else _opponent(match, e.team_id)
        if conceding == appearance.team_id and appearance.minute_on <= e.minute <= appearance.minute_off:
            count += 1
    return count


def _score_player(match: Match, app: PlayerAppearance, events: list[GameEvent],
                  position: Position | None, match_issues: list[DataIssue]) -> PlayerMatchPoints:
    issues = list(app.issues)
    count = lambda t: sum(1 for e in events if e.event_type == t)  # noqa: E731
    goals = sum(1 for e in events if e.event_type == EventType.GOAL and not e.is_own_goal)
    own_goals = sum(1 for e in events if e.event_type == EventType.GOAL and e.is_own_goal)
    yellows, reds = count(EventType.YELLOW_CARD), count(EventType.RED_CARD)
    conceded = goals_conceded_while_on_pitch(match, app)
    minutes = app.minutes

    components: dict[str, int | None] = {
        "MinutesPlayed": rules.minutes_points(minutes),
        "OwnGoals": rules.OWN_GOAL_POINTS * own_goals,
        "Assists": rules.ASSIST_POINTS * count(EventType.ASSIST),
        "YellowCards": rules.YELLOW_CARD_POINTS * yellows,
        "RedCards": rules.RED_CARD_POINTS * reds,
        "PenaltiesMissed": rules.PENALTY_MISSED_POINTS * count(EventType.PENALTY_MISSED),
        "CausedPenalty": rules.PENALTY_CAUSED_POINTS * count(EventType.PENALTY_CAUSED),
        "FailedForPenalty": rules.PENALTY_WON_POINTS * count(EventType.PENALTY_WON),
        "PenaltiesStopped": rules.PENALTY_SAVED_POINTS * count(EventType.PENALTY_SAVED),
    }
    if position is not None:
        components["Goals"] = rules.goal_points(goals, position)
        components["CleanGames"] = rules.clean_sheet_points(minutes, conceded, position)
        components["GoalsAbsorbed"] = rules.goals_conceded_points(conceded, position)
    else:
        issues.append(DataIssue.POSITION_UNKNOWN)
        # Only fill a position-dependent component when every position gives the same value.
        components["Goals"] = 0 if goals == 0 else None
        no_clean_sheet = minutes < rules.FULL_MINUTES_THRESHOLD or conceded > 0
        components["CleanGames"] = 0 if no_clean_sheet else None
        components["GoalsAbsorbed"] = 0 if conceded <= 1 else None

    if yellows >= 2 or (yellows and reds):
        issues.append(DataIssue.MULTIPLE_CARDS_UNVERIFIED)  # rules: 2Y = -3, Y+R = -4; event encoding unseen
    if any(e.event_type not in KNOWN_EVENT_TYPES for e in events):
        issues.append(DataIssue.UNKNOWN_EVENT_TYPE)

    resolved = all(v is not None for v in components.values())
    points = sum(v for v in components.values() if v is not None) if resolved else None
    uncertain = (
        any(i in _UNCERTAIN_APPEARANCE_ISSUES for i in issues)
        or DataIssue.MULTIPLE_CARDS_UNVERIFIED in issues
        or DataIssue.UNKNOWN_EVENT_TYPE in issues
        or any(i in (DataIssue.INCOMPLETE_LINEUP, DataIssue.MISSING_LINEUP) for i in match_issues)
    )
    status = ResultStatus.UNRESOLVED if not resolved else ResultStatus.UNCERTAIN if uncertain else ResultStatus.OK
    return PlayerMatchPoints(
        player_id=app.player_id, match_id=match.match_id, round_id=match.round_id, team_id=app.team_id,
        position=position, minutes=minutes, started=app.started, goals_conceded=conceded,
        components=components, points=points, status=status, issues=tuple(dict.fromkeys(issues)),
    )


def score_match(match: Match, positions: Mapping[int, Position | int]) -> MatchResult:
    """Score every participant of a finished match.

    Penalty-shootout events (codes 10/11) are ignored. Events for players who did not take part are
    not scored and are reported as a match-level issue.
    """
    appearances, match_issues = reconstruct_appearances(match)
    match_issues = list(match.issues) + match_issues
    by_player: dict[int, list[GameEvent]] = {}
    for e in match.events:
        if e.event_type in SHOOTOUT_EVENT_TYPES:
            continue
        if e.player_id not in appearances:
            if DataIssue.EVENT_FOR_NON_PARTICIPANT not in match_issues:
                match_issues.append(DataIssue.EVENT_FOR_NON_PARTICIPANT)
            continue
        by_player.setdefault(e.player_id, []).append(e)

    players = []
    for pid, app in appearances.items():
        raw = positions.get(pid)
        position = Position(raw) if raw is not None else None
        players.append(_score_player(match, app, by_player.get(pid, []), position, match_issues))
    return MatchResult(match.match_id, match.round_id, players, tuple(match_issues))
