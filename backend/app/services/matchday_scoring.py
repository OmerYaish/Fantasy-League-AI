"""`score-round`: user matchday results from saved round entries and official Sport5 points (Step 17E.2).

For each saved team, the squad of the matchday is resolved exactly as for transfers and locks
(services/round_entries.py: the matchday's own entry, else the latest earlier one committed before the lock;
none before a user's first entry, so late joiners get no result for earlier matchdays). Entries are only
read: `fantasy_teams` is never written. Results go to `matchday_results`, one per user, season and round.

Idempotent: the result's content hash covers the squad reference, every input record's revision and hash,
and the rules version. Re-scoring unchanged inputs writes nothing; a changed result is a new revision and
the previous one is archived. Scoring is a separate command: it never affects the transfer window.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.core.canonical import canonical_sha256
from app.repositories.scoring import MatchdayResultsStore, OfficialPointsStore
from app.repositories.teams import TeamRecord
from app.services.round_entries import squad_for_round
from app.services.squad_window import MatchdayTimes
from app.services.team_scoring import RULES_VERSION, PlayerInput, score


class RoundNotLocked(Exception):
    """The matchday has not locked yet: there is nothing to score."""


def squad_player_ids(squad: dict[str, Any]) -> list[int]:
    starters = [pid for ids in (squad.get("starters") or {}).values() for pid in ids]
    return starters + [pid for pid in (squad.get("bench") or {}).values() if pid is not None]


@dataclass
class ResultItem:
    team_ref: str
    action: Literal["new", "corrected", "unchanged", "skipped", "conflict"]
    reason: str = ""
    status: str | None = None
    total: int | None = None
    entry_round_id: int | None = None
    document: dict[str, Any] | None = field(default=None, repr=False)

    def format(self) -> str:
        what = f"{self.status}, total {self.total}" if self.status else self.reason
        source = f" (squad from round {self.entry_round_id})" if self.entry_round_id is not None else ""
        return f"team {self.team_ref}: {self.action}: {what}{source}"


def _ref(doc: dict[str, Any]) -> str:
    return canonical_sha256(str(doc["_id"]))[:8]


def squads_for_round(team_docs: list[dict[str, Any]], matchdays: list[MatchdayTimes], round_id: int) -> dict[str, Any]:
    """team ref -> (TeamRecord, LockedSquad) for teams that take part in the round."""
    out = {}
    for doc in team_docs:
        team = TeamRecord.from_doc(doc)
        locked = squad_for_round(team, matchdays, round_id)
        if locked is not None:
            out[_ref(doc)] = (doc, team, locked)
    return out


async def score_round(team_docs: list[dict[str, Any]], matchdays: list[MatchdayTimes], points: OfficialPointsStore,
                      results: MatchdayResultsStore, season_id: int, round_id: int, now: datetime, *,
                      dry_run: bool) -> list[ResultItem]:
    target = next((m for m in matchdays if m.round_id == round_id), None)
    if target is None or target.locks_at > now:
        raise RoundNotLocked(f"round {round_id} has not locked yet")
    taking_part = squads_for_round(team_docs, matchdays, round_id)
    records = await points.for_round(season_id, round_id,
                                     sorted({pid for _, _, s in taking_part.values() for pid in squad_player_ids(s.squad)}))
    items = []
    for doc in team_docs:
        ref = _ref(doc)
        if ref not in taking_part:
            items.append(ResultItem(ref, "skipped", "no squad entry for or before this matchday"))
            continue
        _, team, locked = taking_part[ref]
        inputs = {pid: PlayerInput.of(records[pid]) for pid in squad_player_ids(locked.squad) if pid in records}
        result = score(locked.squad, inputs)
        used = {str(pid): {"revision": records[pid].get("revision"), "content_hash": records[pid].get("content_hash"),
                           "finality": records[pid].get("finality")}
                for pid in squad_player_ids(locked.squad) if pid in records}
        entry = {"round_id": locked.entry_round_id, "version": locked.team_version, "committed_at": locked.committed_at,
                 "squad_hash": canonical_sha256(locked.squad), "carried_forward": locked.entry_round_id != round_id}
        content = {"entry": entry, **result.as_dict(), "inputs": used}
        document = {"user_id": doc["user_id"], "team_id": doc["_id"], "season_id": season_id, "round_id": round_id,
                    "round_index": target.index, **content, "inputs_hash": canonical_sha256(used),
                    "content_hash": canonical_sha256(content), "computed_at": now}
        stored = await results.get(user_id=doc["user_id"], season_id=season_id, round_id=round_id)
        action: Literal["new", "corrected", "unchanged"] = (
            "new" if stored is None else "unchanged" if stored.get("content_hash") == document["content_hash"] else "corrected")
        item = ResultItem(ref, action, status=result.status, total=result.total, entry_round_id=locked.entry_round_id,
                          document=document)
        if not dry_run and action != "unchanged":
            if not await results.write(document, stored, new_revision=action == "corrected", now=now):
                item.action = "conflict"
        items.append(item)
    return items


def summarize(items: list[ResultItem]) -> dict[str, Any]:
    return {"actions": dict(Counter(i.action for i in items)), "status": dict(Counter(i.status for i in items if i.status)),
            "rules_version": RULES_VERSION}
