"""Which squad applies to each matchday, from the per-round entries saved atomically with the team.

Resolution (Step 17D.5): the squad for matchday X is X's own entry when the user saved one for it;
otherwise the user's entry for the latest scheduled matchday whose lock is at or before X's lock, among
entries committed before X's lock. Missing matchdays therefore
carry the last saved squad forward, exactly as a snapshot of the saved team would have. Nothing is
resolved before the user's first entry: a user who joined later never "took part" in earlier matchdays.

Transfer baseline: the squad of the most recent matchday that has locked. None means initial squad
creation (no locked matchday applies to the user yet).

Moved schedules: once a matchday's lock has been observed while the matchday is in progress, it is
recorded (observed_round_locks, written by the API on first sight, no job). If the schedule later says that matchday has not locked yet (e.g. its
first match was postponed after the deadline), saving fails closed. Entries are protected independently
by the entry guard in the save itself (repositories/teams.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.repositories.teams import RoundEntry, TeamRecord
from app.services.squad_window import MatchdayTimes, SquadWindow, unavailable


@dataclass(frozen=True)
class LockedSquad:
    """The squad that applies to a locked matchday (the transfer baseline type)."""
    round_id: int
    round_index: int | None
    locked_at: datetime
    squad: dict[str, Any]
    team_version: int
    committed_at: datetime
    entry_round_id: int  # the round whose entry this is (differs from round_id when carried forward)

    def as_dict(self) -> dict[str, Any]:
        return {"round_id": self.round_id, "round_index": self.round_index, "locked_at": self.locked_at.isoformat(),
                "squad": self.squad, "team_version": self.team_version, "committed_at": self.committed_at.isoformat(),
                "carried_from_round_id": None if self.entry_round_id == self.round_id else self.entry_round_id}


def _eligible(entry: RoundEntry, target: MatchdayTimes) -> bool:
    return entry.committed_at < target.locks_at


def squad_for_round(team: TeamRecord | None, matchdays: list[MatchdayTimes], round_id: int) -> LockedSquad | None:
    if team is None:
        return None
    target = next((m for m in matchdays if m.round_id == round_id), None)
    if target is None:
        return None
    own = team.rounds.get(round_id)
    if own is not None and _eligible(own, target):
        source = target  # the matchday's own saved entry always wins, even if the schedule was reordered later
    else:
        candidates = [m for m in matchdays if m.locks_at <= target.locks_at and m.round_id in team.rounds
                      and _eligible(team.rounds[m.round_id], target)]
        if not candidates:
            return None
        source = max(candidates, key=lambda m: m.locks_at)
    entry = team.rounds[source.round_id]
    return LockedSquad(target.round_id, target.index, target.locks_at, entry.squad, entry.version, entry.committed_at,
                       source.round_id)


def last_locked(matchdays: list[MatchdayTimes], now: datetime) -> MatchdayTimes | None:
    locked = [m for m in matchdays if m.locks_at <= now]
    return max(locked, key=lambda m: m.locks_at) if locked else None


def transfer_baseline(team: TeamRecord | None, matchdays: list[MatchdayTimes], now: datetime) -> LockedSquad | None:
    m = last_locked(matchdays, now)
    return None if m is None else squad_for_round(team, matchdays, m.round_id)


def locked_squads(team: TeamRecord | None, matchdays: list[MatchdayTimes], now: datetime) -> list[LockedSquad]:
    out = [squad_for_round(team, matchdays, m.round_id) for m in sorted(matchdays, key=lambda m: m.locks_at)
           if m.locks_at <= now]
    return [s for s in out if s is not None]


def moved_after_lock(matchdays: list[MatchdayTimes], observed: dict[int, datetime], now: datetime) -> list[MatchdayTimes]:
    """Matchdays whose lock was observed but that the current schedule says have not locked yet."""
    return [m for m in matchdays if m.round_id in observed and m.locks_at > now]


def gate_window(window: SquadWindow, moved: list[MatchdayTimes]) -> SquadWindow:
    if window.editable and moved:
        return unavailable("a matchday that already locked is in the future of the current schedule")
    return window
