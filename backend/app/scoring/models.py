"""Data models for Sport5 fantasy-point reconstruction.

Event-type codes were decoded empirically (2026-10-19) by correlating season-12 match events with
Sport5's own per-player stat counts; codes 10/11 were inferred from a penalty shootout and are ignored.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum


class Position(IntEnum):
    GK = 1
    DEF = 2
    MID = 3
    FWD = 4  # Sport5 calls this position "Pioneer"


class EventType(IntEnum):
    GOAL = 1  # own goals are type 1 with is_own_goal=True; team_id is the scorer's own team
    ASSIST = 2
    SUBSTITUTION = 3
    RED_CARD = 4
    YELLOW_CARD = 5
    PENALTY_MISSED = 6
    PENALTY_CAUSED = 7
    PENALTY_WON = 8  # Sport5 stat key "FailedForPenalty"
    PENALTY_SAVED = 9
    SHOOTOUT_MISSED = 10  # inferred; shootouts do not score
    SHOOTOUT_SCORED = 11  # inferred; shootouts do not score


SHOOTOUT_EVENT_TYPES = frozenset({EventType.SHOOTOUT_MISSED, EventType.SHOOTOUT_SCORED})
KNOWN_EVENT_TYPES = frozenset(int(t) for t in EventType)


class PointsSource(str, Enum):
    OFFICIAL = "official"
    RECONSTRUCTED = "reconstructed"


class ResultStatus(str, Enum):
    OK = "ok"
    UNCERTAIN = "uncertain"  # points computed, but the input data or an unverified rule case is involved
    UNRESOLVED = "unresolved"  # points cannot be computed without inventing data (e.g. unknown position)


class DataIssue(str, Enum):
    SUBBED_OFF_NOT_IN_STARTING_LINEUP = "subbed_off_not_in_starting_lineup"
    STARTER_ALSO_SUBBED_IN = "starter_also_subbed_in"
    SUBSTITUTIONS_UNORDERED = "substitutions_unordered"
    INCOMPLETE_LINEUP = "incomplete_lineup"
    MISSING_LINEUP = "missing_lineup"
    TEAM_UNKNOWN = "team_unknown"
    EVENT_FOR_NON_PARTICIPANT = "event_for_non_participant"
    UNKNOWN_EVENT_TYPE = "unknown_event_type"
    MULTIPLE_CARDS_UNVERIFIED = "multiple_cards_unverified"  # 2 yellows / yellow+red never observed in data
    POSITION_UNKNOWN = "position_unknown"


@dataclass(frozen=True)
class GameEvent:
    event_type: int
    minute: int
    extra_minute: int | None
    player_id: int
    team_id: int
    is_own_goal: bool = False


@dataclass(frozen=True)
class Substitution:
    player_out: int
    player_in: int
    minute: int
    extra_minute: int | None = None


@dataclass(frozen=True)
class TeamLineup:
    team_id: int
    starters: tuple[int, ...]
    bench: tuple[int, ...]


@dataclass(frozen=True)
class Match:
    """A finished match. team_a/team_b follow Sport5's teamA/teamB (Team1/Team2) order."""

    match_id: int
    round_id: int
    team_a: TeamLineup
    team_b: TeamLineup
    total_minutes: int
    events: tuple[GameEvent, ...]
    substitutions: tuple[Substitution, ...]
    team_a_goals: int | None = None
    team_b_goals: int | None = None
    issues: tuple[DataIssue, ...] = ()


@dataclass
class PlayerMatchPoints:
    player_id: int
    match_id: int
    round_id: int
    team_id: int | None
    position: Position | None
    minutes: int
    started: bool
    goals_conceded: int
    # Keys use Sport5 statsData names; None means the component depends on an unknown position.
    components: dict[str, int | None]
    points: int | None
    status: ResultStatus
    issues: tuple[DataIssue, ...] = ()
    source: PointsSource = PointsSource.RECONSTRUCTED


@dataclass
class MatchResult:
    match_id: int
    round_id: int
    players: list[PlayerMatchPoints]
    issues: tuple[DataIssue, ...] = ()


@dataclass
class PlayerSeasonSummary:
    player_id: int
    appearances: int
    points: int | None  # None if any match is unresolved
    resolved_points: int  # sum over resolved matches only
    average_points: float | None  # None for zero appearances or unresolved totals
    unresolved_matches: int = 0
    uncertain_matches: int = 0
    matches: list[PlayerMatchPoints] = field(default_factory=list)
    source: PointsSource = PointsSource.RECONSTRUCTED
    official_points: int | None = None  # filled only from Sport5's own data, never from reconstruction
