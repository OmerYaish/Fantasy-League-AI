"""Sport5 round deadlines with explicit time zones.

Sport5 serves naive local times (Israel). They are interpreted as Asia/Jerusalem, never as UTC.
MongoDB returns naive datetimes that are UTC (pymongo's default), so stored capture timestamps are
interpreted as UTC. Anything that cannot be verified raises `DeadlineUnverifiable`; callers must then
refuse the protected operation (fail safe) rather than guess.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Iterable

SPORT5_TZ_NAME = "Asia/Jerusalem"
MAX_DEADLINE_LEAD = timedelta(days=21)  # a transfer deadline far earlier than the round is not trusted


class DeadlineUnverifiable(Exception):
    """The round's deadline or the time zone could not be established."""


def sport5_zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(SPORT5_TZ_NAME)
    except Exception as exc:  # ZoneInfoNotFoundError when tzdata is missing (e.g. Windows without tzdata)
        raise DeadlineUnverifiable(f"time zone {SPORT5_TZ_NAME} unavailable: {exc}") from exc


def from_sport5(value: datetime | None) -> datetime | None:
    """A Sport5 time (naive = Israel local) as an aware datetime."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=sport5_zone())
    return value.astimezone(sport5_zone())


def from_mongo_utc(value: datetime | None) -> datetime | None:
    """A stored processing/capture timestamp (naive = UTC) as an aware datetime."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def to_sport5_naive(value: datetime) -> datetime:
    """An aware instant expressed on Sport5's naive local clock (for comparisons with kickoffs)."""
    if value.tzinfo is None:
        raise DeadlineUnverifiable("refusing to convert a naive datetime of unknown zone")
    return value.astimezone(sport5_zone()).replace(tzinfo=None)


def now_utc() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RoundDeadline:
    season_id: int
    round_id: int
    deadline: datetime  # aware, Asia/Jerusalem
    first_kickoff: datetime  # aware, Asia/Jerusalem
    last_kickoff: datetime
    fixtures: int
    window_start: datetime | None

    def passed(self, now: datetime) -> bool:
        if now.tzinfo is None:
            raise DeadlineUnverifiable("the current time must be timezone-aware")
        return now >= self.deadline

    def as_dict(self) -> dict:
        return {"season_id": self.season_id, "round_id": self.round_id, "deadline": self.deadline.isoformat(),
                "first_kickoff": self.first_kickoff.isoformat(), "last_kickoff": self.last_kickoff.isoformat(),
                "fixtures": self.fixtures, "window_start": self.window_start.isoformat() if self.window_start else None,
                "time_zone": SPORT5_TZ_NAME}


def round_deadline(season_id: int, current_round_id: int, window_start: datetime | None, window_end: datetime | None,
                   kickoffs: Iterable[datetime | None]) -> RoundDeadline:
    """The transfer deadline of Sport5's *current* round, checked for consistency.

    `window_end` is Sport5's exchange end for the current round; it must exist, follow the window start,
    and fall at or before the round's first kickoff (and not absurdly early).
    """
    if window_end is None:
        raise DeadlineUnverifiable("Sport5 gives no transfer deadline for the current round")
    ks = [from_sport5(k) for k in kickoffs if k is not None]
    if not ks:
        raise DeadlineUnverifiable(f"round {current_round_id} has no fixture kickoffs")
    deadline, start = from_sport5(window_end), from_sport5(window_start)
    first, last = min(ks), max(ks)
    if start is not None and start >= deadline:
        raise DeadlineUnverifiable(f"transfer window starts {start} after it ends {deadline}")
    if deadline > first:
        raise DeadlineUnverifiable(f"deadline {deadline} is after the round's first kickoff {first}")
    if first - deadline > MAX_DEADLINE_LEAD:
        raise DeadlineUnverifiable(f"deadline {deadline} is implausibly early for a round starting {first}")
    return RoundDeadline(season_id, current_round_id, deadline, first, last, len(ks), start)


def season_round_deadline(season, fixtures) -> RoundDeadline:
    """From normalized `Season` and `Fixture` models (sync / live Sport5 data)."""
    rid = season.current_round_id
    return round_deadline(season.id, rid, season.transfer_window_start, season.transfer_window_end,
                          [f.kickoff for f in fixtures if f.round_id == rid])
