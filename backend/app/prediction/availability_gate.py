"""Experimental squad-selection policy `availability_gate_v1`: keep Sport5-flagged unavailable players out of the
starting XI. It changes selection only; it never changes a model's predictions.

Sport5's availability fields (enums in Sport5's own team-builder bundle, fantasyleague.sport5.co.il main.js,
read 2026-12-10; the same bundle's random-team helper `isPlayerEligible` accepts only Healthy + Playing + Playing):

| field (`*_status_code`) | values                                                                    |
|-------------------------|---------------------------------------------------------------------------|
| `injured_status_code`   | 0 Healthy, 1 Injured                                                      |
| `expelled_status_code`  | 0 Playing, 1 Expelled (suspended)                                         |
| `missing_status_code`   | 0 Playing, 1 Missing, 2 NotInRoster, 10 PlayerTeamNotInCurrentRound       |

Sport5 has no "doubtful" or "uncertain" value; the flags are binary badges. NotInRoster (2) and a club without a
game (10) are already handled by selectability (`app.services.sport5_selection`), so the frozen eligible
population never contains them: the gate does not filter them a second time, it only reports them if present.

Rule (fixed before evaluation; no thresholds, no fitted values):
- only the frozen pool snapshot captured before the deadline is read (`availability_source` must be
  `pool_snapshot_before_cutoff` and the snapshot must predate the deadline); nothing is read from later data;
- a player is barred from the starting XI when Sport5 flags him Injured (injured 1), Expelled (expelled 1) or
  Missing (missing 1);
- every other case is not gated: Healthy/Playing (available), a missing snapshot or a missing value (unknown),
  and any value outside the enums above (unrecognized, e.g. a future "doubtful" code). Unknown is never treated
  as unavailable;
- barred players stay in the candidate pool and may be chosen as substitutes (the squad structure, budget, club
  limits, seven formations, the XI objective, the bench policy and bonus-free autosub scoring are unchanged).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Iterable, Mapping

POLICY = "availability_gate_v1"
BASELINE = "baseline"
POLICIES = (BASELINE, POLICY)
PRE_DEADLINE_SOURCE = "pool_snapshot_before_cutoff"

INJURED = {0: "healthy", 1: "injured"}
EXPELLED = {0: "playing", 1: "expelled"}
MISSING = {0: "playing", 1: "missing", 2: "not_in_roster", 10: "club_not_in_round"}
GATED = {("injured_status_code", 1): "injured", ("expelled_status_code", 1): "expelled",
         ("missing_status_code", 1): "missing"}
HANDLED_BY_SELECTABILITY = {("missing_status_code", 2): "not_in_roster", ("missing_status_code", 10): "club_not_in_round"}
FIELDS = (("injured_status_code", INJURED), ("expelled_status_code", EXPELLED), ("missing_status_code", MISSING))

AVAILABLE, UNAVAILABLE, UNKNOWN, UNRECOGNIZED, NOT_SELECTABLE = "available", "unavailable", "unknown", "unrecognized", "not_selectable"


class AvailabilityLeak(Exception):
    """The availability data would not be strictly pre-deadline."""


def classify(row: Mapping[str, Any]) -> dict:
    """Availability category of one frozen pool row, with every reason. Pure."""
    if row.get("availability_source") != PRE_DEADLINE_SOURCE:
        return {"category": UNKNOWN, "reasons": ["no_pre_deadline_snapshot"]}
    values = {f: row.get(f) for f, _ in FIELDS}
    if any(v is None for v in values.values()):
        return {"category": UNKNOWN, "reasons": [f"{f}_missing" for f, v in values.items() if v is None]}
    unrecognized = [f"{f}={v}" for f, enum in FIELDS if (v := values[f]) not in enum]
    if unrecognized:
        return {"category": UNRECOGNIZED, "reasons": unrecognized}
    selectability = [why for key, why in HANDLED_BY_SELECTABILITY.items() if values[key[0]] == key[1]]
    if selectability:
        return {"category": NOT_SELECTABLE, "reasons": selectability}
    gated = [why for key, why in GATED.items() if values[key[0]] == key[1]]
    return {"category": UNAVAILABLE, "reasons": gated} if gated else {"category": AVAILABLE, "reasons": []}


def check_pre_deadline(payload: Mapping[str, Any]) -> None:
    """The frozen snapshot that supplied the flags must predate the deadline (and the freeze itself)."""
    snap = payload.get("snapshot") or {}
    deadline = (payload.get("deadline") or {}).get("deadline")
    if not snap.get("captured_at") or not deadline:
        raise AvailabilityLeak("the freeze records no snapshot time or deadline")
    if datetime.fromisoformat(snap["captured_at"]) >= datetime.fromisoformat(deadline):
        raise AvailabilityLeak("the availability snapshot was captured at or after the deadline")


def starter_exclusions(payload: Mapping[str, Any], pool: Mapping[int, Mapping[str, Any]]) -> dict:
    """`availability_gate_v1` for a frozen round: the pool players barred from the starting XI with their reasons,
    and counts of every category. Reads only the frozen payload. Pure apart from the leak check."""
    check_pre_deadline(payload)
    barred, categories, reasons = {}, Counter(), Counter()
    for pid in sorted(pool):
        c = classify(pool[pid])
        categories[c["category"]] += 1
        if c["category"] == UNAVAILABLE:
            barred[pid] = c["reasons"]
            reasons.update(c["reasons"])
    return {"policy": POLICY, "barred": barred, "categories": dict(categories), "reasons": dict(reasons),
            "snapshot_captured_at": payload["snapshot"]["captured_at"], "deadline": payload["deadline"]["deadline"]}


def barred_ids(gate: Mapping[str, Any] | None, ids: Iterable[int]) -> frozenset[int]:
    if gate is None:
        return frozenset()
    keep = set(ids)
    return frozenset(pid for pid in gate["barred"] if pid in keep)


__all__ = ["POLICY", "BASELINE", "POLICIES", "AvailabilityLeak", "classify", "check_pre_deadline", "starter_exclusions",
           "barred_ids", "AVAILABLE", "UNAVAILABLE", "UNKNOWN", "UNRECOGNIZED", "NOT_SELECTABLE"]
