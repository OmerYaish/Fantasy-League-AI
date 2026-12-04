"""DEPRECATED deletion workflow. Players are no longer deleted for registration; use the eligibility refresh:

    python -m app.player_eligibility            (dry run; see that module for --apply and revert)

Only the restore of the earlier applied deletion remains (run from backend/):

    python -m app.player_cleanup restore --backup FILE [--apply]
        put the deleted player records back and lift their exclusions (they stay unavailable until an
        eligibility refresh verifies them)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.database import create_client
from app.services.player_cleanup import CleanupError, read_backup, restore_backup

DEPRECATED = ("Player deletion is deprecated: players are kept and marked unavailable instead.\n"
              "Use: python -m app.player_eligibility   (dry run by default)")


async def run_restore(backup_path: Path, apply: bool) -> int:
    client = create_client(settings)
    if client is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    try:
        result = await restore_backup(client[settings.mongodb_database], read_backup(backup_path), apply)
    except (CleanupError, PyMongoError) as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await client.close()
    print(("Restored: " if apply else "Restore dry run (add --apply): ") + json.dumps(result))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] != "restore":  # every deletion command (dry run, --plan, --apply) is retired
        print(DEPRECATED, file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(prog="python -m app.player_cleanup", description=DEPRECATED)
    parser.add_argument("command", choices=["restore"])
    parser.add_argument("--backup", type=Path, help="backup file to restore")
    parser.add_argument("--apply", action="store_true", help="write to the database (default: dry run)")
    args = parser.parse_args(argv)
    if not args.backup:
        parser.error("restore needs --backup")
    return asyncio.run(run_restore(args.backup, args.apply))


if __name__ == "__main__":
    sys.exit(main())
