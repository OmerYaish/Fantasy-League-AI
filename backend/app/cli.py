"""Backend command line. Run from backend/:

    python -m app.cli sync            fetch the current Sport5 season and upsert it into MongoDB
    python -m app.cli sync --dry-run  fetch and validate only; no database needed
    python -m app.cli sync-history --season-id 8 [--dry-run]
                                      reconstruct a previous season's statistics into MongoDB
    python -m app.cli sync-uefa-history [--dir PATH] [--dry-run]
                                      store captured UEFA rankings (2023-2027) and pre-season club strength
    python -m app.cli dataset [--season-id N] [--round-index N] [--limit N] [--write]
                                      build the prediction dataset; read-only preview unless --write
    python -m app.cli backtest [--models a,b] [--seasons 5,8] [--top-k N] [--json PATH] [--write]
                                      walk-forward backtest on the dataset; read-only unless --write
    python -m app.cli sync-uefa [--snapshot PATH] [--dry-run]
                                      import UEFA ten-season club coefficients for the current Sport5 teams
"""
from __future__ import annotations

import argparse
import json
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
from app.services.prediction_dataset import (
    DatasetLeakageError,
    build_dataset,
    load_inputs,
    preview_rows,
    summarize,
    write_dataset,
)
from app.services.uefa_strength import (
    SeasonTeams,
    UefaStrengthError,
    load_ranking_snapshots,
    sync_uefa_history,
)
from app.services.uefa_sync import UefaSyncError, sync_uefa
from app.prediction.backtest import (
    BacktestIntegrityError,
    format_report,
    load_backtest_inputs,
    run_backtest,
    write_report,
)
from app.prediction.registry import DEFAULT_MODELS, MODELS

DEFAULT_UEFA_SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "uefa" / "ten_year_club_coefficients_2027.json"
DEFAULT_UEFA_RANKINGS_DIR = Path(__file__).resolve().parents[1] / "data" / "uefa" / "ten_year_rankings"


