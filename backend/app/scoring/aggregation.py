"""Aggregate per-match reconstructed points into per-player season summaries."""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from .models import MatchResult, PlayerSeasonSummary, ResultStatus


def aggregate_season(results: Iterable[MatchResult],
                     include_players: Iterable[int] = (),
                     official_points: Mapping[int, int] | None = None) -> dict[int, PlayerSeasonSummary]:
    """Build season summaries.

    - An appearance is any match the player took part in (started, or came on as a substitute).
    - `points` is None if any of the player's matches is unresolved; `resolved_points` sums the rest.
    - `average_points` is points / appearances, or None for zero appearances or unresolved totals.
    - `include_players` adds zero-appearance summaries for players who never took part.
    - `official_points` (Sport5's own totals, when known) are stored separately and never mixed in.
    """
    summaries: dict[int, PlayerSeasonSummary] = {}
    for result in results:
        for pm in result.players:
            s = summaries.setdefault(pm.player_id, PlayerSeasonSummary(pm.player_id, 0, 0, 0, None))
            s.matches.append(pm)
    for pid in include_players:
        summaries.setdefault(pid, PlayerSeasonSummary(pid, 0, 0, 0, None))

    for s in summaries.values():
        s.matches.sort(key=lambda m: (m.round_id, m.match_id))
        s.appearances = len(s.matches)
        s.unresolved_matches = sum(m.status is ResultStatus.UNRESOLVED for m in s.matches)
        s.uncertain_matches = sum(m.status is ResultStatus.UNCERTAIN for m in s.matches)
        s.resolved_points = sum(m.points for m in s.matches if m.points is not None)
        s.points = None if s.unresolved_matches else s.resolved_points
        s.average_points = s.points / s.appearances if s.appearances and s.points is not None else None
        if official_points is not None:
            s.official_points = official_points.get(s.player_id)
    return summaries
