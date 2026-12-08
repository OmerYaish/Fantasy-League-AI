"""`sync-round-points`: copy Sport5's official points and statistics for chosen matchdays (Step 17E.2).

Request plan (read-only towards Sport5):
1. `Leagues/Get` once: match status, end times (finality) and match sheets (participation evidence).
2. `Players/GetTeamsAndPlayers` once: every player's latest round with stats. For the most recent round this
   is complete on its own: points and statsData for everyone with a stats row, and the match sheets show
   who did not play, so no detail request is needed.
3. `Players/GetPlayerData` only for records that are not complete (typically historical rounds, where the
   bulk row has moved on: a player who played needs his points). Fantasy-squad players first. One request
   per player covers every requested round; requests are paced, capped, retried on timeouts/server errors,
   and skipped when a final detail record is already stored.

Write mode upserts `official_round_points` with revisions (repositories/scoring.py); dry runs write nothing.
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from app.ingestion.client import Sport5Client, Sport5Error, Sport5UnavailableError
from app.ingestion.normalize import fixture as normalize_fixture
from app.ingestion.normalize import position_name
from app.models.fantasy import Fixture
from app.repositories.scoring import OfficialPointsStore
from app.services.deadlines import from_sport5
from app.services.official_points import (
    DETAIL,
    OfficialRecord,
    RoundStatus,
    checked_quality,
    compare,
    finalize,
    from_bulk,
    from_detail,
    round_status,
)
from app.services.stat_catalog import statistics_complete, unknown_categories

DEFAULT_MAX_DETAIL_REQUESTS = 100
DEFAULT_DETAIL_DELAY_SECONDS = 1.0
RETRY_BACKOFF_SECONDS = (2.0, 5.0)


class RoundNotPlayable(Exception):
    """A requested round is unknown or none of its matches has started."""


@dataclass
class RequestLog:
    counts: Counter = field(default_factory=Counter)
    retries: int = 0
    failures: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {"requests": dict(self.counts), "total": sum(self.counts.values()), "retries": self.retries,
                "failures": self.failures, "seconds": round(self.seconds, 2)}


@dataclass
class RoundReport:
    status: RoundStatus
    records: list[OfficialRecord]
    changes: Counter
    squad_players: int
    squad_unresolved: list[int]
    retained: dict[int, dict[str, Any]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        docs = [self.retained.get(r.player_id, r.document()) for r in self.records]
        by = Counter((d["participation"], d["evidence"]) for d in docs)
        rows = Counter(d["stats_row"] for d in docs)
        unknown = sorted({k for d in docs for k in unknown_categories(d.get("native_stats"))})
        return {"round": self.status.as_dict(), "players": len(self.records),
                "with_points": sum(1 for d in docs if d.get("points") is not None),
                "participation": {f"{p}/{e}": n for (p, e), n in sorted(by.items())},
                "completeness": dict(Counter(d["completeness"] for d in docs)), "stats_row": dict(rows),
                "finality": dict(Counter(d["finality"] for d in docs)),
                "changes": dict(self.changes), "unknown_stat_categories": unknown,
                "conflicts": sum(1 for d in docs if d.get("conflicts")),
                "squad_players": self.squad_players, "squad_players_unresolved": self.squad_unresolved}


@dataclass
class SyncReport:
    season_id: int
    rounds: list[RoundReport]
    requests: RequestLog
    detail_planned: int
    detail_fetched: int
    detail_skipped_cap: int
    detail_skipped_final: int
    dry_run: bool
    write_conflicts: int = 0

    def summary(self) -> dict[str, Any]:
        return {"season_id": self.season_id, "dry_run": self.dry_run, "requests": self.requests.as_dict(),
                "detail": {"planned": self.detail_planned, "fetched": self.detail_fetched,
                           "not_fetched_cap": self.detail_skipped_cap, "skipped_final_stored": self.detail_skipped_final},
                "write_conflicts": self.write_conflicts, "rounds": [r.summary() for r in self.rounds]}


def _aware(f: Fixture) -> Fixture:
    return f.model_copy(update={"kickoff": from_sport5(f.kickoff), "ended_at": from_sport5(f.ended_at)})


class _Fetcher:
    def __init__(self, client: Sport5Client, log: RequestLog, sleep: Callable[[float], None]):
        self.client, self.log, self.sleep = client, log, sleep

    def call(self, name: str, fn: Callable[[], Any]) -> Any:
        for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
            started = time.monotonic()
            try:
                self.log.counts[name] += 1
                return fn()
            except Sport5UnavailableError:
                if attempt == len(RETRY_BACKOFF_SECONDS):
                    raise
                self.log.retries += 1
                self.sleep(RETRY_BACKOFF_SECONDS[attempt])
            finally:
                self.log.seconds += time.monotonic() - started
        raise AssertionError("unreachable")


def _reusable_detail(doc: dict[str, Any] | None, include_match_details: bool) -> bool:
    if not doc or doc.get("finality") != "final" or doc.get("source") != DETAIL or doc.get("completeness") != "complete":
        return False
    if doc.get("participation") == "did_not_play":
        return True
    if doc.get("participation") != "played" or not statistics_complete(doc.get("native_stats"), doc.get("position")):
        return False
    return not include_match_details or bool(doc.get("games")) and all(
        statistics_complete(g.get("native_stats"), doc.get("position")) for g in doc["games"])


async def sync_round_points(client: Sport5Client, store: OfficialPointsStore, season_id: int, round_ids: list[int], *,
                            squad_players: dict[int, set[int]], dry_run: bool, now: Callable[[], datetime],
                            max_detail_requests: int = DEFAULT_MAX_DETAIL_REQUESTS,
                            detail_delay: float = DEFAULT_DETAIL_DELAY_SECONDS, refresh: bool = False,
                            include_match_details: bool = False,
                            sleep: Callable[[float], None] = time.sleep) -> SyncReport:
    """squad_players: round id -> player ids in users' squads for that round (fetched with priority)."""
    if max_detail_requests < 0 or detail_delay < 0:
        raise ValueError("Detail request cap and delay must be non-negative")
    log = RequestLog()
    fetch = _Fetcher(client, log, sleep)
    league = fetch.call("Leagues/Get", lambda: client.get_league_round(season_id))
    fixtures = [_aware(normalize_fixture(g)) for g in league.games or []]
    compositions = {g.id: (g.result_data.model_dump(by_alias=True).get("GameCompositionModel") if g.result_data else None)
                    for g in league.games or []}
    known_rounds = {r.id for r in league.all_rounds or []} | {f.round_id for f in fixtures}
    statuses: dict[int, RoundStatus] = {}
    for rid in round_ids:
        mine = [f for f in fixtures if f.round_id == rid]
        if rid not in known_rounds or not mine:
            raise RoundNotPlayable(f"round {rid} is not a round of season {season_id}")
        if not any(f.is_finished or (f.kickoff is not None and f.kickoff <= now()) for f in mine):
            raise RoundNotPlayable(f"round {rid} has not started: there are no official points yet")
        statuses[rid] = round_status(rid, fixtures, compositions)

    teams = fetch.call("Players/GetTeamsAndPlayers", lambda: client.get_teams_and_players(season_id))
    bulk_at = now()
    raw_players = {p.id: p for t in teams for p in (t.players or [])}
    positions = {pid: position_name(p.position) for pid, p in raw_players.items()}

    records: dict[int, dict[int, OfficialRecord]] = {}
    for rid, status in statuses.items():
        records[rid] = {pid: from_bulk(season_id, status, p, positions[pid], bulk_at)
                        for pid, p in raw_players.items() if not status.team_ids or p.team_id in status.team_ids}
        historical = {pid for pid, entry in status.sheets.items() if entry in ("started", "substitute_in")} \
            if include_match_details else set()
        for pid in (squad_players.get(rid, set()) | historical) - set(records[rid]):
            if pid in raw_players:
                records[rid][pid] = from_bulk(season_id, status, raw_players[pid], positions[pid], bulk_at)
            else:
                entry = status.sheets.get(pid)
                records[rid][pid] = OfficialRecord(
                    season_id, rid, pid, None, None, None, "played" if pid in historical else "no_data",
                    f"match_sheet_{entry}" if pid in historical else "not_in_player_feed",
                    "unknown", None, None, "none", bulk_at)

    stored = {rid: await store.for_round(season_id, rid) for rid in statuses}
    want: dict[int, int] = {}  # player id -> priority (0: in a squad)
    needed: dict[int, set[int]] = {}
    for rid, recs in records.items():
        squad = squad_players.get(rid, set())
        for pid, rec in recs.items():
            if rec.completeness != "complete" or (include_match_details and rec.participation == "played"):
                want[pid] = min(want.get(pid, 1), 0 if pid in squad else 1)
                needed.setdefault(pid, set()).add(rid)
    skipped_final = 0
    if not refresh:
        for pid in list(want):
            if all(_reusable_detail(stored[rid].get(pid), include_match_details) for rid in needed[pid]):
                del want[pid]
                skipped_final += 1
    ordered = sorted(want, key=lambda pid: (want[pid], pid))
    to_fetch, beyond_cap = ordered[:max_detail_requests], ordered[max_detail_requests:]
    fetched = 0
    for i, pid in enumerate(to_fetch):
        if i and detail_delay:
            sleep(detail_delay)
        try:
            detail = fetch.call("Players/GetPlayerData", lambda pid=pid: client.get_player_data(season_id, pid))
        except Sport5Error as exc:
            log.failures.append(f"player {pid}: {type(exc).__name__}")
            continue
        if detail.player.id != pid:
            log.failures.append(f"player {pid}: mismatched Sport5 player ID {detail.player.id}")
            continue
        fetched += 1
        at = now()
        for rid in statuses:
            if pid in records[rid]:
                records[rid][pid] = from_detail(season_id, statuses[rid], detail, positions.get(pid), at)

    report = SyncReport(season_id, [], log, len(ordered), fetched, len(beyond_cap), skipped_final, dry_run)
    for rid, status in statuses.items():
        changes: Counter = Counter()
        final_records = []
        retained = {}
        for pid, rec in sorted(records[rid].items()):
            finalize(rec, status)
            change = compare(stored[rid].get(pid), rec)
            changes[change] += 1
            final_records.append(rec)
            if change == "kept_stronger":
                retained[pid] = checked_quality(stored[rid][pid])
            if dry_run or change in ("unchanged", "kept_stronger"):
                continue
            ok = await store.write(rec.document(), stored[rid].get(pid), new_revision=change == "corrected", now=now())
            if not ok:
                report.write_conflicts += 1
        squad = squad_players.get(rid, set())
        unresolved = sorted(pid for pid in squad
                            if retained.get(pid, records[rid][pid].document())["completeness"] != "complete")
        report.rounds.append(RoundReport(status, final_records, changes, len(squad), unresolved, retained))
    if not dry_run:
        await store.log_run({**report.summary(), "finished_at": now()})
    return report
