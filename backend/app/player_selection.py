"""Manual Sport5 selection refresh: the only way the approved selectable-player list changes (see
app.services.selection_migration). The routine sync never changes it; it only reports pending differences.

    python -m app.player_selection                                   # dry run: 2 public Sport5 requests, reads MongoDB only
    python -m app.player_selection --plan <plan.json>                # re-check the plan against the database
    python -m app.player_selection --plan <plan.json> --apply        # write exactly that plan (one transaction, within 48 h)
    python -m app.player_selection revert --revert-file <revert.json> [--apply]

The dry run writes the Sport5 source snapshot, the plan, its revert file and the collection fingerprints to
backend/data/backups (git-ignored; Sport5 data is for personal, local use only).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.database import create_client
from app.ingestion.client import Sport5Client
from app.services.fantasy_data import FantasyDataService
from app.services.selection_migration import (
    MigrationError,
    apply_plan,
    build_plan,
    check_plan,
    fingerprints,
    loads,
    revert,
    revert_document,
    source_document,
    write_json,
)
from app.services.sport5_selection import SELECTION

BACKUPS = Path(__file__).resolve().parents[1] / "data" / "backups"


def latest_cleanup_backup(season_id: int) -> Path | None:
    found = sorted(BACKUPS.glob(f"player_cleanup_season{season_id}_*_backup.json"))
    return found[-1] if found else None


def _client():
    client = create_client(settings)
    if client is None:
        print("MONGODB_URI is not configured.", file=sys.stderr)
    return client


async def run_dry(season_id: int, cleanup: Path | None, out_dir: Path) -> int:
    client = _client()
    if client is None:
        return 2
    db = client[settings.mongodb_database]
    try:
        source = FantasyDataService(Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds),
                                    settings.sport5_league_id, season_id)
        season = source.season()  # GET Leagues/Get
        players = source.players()  # GET Players/GetTeamsAndPlayers
        fetched_at = datetime.now(UTC)
        fixtures = source.fixtures()  # same Leagues/Get response
        stamp = fetched_at.strftime("%Y%m%dT%H%M%SZ")
        src_path = out_dir / f"sport5_selection_s{season_id}_{stamp}_source.json"
        src_sha = write_json(src_path, source_document(season_id, season.current_round_id, fetched_at, players, fixtures))
        backup = loads(cleanup.read_text(encoding="utf-8")) if cleanup else None
        before = await fingerprints(db, season_id)
        plan = await build_plan(db, season_id, season.current_round_id, fetched_at, players, fixtures, backup,
                                str(src_path), src_sha)
        previous = await db[SELECTION].find_one({"season_id": season_id})
        base = out_dir / plan["plan_id"]
        plan["revert_file"] = str(base) + "_revert.json"
        plan["cleanup_backup"] = str(cleanup) if cleanup else None
        write_json(Path(plan["revert_file"]), revert_document(plan, previous))
        write_json(Path(str(base) + "_fingerprints_before.json"), before)
        plan_sha = write_json(Path(str(base) + "_plan.json"), plan)
    finally:
        await client.close()
    r = plan["report"]
    print(f"plan {plan['plan_id']}  (sha256 {plan_sha[:16]}...)")
    print(f"  Sport5 pool {r['sport5_pool']}, statuses {r['statuses']}, selectable by position {r['selectable_by_position']}")
    print(f"  restore {len(plan['restore']['player_ids'])}, insert {plan['insert']['player_ids']}, "
          f"lift exclusions {len(plan['lift_exclusions']['player_ids'])}")
    print(f"  API after: {r['api_after']}; selectable but not listed after: {r['selectable_not_listed_after']}")
    print(f"  changes vs the approved selection: {r['changes_vs_approved']}; club changes: {len(r['club_changes'])}")
    print(f"  files: {base}_plan.json, _revert.json, _fingerprints_before.json; source {src_path}")
    return 0


async def run_apply(plan_path: Path, apply: bool) -> int:
    plan = loads(plan_path.read_text(encoding="utf-8"))
    client = _client()
    if client is None:
        return 2
    db = client[settings.mongodb_database]
    try:
        if not apply:
            problems = await check_plan(db, plan, datetime.now(UTC))
            print("plan still matches the database" if not problems else "plan is stale:\n  " + "\n  ".join(problems))
            return 0 if not problems else 1
        result = await apply_plan(db, plan, client)
        write_json(plan_path.with_name(plan["plan_id"] + "_fingerprints_after.json"), await fingerprints(db, plan["season_id"]))
        print(result)
        return 0
    except (MigrationError, PyMongoError) as exc:
        print(f"not applied: {exc}", file=sys.stderr)
        return 1
    finally:
        await client.close()


async def run_revert(path: Path, apply: bool) -> int:
    client = _client()
    if client is None:
        return 2
    try:
        result = await revert(client[settings.mongodb_database], loads(path.read_text(encoding="utf-8")), apply,
                              client if apply else None)
        print(result)
        return 0 if not result["problems"] else 1
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.player_selection")
    parser.add_argument("command", nargs="?", choices=["migrate", "revert"], default="migrate")
    parser.add_argument("--season-id", type=int, default=settings.sport5_season_id or 12)
    parser.add_argument("--cleanup-backup", type=Path, help="backup of the earlier cleanup (default: the latest for the season)")
    parser.add_argument("--out-dir", type=Path, default=BACKUPS)
    parser.add_argument("--plan", type=Path, help="a dry-run plan to check (and write, with --apply)")
    parser.add_argument("--revert-file", type=Path)
    parser.add_argument("--apply", action="store_true", help="write to the database (default: dry run)")
    args = parser.parse_args(argv)
    if args.command == "revert":
        if not args.revert_file:
            parser.error("revert needs --revert-file")
        return asyncio.run(run_revert(args.revert_file, args.apply))
    if args.plan:
        return asyncio.run(run_apply(args.plan, args.apply))
    if args.apply:
        parser.error("--apply needs --plan from a dry run, so exactly the reviewed plan is written")
    return asyncio.run(run_dry(args.season_id, args.cleanup_backup or latest_cleanup_backup(args.season_id), args.out_dir))


if __name__ == "__main__":
    sys.exit(main())
