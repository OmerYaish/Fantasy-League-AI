"""Which players can be picked: Sport5's own team-builder rule (the only authority for selectability).

Sport5's team builder (fantasyleague.sport5.co.il, verified in its frontend bundle 2026-12-04) loads the whole
pool from `Players/GetTeamsAndPlayers` and the current round from `Leagues/Get`, then:
1. hides every player with `missingStatus == 2` (NotInRoster);
2. greys out, and refuses clicks on, players whose club has no game in the current round
   (games of that round with `skipPointsCalculation` false);
3. offers optional UI filters only (name, clubs, position, price, "hide unavailable"; all off by default).
Injured (`injuredStatus` 1) and expelled (`expelledStatus` 1) players keep a badge but stay selectable.

`RULE_VERSION` names exactly that rule; `decide` applies it. The result is stored per season as one approved
`sport5_selection` snapshot (selectable ids, hidden ids with their reason, round, capture time, checksum). It is
written ONLY by the explicit, reviewed selection refresh (`python -m app.player_selection`: dry run, then
`--plan ... --apply`); the routine Sport5 sync never changes it and only reports what a refresh would change.
The replaced snapshot is kept in `sport5_selection_history`. UEFA registration (`player_eligibility`) is
supplementary evidence only and never decides selectability.

The approved snapshot stays authoritative for as long as it is valid: its age and round are informational (for
auditing), never a reason to block selection. Fallback (`Sport5Selection`): a missing snapshot, or one whose
structure or checksum is invalid, makes nobody selectable and is reported as an error (fail closed) — never
"everyone is selectable".
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from datetime import UTC, datetime
from typing import Any, Iterable

RULE_VERSION = "sport5_team_builder_v1"
SELECTION = "sport5_selection"
SELECTION_HISTORY = "sport5_selection_history"

SELECTABLE = "selectable"
NOT_IN_ROSTER = "not_in_roster"  # Sport5 missingStatus 2: hidden from the team builder
CLUB_NOT_IN_ROUND = "club_not_in_round"  # club has no counted game in the current round: greyed out, not clickable
NOT_IN_SPORT5_POOL = "not_in_sport5_pool"  # stored here, but absent from Sport5's latest pool
NO_SNAPSHOT = "no_sport5_snapshot"  # the season has no Sport5 selection snapshot yet
NOT_IN_ROSTER_CODE = 2
POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


def playing_clubs(fixtures: Iterable[Any], round_id: int) -> set[int]:
    """Clubs with a counted game in the round (Sport5: games of the round without skipPointsCalculation)."""
    out: set[int] = set()
    for f in fixtures:
        get = f.get if isinstance(f, dict) else lambda k, f=f: getattr(f, k, None)
        if get("round_id") == round_id and not get("skip_points_calculation"):
            out.update((get("team_a_id"), get("team_b_id")))
    return out


def status_of(missing_status_code: int | None, team_id: int, clubs: set[int]) -> str:
    if missing_status_code == NOT_IN_ROSTER_CODE:
        return NOT_IN_ROSTER
    if team_id not in clubs:
        return CLUB_NOT_IN_ROUND
    return SELECTABLE


def decide(players: Iterable[Any], fixtures: Iterable[Any], round_id: int) -> dict[int, str]:
    """Sport5's team-builder status of every player in a Sport5 pool (Player models or pool rows)."""
    clubs = playing_clubs(fixtures, round_id)
    out = {}
    for p in players:
        get = p.get if isinstance(p, dict) else lambda k, p=p: getattr(p, k, None)
        pid = get("id") if get("id") is not None else get("player_id")
        out[pid] = status_of(get("missing_status_code"), get("team_id"), clubs)
    return out


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def statuses_checksum(doc: dict[str, Any]) -> str:
    """Checksum of a snapshot's decisions (round and the three id lists); stored as `statuses_sha256`."""
    return _sha({k: doc[k] for k in ("round_id", "selectable_ids", "not_in_roster_ids", "club_not_in_round_ids")})


def snapshot_document(season_id: int, round_id: int, captured_at: datetime, players: Iterable[Any], fixtures: Iterable[Any],
                      written_by: str, source: str) -> dict[str, Any]:
    """The season's selection snapshot from one Sport5 response (players with team, position and missingStatus)."""
    players = list(players)
    statuses = decide(players, fixtures, round_id)
    position = {}
    for p in players:
        get = p.get if isinstance(p, dict) else lambda k, p=p: getattr(p, k, None)
        code = get("position_code") if get("position_code") is not None else get("position")
        position[get("id") if get("id") is not None else get("player_id")] = POSITIONS.get(code, str(code))
    by_status: dict[str, list[int]] = {SELECTABLE: [], NOT_IN_ROSTER: [], CLUB_NOT_IN_ROUND: []}
    for pid, s in sorted(statuses.items()):
        by_status[s].append(pid)
    counts = {"pool": len(statuses), **{s: len(ids) for s, ids in by_status.items()},
              "selectable_by_position": dict(sorted(Counter(position[p] for p in by_status[SELECTABLE]).items()))}
    captured = captured_at.astimezone(UTC) if captured_at.tzinfo else captured_at.replace(tzinfo=UTC)
    doc = {"season_id": season_id, "round_id": round_id, "captured_at": captured.replace(tzinfo=None), "rule_version": RULE_VERSION,
           "source": source, "written_by": written_by, "selectable_ids": by_status[SELECTABLE],
           "not_in_roster_ids": by_status[NOT_IN_ROSTER], "club_not_in_round_ids": by_status[CLUB_NOT_IN_ROUND], "counts": counts}
    doc["statuses_sha256"] = statuses_checksum(doc)
    doc["snapshot_id"] = f"s{season_id}_r{round_id}_{captured.strftime('%Y%m%dT%H%M%SZ')}_{doc['statuses_sha256'][:8]}"
    return doc


