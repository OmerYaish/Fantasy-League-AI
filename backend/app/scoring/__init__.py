"""Reconstruct Sport5 Champions League fantasy points from historical match data.

Pure computation: no network or database access. Feed it Sport5 `Leagues/Get` game records
(see `parsing.parse_games`) and an external player-id -> Position mapping.
"""
from .aggregation import aggregate_season
from .models import (
    DataIssue,
    EventType,
    GameEvent,
    Match,
    MatchResult,
    PlayerMatchPoints,
    PlayerSeasonSummary,
    PointsSource,
    Position,
    ResultStatus,
    Substitution,
    TeamLineup,
)
from .parsing import parse_game, parse_games
from .scoring import score_match

__all__ = [
    "DataIssue", "EventType", "GameEvent", "Match", "MatchResult", "PlayerMatchPoints",
    "PlayerSeasonSummary", "PointsSource", "Position", "ResultStatus", "Substitution", "TeamLineup",
    "aggregate_season", "parse_game", "parse_games", "score_match",
]
