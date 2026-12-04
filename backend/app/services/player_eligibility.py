"""Season-specific player eligibility: which stored Sport5 players may be used in the active fantasy experience.

Players are never deleted for eligibility. Every Sport5 record stays in `players` (raw Sport5 data keeps
syncing); a separate `player_eligibility` document per (season, player) says whether the player is
selectable. Only `verified_registered` (positively matched to the club's official UEFA List A or List B) is
selectable. The status is decided by app.services.registration_matching from local evidence snapshots.

Enforcement (see `Eligibility`):
- A season with no eligibility documents is unrestricted (the state before the first applied refresh).
- Once a refresh is applied, a player without a document (e.g. a new Sport5 player added by a later sync) is
  `not_verified` and NOT selectable until a later refresh verifies them. Nothing in the Sport5 sync writes
  this collection, so no Sport5 field can make a player selectable.

The refresh is a plan/apply workflow: a dry run writes a plan (with the previous eligibility documents as a
revert file); `apply` replaces the season's documents in one transaction after checking that the inputs,
the stored identities and the previous state still match the plan; `revert` puts the previous documents
back. Players, statistics, points, squads and portraits are never written.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from bson import json_util

from app.services.registration_matching import decide, load_365, load_official

ELIGIBILITY = "player_eligibility"
EXCLUSIONS = "player_exclusions"
MAINTENANCE_LOG = "maintenance_log"

VERIFIED_REGISTERED = "verified_registered"
NOT_VERIFIED = "not_verified"
VERIFIED_NOT_REGISTERED = "verified_not_registered"
CONFLICTING_EVIDENCE = "conflicting_evidence"
STATUSES = (VERIFIED_REGISTERED, NOT_VERIFIED, VERIFIED_NOT_REGISTERED, CONFLICTING_EVIDENCE)
SELECTABLE_STATUSES = frozenset({VERIFIED_REGISTERED})
NO_RECORD = "no_eligibility_record"  # reason for a stored player that no applied refresh has decided yet

POLICY = "selectable only when positively matched to the club's official UEFA Champions League List A or List B"
_JSON = json_util.JSONOptions(json_mode=json_util.JSONMode.CANONICAL, tz_aware=False)


class EligibilityError(Exception):
    """The refresh cannot proceed safely; nothing was written."""


def status_for(decision: str, reason: str) -> str:
    """Registration decision -> eligibility status. Anything short of positive evidence is not selectable."""
    if decision == "KEEP":
        return VERIFIED_REGISTERED
    return {"confirmed_not_registered": VERIFIED_NOT_REGISTERED, "conflicting_evidence": CONFLICTING_EVIDENCE}.get(reason, NOT_VERIFIED)


# ── Read side: UEFA registration evidence. Informational only: selectability is decided by Sport5's team
# builder (app.services.sport5_selection); nothing may filter, block or rank players with this class. ─────


@dataclass(frozen=True)
class Eligibility:
    season_id: int
    records: dict[int, dict[str, Any]]  # player_id -> eligibility document

    @property
    def enforced(self) -> bool:
        return bool(self.records)

    def status(self, player_id: int) -> str | None:
        """None while the season is unrestricted; `not_verified` for a player no refresh has decided."""
        if not self.enforced:
            return None
        rec = self.records.get(player_id)
        return rec["status"] if rec else NOT_VERIFIED

    def is_registered(self, player_id: int) -> bool:
        """Positively matched to the official UEFA List A/B (the stored `selectable` flag of a record is the
        legacy name of this; it is no longer enforced anywhere)."""
        if not self.enforced:
            return True
        rec = self.records.get(player_id)
        return bool(rec and rec.get("selectable") is True and rec.get("status") in SELECTABLE_STATUSES)

    def registered_ids(self, player_ids: Iterable[int]) -> list[int]:
        return [pid for pid in player_ids if self.is_registered(pid)]

    def unregistered_ids(self, player_ids: Iterable[int]) -> list[int]:
        return sorted({pid for pid in player_ids if not self.is_registered(pid)})

    def api_fields(self, player_id: int) -> dict[str, Any]:
        return {"uefa_registration_status": self.status(player_id)}


async def load_eligibility(db: Any, season_id: int) -> Eligibility:
    docs = await db[ELIGIBILITY].find({"season_id": season_id}).to_list(None)
    return Eligibility(season_id, {d["player_id"]: d for d in docs})


# ── Refresh plan ────────────────────────────────────────────────────────────────────────────────────


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_json(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def _canonical(doc: dict[str, Any]) -> str:
    return json_util.dumps(doc, json_options=_JSON, sort_keys=True)


def previous_sha(docs: list[dict[str, Any]]) -> str:
    return sha256_json(sorted(_canonical(d) for d in docs))


def squad_player_ids(squad: Any) -> set[int]:
    """Player ids of one saved squad: starters, bench, captain and vice-captain."""
    ids: set[int] = set()
    if not isinstance(squad, dict):
        return ids
    for group in ("starters", "bench"):
        for v in (squad.get(group) or {}).values():
            ids.update(i for i in (v if isinstance(v, list) else [v]) if isinstance(i, int))
    ids.update(i for i in (squad.get("captain_id"), squad.get("vice_captain_id")) if isinstance(i, int))
    return ids


def _snapshot_date(path: Path) -> str | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("retrieved_at") or data.get("fetched_at") or data.get("generated_at")


@dataclass
class EligibilityPlan:
    season_id: int
    policy: str
    refresh_id: str
    created_at: str
    inputs: dict[str, dict[str, Any]]  # role -> {path, sha256, snapshot_date}
    identities: dict[str, list[Any]]  # str(player_id) -> [team_id, name] at planning time
    records: list[dict[str, Any]]  # the eligibility documents to write (without write timestamps)
    previous_count: int
    previous_sha256: str
    changes: dict[str, list[int]]
    squads: list[dict[str, Any]]  # saved squads holding players that are or would be unavailable
    impact: dict[str, Any]
    existing_exclusions: list[int]
    records_sha256: str = ""
    revert_file: str = ""
    revert_sha256: str = ""

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> EligibilityPlan:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in STATUSES}
        for r in self.records:
            out[r["status"]] += 1
        return out


async def _docs(db: Any, collection: str, query: dict[str, Any]) -> list[dict[str, Any]]:
    return await db[collection].find(query).to_list(None)


def _record(season_id: int, refresh_id: str, d: dict[str, Any], snapshot_date: str | None) -> dict[str, Any]:
    status = status_for(d["decision"], d["reason"])
    return {
        "season_id": season_id, "player_id": d["player_id"], "status": status, "selectable": status in SELECTABLE_STATUSES,
        "reason": d["reason"], "uefa_player_id": d["uefa_id"], "uefa_official_name": d["official_name"],
        "official_list": d["official_list"], "method": d["method"], "confidence": d["confidence"],
        "s365_id": d["s365_id"], "duplicate_of": d["duplicate_of"], "evidence": d["evidence"],
        "evidence_source": "uefa.com official club squad pages (List A/B), 365Scores squads (he/en), UEFA portrait mapping",
        "evidence_snapshot_date": snapshot_date, "sport5_name": d["name"], "sport5_team_id": d["team_id"],
        "refresh_id": refresh_id, "policy": POLICY,
    }


async def build_plan(db: Any, season_id: int, official_path: Path, s365_he_path: Path, s365_en_path: Path,
                     portrait_path: Path, now: datetime | None = None) -> EligibilityPlan:
    """Read-only: decide every stored player of the season and compare with the current eligibility."""
    now = now or datetime.now(UTC)
    players = await _docs(db, "players", {"season_id": season_id})
    if not players:
        raise EligibilityError(f"no players stored for season {season_id}")
    teams = {t["id"]: t["name"] for t in await _docs(db, "teams", {"season_id": season_id})}
    official = load_official(json.loads(official_path.read_text(encoding="utf-8")))
    s365 = load_365(json.loads(s365_he_path.read_text(encoding="utf-8")), json.loads(s365_en_path.read_text(encoding="utf-8")), teams)
    portrait = {int(k): v for k, v in json.loads(portrait_path.read_text(encoding="utf-8")).get("portraits", {}).items()}
    saved = [t for t in await _docs(db, "fantasy_teams", {"season_id": season_id}) if (t.get("version") or 0) > 0]
    in_squads = set().union(*(squad_player_ids(t.get("squad")) for t in saved)) if saved else set()
    played = {d["player_id"] for d in await _docs(db, "player_match_stats", {"season_id": season_id})
              if (d.get("minutes") or 0) > 0 or (d.get("points") or 0) != 0 or d.get("started")}
    # Only for picking one record among same-person duplicates; never decides registration itself.
    priority = {p["id"]: (p["id"] in in_squads, p["id"] in played, p.get("official_points") or 0, bool(p.get("in_pool")))
                for p in players}
    decisions = decide(players, teams, official, s365, portrait, priority)

    snapshot_date = _snapshot_date(official_path)
    refresh_id = f"eligibility_s{season_id}_{now.strftime('%Y%m%dT%H%M%SZ')}"
    records = [_record(season_id, refresh_id, asdict(d), snapshot_date) for d in sorted(decisions, key=lambda d: d.player_id)]
    new = Eligibility(season_id, {r["player_id"]: r for r in records})
    previous_docs = await _docs(db, ELIGIBILITY, {"season_id": season_id})
    old = Eligibility(season_id, {d["player_id"]: d for d in previous_docs})
    ids = sorted(p["id"] for p in players)
    changes = {
        "becoming_available": [i for i in ids if new.is_registered(i) and not old.is_registered(i)],
        "becoming_unavailable": [i for i in ids if old.is_registered(i) and not new.is_registered(i)],
        "status_changed": [i for i in ids if old.enforced and old.status(i) != new.status(i)],
    }

    squads = []
    for t in saved:
        current = squad_player_ids(t.get("squad"))
        rounds = set().union(*(squad_player_ids(r.get("squad")) for r in (t.get("rounds") or {}).values() if isinstance(r, dict))) \
            if t.get("rounds") else set()
        cur_bad, hist_bad = new.unregistered_ids(current), new.unregistered_ids(rounds - current)
        if cur_bad or hist_bad:
            squads.append({"team": str(t["_id"]), "name": t.get("name"), "version": t.get("version"),
                           "current_squad_unavailable": cur_bad, "round_entries_only_unavailable": hist_bad})

    in_pool = [p["id"] for p in players if p.get("in_pool")]
    impact = {
        "api_players_now": len(old.registered_ids(in_pool)),
        "api_players_after": len(new.registered_ids(in_pool)),
        "in_pool": len(in_pool),
        "in_pool_unavailable_after": len(new.unregistered_ids(in_pool)),
        "unavailable_with_match_history": sorted(i for i in played if i in new.records and not new.is_registered(i)),
        "saved_squads": len(saved),
        "saved_squad_players": len(in_squads),
        "saved_squad_players_unavailable": new.unregistered_ids(in_squads),
        "lists": {lst: sum(1 for r in records if r["selectable"] and r["official_list"] == lst) for lst in ("A", "B")},
        "methods": {f"{m}/{c}": n for (m, c), n in sorted(_count((r["method"], r["confidence"]) for r in records if r["selectable"]).items())},
        "reasons": dict(sorted(_count(r["reason"] for r in records if not r["selectable"]).items())),
    }
    inputs = {role: {"path": str(p), "sha256": sha256_file(p), "snapshot_date": _snapshot_date(p) if role != "portrait" else None}
              for role, p in (("official", official_path), ("s365_he", s365_he_path), ("s365_en", s365_en_path), ("portrait", portrait_path))}
    plan = EligibilityPlan(
        season_id=season_id, policy=POLICY, refresh_id=refresh_id, created_at=now.isoformat(), inputs=inputs,
        identities={str(p["id"]): [p["team_id"], p.get("name")] for p in sorted(players, key=lambda p: p["id"])},
        records=records, previous_count=len(previous_docs), previous_sha256=previous_sha(previous_docs), changes=changes,
        squads=squads, impact=impact,
        existing_exclusions=sorted(d["player_id"] for d in await _docs(db, EXCLUSIONS, {"season_id": season_id})),
    )
    plan.records_sha256 = sha256_json(records)
    return plan


def _count(items: Iterable[Any]) -> dict[Any, int]:
    out: dict[Any, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


# ── Revert file ─────────────────────────────────────────────────────────────────────────────────────


def write_revert(path: Path, season_id: int, refresh_id: str, previous: list[dict[str, Any]]) -> str:
    """The season's eligibility documents before the refresh (extended JSON, exact types and _ids)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"kind": "player_eligibility_revert", "season_id": season_id, "refresh_id": refresh_id,
               "created_at": datetime.now(UTC).isoformat(), "documents": previous}
    path.write_text(json_util.dumps(payload, json_options=_JSON, ensure_ascii=False, indent=1), encoding="utf-8")
    return sha256_file(path)


