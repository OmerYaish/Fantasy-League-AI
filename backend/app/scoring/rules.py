"""Sport5 Champions League fantasy scoring rules (rules page as of 2026-10-19).

Each function returns points for one player in one match. Every rule here was matched against
Sport5's own per-component points for all 674 season-12 players with stats.
"""
from __future__ import annotations

from .models import Position

FULL_MINUTES_THRESHOLD = 60
GOAL_POINTS = {Position.GK: 7, Position.DEF: 6, Position.MID: 5, Position.FWD: 4}
ASSIST_POINTS = 3
OWN_GOAL_POINTS = -3
YELLOW_CARD_POINTS = -1
RED_CARD_POINTS = -3
PENALTY_MISSED_POINTS = -2
PENALTY_CAUSED_POINTS = -3
PENALTY_WON_POINTS = 2
PENALTY_SAVED_POINTS = 4
CLEAN_SHEET_POINTS = 4
CLEAN_SHEET_POSITIONS = frozenset({Position.GK, Position.DEF})


def minutes_points(minutes: int) -> int:
    """1 point for any appearance (including 0 recorded minutes), 2 for 60+ minutes."""
    return 2 if minutes >= FULL_MINUTES_THRESHOLD else 1


def multi_goal_bonus(goals: int) -> int:
    """Brace +1, hat-trick +2, four goals +3, and so on."""
    return max(0, goals - 1)


def goal_points(goals: int, position: Position) -> int:
    return goals * GOAL_POINTS[position] + multi_goal_bonus(goals)


def clean_sheet_points(minutes: int, goals_conceded: int, position: Position) -> int:
    eligible = position in CLEAN_SHEET_POSITIONS and minutes >= FULL_MINUTES_THRESHOLD
    return CLEAN_SHEET_POINTS if eligible and goals_conceded == 0 else 0


def goals_conceded_points(goals_conceded: int, position: Position) -> int:
    """GK/DEF: the first goal conceded only cancels the clean sheet; -1 per goal from the second.

    Applies regardless of minutes played (validated on season-12 data).
    """
    if position not in CLEAN_SHEET_POSITIONS:
        return 0
    return -max(0, goals_conceded - 1)