# ── Read side: player API, squad saves, prediction freezes and any optimizer or recommender ─────────


def snapshot_problem(doc: dict[str, Any] | None) -> str | None:
    """Why a stored snapshot cannot be trusted (None: valid). Checks structure and the decisions' checksum."""
    if doc is None:
        return "missing"
    try:
        lists = {k: doc[k] for k in ("selectable_ids", "not_in_roster_ids", "club_not_in_round_ids")}
        if not all(isinstance(v, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in v) for v in lists.values()):
            return "invalid: id lists are malformed"
        flat = [i for v in lists.values() for i in v]
        if len(flat) != len(set(flat)):
            return "invalid: a player has more than one status"
        if not lists["selectable_ids"]:
            return "invalid: no selectable players"
        if doc.get("rule_version") != RULE_VERSION:
            return f"invalid: unknown rule version {doc.get('rule_version')!r}"
        if not isinstance(doc.get("round_id"), int) or not isinstance(doc.get("captured_at"), datetime):
            return "invalid: round or capture time missing"
        if doc.get("statuses_sha256") != statuses_checksum(doc):
            return "invalid: checksum does not match the stored decisions"
    except (KeyError, TypeError):
        return "invalid: required fields missing"
    return None


@dataclass(frozen=True)
class Sport5Selection:
    """The season's approved Sport5 selection. Valid indefinitely; refreshed only by an explicit, reviewed apply."""
    season_id: int
    snapshot: dict[str, Any] | None
    current_round_id: int | None = None

    @cached_property
    def problem(self) -> str | None:
        return snapshot_problem(self.snapshot)

    @property
    def available(self) -> bool:
        return self.problem is None

    @property
    def captured_at(self) -> datetime | None:
        """When Sport5's data behind the snapshot was fetched (informational, for auditing)."""
        c = (self.snapshot or {}).get("captured_at")
        if not isinstance(c, datetime):
            return None
        return c.replace(tzinfo=UTC) if c.tzinfo is None else c

    @cached_property
    def _selectable(self) -> frozenset[int]:
        return frozenset(self.snapshot["selectable_ids"]) if self.available else frozenset()

    @cached_property
    def _hidden(self) -> dict[int, str]:
        if not self.available:
            return {}
        return {**{pid: NOT_IN_ROSTER for pid in self.snapshot["not_in_roster_ids"]},
                **{pid: CLUB_NOT_IN_ROUND for pid in self.snapshot["club_not_in_round_ids"]}}

    def status(self, player_id: int) -> str:
        if not self.available:
            return NO_SNAPSHOT
        if player_id in self._selectable:
            return SELECTABLE
        return self._hidden.get(player_id, NOT_IN_SPORT5_POOL)

    def is_selectable(self, player_id: int) -> bool:
        """Selectable per the approved snapshot (always False while it is missing or invalid)."""
        return player_id in self._selectable

    def selectable_ids(self, player_ids: Iterable[int]) -> list[int]:
        """Candidates for selection, recommendations and squad optimization. Every optimizer or recommender must
        draw its candidates through this (or `is_selectable`), the same rule as the player API and squad saves."""
        return [pid for pid in player_ids if self.is_selectable(pid)]

    def unselectable_ids(self, player_ids: Iterable[int]) -> list[int]:
        return sorted({pid for pid in player_ids if not self.is_selectable(pid)})

    def api_fields(self, player_id: int) -> dict[str, Any]:
        return {"selectable": self.is_selectable(player_id), "selection_status": self.status(player_id)}

    def meta(self) -> dict[str, Any]:
        s = self.snapshot or {}
        return {"season_id": self.season_id, "available": self.available, "error": self.problem,
                "rule_version": RULE_VERSION, "snapshot_id": s.get("snapshot_id"), "round_id": s.get("round_id"),
                "current_round_id": self.current_round_id,
                "captured_at": self.captured_at.isoformat() if self.captured_at else None,
                "counts": s.get("counts") if self.available else None}


class SelectionUnavailable(Exception):
    """The season has no valid approved Sport5 selection snapshot."""


async def load_selection(db: Any, season_id: int, current_round_id: int | None = None) -> Sport5Selection:
    return Sport5Selection(season_id, await db[SELECTION].find_one({"season_id": season_id}), current_round_id)


def changes(previous: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, list[int]]:
    old = set(previous["selectable_ids"]) if previous else set()
    cur = set(new["selectable_ids"])
    return {"became_selectable": sorted(cur - old), "became_unselectable": sorted(old - cur)}
