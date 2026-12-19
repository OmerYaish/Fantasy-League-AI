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
    python -m app.cli evaluate-squads FILE [--expected-sha SHA] [--json PATH] [--stage STAGE --budget N]
                                      best legal bonus-free squad per frozen model, scored with the results (read-only)
    python -m app.cli sync-uefa [--snapshot PATH] [--dry-run]
                                      import UEFA ten-season club coefficients for the current Sport5 teams
    python -m app.cli sync-portraits [--snapshot PATH] [--check-images] [--dry-run]
                                      match UEFA Fantasy players to Sport5 players and write the local-only
                                      portrait mapping (image URLs only) under the git-ignored backend/data/
    python -m app.cli migrate-round-entries [--dry-run]
                                      one-off: record the per-round entry of teams saved before Step 17D.5
                                      (guarded, idempotent); --dry-run lists exactly what would be written
    python -m app.cli precompute-recommendations [--publish]
                                      build the upcoming matchday's recommendation predictions (read-only dry
                                      run; --publish stores them in recommendation_prediction_cache only)
    python -m app.cli rounds-check    read-only: verify the matchday schedule against Sport5's deadline and
                                      report rounds whose stage-transition rules are unverified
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
from app.prediction.squad_evaluation import evaluate_freeze_squads
from app.prediction.squad_optimizer import SquadRulesUnavailable, Stage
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


async def _season_schedule(db, now):
    """(season, matchdays) with the same Sport5 deadline check as the API; raises DeadlineUnverifiable."""
    from app.services.squad_window import FeedDeadline, matchday_schedule

    repo = FantasyRepository(db)
    season = await repo.latest_season()
    if season is None:
        return None, []
    matchdays, _ = matchday_schedule(season.rounds, await repo.fixtures(season.id), now, FeedDeadline.of_season(season))
    return season, matchdays


def _readiness(season, matchdays, now) -> None:
    from app.services.transfers import TransferPolicy

    upcoming = [r.id for r in season.rounds if r.id not in {m.round_id for m in matchdays if m.locks_at <= now}]
    unverified = TransferPolicy.for_season(season).unverified_rounds(upcoming)
    if unverified:
        print(f"WARNING (readiness, non-blocking): season {season.id} rounds {unverified} have unverified Sport5 "
              "stage-transition rules; their windows use the per-matchday allowance until confirmed "
              "(app/services/transfers.py).")


def _connect(action: str):
    try:
        return create_client(settings), None  # an SRV address is resolved here: offline or invalid fails early
    except PyMongoError as exc:
        # Only the error type: pymongo messages can contain the connection string or cluster host.
        return None, f"{action} not run: cannot set up the database connection ({type(exc).__name__}); safe to re-run."


