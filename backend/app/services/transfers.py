"""Transfer accounting against the last locked squad (approved rules).

- Three free transfers per matchday. A fourth is refused (no point deductions, no rollover).
- A transfer is a player in the candidate squad who was absent from the baseline: the user's most recent
  immutable matchday snapshot. Counting is a set difference of player ids, so it depends on the final
  squad only: removing a player and restoring them costs nothing, and starter/bench moves and captain or
  vice-captain changes are free. Repeated saves never move the baseline; only a new lock does.
- No snapshot yet: initial squad creation. Changes are unlimited until the first lock.
- Missed matchdays: the baseline stays the most recent genuine snapshot, however old. The user then has the
  normal three transfers against it; nothing is carried over and nothing is invented for the rounds missed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal

from app.repositories.squad_locks import Snapshot

FREE_TRANSFERS_PER_MATCHDAY = 3


def squad_player_ids(squad: dict[str, Any]) -> list[int]:
    starters = [pid for line in squad.get("starters", {}).values() for pid in line]
    return starters + [pid for pid in squad.get("bench", {}).values() if pid is not None]


def players_in(candidate: Iterable[int], baseline: Iterable[int]) -> list[int]:
    before = set(baseline)
    return sorted(set(candidate) - before)


@dataclass(frozen=True)
class TransferStatus:
    mode: Literal["initial", "transfers"]
    baseline: Snapshot | None
    used: int
    limit: int | None  # None in initial mode (unlimited)
    players_in: list[int]
    players_out: list[int]

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(0, self.limit - self.used)

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used > self.limit

    def as_dict(self) -> dict[str, Any]:
        b = self.baseline
        return {
            "mode": self.mode, "free_per_matchday": FREE_TRANSFERS_PER_MATCHDAY, "limit": self.limit,
            "used": self.used, "remaining": self.remaining, "players_in": self.players_in, "players_out": self.players_out,
            "baseline": None if b is None else {"round_id": b.round_id, "round_index": b.round_index,
                                                "locked_at": b.locked_at.isoformat(), "squad": b.squad},
        }


def transfer_status(candidate: dict[str, Any] | None, baseline: Snapshot | None) -> TransferStatus:
    if baseline is None:
        return TransferStatus("initial", None, 0, None, [], [])
    after = squad_player_ids(candidate) if candidate is not None else squad_player_ids(baseline.squad)
    before = squad_player_ids(baseline.squad)
    ins = players_in(after, before)
    outs = sorted(set(before) - set(after))
    return TransferStatus("transfers", baseline, len(ins), FREE_TRANSFERS_PER_MATCHDAY, ins, outs)


def limit_message(status: TransferStatus) -> str:
    where = f"במחזור {status.baseline.round_index}" if status.baseline and status.baseline.round_index else "במחזור הקודם"
    return (f"ניתן לבצע עד {FREE_TRANSFERS_PER_MATCHDAY} העברות למחזור. בקבוצה הזו יש {status.used} שחקנים חדשים "
            f"לעומת הקבוצה שננעלה {where}. החזירו שחקנים מהקבוצה הקודמת כדי לשמור.")
