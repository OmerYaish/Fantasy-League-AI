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
    python -m app.cli freeze-predictions --season-id 12 --round-index 5 [--models a,b] [--out DIR]
                                      freeze predictions before the transfer deadline (writes a file only)
    python -m app.cli evaluate-freeze FILE [--expected-sha SHA] [--json PATH]
                                      score a freeze after its matchday (read-only)
    python -m app.cli sync-uefa [--snapshot PATH] [--dry-run]
                                      import UEFA ten-season club coefficients for the current Sport5 teams
    python -m app.cli sync-portraits [--snapshot PATH] [--check-images] [--dry-run]
                                      match UEFA Fantasy players to Sport5 players and write the local-only
                                      portrait mapping (image URLs only) under the git-ignored backend/data/
    python -m app.cli lock-squads [--round-id N] [--dry-run | --check]
                                      snapshot every saved squad of each matchday that has locked (idempotent;
                                      run every few minutes); --check exits 1 if a lock is overdue
"""
from __future__ import annotations

import argparse
import json
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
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
from app.services.portrait_sync import PortraitSyncSummary, UefaSource, build_portrait_mapping, write_mapping
from app.services.uefa_sync import UefaSyncError, sync_uefa
from app.prediction.backtest import (
    BacktestIntegrityError,
    format_report,
    load_backtest_inputs,
    run_backtest,
    write_report,
)
from app.prediction.registry import DEFAULT_MODELS, MODELS
from app.prediction.freeze import (
    DEFAULT_FREEZE_MODELS,
    FreezeError,
    build_freeze,
    evaluate_freeze,
    load_freeze,
    validate_models,
    write_freeze,
)
from app.services.deadlines import DeadlineUnverifiable, now_utc, season_round_deadline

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


def run_sync_portraits(snapshot_path: Path, check_images: bool, dry_run: bool) -> int:
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    source = FantasyDataService(client, settings.sport5_league_id, settings.sport5_season_id)
    http = httpx.Client(timeout=30.0, headers={"User-Agent": "fantasy-league-local/1.0"}, follow_redirects=True)

    def progress(done: int, total: int) -> None:
        if done % 100 == 0 or done == total:
            print(f"  checked {done}/{total} portraits", file=sys.stderr)

    try:
        snapshot = load_snapshot(snapshot_path)
        document = build_portrait_mapping(source.players(), source.teams(), snapshot, source.current_season_id(),
                                          UefaSource(http), check_images, progress)
    except (UefaSnapshotError, ValueError, KeyError) as exc:
        print(f"Portrait sync aborted, nothing written: {exc}", file=sys.stderr)
        return 1
    except Sport5Error as exc:
        print(f"Portrait sync aborted, nothing written: Sport5 request failed: {exc}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"Portrait sync aborted, nothing written: UEFA request failed: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
        http.close()
    path = None if dry_run else write_mapping(document, settings.uefa_portraits_dir)
    print(PortraitSyncSummary(document, path).format())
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


async def run_freeze_predictions(season_id: int, round_index: int, model_names: list[str], out_dir: Path,
                                 allow_additional: bool) -> int:
    """Read-only for MongoDB and Sport5; writes only the freeze file and its ledger line."""
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    try:
        validate_models(model_names)
        live = FantasyDataService(client, settings.sport5_league_id, season_id=season_id)
        deadline = season_round_deadline(live.season(), live.fixtures())  # one live read-only request
        verified_at = now_utc()
        source = {"source": "Sport5 Leagues/Get, live, read-only", "verified_at": verified_at.isoformat()}
        print(f"Verified deadline: round {deadline.round_id}, {deadline.deadline.isoformat()} "
              f"(first kickoff {deadline.first_kickoff.isoformat()}); now {verified_at.astimezone(deadline.deadline.tzinfo).isoformat()}")
        payload = await build_freeze(repo, season_id, round_index, model_names, deadline, verified_at, source)
        if deadline.passed(now_utc()):
            raise FreezeError("the deadline passed while the predictions were being built; nothing was written")
        result = write_freeze(payload, out_dir, allow_additional)
    except (FreezeError, DeadlineUnverifiable, BacktestIntegrityError, DatasetLeakageError) as exc:
        print(f"Freeze refused, nothing written: {exc}", file=sys.stderr)
        return 1
    except Sport5Error as exc:
        print(f"Freeze refused, nothing written: the deadline could not be verified live ({exc})", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Freeze failed during a database read: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
        await mongo.close()
    pop = payload["population"]
    print(f"Frozen season {season_id} round {payload['round_id']} (matchday {round_index}) at {payload['predicted_at']}")
    print(f"  snapshot {payload['snapshot']['kind']} {payload['snapshot']['id']} captured {payload['snapshot']['captured_at_local']}")
    print(f"  population: {pop['eligible']} eligible of {pop['feature_rows']} candidates; excluded {pop['excluded_counts']}")
    for name, block in payload["models"].items():
        print(f"  {name:<18} {block['version']:<18} predicted {block['coverage']['predicted']}/{block['coverage']['eligible']}"
              f"  abstentions {block['coverage']['abstentions']}")
    print(f"  file: {result['path']}")
    print(f"  payload_sha256 (RECORD THIS EXTERNALLY BEFORE THE DEADLINE): {result['payload_sha256']}")
    print(f"  file_sha256: {result['file_sha256']}")
    if result["earlier_freezes_of_round"]:
        print(f"  note: {result['earlier_freezes_of_round']} earlier freeze(s) of this round are listed in the ledger")
    return 0


async def run_lock_squads(round_id: int | None, dry_run: bool, check: bool) -> int:
    from app.repositories.squad_locks import LockStore
    from app.repositories.teams import TeamStore
    from app.services.matchday_locks import LOCK_JOB_GRACE, overdue_rounds, run_locks
    from app.services.squad_window import FeedDeadline, matchday_schedule
    from app.services.transfers import TransferPolicy

    try:
        mongo = create_client(settings)  # an SRV address is resolved here: offline or invalid fails early
    except PyMongoError as exc:
        # Only the error type: pymongo messages can contain the connection string or cluster host.
        print(f"Squad locks not run: cannot set up the database connection ({type(exc).__name__}); safe to re-run.",
              file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    db = mongo[settings.mongodb_database]
    try:
        repo, teams, locks = FantasyRepository(db), TeamStore(db), LockStore(db)
        season = await repo.latest_season()
        if season is None:
            print("No season has been synchronized yet.", file=sys.stderr)
            return 1
        now = now_utc()
        try:
            # The same Sport5 deadline check as the API (app.api.teams.feed_deadline).
            matchdays, _ = matchday_schedule(season.rounds, await repo.fixtures(season.id), now, FeedDeadline.of_season(season))
        except DeadlineUnverifiable as exc:
            print(f"Squad locks not run: the matchday schedule cannot be verified ({exc}).", file=sys.stderr)
            return 1
        # Readiness only (never changes the exit code): upcoming rounds whose stage rules are unconfirmed.
        upcoming = [r.id for r in season.rounds if r.id not in {m.round_id for m in matchdays if m.locks_at <= now}]
        unverified = TransferPolicy.for_season(season).unverified_rounds(upcoming)
        if unverified:
            print(f"WARNING (readiness, non-blocking): season {season.id} rounds {unverified} have unverified Sport5 "
                  "stage-transition rules; their windows use the per-matchday allowance until confirmed "
                  "(app/services/transfers.py).")
        if check:
            overdue = [m for m in overdue_rounds(matchdays, await teams.earliest_created_at(season.id),
                                                 await locks.round_locks(season.id), now)
                       if now >= m.locks_at + LOCK_JOB_GRACE]
            for m in overdue:
                print(f"OVERDUE: season {season.id} round {m.round_id} (matchday {m.index}) locked at "
                      f"{m.locks_at.isoformat()} and its squad snapshots are not complete; run lock-squads.")
            if not overdue:
                print(f"Season {season.id}: no overdue matchday locks.")
            return 1 if overdue else 0
        reports = await run_locks(matchdays, season.id, teams, locks, now, round_id=round_id, dry_run=dry_run)
    except PyMongoError as exc:
        print(f"Squad locks interrupted by a database error (safe to re-run): {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    if round_id is not None and not reports:
        print(f"Round {round_id} is not a scheduled matchday of season {season.id}.", file=sys.stderr)
        return 1
    print(f"Season {season.id} squad locks{' (dry run: nothing written)' if dry_run else ''}:")
    for r in reports:
        print("  " + r.format())
    return 1 if any(r.outcome == "incomplete" for r in reports) else 0


async def run_evaluate_freeze(path: Path, expected_sha: str | None, json_path: Path | None, allow_version_mismatch: bool) -> int:
    """Read-only: verifies the freeze, builds the round's results in memory and scores the frozen predictions."""
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    try:
        document = load_freeze(path, expected_sha)
        report = await evaluate_freeze(repo, document, now_utc(), allow_version_mismatch)
    except (FreezeError, DeadlineUnverifiable, DatasetLeakageError) as exc:
        print(f"Evaluation refused: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Evaluation failed during a database read: {exc}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    ledger = Path(path).parent / "freeze-ledger.jsonl"
    if ledger.exists():
        same = [line for line in ledger.read_text(encoding="utf-8").splitlines()
                if f'"round_id":{report["round_id"]}' in line and f'"season_id":{report["season_id"]}' in line]
        if len(same) > 1:
            print(f"WARNING: {len(same)} freezes exist for this round (see {ledger}); evaluate the first, pre-registered one.")
    print(f"Frozen-prediction evaluation, season {report['season_id']} matchday {report['round_index']} "
          f"(payload {report['freeze_payload_sha256'][:16]}); predictions read from the freeze, no model re-run")
    print(f"  population {report['population']['eligible']}, target groups {report['population']['target_groups']}; "
          f"appeared outside the frozen population: {len(report['population']['appeared_outside_frozen_population'])}")
    fmt = lambda x: "-" if x is None else f"{x:.3f}"  # noqa: E731
    for group, res in report["results"].items():
        print(f"  [{group}] eligible with a valid target {res['eligible_with_valid_target']}; common predicted {res['common_population']['n']}")
        for scope, metrics in (("own", res["own_predictions"]), ("common", res["common_population"]["metrics"])):
            for name, m in metrics.items():
                tops = " ".join(f"top{k} {m[f'top{k}']['points']}/{m[f'top{k}']['best_points']}" if m.get(f"top{k}") else f"top{k} -"
                                for k in (5, 10, 11))
                print(f"    {scope:<6} {name:<18} n {m['n']:>4} cov {fmt(m['coverage'])} MAE {fmt(m['mae'])} RMSE {fmt(m['rmse'])} "
                      f"Spearman {fmt(m['spearman'])} {tops}")
    if json_path is not None:
        with open(json_path, "x", encoding="utf-8") as fh:  # never overwrites
            fh.write(json.dumps(report, indent=1, ensure_ascii=False, default=str))
        print(f"report written to {json_path}")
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
    portraits_parser = commands.add_parser(
        "sync-portraits", help="match UEFA Fantasy players to Sport5 players and write the local portrait mapping")
    portraits_parser.add_argument("--snapshot", type=Path, default=DEFAULT_UEFA_SNAPSHOT, help="captured UEFA ranking snapshot (club mapping)")
    portraits_parser.add_argument("--check-images", action="store_true", help="check each matched portrait URL (one small request every 0.5 s)")
    portraits_parser.add_argument("--dry-run", action="store_true", help="match and report without writing the mapping file")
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
    fz = commands.add_parser("freeze-predictions", help="freeze next-matchday predictions before the transfer deadline (file only)")
    fz.add_argument("--season-id", type=int, required=True)
    fz.add_argument("--round-index", type=int, required=True, help="matchday number within the season, e.g. 5")
    fz.add_argument("--models", default=",".join(DEFAULT_FREEZE_MODELS))
    fz.add_argument("--out", type=Path, default=Path("../freezes"), help="directory for freeze files and the ledger")
    fz.add_argument("--allow-additional", action="store_true", help="allow another freeze of an already frozen round")
    ev = commands.add_parser("evaluate-freeze", help="score a freeze after its matchday (read-only)")
    ev.add_argument("file", type=Path)
    ev.add_argument("--expected-sha", help="payload_sha256 recorded externally at freeze time")
    ev.add_argument("--json", type=Path, help="write the evaluation report to a new local file")
    ev.add_argument("--allow-version-mismatch", action="store_true")
    lk = commands.add_parser("lock-squads", help="snapshot saved squads of every matchday that has locked (idempotent)")
    lk.add_argument("--round-id", type=int, help="only this round")
    lk_mode = lk.add_mutually_exclusive_group()
    lk_mode.add_argument("--dry-run", action="store_true", help="report what would be captured; writes nothing")
    lk_mode.add_argument("--check", action="store_true", help="exit 1 if a matchday lock is overdue (for monitoring)")
    args = parser.parse_args(argv)
    if args.command == "lock-squads":
        return asyncio.run(run_lock_squads(args.round_id, args.dry_run, args.check))
    if args.command == "freeze-predictions":
        return asyncio.run(run_freeze_predictions(args.season_id, args.round_index, args.models.split(","), args.out, args.allow_additional))
    if args.command == "evaluate-freeze":
        return asyncio.run(run_evaluate_freeze(args.file, args.expected_sha, args.json, args.allow_version_mismatch))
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
    if args.command == "sync-portraits":
        return run_sync_portraits(args.snapshot, args.check_images, args.dry_run)
    if args.command == "sync-uefa":
        return asyncio.run(run_sync_uefa(args.snapshot, args.dry_run))
    if args.command == "sync-history":
        return asyncio.run(run_sync_history(args.season_id, args.dry_run))
    return asyncio.run(run_sync(args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
