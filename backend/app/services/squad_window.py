"""When a saved squad may be changed: the server's authoritative squad lock and reopening times.

Rules (all times Asia/Jerusalem, the zone Sport5 kickoffs and end times are given in). They follow Sport5's
Fantasy Champions League, with one approved exception (rule 3's 08:00; Sport5 reopens at 11:00):
1. A matchday locks exactly 30 minutes before its earliest scheduled kickoff (Sport5's transfer deadline).
   Where Sport5 states the deadline of its current round (`exchangeEndDate`), it must equal this time;
   otherwise the schedule is treated as unverifiable and editing fails closed.
2. It stays locked throughout the matchday.
3. Editing reopens at 08:00 on the calendar day after the matchday's last playing date: the latest Israel
   calendar date on which one of its matches was played. A match's playing date is the local date of its
   kickoff as Sport5 currently states it (a rescheduled match carries its new kickoff), so a 22:00 match that
   ends after midnight still belongs to its kickoff day. Sport5's end time (`ended_at`) is only the
   confirmation that a match is final: Sport5 publishes final statuses and end times hours after the match
   (round 290 shows end times of 08:04-08:14 on the following morning, and one 18 hours late), so its calendar
   day is not the playing date. Exception: a final match whose end time is more than PLAYED_WITHIN after its
   stated kickoff was evidently not played at that kickoff (suspended and resumed, or replayed without a new
   kickoff); its playing date is then the end time's date, which can only make the reopening later.
4. Every fixture of every locked matchday must be confirmed final (finished, status 6, with an end time that
   is not in the future) before reopening: a late, postponed, cancelled or uncertain match keeps the squad
   locked, whatever the calendar says. So editing opens at max(08:00 on the day after the last playing date,
   the moment the data confirms every match final).
5. Reopening never overrides the next matchday's lock: editing is only open strictly before it.

Anything missing or inconsistent fails closed (state "unavailable"). This module decides editability from
the schedule only; per-round squad entries and observed locks live in services/round_entries.py.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Iterable, Literal

from app.models.fantasy import Fixture, Round
from app.services.deadlines import SPORT5_TZ_NAME, DeadlineUnverifiable, from_sport5, sport5_zone

LOCK_BEFORE_FIRST_KICKOFF = timedelta(minutes=30)  # Sport5: transfers close half an hour before the matchday
REOPEN_LOCAL_TIME = time(8, 0)
# Longest gap between a stated kickoff and Sport5's end time still read as "played at that kickoff". Covers the
# match itself (up to ~3.5 hours with extra time, penalties and stoppages) plus Sport5's publication delay
# (observed up to ~18 hours); a larger gap means the match was evidently played later than stated.
PLAYED_WITHIN = timedelta(hours=48)
FINISHED_STATUS = 6  # Sport5 gameStatus of a final result

WindowState = Literal["open", "locked", "season_over", "unavailable"]
Reason = Literal[
    "open",  # editing allowed until closes_at
    "matchday_in_progress",  # a locked matchday has a match that is not confirmed final
    "awaiting_reopen",  # every match is final; reopens at opens_at (08:00 the next day)
    "season_over",
    "schedule_unavailable",  # missing or inconsistent fixture data: fail closed
]


@dataclass(frozen=True)
class MatchdayTimes:
    round_id: int
    index: int | None
    first_kickoff: datetime  # aware, Asia/Jerusalem
    locks_at: datetime
    completed_at: datetime | None  # Sport5's latest end time, when every match is confirmed final (a publication
    #                                time, possibly hours after the match: never used for the reopening date)
    reopens_at: datetime | None  # 08:00 the day after the last playing date, when every match is final

    def as_dict(self) -> dict:
        iso = lambda v: v.isoformat() if v is not None else None  # noqa: E731
        return {"round_id": self.round_id, "index": self.index, "first_kickoff": iso(self.first_kickoff),
                "locks_at": iso(self.locks_at), "completed_at": iso(self.completed_at), "reopens_at": iso(self.reopens_at)}


@dataclass(frozen=True)
class SquadWindow:
    state: WindowState
    reason: Reason
    message: str  # Hebrew, for the user
    closes_at: datetime | None = None  # open: the next lock
    opens_at: datetime | None = None  # locked: the known reopening time, if any
    locked_matchday: MatchdayTimes | None = None
    next_matchday: MatchdayTimes | None = None

    @property
    def editable(self) -> bool:
        return self.state == "open"

    def as_dict(self) -> dict:
        iso = lambda v: v.isoformat() if v is not None else None  # noqa: E731
        return {
            "state": self.state, "reason": self.reason, "editable": self.editable, "message": self.message,
            "closes_at": iso(self.closes_at), "opens_at": iso(self.opens_at), "time_zone": SPORT5_TZ_NAME,
            "locked_matchday": self.locked_matchday.as_dict() if self.locked_matchday else None,
            "next_matchday": self.next_matchday.as_dict() if self.next_matchday else None,
        }


def _label(m: MatchdayTimes | None) -> str:
    return f"מחזור {m.index}" if m is not None and m.index else "המחזור"


def unavailable(detail: str = "") -> SquadWindow:
    del detail  # internal reason; never shown to users
    return SquadWindow("unavailable", "schedule_unavailable",
                       "לא ניתן לאמת כרגע את מועדי הנעילה של המחזור, ולכן שמירת הקבוצה חסומה זמנית. נסו שוב מאוחר יותר.")


def reopening_time(last_played: datetime) -> datetime:
    """08:00 Israel time on the calendar day after `last_played` (DST-safe: built from the local date)."""
    local = last_played.astimezone(sport5_zone())
    return datetime.combine(local.date() + timedelta(days=1), REOPEN_LOCAL_TIME, tzinfo=sport5_zone())


def playing_time(kickoff: datetime, ended: datetime) -> datetime:
    """When a final match was played, for its calendar date (rule 3): its stated kickoff, unless Sport5's end
    time is so far after it that the match evidently was not played then."""
    return kickoff if ended - kickoff <= PLAYED_WITHIN else ended


def matchday_times(round_: Round, fixtures: list[Fixture], now: datetime) -> MatchdayTimes:
    """Raises DeadlineUnverifiable when the matchday's times cannot be trusted."""
    if any(f.kickoff is None for f in fixtures):
        raise DeadlineUnverifiable(f"round {round_.id} has a fixture without a kickoff")
    kickoffs = [from_sport5(f.kickoff) for f in fixtures]
    first = min(kickoffs)
    final = [f.is_finished and f.status_code == FINISHED_STATUS and f.ended_at is not None for f in fixtures]
    completed_at = reopens_at = None
    if all(final):
        ends, played = [], []
        for f, kickoff in zip(fixtures, kickoffs):
            end = from_sport5(f.ended_at)
            if end < kickoff:
                raise DeadlineUnverifiable(f"fixture {f.id} ended before its kickoff")
            ends.append(end)
            played.append(playing_time(kickoff, end))
        # An end time still in the future is not a confirmed completion: the matchday stays unfinished.
        if max(ends) <= now:
            completed_at = max(ends)
            reopens_at = reopening_time(max(played))
    return MatchdayTimes(round_.id, round_.index, first, first - LOCK_BEFORE_FIRST_KICKOFF, completed_at, reopens_at)


