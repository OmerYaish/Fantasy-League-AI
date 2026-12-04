"""DEPRECATED: deleting players who are not on UEFA's official lists is no longer done.

Registration now only decides selectability, in `player_eligibility` (see app.services.player_eligibility and
`python -m app.player_eligibility`); players and their statistics stay stored. What remains here is the restore
path for the one deletion that was applied (79 players, season 12, 2026-12-03), whose `player_exclusions`
records keep the Sport5 sync from writing those players back until they are restored on purpose.

Restore re-inserts the backed-up `players` / `player_season_stats` documents that are missing and lifts their
exclusions. It never touches `player_eligibility`: a restored player has no eligibility decision and therefore
stays unavailable until an eligibility refresh verifies them.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bson import json_util

EXCLUSIONS = "player_exclusions"
MAINTENANCE_LOG = "maintenance_log"
RESTORABLE = ("players", "player_season_stats")
_JSON = json_util.JSONOptions(json_mode=json_util.JSONMode.CANONICAL, tz_aware=False)


class CleanupError(Exception):
    """The restore cannot proceed safely; nothing was written."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_backup(path: Path) -> dict[str, Any]:
    data = json_util.loads(path.read_text(encoding="utf-8"), json_options=_JSON)
    if data.get("kind") != "player_cleanup_backup":
        raise CleanupError(f"{path} is not a player cleanup backup")
    return data


async def _docs(db: Any, collection: str, query: dict[str, Any]) -> list[dict[str, Any]]:
    return await db[collection].find(query).to_list(None)


async def restore_backup(db: Any, backup: dict[str, Any], apply: bool) -> dict[str, Any]:
    """Re-insert backed-up player documents that are missing and lift their exclusions (eligibility untouched)."""
    report: dict[str, Any] = {"insert": {}, "already_present": {}}
    for name in RESTORABLE:
        docs = backup["collections"].get(name, [])
        present = {d["_id"] for d in await _docs(db, name, {"_id": {"$in": [d["_id"] for d in docs]}})}
        missing = [d for d in docs if d["_id"] not in present]
        report["insert"][name], report["already_present"][name] = len(missing), len(present)
        if apply:
            for d in missing:
                await db[name].insert_one(d)
    ids, season = backup["candidate_ids"], backup["season_id"]
    report["exclusions_to_lift"] = len(await _docs(db, EXCLUSIONS, {"season_id": season, "player_id": {"$in": ids}}))
    if apply:
        await db[EXCLUSIONS].delete_many({"season_id": season, "player_id": {"$in": ids}})
        await db[MAINTENANCE_LOG].insert_one({"action": "player_cleanup_restore", "season_id": season, "at": datetime.now(UTC),
                                              "player_ids": ids, "inserted": report["insert"]})
    return report
