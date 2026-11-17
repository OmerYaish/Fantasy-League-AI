"""Backend command line. Run from backend/:

    python -m app.cli sync            fetch the current Sport5 season and upsert it into MongoDB
    python -m app.cli sync --dry-run  fetch and validate only; no database needed
    python -m app.cli sync-history --season-id 8 [--dry-run]
                                      reconstruct a previous season's statistics into MongoDB
    python -m app.cli sync-uefa-history [--dir PATH] [--dry-run]
                                      store captured UEFA rankings (2023-2027) and pre-season club strength
    python -m app.cli sync-uefa [--snapshot PATH] [--dry-run]
                                      import UEFA ten-season club coefficients for the current Sport5 teams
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
from app.ingestion.client import Sport5Client, Sport5Error
from app.repositories.fantasy import FantasyRepository
from app.services.fantasy_data import FantasyDataService
from app.ingestion.uefa import UefaSnapshotError, load_snapshot
from app.services.history import HistorySyncError, sync_history
from app.services.sync import SyncValidationError, sync
from app.services.uefa_strength import (
    SeasonTeams,
    UefaStrengthError,
    load_ranking_snapshots,
    sync_uefa_history,
)
from app.services.uefa_sync import UefaSyncError, sync_uefa

DEFAULT_UEFA_SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "uefa" / "ten_year_club_coefficients_2027.json"
DEFAULT_UEFA_RANKINGS_DIR = Path(__file__).resolve().parents[1] / "data" / "uefa" / "ten_year_rankings"


async def run_sync(dry_run: bool) -> int:
    mongo = None if dry_run else create_client(settings)
    if not dry_run and mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    # A short cache so season and fixtures share one Leagues/Get request.
    source = FantasyDataService(client, settings.sport5_league_id, settings.sport5_season_id, cache_ttl_seconds=600)
    repo = None if mongo is None else FantasyRepository(mongo[settings.mongodb_database])
    try:
        summary = await sync(source, repo, synced_at=datetime.now(UTC))
    except Sport5Error as exc:
        print(f"Sync aborted, nothing written: Sport5 request failed: {exc}", file=sys.stderr)
        return 1
    except SyncValidationError as exc:
        print(f"Sync aborted, nothing written: invalid data: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Sync failed during database write (safe to re-run): {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
        if mongo is not None:
            await mongo.close()
    print(summary.format())
    return 0


async def run_sync_history(season_id: int, dry_run: bool) -> int:
    mongo = None if dry_run else create_client(settings)
    if not dry_run and mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    history = FantasyDataService(client, settings.sport5_league_id, season_id=season_id, cache_ttl_seconds=600)
    current = FantasyDataService(client, settings.sport5_league_id, settings.sport5_season_id, cache_ttl_seconds=600)
    repo = None if mongo is None else FantasyRepository(mongo[settings.mongodb_database])
    try:
        summary = await sync_history(history, current, repo, synced_at=datetime.now(UTC))
    except Sport5Error as exc:
        print(f"Historical sync aborted, nothing written: Sport5 request failed: {exc}", file=sys.stderr)
        return 1
    except HistorySyncError as exc:
        print(f"Historical sync aborted, nothing written: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Historical sync failed during database write (safe to re-run): {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
        if mongo is not None:
            await mongo.close()
    print(summary.format())
    return 0


async def run_sync_uefa(snapshot_path: Path, dry_run: bool) -> int:
    mongo = None if dry_run else create_client(settings)
    if not dry_run and mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    source = FantasyDataService(client, settings.sport5_league_id, settings.sport5_season_id)
    repo = None if mongo is None else FantasyRepository(mongo[settings.mongodb_database])
    try:
        snapshot = load_snapshot(snapshot_path)
        season_id = source.current_season_id()
        teams = {t.id: t.name for t in source.teams()}
        summary = await sync_uefa(snapshot, teams, season_id, repo, synced_at=datetime.now(UTC))
    except (UefaSnapshotError, UefaSyncError) as exc:
        print(f"UEFA sync aborted, nothing written: {exc}", file=sys.stderr)
        return 1
    except Sport5Error as exc:
        print(f"UEFA sync aborted, nothing written: Sport5 request failed: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"UEFA sync failed during database write (safe to re-run): {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
        if mongo is not None:
            await mongo.close()
    print(summary.format())
    return 0


async def run_sync_uefa_history(directory: Path, dry_run: bool) -> int:
    """Teams and season dates are read from MongoDB (also in a dry run); only a real run writes."""
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    try:
        snapshots = load_ranking_snapshots(directory)
        seasons = []
        for season_id, first_round, teams in await repo.seasons_with_teams():
            if first_round is None or not teams:
                print(f"UEFA history aborted, nothing written: season {season_id} has no rounds or teams", file=sys.stderr)
                return 1
            seasons.append(SeasonTeams(season_id, first_round.year, teams))
        summary = await sync_uefa_history(snapshots, seasons, None if dry_run else repo, synced_at=datetime.now(UTC))
    except (UefaSnapshotError, UefaStrengthError) as exc:
        print(f"UEFA history aborted, nothing written: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"UEFA history failed during a database operation (safe to re-run): {exc}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    print(summary.format())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    sync_parser = commands.add_parser("sync", help="synchronize the current Sport5 season into MongoDB")
    sync_parser.add_argument("--dry-run", action="store_true", help="fetch and validate without writing")
    history_parser = commands.add_parser("sync-history", help="reconstruct a previous season's statistics into MongoDB")
    history_parser.add_argument("--season-id", type=int, required=True, help="Sport5 season id, e.g. 8 for 2025/26")
    history_parser.add_argument("--dry-run", action="store_true", help="fetch and reconstruct without writing")
    uefa_parser = commands.add_parser("sync-uefa", help="import UEFA ten-season club coefficients into MongoDB")
    uefa_parser.add_argument("--snapshot", type=Path, default=DEFAULT_UEFA_SNAPSHOT, help="captured UEFA ranking snapshot (JSON)")
    uefa_parser.add_argument("--dry-run", action="store_true", help="match and report without writing")
    uefa_history_parser = commands.add_parser(
        "sync-uefa-history", help="store captured UEFA rankings and build pre-season club strength for every synced season"
    )
    uefa_history_parser.add_argument("--dir", type=Path, default=DEFAULT_UEFA_RANKINGS_DIR, help="directory of *_seasons.json snapshots")
    uefa_history_parser.add_argument("--dry-run", action="store_true", help="build and report without writing")
    args = parser.parse_args(argv)
    if args.command == "sync-uefa-history":
        return asyncio.run(run_sync_uefa_history(args.dir, args.dry_run))
    if args.command == "sync-uefa":
        return asyncio.run(run_sync_uefa(args.snapshot, args.dry_run))
    if args.command == "sync-history":
        return asyncio.run(run_sync_history(args.season_id, args.dry_run))
    return asyncio.run(run_sync(args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
