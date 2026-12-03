"""Matchday squad locks: capturing every participating squad when a matchday locks.

The lock job (`python -m app.cli lock-squads`) is idempotent and independent of any browser session:

1. For every matchday whose lock time (60 minutes before the first kickoff) has passed by at least
   LOCK_JOB_GRACE, and which is TRACKED (see below), it records a `matchday_locks` entry ("pending").
2. For each saved team of the season it decides eligibility from the database commit time: a squad whose
   last write reached MongoDB at or after the lock (and a team created after it) does not take part.
3. It fences the team (compare-and-set on the version; a later save for that window can never match) and
   inserts the snapshot (unique per user, season and round; a retry keeps the existing one).
4. When every team is handled the round becomes "complete". Any failure leaves it "pending"; re-running
   the command resumes safely.

Tracking: a matchday needs a lock record only if it locks after the season's first saved team was
created. Earlier matchdays had no saved squads, so they are never snapshotted (nothing historical is
derived from today's squads). While a tracked matchday that has locked is not complete, saving stays
closed (reason "lock_pending"), so a lock job that did not run is visible and cannot lose squads.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from app.repositories.squad_locks import LockStore, RoundLock
from app.repositories.teams import TeamRecord, TeamStore
from app.services.squad_rules import SquadIn
from app.services.squad_window import MatchdayTimes, SquadWindow, unavailable
from app.services.transfers import FREE_TRANSFERS_PER_MATCHDAY, players_in, squad_player_ids

log = logging.getLogger(__name__)

# The job captures a matchday only once BOTH this process's clock and MongoDB's clock are this far past the
# lock. MongoDB's clock is the one every save is checked against ($$NOW), so once it has passed the lock no
# save for that window can still commit: the set of teams the job reads is final.
LOCK_JOB_GRACE = timedelta(minutes=2)
MAX_FENCE_ATTEMPTS = 5

LOCK_PENDING_MESSAGE = ("הקבוצות של המחזור הקודם עדיין נרשמות במערכת, ולכן שמירת הקבוצה חסומה זמנית. "
                        "נסו שוב בעוד מספר דקות.")


def is_tracked(m: MatchdayTimes, earliest_team: datetime | None) -> bool:
    return earliest_team is not None and m.locks_at > earliest_team


def overdue_rounds(matchdays: list[MatchdayTimes], earliest_team: datetime | None, records: dict[int, RoundLock],
                   now: datetime) -> list[MatchdayTimes]:
    """Tracked matchdays that have locked but whose snapshots are not complete."""
    return [m for m in matchdays if m.locks_at <= now and is_tracked(m, earliest_team)
            and (records.get(m.round_id) is None or records[m.round_id].status != "complete")]


def moved_after_lock(matchdays: list[MatchdayTimes], records: dict[int, RoundLock], now: datetime) -> list[MatchdayTimes]:
    """Matchdays that already have a lock record but that the current schedule says have not locked yet
    (e.g. a postponed first match moved the lock later). Saving must not reopen for them."""
    return [m for m in matchdays if m.round_id in records and m.locks_at > now]


def gate_window(window: SquadWindow, pending: list[MatchdayTimes], moved: list[MatchdayTimes] | None = None) -> SquadWindow:
    """An open window stays closed until every tracked lock before it is complete, and fails closed when
    the schedule contradicts a lock that already happened."""
    if window.editable and moved:
        return unavailable("a recorded matchday lock is in the future of the current schedule")
    if not window.editable or not pending:
        return window
    return SquadWindow("locked", "lock_pending", LOCK_PENDING_MESSAGE, locked_matchday=pending[0],
                       next_matchday=window.next_matchday)


# --- the job --------------------------------------------------------------------------------------------
@dataclass
class RoundReport:
    round_id: int
    index: int | None
    locks_at: datetime
    outcome: str  # complete | already_complete | not_due | before_tracking | incomplete | dry_run
    counts: dict[str, int] = field(default_factory=dict)

    def format(self) -> str:
        label = f"matchday {self.index}" if self.index else f"round {self.round_id}"
        counts = ", ".join(f"{k}={v}" for k, v in sorted(self.counts.items()))
        return f"{label} (round {self.round_id}, locks {self.locks_at.isoformat()}): {self.outcome}" + (f" [{counts}]" if counts else "")


class LockIntegrityError(Exception):
    """A fenced team changed before its snapshot was written; the round stays pending for investigation."""


def _counts() -> dict[str, int]:
    return {"teams": 0, "created": 0, "existing": 0, "not_eligible": 0, "invalid": 0, "errors": 0}


async def lock_round(m: MatchdayTimes, season_id: int, teams: TeamStore, locks: LockStore, now: datetime,
                     dry_run: bool = False) -> RoundReport:
    counts = _counts()
    if not dry_run:
        record = await locks.begin_round(season_id, m.round_id, m.locks_at, now)
        if record.status == "complete":
            return RoundReport(m.round_id, m.index, m.locks_at, "already_complete")
        if record.locks_at != m.locks_at:
            # The schedule changed after the first attempt: the recorded lock time stays authoritative.
            log.warning("Season %s round %s lock time changed since its first lock attempt; using the recorded one",
                        season_id, m.round_id)
            m = replace(m, locks_at=record.locks_at)
    for doc in await teams.season_team_docs(season_id):
        counts["teams"] += 1
        try:
            outcome = await _capture(doc, m, season_id, teams, locks, now, dry_run)
        except LockIntegrityError as exc:
            log.error("Squad lock integrity problem in season %s round %s: %s", season_id, m.round_id, exc)
            outcome = "errors"
        counts[outcome] += 1
    if dry_run:
        return RoundReport(m.round_id, m.index, m.locks_at, "dry_run", counts)
    if counts["errors"]:
        log.warning("Squad lock for season %s round %s left pending: %s", season_id, m.round_id, counts)
        return RoundReport(m.round_id, m.index, m.locks_at, "incomplete", counts)
    await locks.complete_round(season_id, m.round_id, now, counts)
    log.info("Squad lock for season %s round %s complete: %s", season_id, m.round_id, counts)
    return RoundReport(m.round_id, m.index, m.locks_at, "complete", counts)


async def _capture(doc: dict[str, Any], m: MatchdayTimes, season_id: int, teams: TeamStore, locks: LockStore,
                   now: datetime, dry_run: bool) -> str:
    user_id = doc["user_id"]
    for _ in range(MAX_FENCE_ATTEMPTS):
        if await locks.snapshot(user_id, season_id, m.round_id) is not None:
            return "existing"
        team = TeamRecord.from_doc(doc)
        if team.created_at >= m.locks_at or team.last_write >= m.locks_at:
            return "not_eligible"  # committed at or after the lock: never part of this matchday
        try:
            squad = SquadIn.model_validate(team.squad).canonical()
        except ValidationError:
            return "invalid"
        if dry_run:
            return "created"
        if doc.get("fenced_round_id") == m.round_id:
            if doc.get("fenced_version") != team.version:
                raise LockIntegrityError("team changed after it was fenced")
        elif await teams.fence(doc["_id"], team.version, m.round_id) is None:
            doc = await teams.team_doc(doc["_id"])  # a save landed first: decide again on the latest commit
            if doc is None:
                return "not_eligible"
            continue
        baseline = await locks.latest_snapshot(user_id, season_id, before=m.locks_at)
        used = None if baseline is None else len(players_in(squad_player_ids(squad), squad_player_ids(baseline.squad)))
        if used is not None and used > FREE_TRANSFERS_PER_MATCHDAY:
            log.warning("Locked squad in season %s round %s exceeds the transfer limit", season_id, m.round_id)
        created = await locks.insert_snapshot({
            "user_id": user_id, "season_id": season_id, "round_id": m.round_id, "round_index": m.index,
            "squad": squad, "team_version": team.version, "locked_at": m.locks_at,
            "baseline_round_id": None if baseline is None else baseline.round_id, "transfers_used": used,
            "created_at": now,
        })
        return "created" if created else "existing"
    raise LockIntegrityError("team kept changing while being fenced")


async def run_locks(matchdays: list[MatchdayTimes], season_id: int, teams: TeamStore, locks: LockStore, now: datetime,
                    round_id: int | None = None, dry_run: bool = False) -> list[RoundReport]:
    """Lock every due, tracked matchday in order (or only `round_id`). Safe to repeat at any time.

    A matchday is due only when both `now` and the database clock are LOCK_JOB_GRACE past its lock."""
    if not dry_run:
        await teams.ensure_indexes()
        await locks.ensure_indexes()
    db_now = await locks.server_time()
    now = min(now, db_now)
    earliest = await teams.earliest_created_at(season_id)
    reports: list[RoundReport] = []
    for m in matchdays:
        if round_id is not None and m.round_id != round_id:
            continue
        if now < m.locks_at + LOCK_JOB_GRACE:
            reports.append(RoundReport(m.round_id, m.index, m.locks_at, "not_due"))
        elif not is_tracked(m, earliest):
            reports.append(RoundReport(m.round_id, m.index, m.locks_at, "before_tracking"))
        else:
            reports.append(await lock_round(m, season_id, teams, locks, now, dry_run))
    return reports
