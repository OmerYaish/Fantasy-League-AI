"""Refresh season player eligibility against UEFA's official Champions League lists (app.services.player_eligibility).
Run from backend/:

    python -m app.player_eligibility                    dry run: decisions, changes, squad/API/prediction impact,
                                                        plan + per-player CSV + revert file (reads the database only)
    python -m app.player_eligibility --plan FILE --apply
                                                        write exactly that plan's eligibility in one transaction
    python -m app.player_eligibility revert --revert-file FILE [--apply]
                                                        put back the eligibility documents from before that refresh

Never deletes or edits players, statistics, points, squads or the portrait mapping; it writes only the
season's `player_eligibility` documents and an audit entry in `maintenance_log`. Outputs go to the git-ignored
backend/data/backups/.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

from pymongo.errors import PyMongoError

from app.core.config import settings
from app.core.database import create_client
from app.repositories.fantasy import FantasyRepository
from app.services.player_eligibility import (
    ELIGIBILITY,
    EligibilityError,
    EligibilityPlan,
    apply_plan,
    build_plan,
    check_plan,
    read_revert,
    revert,
    write_revert,
)

DATA = Path(__file__).resolve().parents[1] / "data"
AUDITS = DATA / "audits"
DEFAULT_OFFICIAL = AUDITS / "source_uefa_official_squads_20261203.json"
DEFAULT_365_HE = AUDITS / "source_365scores_squads_20261203.json"
DEFAULT_365_EN = AUDITS / "source_365scores_squads_en_20261203.json"
DEFAULT_OUT = DATA / "backups"
CSV_FIELDS = ["player_id", "sport5_name", "sport5_team_id", "status", "selectable", "reason", "uefa_player_id", "uefa_official_name",
              "official_list", "method", "confidence", "s365_id", "duplicate_of", "evidence"]


def report(plan: EligibilityPlan) -> str:
    c, i, ch = plan.counts(), plan.impact, plan.changes
    lines = [
        f"Season {plan.season_id} eligibility refresh {plan.refresh_id}",
        f"  stored players: {len(plan.records)} (+{len(plan.existing_exclusions)} deleted earlier, kept excluded, not restored)",
        f"  verified_registered (selectable): {c['verified_registered']} — List A {i['lists']['A']}, List B {i['lists']['B']}",
        "    by method: " + ", ".join(f"{k} {v}" for k, v in i["methods"].items()),
        f"  not selectable: {len(plan.records) - c['verified_registered']} — not_verified {c['not_verified']}, "
        f"verified_not_registered {c['verified_not_registered']}, conflicting_evidence {c['conflicting_evidence']}",
        "    by reason: " + ", ".join(f"{k} {v}" for k, v in i["reasons"].items()),
        f"  changes vs current ({plan.previous_count} eligibility documents now): becoming available {len(ch['becoming_available'])}, "
        f"becoming unavailable {len(ch['becoming_unavailable'])}, status changed {len(ch['status_changed'])}",
        f"  /api/players (in-pool): {i['api_players_now']} now -> {i['api_players_after']} after "
        f"({i['in_pool_unavailable_after']} of {i['in_pool']} in-pool players unavailable; ?include_unavailable=true still lists them)",
        f"  new predictions: in-pool candidates {i['in_pool']} -> {i['api_players_after']}; past freezes and training history unchanged",
        f"  unavailable players with match history (history kept): {len(i['unavailable_with_match_history'])}",
        f"  saved squads: {i['saved_squads']} ({i['saved_squad_players']} players); unavailable squad players: "
        f"{i['saved_squad_players_unavailable'] or 'none'}",
    ]
    for s in plan.squads:
        lines.append(f"    team {s['team']} ({s['name']}): current squad {s['current_squad_unavailable']}, "
                     f"round entries only {s['round_entries_only_unavailable']} — kept, reported, not modified")
    lines.append("  evidence: " + ", ".join(f"{k} {Path(v['path']).name} {v['sha256'][:8]} ({v['snapshot_date'] or 'n/a'})"
                                             for k, v in plan.inputs.items()))
    lines.append(f"  records sha256: {plan.records_sha256[:16]}…")
    return "\n".join(lines)


def _client():
    client = create_client(settings)
    if client is None:
        print("MONGODB_URI is not set (see backend/.env.example).", file=sys.stderr)
    return client


async def run_dry(season_id: int, official: Path, he: Path, en: Path, out_dir: Path) -> int:
    client = _client()
    if client is None:
        return 2
    db = client[settings.mongodb_database]
    try:
        plan = await build_plan(db, season_id, official, he, en, settings.uefa_portraits_dir / f"season_{season_id}.json")
        base = out_dir / plan.refresh_id
        plan.revert_file = str(base.with_name(base.name + "_revert.json"))
        previous = await db[ELIGIBILITY].find({"season_id": season_id}).to_list(None)
        plan.revert_sha256 = write_revert(Path(plan.revert_file), season_id, plan.refresh_id, previous)
        plan_path = base.with_name(base.name + "_plan.json")
        plan_path.write_text(json.dumps(plan.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
        csv_path = base.with_name(base.name + "_records.csv")
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
            w.writeheader()
            for r in plan.records:
                w.writerow({**r, "evidence": " | ".join(r["evidence"])})
    except (EligibilityError, PyMongoError, ValueError) as exc:
        print(f"Eligibility dry run failed, nothing written to the database: {exc}", file=sys.stderr)
        return 1
    finally:
        await client.close()
    print(report(plan))
    print(f"  plan: {plan_path}\n  records: {csv_path}\n  revert file: {plan.revert_file}")
    print(f"Dry run: nothing written. To apply exactly this plan:\n  python -m app.player_eligibility --plan \"{plan_path}\" --apply")
    return 0


async def run_apply(plan_path: Path, apply: bool) -> int:
    plan = EligibilityPlan.from_json(json.loads(plan_path.read_text(encoding="utf-8")))
    print(report(plan))
    client = _client()
    if client is None:
        return 2
    db = client[settings.mongodb_database]
    try:
        if not apply:
            extra = await check_plan(db, plan)
            print(f"Plan still matches the database ({len(extra['new_players_default_unavailable'])} players added since, "
                  "they stay unavailable). Add --apply to write it.")
            return 0
        await FantasyRepository(db).ensure_indexes()
        result = await apply_plan(db, plan, client)
    except (EligibilityError, PyMongoError) as exc:
        print(f"Eligibility refresh aborted (nothing written): {exc}", file=sys.stderr)
        return 1
    finally:
        await client.close()
    print(f"Written: {result['written']} eligibility documents; players added since the dry run (unavailable): "
          f"{result['new_players_default_unavailable']}")
    print(f"Validation: {result['validation']}")
    print(f"To undo: python -m app.player_eligibility revert --revert-file \"{plan.revert_file}\" --apply")
    return 0 if result["validation"]["ok"] else 1


async def run_revert(path: Path, apply: bool) -> int:
    client = _client()
    if client is None:
        return 2
    try:
        result = await revert(client[settings.mongodb_database], read_revert(path), apply, client if apply else None)
    except (EligibilityError, PyMongoError) as exc:
        print(f"Revert failed (nothing written): {exc}", file=sys.stderr)
        return 1
    finally:
        await client.close()
    print(("Reverted: " if apply else "Revert dry run (add --apply): ") + json.dumps(result))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.player_eligibility")
    parser.add_argument("command", nargs="?", choices=["refresh", "revert"], default="refresh")
    parser.add_argument("--season-id", type=int, default=12)
    parser.add_argument("--official", type=Path, default=DEFAULT_OFFICIAL, help="official UEFA squad snapshot JSON")
    parser.add_argument("--s365-he", type=Path, default=DEFAULT_365_HE, help="365Scores squads snapshot (Hebrew)")
    parser.add_argument("--s365-en", type=Path, default=DEFAULT_365_EN, help="365Scores squads snapshot (English)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--plan", type=Path, help="a dry-run plan to check (and write, with --apply)")
    parser.add_argument("--revert-file", type=Path, help="revert file written by the dry run")
    parser.add_argument("--apply", action="store_true", help="write to the database (default: dry run)")
    args = parser.parse_args(argv)
    if args.command == "revert":
        if not args.revert_file:
            parser.error("revert needs --revert-file")
        return asyncio.run(run_revert(args.revert_file, args.apply))
    if args.plan:
        return asyncio.run(run_apply(args.plan, args.apply))
    if args.apply:
        parser.error("--apply needs --plan from a dry run, so exactly the reviewed eligibility is written")
    return asyncio.run(run_dry(args.season_id, args.official, args.s365_he, args.s365_en, args.out_dir))


if __name__ == "__main__":
    sys.exit(main())