async def run_gradient_evaluation_command(allow_retrospective_positions: bool, seasons: list[int] | None,
                                          top_k_size: int, json_path: Path | None) -> int:
    from app.prediction.gradient_evaluation import format_gradient_evaluation, run_gradient_evaluation
    from app.prediction.position_evaluation import load_current_season_pool

    mongo = None
    try:
        mongo = create_client(settings)
        if mongo is None:
            print("MONGODB_URI is not set.", file=sys.stderr)
            return 2
        repo = FantasyRepository(mongo[settings.mongodb_database])
        inputs = await load_backtest_inputs(repo)
        pool = await load_current_season_pool(repo) if allow_retrospective_positions else None
        result = run_gradient_evaluation(
            inputs, pool=pool, allow_retrospective_positions=allow_retrospective_positions,
            seasons=seasons, top_k_size=top_k_size, generated_at=datetime.now(UTC),
        )
        print("\n".join(format_gradient_evaluation(result)))
        if json_path is not None:
            json_path.write_text(json.dumps(result, default=str, indent=1), encoding="utf-8")
            print(f"Gradient comparison report saved to {json_path}")
    except BacktestIntegrityError as exc:
        print(f"Gradient evaluation aborted: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Gradient evaluation database failure: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if mongo is not None:
            await mongo.close()
    return 0


async def run_position_evaluation_command(allow_retrospective_positions: bool, seasons: list[int] | None,
                                          top_k_size: int, json_path: Path | None) -> int:
    from app.prediction.position_evaluation import (
        format_position_evaluation, load_current_season_pool, run_position_evaluation,
    )

    mongo = None
    try:
        mongo = create_client(settings)
        if mongo is None:
            print("MONGODB_URI is not set.", file=sys.stderr)
            return 2
        repo = FantasyRepository(mongo[settings.mongodb_database])
        inputs = await load_backtest_inputs(repo)
        pool = await load_current_season_pool(repo) if allow_retrospective_positions else None
        result = run_position_evaluation(
            inputs, pool=pool, allow_retrospective_positions=allow_retrospective_positions,
            seasons=seasons, top_k_size=top_k_size, generated_at=datetime.now(UTC),
        )
        print("\n".join(format_position_evaluation(result)))
        if json_path is not None:
            json_path.write_text(json.dumps(result, default=str, indent=1), encoding="utf-8")
            print(f"Position comparison report saved to {json_path}")
    except BacktestIntegrityError as exc:
        print(f"Position evaluation aborted: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Position evaluation database failure: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if mongo is not None:
            await mongo.close()
    return 0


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


async def run_dataset(write: bool, season_id: int | None, round_index: int | None, limit: int) -> int:
    """Build the prediction dataset from MongoDB. Without --write it is read-only (report + preview)."""
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    now = datetime.now(UTC)
    try:
        build = build_dataset(await load_inputs(repo), built_at=now.replace(tzinfo=None))
        print("\n".join(summarize(build)))
        for row in preview_rows(build, season_id, round_index, limit):
            print(json.dumps(row, default=str, ensure_ascii=False))
        if write:
            result = await write_dataset(repo, build, now)
            for name, w in result["written"].items():
                print(f"wrote {name}: {w.inserted} new, {w.updated} updated, {result['removed'][name]} stale removed")
        else:
            print("(read-only: nothing written; use --write to store this dataset version)")
    except DatasetLeakageError as exc:
        print(f"Dataset aborted, nothing written: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Dataset failed during a database operation (safe to re-run): {exc}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    return 0


async def run_backtest_command(model_names: list[str], seasons: list[int] | None, top_k_size: int,
                               json_path: Path | None, write: bool) -> int:
    """Read-only unless `write`: then only the report is stored in backtest_runs."""
    unknown = [m for m in model_names if m not in MODELS]
    if unknown:
        print(f"Unknown models {unknown}; available: {sorted(MODELS)}", file=sys.stderr)
        return 2
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    now = datetime.now(UTC)
    try:
        inputs = await load_backtest_inputs(repo)
        report = run_backtest(inputs, {m: MODELS[m] for m in model_names}, seasons, top_k_size, generated_at=now)
        print("\n".join(format_report(report)))
        if json_path is not None:
            json_path.write_text(json.dumps(report, default=str, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"full report written to {json_path}")
        if write:
            await repo.ensure_indexes()
            await write_report(repo, report, now)
            print(f"stored in backtest_runs as run {report['report_fingerprint'][:12]}")
        else:
            print("(read-only: nothing stored; use --write to keep the report in backtest_runs)")
    except BacktestIntegrityError as exc:
        print(f"Backtest aborted: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Backtest failed during a database operation: {exc}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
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
    dataset_parser = commands.add_parser("dataset", help="build the leakage-safe prediction dataset (read-only preview by default)")
    dataset_parser.add_argument("--write", action="store_true", help="store the dataset version in prediction_features/targets")
    dataset_parser.add_argument("--season-id", type=int, help="preview filter")
    dataset_parser.add_argument("--round-index", type=int, help="preview filter")
    dataset_parser.add_argument("--limit", type=int, default=5, help="preview rows")
    bt = commands.add_parser("backtest", help="walk-forward backtest of registered models; read-only by default")
    bt.add_argument("--models", default=",".join(DEFAULT_MODELS), help="comma-separated model names (see app/prediction/registry.py)")
    bt.add_argument("--seasons", help="comma-separated season ids to evaluate (training still uses all earlier matchdays)")
    bt.add_argument("--top-k", type=int, default=11)
    bt.add_argument("--json", type=Path, help="also write the full structured report to this file")
    bt.add_argument("--write", action="store_true", help="store the report in backtest_runs")
    positions = commands.add_parser("backtest-positions", help="read-only strict/retrospective position comparison with event ablations")
    positions.add_argument("--allow-retrospective-positions", action="store_true",
                           help="explicitly enable a separately labelled exploratory current-season-pool comparison")
    positions.add_argument("--seasons", help="comma-separated season ids to evaluate; training still uses earlier seasons")
    positions.add_argument("--top-k", type=int, default=11)
    positions.add_argument("--json", type=Path, help="write the comparison to a local JSON file (never MongoDB)")
    gradient = commands.add_parser("backtest-gradient", help="read-only boosting ablations, references and separate strict events")
    gradient.add_argument("--allow-retrospective-positions", action="store_true",
                          help="also run a separately labelled exploratory Event-Based comparison; boosting keeps strict features")
    gradient.add_argument("--seasons", help="comma-separated season ids to evaluate; training still uses earlier seasons")
    gradient.add_argument("--top-k", type=int, default=11)
    gradient.add_argument("--json", type=Path, help="write the comparison to a local JSON file (never MongoDB)")
    args = parser.parse_args(argv)
    if args.command == "backtest-gradient":
        seasons = [int(s) for s in args.seasons.split(",")] if args.seasons else None
        return asyncio.run(run_gradient_evaluation_command(args.allow_retrospective_positions, seasons, args.top_k, args.json))
    if args.command == "backtest-positions":
        seasons = [int(s) for s in args.seasons.split(",")] if args.seasons else None
        return asyncio.run(run_position_evaluation_command(args.allow_retrospective_positions, seasons, args.top_k, args.json))
    if args.command == "backtest":
        seasons = [int(s) for s in args.seasons.split(",")] if args.seasons else None
        return asyncio.run(run_backtest_command(args.models.split(","), seasons, args.top_k, args.json, args.write))
    if args.command == "dataset":
        return asyncio.run(run_dataset(args.write, args.season_id, args.round_index, args.limit))
    if args.command == "sync-uefa-history":
        return asyncio.run(run_sync_uefa_history(args.dir, args.dry_run))
    if args.command == "sync-uefa":
        return asyncio.run(run_sync_uefa(args.snapshot, args.dry_run))
    if args.command == "sync-history":
        return asyncio.run(run_sync_history(args.season_id, args.dry_run))
    return asyncio.run(run_sync(args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
