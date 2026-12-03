"""One-off migration (Step 17D.5): give teams saved before per-round entries existed the entry of the
matchday their current squad was saved for.

For each saved team the target is the first scheduled matchday whose lock is after the squad's last write
(`committed_at`, or `updated_at` for teams saved before database stamps existed). An entry is created only
when that matchday has NOT locked yet: an entry for a matchday that already locked would be historical
participation and is never created here. The write is guarded and atomic (repositories/teams.py
add_migrated_entry): the team must still be at the same version, have no entry for that round, and the
database clock must be before the round's deadline. The current squad, version and timestamps are never
modified, so a concurrent save is preserved (it records its own entry). Re-running is a no-op.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from app.repositories.teams import TeamRecord, TeamStore
from app.services.squad_rules import SquadIn
from app.services.squad_window import MatchdayTimes


@dataclass
class MigrationItem:
    ref: str  # a short non-reversible reference, never a user id or email
    version: int
    saved_at: datetime
    round_id: int | None
    round_index: int | None
    deadline: datetime | None
    action: str  # create | created | exists | changed | skip
    reason: str

    def format(self) -> str:
        target = f"round {self.round_id} (matchday {self.round_index}, deadline {self.deadline.isoformat()})" \
            if self.round_id is not None and self.deadline is not None else "no target round"
        return (f"team {self.ref}: version {self.version}, saved {self.saved_at.isoformat(timespec='seconds')} -> "
                f"{target}: {self.action} ({self.reason})")


def _ref(doc: dict[str, Any]) -> str:
    return hashlib.sha256(str(doc["_id"]).encode()).hexdigest()[:8]


def plan(docs: list[dict[str, Any]], matchdays: list[MatchdayTimes], now: datetime) -> list[tuple[dict[str, Any], MigrationItem]]:
    ordered = sorted(matchdays, key=lambda m: m.locks_at)
    out = []
    for doc in docs:
        team = TeamRecord.from_doc(doc)
        saved = team.last_write
        target = next((m for m in ordered if m.locks_at > saved), None)
        item = MigrationItem(_ref(doc), team.version, saved, target.round_id if target else None,
                             target.index if target else None, target.locks_at if target else None, "skip", "")
        if target is None:
            item.reason = "no scheduled matchday locks after the save"
        elif target.round_id in team.rounds:
            item.action, item.reason = "exists", "the team already has an entry for this matchday"
        elif target.locks_at <= now:
            item.reason = "that matchday already locked: an entry now would be historical participation (not created)"
        else:
            try:
                SquadIn.model_validate(team.squad)
            except ValidationError:
                item.reason = "the stored squad is not a valid squad"
            else:
                earlier = [m.index for m in ordered if m.locks_at <= saved]
                item.action = "create"
                item.reason = (f"saved before this deadline; earlier matchdays {earlier or 'none'} locked before the save "
                               "and get no entry")
        out.append((doc, item))
    return out


async def apply(teams: TeamStore, planned: list[tuple[dict[str, Any], MigrationItem]]) -> None:
    for doc, item in planned:
        if item.action != "create":
            continue
        assert item.round_id is not None and item.deadline is not None
        ok = await teams.add_migrated_entry(doc["_id"], item.version, item.round_id, doc["squad"], item.saved_at, item.deadline)
        item.action = "created" if ok else "changed"
        if not ok:
            item.reason = "the team changed, already has the entry, or the deadline passed meanwhile; re-run to re-plan"