async def run_precompute_recommendations(publish: bool) -> int:
    """Builds the upcoming matchday's recommendation predictions; with publish, stores them for every instance.
    Writes only the recommendation_prediction_cache collection, and only with --publish."""
    from app.services.recommendation_precompute import PrecomputeRefused, precompute

    mongo, failure = _connect("Precompute")
    if failure:
        print(failure, file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    mode = "PUBLISH to recommendation_prediction_cache" if publish else "DRY RUN (nothing is written)"
    print(f"Recommendation predictions, database {settings.mongodb_database!r}: {mode}")
    try:
        report = await precompute(mongo[settings.mongodb_database], now_utc(), publish)
    except PrecomputeRefused as exc:
        print(f"Not prepared: {exc.reason}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Not prepared: database error ({type(exc).__name__}); safe to re-run.", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    for name, value in report.items():
        print(f"  {name}: {value}")
    if not publish:
        print("Nothing was written. Re-run with --publish to store this table for every server instance.")
    return 0


async def run_rounds_check() -> int:
    """Read-only: is the schedule verifiable against Sport5's deadline, and which rounds lack verified stage rules."""
    mongo, failure = _connect("Rounds check")
    if failure:
        print(failure, file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    try:
        now = now_utc()
        try:
            season, matchdays = await _season_schedule(mongo[settings.mongodb_database], now)
        except DeadlineUnverifiable as exc:
            print(f"Schedule NOT verifiable: saving is closed until it is ({exc}).", file=sys.stderr)
            return 1
        if season is None:
            print("No season has been synchronized yet.", file=sys.stderr)
            return 1
        _readiness(season, matchdays, now)
        upcoming = [m for m in matchdays if m.locks_at > now]
        nxt = min(upcoming, key=lambda m: m.locks_at) if upcoming else None
        print(f"Season {season.id}: schedule verified; next lock "
              f"{f'matchday {nxt.index} (round {nxt.round_id}) at {nxt.locks_at.isoformat()}' if nxt else 'none'}.")
        return 0
    except PyMongoError as exc:
        print(f"Rounds check failed during a database read: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()


async def run_migrate_round_entries(dry_run: bool) -> int:
    from app.repositories.teams import TeamStore
    from app.services.entry_migration import apply, plan

    mongo, failure = _connect("Round-entry migration")
    if failure:
        print(failure, file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    db = mongo[settings.mongodb_database]
    try:
        now = now_utc()
        try:
            season, matchdays = await _season_schedule(db, now)
        except DeadlineUnverifiable as exc:
            print(f"Migration not run: the matchday schedule cannot be verified ({exc}).", file=sys.stderr)
            return 1
        if season is None:
            print("No season has been synchronized yet.", file=sys.stderr)
            return 1
        teams = TeamStore(db)
        planned = plan(await teams.season_team_docs(season.id), matchdays, now)
        if not dry_run:
            await apply(teams, planned)
    except PyMongoError as exc:
        print(f"Migration interrupted by a database error (safe to re-run): {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    print(f"Season {season.id} round-entry migration{' (dry run: nothing written)' if dry_run else ''}: "
          f"{len(planned)} saved team(s)")
    for _, item in planned:
        print("  " + item.format())
    return 1 if any(item.action == "changed" for _, item in planned) else 0


async def _squad_context(db, now):
    """(season, matchdays or [], team docs, warning). An unverifiable schedule leaves matchdays empty."""
    from app.repositories.teams import TeamStore

    repo = FantasyRepository(db)
    season = await repo.latest_season()
    if season is None:
        return None, [], [], None
    warning = None
    try:
        _, matchdays = await _season_schedule(db, now)
    except DeadlineUnverifiable as exc:
        matchdays, warning = [], f"matchday schedule not verifiable ({exc})"
    return season, matchdays, await TeamStore(db).season_team_docs(season.id), warning


def _print_points_report(report) -> None:
    s = report.summary()
    req = s["requests"]
    print(f"Season {s['season_id']} official points{' (dry run: nothing written)' if s['dry_run'] else ''}: "
          f"{req['total']} Sport5 request(s) {req['requests']} in {req['seconds']}s, {req['retries']} retr(y/ies)"
          + (f", failures {req['failures']}" if req["failures"] else ""))
    d = s["detail"]
    print(f"  player detail: {d['planned']} needed, {d['fetched']} fetched, {d['not_fetched_cap']} over the cap, "
          f"{d['skipped_final_stored']} skipped (final detail already stored)")
    for r in s["rounds"]:
        rnd = r["round"]
        print(f"  round {rnd['round_id']}: complete={rnd['complete']} final_after={rnd['final_after']} "
              f"unfinished={rnd['unfinished_fixture_ids']} skip_points={rnd['skip_points_fixture_ids']}")
        print(f"    match sheets: complete={rnd['sheets_complete']} players listed {rnd['sheet_players']} "
              f"missing for fixtures {rnd['missing_sheet_fixture_ids'] or 'none'}")
        print(f"    players {r['players']}, with points {r['with_points']}, finality {r['finality']}, changes {r['changes']}")
        print(f"    completeness {r['completeness']}, stats row {r['stats_row']}")
        print(f"    participation/evidence {r['participation']}")
        print(f"    squad players {r['squad_players']}, unresolved {len(r['squad_players_unresolved'])}; "
              f"conflicts {r['conflicts']}; unknown stat categories {r['unknown_stat_categories'] or 'none'}")
    if s["write_conflicts"]:
        print(f"  {s['write_conflicts']} record(s) changed concurrently and were not written; re-run.")


async def run_sync_round_points(round_ids: list[int], dry_run: bool, max_detail: int | None, delay: float, refresh: bool,
                                include_match_details: bool = False) -> int:
    from app.repositories.scoring import OfficialPointsStore
    from app.services.matchday_scoring import squad_player_ids, squads_for_round
    from app.services.official_points_sync import RoundNotPlayable, sync_round_points

    mongo, failure = _connect("Official points sync")
    if failure:
        print(failure, file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    db = mongo[settings.mongodb_database]
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    try:
        season, matchdays, team_docs, warning = await _squad_context(db, now_utc())
        if season is None:
            print("No season has been synchronized yet.", file=sys.stderr)
            return 1
        if warning:
            print(f"WARNING: {warning}; fantasy-squad players get no detail priority.", file=sys.stderr)
        squads = {rid: {pid for _, _, s in squads_for_round(team_docs, matchdays, rid).values() for pid in squad_player_ids(s.squad)}
                  for rid in round_ids} if matchdays else {}
        store = OfficialPointsStore(db)
        if not dry_run:
            await store.ensure_indexes()
        report = await sync_round_points(client, store, season.id, round_ids, squad_players=squads, dry_run=dry_run,
                                         now=now_utc, max_detail_requests=(0 if dry_run else 100) if max_detail is None else max_detail,
                                         detail_delay=delay, refresh=refresh, include_match_details=include_match_details)
    except RoundNotPlayable as exc:
        print(f"Not run: {exc}.", file=sys.stderr)
        return 1
    except Sport5Error as exc:
        print(f"Sport5 request failed ({type(exc).__name__}: {exc}); nothing more was written. Safe to re-run.", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Official points sync interrupted by a database error (safe to re-run): {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        client.close()
        await mongo.close()
    _print_points_report(report)
    return 1 if report.write_conflicts else 0


async def run_score_round(round_id: int, dry_run: bool) -> int:
    from app.repositories.scoring import MatchdayResultsStore, OfficialPointsStore
    from app.services.matchday_scoring import RoundNotLocked, score_round, summarize

    mongo, failure = _connect("Matchday scoring")
    if failure:
        print(failure, file=sys.stderr)
        return 1
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    db = mongo[settings.mongodb_database]
    try:
        now = now_utc()
        season, matchdays, team_docs, warning = await _squad_context(db, now)
        if season is None:
            print("No season has been synchronized yet.", file=sys.stderr)
            return 1
        if warning:
            print(f"Scoring not run: {warning}.", file=sys.stderr)
            return 1
        results = MatchdayResultsStore(db)
        if not dry_run:
            await results.ensure_indexes()
        items = await score_round(team_docs, matchdays, OfficialPointsStore(db), results, season.id, round_id, now,
                                  dry_run=dry_run)
    except RoundNotLocked as exc:
        print(f"Not run: {exc}.", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Matchday scoring interrupted by a database error (safe to re-run): {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    print(f"Season {season.id} round {round_id} scoring{' (dry run: nothing written)' if dry_run else ''}: {summarize(items)}")
    for item in items:
        print("  " + item.format())
    return 1 if any(i.action == "conflict" for i in items) else 0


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


async def run_evaluate_squads(path: Path, expected_sha: str | None, json_path: Path | None,
                              stage: str | None = None, budget: int | None = None) -> int:
    """Read-only: the best legal bonus-free squad of each frozen model, scored with the verified results."""
    mongo = create_client(settings)
    if mongo is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
        return 2
    repo = FantasyRepository(mongo[settings.mongodb_database])
    try:
        document = load_freeze(path, expected_sha)
        report = await evaluate_freeze_squads(repo, document, now_utc(), Stage(stage) if stage else None, budget)
    except (FreezeError, DeadlineUnverifiable, DatasetLeakageError, SquadRulesUnavailable) as exc:
        print(f"Squad evaluation refused: {exc}", file=sys.stderr)
        return 1
    except PyMongoError as exc:
        print(f"Squad evaluation failed during a database read: {exc}", file=sys.stderr)
        return 1
    finally:
        await mongo.close()
    rules = report["rules"]
    print(f"Legal-squad evaluation, season {report['season_id']} matchday {report['round_index']} "
          f"(payload {str(report['freeze_payload_sha256'])[:16]}); stage {rules['stage']}, budget {rules['budget']:,}, "
          f"max {rules['max_per_club']} per club; bonus-free (no captain multiplier, no chips)")
    print(f"  pool {report['pool']}")
    num = lambda x: "-" if x is None else (f"{x:.2f}" if isinstance(x, float) else str(x))  # noqa: E731
    for scope, pop in report["populations"].items():
        print(f"  [{scope}] ranking by actual bonus-free squad points")
        for r in pop["ranking"]:
            m = pop["models"][r["model"]]
            print(f"    {r['model']:<16} actual {num(r['actual_bonus_free_squad_points'])} (XI {num(r['actual_starting_xi'])} "
                  f"+ subs {num(r['actual_substitute_contribution'])}) predicted XI {num(r['predicted_starting_xi'])} "
                  f"regret {num(r['regret'])} | {m['squad']['formation']} cost {m['squad']['cost']:,} candidates {m['candidates']}")
        for name, m in pop["models"].items():
            if m["status"] != "ok":
                print(f"    {name}: {m['status']} ({m['reason']})")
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
    sq = commands.add_parser("evaluate-squads", help="best legal bonus-free squad per frozen model, scored after the matchday (read-only)")
    sq.add_argument("file", type=Path)
    sq.add_argument("--expected-sha", help="payload_sha256 recorded externally at freeze time")
    sq.add_argument("--json", type=Path, help="write the report to a new local file")
    sq.add_argument("--stage", choices=[s.value for s in Stage],
                    help="tournament stage for a round without a verified stage (sets the club limit); never guessed")
    sq.add_argument("--budget", type=int, help="squad budget for that stage (required for non-league stages)")
    mg = commands.add_parser("migrate-round-entries", help="record per-round entries of teams saved before Step 17D.5")
    mg.add_argument("--dry-run", action="store_true", help="list exactly what would be written; writes nothing")
    commands.add_parser("rounds-check", help="read-only: schedule verification and stage-rule readiness")
    pc = commands.add_parser("precompute-recommendations",
                             help="build the upcoming matchday's recommendation predictions (dry run unless --publish)")
    pc.add_argument("--publish", action="store_true",
                    help="store them in recommendation_prediction_cache (the only collection written)")
    rp = commands.add_parser("sync-round-points", help="copy Sport5's official player points and statistics for matchdays")
    rp.add_argument("--round", dest="rounds", type=int, action="append", required=True, help="round id (repeatable)")
    rp.add_argument("--dry-run", action="store_true", help="fetch and compare; write nothing (no detail requests by default)")
    rp.add_argument("--max-detail-requests", type=int, default=None, help="cap on Players/GetPlayerData (default: 0 dry run, 100 write)")
    rp.add_argument("--detail-delay", type=float, default=1.0, help="seconds between detail requests")
    rp.add_argument("--refresh", action="store_true", help="re-fetch detail even when a final detail record is stored")
    rp.add_argument("--include-match-details", action="store_true",
                    help="also capture per-match statistics and historical participants absent from the current pool")
    sr = commands.add_parser("score-round", help="user matchday results from saved entries and official points")
    sr.add_argument("--round", type=int, required=True)
    sr.add_argument("--dry-run", action="store_true", help="compute and print; write nothing")
    args = parser.parse_args(argv)
    if args.command == "migrate-round-entries":
        return asyncio.run(run_migrate_round_entries(args.dry_run))
    if args.command == "precompute-recommendations":
        return asyncio.run(run_precompute_recommendations(args.publish))
    if args.command == "rounds-check":
        return asyncio.run(run_rounds_check())
    if args.command == "sync-round-points":
        if (args.max_detail_requests is not None and args.max_detail_requests < 0) or args.detail_delay < 0:
            parser.error("detail request cap and delay must be non-negative")
        return asyncio.run(run_sync_round_points(args.rounds, args.dry_run, args.max_detail_requests, args.detail_delay,
                                                args.refresh, args.include_match_details))
    if args.command == "score-round":
        return asyncio.run(run_score_round(args.round, args.dry_run))
    if args.command == "freeze-predictions":
        return asyncio.run(run_freeze_predictions(args.season_id, args.round_index, args.models.split(","), args.out, args.allow_additional))
    if args.command == "evaluate-freeze":
        return asyncio.run(run_evaluate_freeze(args.file, args.expected_sha, args.json, args.allow_version_mismatch))
    if args.command == "evaluate-squads":
        return asyncio.run(run_evaluate_squads(args.file, args.expected_sha, args.json, args.stage, args.budget))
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
