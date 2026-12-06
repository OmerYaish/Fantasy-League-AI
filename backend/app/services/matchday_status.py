"""Where each matchday stands for one user's results (read-only, Step 17E.3).

`/me/results` lists only the results `score-round` has stored. This module adds, for every scheduled matchday,
why a result is or is not there, from the same inputs scoring uses: the authoritative schedule (lock and
confirmed completion from Sport5's fixture status and end times, services/squad_window.py) and the per-round
squad resolution (services/round_entries.py: nothing before the user's first entry). It writes nothing and
computes no points.

States, per matchday:
- `scored`: a result is stored (its own status says final / provisional / incomplete).
- `upcoming`: the matchday has not locked; `entered` says whether a saved squad would apply to it.
- `not_entered`: it locked with no squad for or before it (e.g. before the user's first save). Never pending.
- `in_progress`: it locked with a squad, and not every match is confirmed final yet. Not overdue.
- `awaiting_score`: every match is confirmed final, a squad applies, and no result has been stored yet.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Literal

from app.repositories.teams import TeamRecord
from app.services.round_entries import squad_for_round
from app.services.squad_window import MatchdayTimes

MatchdayState = Literal["scored", "upcoming", "not_entered", "in_progress", "awaiting_score"]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def matchday_state(team: TeamRecord | None, matchdays: list[MatchdayTimes], m: MatchdayTimes, scored: bool,
                   now: datetime) -> tuple[MatchdayState, bool, int | None]:
    """(state, entered, entry_round_id) for one matchday."""
    squad = squad_for_round(team, matchdays, m.round_id)
    entered = squad is not None
    entry_round = squad.entry_round_id if squad is not None else None
    if scored:
        return "scored", entered, entry_round
    if m.locks_at > now:
        return "upcoming", entered, entry_round
    if not entered:
        return "not_entered", False, None
    if m.completed_at is None:
        return "in_progress", True, entry_round
    return "awaiting_score", True, entry_round


def matchday_statuses(team: TeamRecord | None, matchdays: list[MatchdayTimes], scored_round_ids: Iterable[int],
                      now: datetime) -> list[dict[str, Any]]:
    """Every scheduled matchday in lock order with its state. A result stored for a round the schedule no
    longer lists is still returned by /me/results; it simply has no row here."""
    scored = set(scored_round_ids)
    out = []
    for m in sorted(matchdays, key=lambda m: m.locks_at):
        state, entered, entry_round = matchday_state(team, matchdays, m, m.round_id in scored, now)
        out.append({"round_id": m.round_id, "round_index": m.index, "state": state, "entered": entered,
                    "entry_round_id": entry_round, "locks_at": _iso(m.locks_at), "completed_at": _iso(m.completed_at)})
    return out