def read_revert(path: Path) -> dict[str, Any]:
    data = json_util.loads(path.read_text(encoding="utf-8"), json_options=_JSON)
    if data.get("kind") != "player_eligibility_revert":
        raise EligibilityError(f"{path} is not an eligibility revert file")
    return data


# ── Apply and revert ────────────────────────────────────────────────────────────────────────────────


async def check_plan(db: Any, plan: EligibilityPlan) -> dict[str, Any]:
    """Refuse when the plan no longer describes the database. Returns players added since the dry run."""
    for role, info in plan.inputs.items():
        p = Path(info["path"])
        if not p.exists() or sha256_file(p) != info["sha256"]:
            raise EligibilityError(f"input {role} ({p.name}) changed since the dry run; run the dry run again")
    if plan.records_sha256 != sha256_json(plan.records):
        raise EligibilityError("the plan's records were modified after the dry run")
    if any(r["season_id"] != plan.season_id or r["status"] not in STATUSES
           or r["selectable"] != (r["status"] in SELECTABLE_STATUSES) for r in plan.records):
        raise EligibilityError("the plan contains an invalid record")
    revert = Path(plan.revert_file)
    if not revert.exists() or sha256_file(revert) != plan.revert_sha256:
        raise EligibilityError("revert file missing or modified; run the dry run again")
    previous = await _docs(db, ELIGIBILITY, {"season_id": plan.season_id})
    if previous_sha(previous) != plan.previous_sha256 or previous_sha(read_revert(revert)["documents"]) != plan.previous_sha256:
        raise EligibilityError("the season's eligibility changed since the dry run; run the dry run again")
    live = {p["id"]: p for p in await _docs(db, "players", {"season_id": plan.season_id})}
    changed = [int(pid) for pid, (team_id, name) in plan.identities.items()
               if int(pid) not in live or live[int(pid)]["team_id"] != team_id or live[int(pid)].get("name") != name]
    if changed:
        raise EligibilityError(f"{len(changed)} players changed identity (club or name) or vanished since the dry run "
                               f"(e.g. {changed[:5]}); run the dry run again")
    return {"new_players_default_unavailable": sorted(set(live) - {int(k) for k in plan.identities})}


