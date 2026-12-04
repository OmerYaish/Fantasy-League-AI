"""The manual Sport5 selection refresh (and the initial migration to the Sport5 policy): dry run, apply, revert.

This is the ONLY writer of the approved `sport5_selection` snapshot; the routine sync never changes it.

From one fresh Sport5 response (pool + current round) it plans exactly:
- the season's `sport5_selection` snapshot (the previous one, if any, goes to `sport5_selection_history`);
- restoring players that the earlier registration cleanup deleted and Sport5 now offers: their backed-up `players`
  and `player_season_stats` documents (original `_id`s, history intact), with the fresh Sport5 fields on top;
- inserting players Sport5 offers that were never stored (new Sport5 ids, normalized like the sync does);
- lifting the exclusions of the restored players. Exclusion records are marked `lifted_at`, never deleted.

Matching is by exact Sport5 player id only; nothing is merged or migrated on name similarity. Players that Sport5
no longer offers stay stored (with their history and saved-squad references); they just stop being selectable.
UEFA registration records (`player_eligibility`), saved squads, round entries, matches, predictions and freezes are
never written.

Apply is one transaction (batched writes), refuses a plan whose Sport5 fetch is older than PLAN_MAX_AGE_HOURS
(the reviewed decisions must be current when written; the applied snapshot itself never expires) or any drift
since the dry run, and is
idempotent: a plan already applied is a no-op. Revert removes exactly the documents the plan inserted (only while
they are unchanged), re-instates the lifted exclusions and the previous snapshot.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from bson import ObjectId, json_util

from app.repositories.fantasy import to_document
from app.services.sport5_selection import (
    POSITIONS,
    RULE_VERSION,
    SELECTABLE,
    SELECTION,
    SELECTION_HISTORY,
    decide,
    snapshot_document,
)

PLAYERS = "players"
SEASON_STATS = "player_season_stats"
EXCLUSIONS = "player_exclusions"
MAINTENANCE_LOG = "maintenance_log"
TEAMS = "fantasy_teams"
ELIGIBILITY = "player_eligibility"
APPLY_ACTION = "sport5_selection_migration_apply"
REVERT_ACTION = "sport5_selection_migration_revert"
_JSON = json_util.JSONOptions(json_mode=json_util.JSONMode.CANONICAL, tz_aware=False)
PLAN_MAX_AGE_HOURS = 48.0  # a reviewed plan must be applied within this time of its Sport5 fetch


class MigrationError(Exception):
    """The migration cannot proceed safely; nothing was written."""


def dumps(value: Any) -> str:
    return json_util.dumps(value, json_options=_JSON, indent=1, ensure_ascii=False)


def loads(text: str) -> Any:
    return json_util.loads(text, json_options=_JSON)


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json_util.dumps(value, json_options=_JSON, sort_keys=True).encode()).hexdigest()


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt


async def _docs(db: Any, collection: str, query: dict[str, Any], session: Any = None) -> list[dict[str, Any]]:
    kw = {"session": session} if session is not None else {}
    return await db[collection].find(query, **kw).to_list(None)


def squad_ids(squad: Any) -> set[int]:
    ids: set[int] = set()
    if not isinstance(squad, dict):
        return ids
    for group in ("starters", "bench"):
        for v in (squad.get(group) or {}).values():
            ids.update(i for i in (v if isinstance(v, list) else [v]) if isinstance(i, int))
    ids.update(i for i in (squad.get("captain_id"), squad.get("vice_captain_id")) if isinstance(i, int))
    return ids


# ── Source snapshot ────────────────────────────────────────────────────────────────────────────────────


def source_document(season_id: int, round_id: int, fetched_at: datetime, players: Iterable[Any], fixtures: Iterable[Any]) -> dict[str, Any]:
    """The minimum Sport5 fields the decision uses (kept locally with the plan; personal use only, Sport5 terms)."""
    return {
        "kind": "sport5_selection_source", "season_id": season_id, "round_id": round_id, "fetched_at": _naive_utc(fetched_at),
        "endpoints": ["GET /api/Players/GetTeamsAndPlayers?seasonId={season}", "GET /api/Leagues/Get?seasonId={season}"],
        "players": sorted(({"id": p.id, "team_id": p.team_id, "name": p.name, "position_code": p.position_code,
                            "price": p.price, "missing_status_code": p.missing_status_code,
                            "injured_status_code": p.injured_status_code, "expelled_status_code": p.expelled_status_code}
                           for p in players), key=lambda d: d["id"]),
        "fixtures": sorted(({"id": f.id, "round_id": f.round_id, "team_a_id": f.team_a_id, "team_b_id": f.team_b_id,
                             "skip_points_calculation": f.skip_points_calculation} for f in fixtures), key=lambda d: d["id"]),
    }


# ── Plan ─────────────────────────────────────────────────────────────────────────────────────────────────


async def build_plan(db: Any, season_id: int, round_id: int, fetched_at: datetime, players: list[Any], fixtures: list[Any],
                     cleanup_backup: dict[str, Any] | None, source_file: str, source_sha256: str,
                     now: datetime | None = None) -> dict[str, Any]:
    """Everything the apply will write, plus the expectations it re-checks. Reads only."""
    now = now or datetime.now(UTC)
    fresh = {p.id: p for p in players}
    selection = snapshot_document(season_id, round_id, fetched_at, players, fixtures, written_by="selection_migration",
                                  source="Players/GetTeamsAndPlayers + Leagues/Get")
    selectable = set(selection["selectable_ids"])
    statuses = decide(players, fixtures, round_id)

    stored = {d["id"]: d for d in await _docs(db, PLAYERS, {"season_id": season_id})}
    exclusions = {d["player_id"]: d for d in await _docs(db, EXCLUSIONS, {"season_id": season_id})}
    active_exclusions = {pid: d for pid, d in exclusions.items() if "lifted_at" not in d}
    previous = await db[SELECTION].find_one({"season_id": season_id})
    approved = set(previous["selectable_ids"]) if previous else None

    backup_players = {d["id"]: d for d in (cleanup_backup or {}).get("collections", {}).get(PLAYERS, [])
                      if d.get("season_id") == season_id}
    backup_stats: dict[int, list[dict[str, Any]]] = {}
    for d in (cleanup_backup or {}).get("collections", {}).get(SEASON_STATS, []):
        if d.get("season_id") == season_id:
            backup_stats.setdefault(d["player_id"], []).append(d)

    synced_at = _naive_utc(fetched_at)
    restore_players, restore_stats, identity_notes, unrestorable = [], [], [], []
    to_restore = sorted(pid for pid in selectable if pid in active_exclusions and pid not in stored)
    for pid in to_restore:
        old = backup_players.get(pid)
        if old is None:
            unrestorable.append(pid)  # excluded but not in the backup: never invented
            continue
        p = fresh[pid]
        if (old.get("team_id"), old.get("name")) != (p.team_id, p.name):
            identity_notes.append({"player_id": pid, "backup": [old.get("team_id"), old.get("name")], "sport5": [p.team_id, p.name]})
        restore_players.append({**old, **to_document(p, season_id=season_id, in_pool=True), "synced_at": synced_at,
                                "restored_by": "sport5_selection_migration"})
        restore_stats.extend(backup_stats.get(pid, []))
    new_ids = sorted(pid for pid in selectable if pid not in stored and pid not in exclusions)
    new_players = [{"_id": ObjectId(), **to_document(fresh[pid], season_id=season_id, in_pool=True), "synced_at": synced_at,
                    "inserted_by": "sport5_selection_migration"} for pid in new_ids]
    lifted = sorted(pid for pid in to_restore if pid not in unrestorable)

    # Expected active list after the apply: stored in-pool players (plus inserted ones) that Sport5 offers.
    after_pool = {pid for pid, d in stored.items() if d.get("in_pool")} | set(lifted) | set(new_ids)
    before_list = sorted(pid for pid, d in stored.items() if d.get("in_pool"))  # pool, before any selection filter
    after_list = sorted(after_pool & selectable)
    position_of = {pid: POSITIONS.get(fresh[pid].position_code) if pid in fresh else stored.get(pid, {}).get("position")
                   for pid in after_pool | set(stored)}

    teams = await _docs(db, TEAMS, {"season_id": season_id, "version": {"$gt": 0}})
    squad_rows = []
    for t in teams:
        current = squad_ids(t.get("squad"))
        entries = {rid: squad_ids(e.get("squad")) for rid, e in (t.get("rounds") or {}).items()}
        squad_rows.append({"team_ref": canonical_sha(t["_id"])[:10], "players": len(current),
                           "unselectable_after": sorted(current - selectable),
                           "not_stored_after": sorted(current - after_pool - set(stored)),
                           "entry_rounds": sorted(entries, key=str),
                           "entry_players_unselectable_after": sorted(set().union(*entries.values()) - selectable) if entries else []})

    plan = {
        "kind": "sport5_selection_migration_plan", "season_id": season_id, "round_id": round_id, "rule_version": RULE_VERSION,
        "created_at": _naive_utc(now),
        "source": {"fetched_at": synced_at, "file": source_file, "sha256": source_sha256},
        "selection": selection,
        "previous_selection_sha256": canonical_sha(previous) if previous else None,
        "previous_selection_id": previous.get("snapshot_id") if previous else None,
        "restore": {"player_ids": lifted, "players": restore_players, "player_season_stats": restore_stats},
        "insert": {"player_ids": new_ids, "players": new_players},
        "lift_exclusions": {"player_ids": lifted, "ids": [active_exclusions[pid]["_id"] for pid in lifted],
                            "sha256": canonical_sha([active_exclusions[pid] for pid in lifted])},
        "report": {
            "sport5_pool": len(fresh), "statuses": dict(Counter(statuses.values())),
            "selectable_by_position": selection["counts"]["selectable_by_position"],
            "api_before": {"pool_players": len(before_list)},
            "api_after": {"total": len(after_list),
                          "by_position": dict(sorted(Counter(position_of[p] for p in after_list).items(), key=lambda kv: str(kv[0])))},
            "selectable_not_listed_after": sorted(selectable - set(after_list)),
            "unrestorable_excluded": unrestorable,
            "excluded_staying_excluded": sorted(pid for pid in active_exclusions if pid not in lifted),
            # In-pool stored players the active list drops after the migration, by Sport5 status.
            "stored_not_selectable": {s: ids for s in sorted({statuses.get(pid, "not_in_sport5_pool") for pid in stored} - {SELECTABLE})
                                      if (ids := sorted(pid for pid in stored if stored[pid].get("in_pool")
                                                        and statuses.get(pid, "not_in_sport5_pool") == s))},
            "stored_missing_from_sport5": sorted(set(stored) - set(fresh)),
            "selectable_stored_not_in_pool": sorted(pid for pid in selectable if pid in stored and not stored[pid].get("in_pool")),
            "stored_status_differs": sorted(pid for pid, d in stored.items() if pid in fresh and
                                            (d.get("team_id"), d.get("missing_status_code")) !=
                                            (fresh[pid].team_id, fresh[pid].missing_status_code)),
            "restore_identity_notes": identity_notes,
            # Against the currently approved snapshot (None: first snapshot of the season).
            "changes_vs_approved": None if approved is None else {
                "became_selectable": sorted(selectable - approved), "became_unselectable": sorted(approved - selectable),
                "approved_ids_missing_from_sport5": sorted(approved - set(fresh))},
            "club_changes": sorted(([pid, d.get("team_id"), fresh[pid].team_id] for pid, d in stored.items()
                                    if pid in fresh and d.get("team_id") != fresh[pid].team_id), key=lambda x: x[0]),
            "saved_squads": squad_rows,
        },
    }
    plan["plan_id"] = f"sel_s{season_id}_r{round_id}_{synced_at.strftime('%Y%m%dT%H%M%SZ')}_{canonical_sha(plan)[:8]}"
    return plan


# ── Checks, apply, validate ──────────────────────────────────────────────────────────────────────────


async def applied_entry(db: Any, plan: dict[str, Any]) -> dict[str, Any] | None:
    entries = await _docs(db, MAINTENANCE_LOG, {"action": APPLY_ACTION, "plan_id": plan["plan_id"]})
    reverted = await _docs(db, MAINTENANCE_LOG, {"action": REVERT_ACTION, "plan_id": plan["plan_id"]})
    return entries[-1] if entries and len(entries) > len(reverted) else None


async def check_plan(db: Any, plan: dict[str, Any], now: datetime, max_age_hours: float = PLAN_MAX_AGE_HOURS,
                     session: Any = None) -> list[str]:
    """Why the plan can no longer be applied as-is (empty: safe to apply)."""
    problems = []
    season_id = plan["season_id"]
    season = await db["seasons"].find_one({"id": season_id}, **({"session": session} if session else {}))
    if season is None or season.get("current_round_id") != plan["round_id"]:
        problems.append(f"the stored season's current round is {season and season.get('current_round_id')}, the plan's is {plan['round_id']}")
    age = _naive_utc(now) - plan["source"]["fetched_at"]
    if age > timedelta(hours=max_age_hours) or age < timedelta(0):
        problems.append(f"the plan's Sport5 fetch is {age} old (plans expire after {max_age_hours} h): run a new dry run")
    previous = await db[SELECTION].find_one({"season_id": season_id}, **({"session": session} if session else {}))
    if (canonical_sha(previous) if previous else None) != plan["previous_selection_sha256"]:
        problems.append("the season's selection snapshot changed since the dry run")
    ids = plan["restore"]["player_ids"] + plan["insert"]["player_ids"]
    present = await _docs(db, PLAYERS, {"season_id": season_id, "id": {"$in": ids}}, session)
    if present:
        problems.append(f"players already stored since the dry run: {sorted(d['id'] for d in present)[:10]}")
    oids = [d["_id"] for d in plan["restore"]["players"] + plan["insert"]["players"]]
    if await _docs(db, PLAYERS, {"_id": {"$in": oids}}, session):
        problems.append("player document ids already in use")
    stat_ids = [d["_id"] for d in plan["restore"]["player_season_stats"]]
    if stat_ids and await _docs(db, SEASON_STATS, {"_id": {"$in": stat_ids}}, session):
        problems.append("season-stat document ids already in use")
    exclusions = await _docs(db, EXCLUSIONS, {"_id": {"$in": plan["lift_exclusions"]["ids"]}}, session)
    by_pid = {d["player_id"]: d for d in exclusions}
    if canonical_sha([by_pid.get(pid) for pid in plan["lift_exclusions"]["player_ids"]]) != plan["lift_exclusions"]["sha256"]:
        problems.append("the exclusions to lift changed since the dry run")
    return problems


async def _write(db: Any, plan: dict[str, Any], now: datetime, session: Any = None) -> dict[str, int]:
    kw = {"session": session} if session is not None else {}
    at = _naive_utc(now)
    players = plan["restore"]["players"] + plan["insert"]["players"]
    if players:
        await db[PLAYERS].insert_many([dict(d) for d in players], ordered=True, **kw)
    stats = plan["restore"]["player_season_stats"]
    if stats:
        await db[SEASON_STATS].insert_many([dict(d) for d in stats], ordered=True, **kw)
    lifted = 0
    if plan["lift_exclusions"]["ids"]:
        res = await db[EXCLUSIONS].update_many(
            {"_id": {"$in": plan["lift_exclusions"]["ids"]}, "lifted_at": {"$exists": False}},
            {"$set": {"lifted_at": at, "lifted_by": plan["plan_id"], "lifted_reason": "selectable_in_sport5_team_builder"}}, **kw)
        lifted = res.modified_count
    previous = await db[SELECTION].find_one({"season_id": plan["season_id"]}, **kw)
    if previous is not None:
        await db[SELECTION_HISTORY].insert_one({**{k: v for k, v in previous.items() if k != "_id"}, "replaced_at": at,
                                                "replaced_by": plan["selection"]["snapshot_id"]}, **kw)
        await db[SELECTION].delete_many({"season_id": plan["season_id"]}, **kw)
    await db[SELECTION].insert_one(dict(plan["selection"]), **kw)
    await db[MAINTENANCE_LOG].insert_one({
        "action": APPLY_ACTION, "plan_id": plan["plan_id"], "season_id": plan["season_id"], "at": at,
        "selection_snapshot_id": plan["selection"]["snapshot_id"], "previous_selection_id": plan["previous_selection_id"],
        "restored_player_ids": plan["restore"]["player_ids"], "inserted_player_ids": plan["insert"]["player_ids"],
        "lifted_exclusions": plan["lift_exclusions"]["player_ids"], "source_sha256": plan["source"]["sha256"]}, **kw)
    return {"players_inserted": len(players), "season_stats_inserted": len(stats), "exclusions_lifted": lifted}


async def apply_plan(db: Any, plan: dict[str, Any], client: Any = None, now: datetime | None = None,
                     max_age_hours: float = PLAN_MAX_AGE_HOURS) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if await applied_entry(db, plan) is not None:
        return {"status": "already_applied", "validation": await validate_after(db, plan)}
    problems = await check_plan(db, plan, now, max_age_hours)
    if problems:
        raise MigrationError("; ".join(problems))
    if client is not None:
        async with client.start_session() as session:
            async def txn(s: Any) -> dict[str, int]:
                inner = await check_plan(db, plan, now, max_age_hours, s)  # re-checked inside the transaction
                if inner:
                    raise MigrationError("; ".join(inner))
                return await _write(db, plan, now, s)
            written = await session.with_transaction(txn)
    else:
        written = await _write(db, plan, now)
    return {"status": "applied", **written, "validation": await validate_after(db, plan)}


async def validate_after(db: Any, plan: dict[str, Any]) -> dict[str, Any]:
    season_id = plan["season_id"]
    current = await db[SELECTION].find_one({"season_id": season_id})
    pool = {d["id"] for d in await _docs(db, PLAYERS, {"season_id": season_id, "in_pool": True})}
    listed = pool & set(plan["selection"]["selectable_ids"])
    ids = plan["restore"]["player_ids"] + plan["insert"]["player_ids"]
    return {
        "selection_is_plan": bool(current and current.get("snapshot_id") == plan["selection"]["snapshot_id"]),
        "api_players": len(listed), "expected_api_players": plan["report"]["api_after"]["total"],
        "planned_players_present": len({d["id"] for d in await _docs(db, PLAYERS, {"season_id": season_id, "id": {"$in": ids}})}),
        "planned_players": len(ids),
        "exclusions_still_active": len(await _docs(db, EXCLUSIONS, {"season_id": season_id, "player_id": {"$in": plan["lift_exclusions"]["player_ids"]},
                                                                  "lifted_at": {"$exists": False}})),
    }


# ── Revert ──────────────────────────────────────────────────────────────────────────────────────────


def revert_document(plan: dict[str, Any], previous_selection: dict[str, Any] | None) -> dict[str, Any]:
    inserted = plan["restore"]["players"] + plan["insert"]["players"]
    return {"kind": "sport5_selection_migration_revert", "plan_id": plan["plan_id"], "season_id": plan["season_id"],
            "applied_selection_id": plan["selection"]["snapshot_id"], "previous_selection": previous_selection,
            "players": [{"_id": d["_id"], "id": d["id"], "sha256": canonical_sha(d)} for d in inserted],
            "player_season_stats": [{"_id": d["_id"], "sha256": canonical_sha(d)} for d in plan["restore"]["player_season_stats"]],
            "lifted_exclusion_ids": plan["lift_exclusions"]["ids"]}


async def revert(db: Any, rev: dict[str, Any], apply: bool, client: Any = None, now: datetime | None = None) -> dict[str, Any]:
    """Undo an applied plan. Refuses if any inserted document changed since (for example a later sync updated it)."""
    now = now or datetime.now(UTC)
    problems = []
    for name, items in ((PLAYERS, rev["players"]), (SEASON_STATS, rev["player_season_stats"])):
        docs = {d["_id"]: d for d in await _docs(db, name, {"_id": {"$in": [i["_id"] for i in items]}})}
        changed = [i["_id"] for i in items if i["_id"] in docs and canonical_sha(docs[i["_id"]]) != i["sha256"]]
        if changed:
            problems.append(f"{len(changed)} {name} documents changed since the apply")
    current = await db[SELECTION].find_one({"season_id": rev["season_id"]})
    if current is not None and current.get("snapshot_id") != rev["applied_selection_id"]:
        problems.append("the selection snapshot was replaced since the apply (a later sync): revert would discard it")
    report = {"players_to_remove": len(rev["players"]), "season_stats_to_remove": len(rev["player_season_stats"]),
              "exclusions_to_reinstate": len(rev["lifted_exclusion_ids"]),
              "selection_restored_to": (rev["previous_selection"] or {}).get("snapshot_id"), "problems": problems}
    if not apply or problems:
        return {**report, "applied": False}

    async def write(session: Any = None) -> None:
        kw = {"session": session} if session is not None else {}
        at = _naive_utc(now)
        await db[PLAYERS].delete_many({"_id": {"$in": [i["_id"] for i in rev["players"]]}}, **kw)
        if rev["player_season_stats"]:
            await db[SEASON_STATS].delete_many({"_id": {"$in": [i["_id"] for i in rev["player_season_stats"]]}}, **kw)
        await db[EXCLUSIONS].update_many({"_id": {"$in": rev["lifted_exclusion_ids"]}, "lifted_by": rev["plan_id"]},
                                         {"$unset": {"lifted_at": "", "lifted_by": "", "lifted_reason": ""}}, **kw)
        if current is not None:
            await db[SELECTION_HISTORY].insert_one({**{k: v for k, v in current.items() if k != "_id"}, "replaced_at": at,
                                                    "replaced_by": f"revert:{rev['plan_id']}"}, **kw)
        await db[SELECTION].delete_many({"season_id": rev["season_id"]}, **kw)
        if rev["previous_selection"] is not None:
            await db[SELECTION].insert_one(dict(rev["previous_selection"]), **kw)
        await db[MAINTENANCE_LOG].insert_one({"action": REVERT_ACTION, "plan_id": rev["plan_id"], "season_id": rev["season_id"],
                                              "at": at, **{k: v for k, v in report.items() if k != "problems"}}, **kw)

    if client is not None:
        async with client.start_session() as session:
            await session.with_transaction(write)
    else:
        await write()
    return {**report, "applied": True}


# ── Fingerprints ─────────────────────────────────────────────────────────────────────────────────────


FINGERPRINTED = (PLAYERS, SEASON_STATS, EXCLUSIONS, SELECTION, SELECTION_HISTORY, ELIGIBILITY, TEAMS, MAINTENANCE_LOG)


async def fingerprints(db: Any, season_id: int) -> dict[str, dict[str, Any]]:
    """Count and content hash of every collection the migration reads or writes (season-scoped where it has one)."""
    out = {}
    for name in FINGERPRINTED:
        query = {} if name == MAINTENANCE_LOG else {"season_id": season_id}
        docs = sorted(await _docs(db, name, query), key=lambda d: str(d["_id"]))
        out[name] = {"count": len(docs), "sha256": canonical_sha(docs)}
    return out


def write_json(path: Path, value: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(value), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()