@dataclass(frozen=True)
class FeedDeadline:
    """Sport5's stated transfer deadline (`exchangeEndDate`, naive Israel time) for its current round."""
    round_id: int | None
    deadline: datetime | None

    @staticmethod
    def of_season(season: Any) -> FeedDeadline:
        """The stored season's `current_round_id` and `transfer_window_end` (Sport5's exchangeEndDate)."""
        return FeedDeadline(season.current_round_id, season.transfer_window_end)


def matchday_schedule(rounds: Iterable[Round], fixtures: Iterable[Fixture], now: datetime,
                      feed: FeedDeadline | None = None) -> tuple[list[MatchdayTimes], int]:
    """Every scheduled matchday ordered by lock time, and the number of rounds without fixtures yet.
    Raises DeadlineUnverifiable on missing or inconsistent data, including a Sport5 deadline that differs
    from the lock computed from the fixtures (callers fail closed)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    rounds = list(rounds)
    by_round: dict[int, list[Fixture]] = defaultdict(list)
    for f in fixtures:
        by_round[f.round_id].append(f)
    if set(by_round) - {r.id for r in rounds}:
        raise DeadlineUnverifiable("fixtures of an unknown round")
    matchdays = sorted((matchday_times(r, by_round[r.id], now) for r in rounds if by_round.get(r.id)),
                       key=lambda m: m.locks_at)
    if feed is not None and feed.deadline is not None:
        stated = from_sport5(feed.deadline)
        current = next((m for m in matchdays if m.round_id == feed.round_id), None)
        if current is None:
            raise DeadlineUnverifiable(f"Sport5 states a deadline for round {feed.round_id}, which has no fixtures")
        if stated != current.locks_at:
            raise DeadlineUnverifiable(f"Sport5 deadline {stated} differs from the computed lock {current.locks_at}")
    return matchdays, sum(1 for r in rounds if not by_round.get(r.id))


def squad_window(rounds: Iterable[Round], fixtures: Iterable[Fixture], now: datetime,
                 feed: FeedDeadline | None = None) -> SquadWindow:
    try:
        matchdays, unscheduled = matchday_schedule(rounds, fixtures, now, feed)
    except DeadlineUnverifiable as exc:
        return unavailable(str(exc))
    if not matchdays:
        return unavailable("no scheduled matchday")

    locked = [m for m in matchdays if m.locks_at <= now]
    upcoming = next((m for m in matchdays if m.locks_at > now), None)
    if not locked:  # before the season's first lock: the initial squad can be built
        return SquadWindow("open", "open", f"חלון ההעברות פתוח עד הנעילה של {_label(upcoming)}.",
                           closes_at=upcoming.locks_at, next_matchday=upcoming)

    latest = locked[-1]
    unfinished = [m for m in locked if m.completed_at is None]
    if unfinished:
        m = unfinished[0]
        return SquadWindow("locked", "matchday_in_progress",
                           f"{_label(m)} ננעל ועדיין לא כל משחקיו הסתיימו סופית, ולכן הקבוצה נעולה לעריכה.",
                           locked_matchday=m, next_matchday=upcoming)
    reopens_at = max(m.reopens_at for m in locked)
    if now < reopens_at:
        opens = reopens_at if upcoming is None or reopens_at < upcoming.locks_at else None
        return SquadWindow("locked", "awaiting_reopen",
                           f"{_label(latest)} הסתיים. העריכה תיפתח מחדש ב־08:00 (שעון ישראל) ביום שאחרי המשחק האחרון.",
                           opens_at=opens, locked_matchday=latest, next_matchday=upcoming)
    if upcoming is None:
        if unscheduled:
            return unavailable("the next matchday has no fixtures yet")
        return SquadWindow("season_over", "season_over", "העונה הסתיימה, ולא ניתן לערוך עוד את הקבוצה.",
                           locked_matchday=latest)
    return SquadWindow("open", "open", f"חלון ההעברות פתוח עד הנעילה של {_label(upcoming)}.",
                       closes_at=upcoming.locks_at, locked_matchday=latest, next_matchday=upcoming)