async def _replace(db: Any, plan: EligibilityPlan, now: datetime, extra: dict[str, Any], session: Any = None) -> int:
    kw = {"session": session} if session is not None else {}
    await db[ELIGIBILITY].delete_many({"season_id": plan.season_id}, **kw)
    # One batched insert: the whole season is written well within the transaction time limit.
    if plan.records:
        await db[ELIGIBILITY].insert_many([{**r, "decided_at": now} for r in plan.records], ordered=True, **kw)
    await db[MAINTENANCE_LOG].insert_one({
        "action": "player_eligibility_apply", "season_id": plan.season_id, "refresh_id": plan.refresh_id, "at": now,
        "policy": plan.policy, "counts": plan.counts(), "records_sha256": plan.records_sha256,
        "previous_count": plan.previous_count, "previous_sha256": plan.previous_sha256,
        "becoming_available": plan.changes["becoming_available"], "becoming_unavailable": plan.changes["becoming_unavailable"],
        "revert_file": plan.revert_file, "revert_sha256": plan.revert_sha256,
        "inputs": {k: v["sha256"] for k, v in plan.inputs.items()}, **extra}, **kw)
    return len(plan.records)


async def apply_plan(db: Any, plan: EligibilityPlan, client: Any = None, now: datetime | None = None) -> dict[str, Any]:
    """Replace the season's eligibility documents with exactly the plan's records (one transaction when a client is
    given). Touches only `player_eligibility` and `maintenance_log`."""
    extra = await check_plan(db, plan)
    now = now or datetime.now(UTC)
    if client is not None:
        async with client.start_session() as session:
            async def txn(s: Any) -> int:
                return await _replace(db, plan, now, extra, s)
            written = await session.with_transaction(txn)
    else:
        written = await _replace(db, plan, now, extra)
    return {"written": written, **extra, "validation": await validate_after(db, plan)}


async def validate_after(db: Any, plan: EligibilityPlan) -> dict[str, Any]:
    docs = await _docs(db, ELIGIBILITY, {"season_id": plan.season_id})
    stored = Eligibility(plan.season_id, {d["player_id"]: d for d in docs})
    expected = {r["player_id"]: r["status"] for r in plan.records}
    wrong = [pid for pid, s in expected.items() if stored.status(pid) != s]
    selectable_ok = all(d["selectable"] == (d["status"] == VERIFIED_REGISTERED) for d in docs)
    ok = len(docs) == len(plan.records) and not wrong and selectable_ok
    return {"ok": ok, "documents": len(docs), "expected": len(plan.records), "mismatched": wrong[:10],
            "selectable": sum(1 for d in docs if d["selectable"]), "selectable_flags_consistent": selectable_ok}


async def revert(db: Any, revert_data: dict[str, Any], apply: bool, client: Any = None) -> dict[str, Any]:
    """Put back the season's eligibility documents exactly as they were before a refresh (none = unrestricted)."""
    season, previous = revert_data["season_id"], revert_data["documents"]
    current = await _docs(db, ELIGIBILITY, {"season_id": season})
    report = {"season_id": season, "refresh_id": revert_data["refresh_id"], "current_documents": len(current),
              "restored_documents": len(previous)}
    if not apply:
        return report

    async def write(session: Any = None) -> None:
        kw = {"session": session} if session is not None else {}
        await db[ELIGIBILITY].delete_many({"season_id": season}, **kw)
        if previous:
            await db[ELIGIBILITY].insert_many([dict(d) for d in previous], ordered=True, **kw)
        await db[MAINTENANCE_LOG].insert_one({"action": "player_eligibility_revert", "season_id": season,
                                              "refresh_id": revert_data["refresh_id"], "at": datetime.now(UTC),
                                              "replaced": len(current), "restored": len(previous)}, **kw)

    if client is not None:
        async with client.start_session() as session:
            await session.with_transaction(write)
    else:
        await write()
    return report
