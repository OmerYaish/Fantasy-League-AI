"""Manual synchronization of the current Sport5 season into MongoDB.

Everything is fetched, reconstructed (app.scoring, over every completed match of the season) and
validated before the first write, so an upstream failure or invalid data leaves the database
untouched. Writes are idempotent upserts. The season document is written last and marks the sync as
complete (the API serves the most recently synced season).

Reconstructed records are derived data: after their upserts succeed, reconstructed rows of this
season's in-scope fixtures/rounds that this sync did not rewrite (e.g. a player removed by an upstream
lineup correction) are deleted. Official rows, snapshots and other seasons are never deleted. If a
sync fails before the sweep, stale rows simply remain until the next successful sync.

Upstream cost: 4 list requests (GetLeagues, Leagues/Get, GetTeams, GetTeamsAndPlayers) plus
per-player detail requests only for players whose reconstruction conflicts with their official
season data (capped, 1 s apart).
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from typing import Callable

from app.core.canonical import canonical_sha256, sha256_hex
from app.models.fantasy import Fixture, Player, PlayerDetail, Season, Team
from app.services.deadlines import DeadlineUnverifiable, RoundDeadline, now_utc, season_round_deadline
from app.repositories.fantasy import (
    OFFICIAL,
    RECONSTRUCTED,
    FantasyRepository,
    WriteCounts,
    season_document,
    to_document,
)
from app.services.fantasy_data import FantasyDataService
from app.services.sport5_selection import SELECTION, snapshot_problem, snapshot_document
from app.services.sport5_selection import changes as selection_changes
from app.services.reconstruction import (
    Reconstruction,
    match_documents,
    official_appearance_map,
    official_detail_documents,
    players_needing_official_detail,
    reconstruct,
    round_documents,
)

# The engine matched 671/674 official season totals when validated; a much lower agreement means the
# source data or rules changed, so the sync stops before writing.
MIN_RECONSTRUCTION_MATCH_RATE = 0.95
DEFAULT_MAX_DETAIL_REQUESTS = 20
DETAIL_REQUEST_DELAY_SECONDS = 1.0

_ROUND_KEY = ("season_id", "player_id", "round_id", "source")
_MATCH_KEY = ("season_id", "player_id", "fixture_id", "source")


class SyncValidationError(Exception):
    """Fetched data is inconsistent; nothing was written."""


@dataclass
class SeasonData:
    season: Season
    teams: list[Team]
    fixtures: list[Fixture]
    players: list[Player]
    reconstruction: Reconstruction
    official_details: list[PlayerDetail] = field(default_factory=list)
    details_not_fetched: list[int] = field(default_factory=list)  # conflicts beyond the request cap
    # When the player pool (prices, positions, availability) was fetched from Sport5: the capture time.
    pool_fetched_at: datetime | None = None


@dataclass
class SyncSummary:
    season_id: int
    current_round_id: int
    fetched: dict[str, int]
    written: dict[str, WriteCounts] = field(default_factory=dict)
    removed: dict[str, int] = field(default_factory=dict)
    players_left_pool: int = 0
    out_of_scope_fixtures: list[int] = field(default_factory=list)
    dry_run: bool = False
    reconstruction: list[str] = field(default_factory=list)
    snapshot_status: str = ""
    excluded_players: int = 0  # pool players skipped because the earlier registration cleanup deleted them
    excluded_with_matches: list[int] = field(default_factory=list)  # excluded players who appear in match data
    # Selection preview: what an explicit selection refresh WOULD change. The sync never changes the approved
    # Sport5 selection snapshot (app.services.sport5_selection); `python -m app.player_selection` does, on approval.
    selection_snapshot_id: str | None = None  # the approved snapshot, unchanged by this sync
    selection_problem: str | None = None  # why the approved snapshot is unusable (missing / invalid), if it is
    pending_selectable: list[int] = field(default_factory=list)  # Sport5 offers them; not selectable until a refresh
    pending_unselectable: list[int] = field(default_factory=list)  # Sport5 hides them; still selectable until a refresh
    selectable_excluded: list[int] = field(default_factory=list)  # Sport5-selectable, but kept out by player_exclusions
    uefa_unregistered_selectable: int = 0  # informational: approved-selectable players without UEFA List A/B evidence

    def format(self) -> str:
        lines = [f"Season {self.season_id}, current round {self.current_round_id}" + (" (dry run, nothing written)" if self.dry_run else "")]
        for name, count in self.fetched.items():
            written = self.written.get(name)
            detail = f": {written.inserted} new, {written.updated} updated" if written else ""
            if name in self.removed:
                detail += f", {self.removed[name]} stale removed"
            lines.append(f"  {name:<20} {count:>5}{detail}")
        if not self.dry_run:
            lines.append(f"  players no longer in pool: {self.players_left_pool}")
            if self.out_of_scope_fixtures:
                lines.append(f"  kept reconstructed rows of fixtures no longer completed: {self.out_of_scope_fixtures}")
            if self.excluded_players:
                lines.append(f"  excluded players skipped (not registered, see player_exclusions): {self.excluded_players}")
            if self.selection_problem:
                lines.append(f"  WARNING: no usable approved Sport5 selection ({self.selection_problem}); nobody can be "
                             f"added to squads until `python -m app.player_selection` is reviewed and applied")
            else:
                lines.append(f"  approved Sport5 selection {self.selection_snapshot_id}: unchanged by this sync")
            if self.pending_selectable or self.pending_unselectable:
                lines.append(f"  Sport5 differs from the approved selection (review with `python -m app.player_selection`): "
                             f"offered now {len(self.pending_selectable)} {self.pending_selectable[:10]}, "
                             f"hidden now {len(self.pending_unselectable)} {self.pending_unselectable[:10]}")
            if self.selectable_excluded:
                lines.append(f"  WARNING: selectable in Sport5 but kept out by player_exclusions (not listed until restored): "
                             f"{len(self.selectable_excluded)} {self.selectable_excluded[:10]}")
            if self.uefa_unregistered_selectable:
                lines.append(f"  informational: selectable players without UEFA List A/B evidence: {self.uefa_unregistered_selectable}")
            if self.excluded_with_matches:
                lines.append(f"  WARNING: excluded players appear in match data, re-check registration: {self.excluded_with_matches}")
        if self.snapshot_status:
            lines.append(f"  pool snapshot: {self.snapshot_status}")
        lines.extend(self.reconstruction)
        return "\n".join(lines)


def fetch_season_data(
    source: FantasyDataService,
    max_detail_requests: int = DEFAULT_MAX_DETAIL_REQUESTS,
    detail_delay: float = DETAIL_REQUEST_DELAY_SECONDS,
    clock: Callable[[], datetime] = now_utc,
) -> SeasonData:
    players = source.players()
    pool_fetched_at = clock()
    games = source.completed_games()
    rec = reconstruct(games, players)
    # Official per-match data only where reconstruction and official season data disagree.
    conflicts = players_needing_official_detail(rec, players)
    details = []
    for i, player_id in enumerate(conflicts[:max_detail_requests]):
        if i and detail_delay:
            time.sleep(detail_delay)
        detail = source.player(player_id)
        if detail is not None:
            details.append(detail)
    if details:
        rec = reconstruct(games, players, official_appearance_map(details))
    return SeasonData(
        season=source.season(),
        teams=source.teams(),
        fixtures=source.fixtures(),
        players=players,
        reconstruction=rec,
        official_details=details,
        details_not_fetched=conflicts[max_detail_requests:],
        pool_fetched_at=pool_fetched_at,
    )


def validate(data: SeasonData) -> None:
    problems: list[str] = []
    for name, items in (("teams", data.teams), ("players", data.players), ("rounds", data.season.rounds)):
        if not items:
            problems.append(f"no {name}")
        duplicates = [i for i, n in Counter(item.id for item in items).items() if n > 1]
        if duplicates:
            problems.append(f"duplicate {name} ids {duplicates[:5]}")
    if dup := [i for i, n in Counter(f.id for f in data.fixtures).items() if n > 1]:
        problems.append(f"duplicate fixture ids {dup[:5]}")

    team_ids = {t.id for t in data.teams}
    round_ids = {r.id for r in data.season.rounds}
    if data.season.rounds and data.season.current_round_id not in round_ids:
        problems.append(f"current round {data.season.current_round_id} not among the season's rounds")
    if unknown := sorted({p.team_id for p in data.players} - team_ids):
        problems.append(f"players reference unknown teams {unknown[:5]}")
    if unknown := sorted({t for f in data.fixtures for t in (f.team_a_id, f.team_b_id)} - team_ids):
        problems.append(f"fixtures reference unknown teams {unknown[:5]}")
    if unknown := sorted({f.round_id for f in data.fixtures} - round_ids):
        problems.append(f"fixtures reference unknown rounds {unknown[:5]}")
    if unknown := sorted(set(data.reconstruction.round_ids()) - round_ids):
        problems.append(f"completed matches reference unknown rounds {unknown[:5]}")
    totals = data.reconstruction.totals
    if totals.match_rate is not None and totals.match_rate < MIN_RECONSTRUCTION_MATCH_RATE:
        problems.append(
            f"reconstructed totals match only {totals.exact}/{totals.compared} official totals "
            f"(minimum {MIN_RECONSTRUCTION_MATCH_RATE:.0%})"
        )
    if problems:
        raise SyncValidationError("; ".join(problems))


def _reconstruction_lines(data: SeasonData) -> list[str]:
    rec = data.reconstruction
    index = {r.id: r.index for r in data.season.rounds}
    pool = {p.id for p in data.players}
    stats = [s for pid, s in rec.season_stats.items() if pid in pool]
    statuses = Counter(pm.status.value for pm in rec.match_points)
    appearance = Counter(rec.appearance_status.values())
    totals = rec.totals
    rate = f"{totals.match_rate:.1%}" if totals.match_rate is not None else "n/a"
    lines = [
        "Reconstruction:",
        f"  completed matches     {len(rec.results)}",
        "  rounds                " + ", ".join(f"{rid} (round {index.get(rid)})" for rid in rec.round_ids()),
        f"  match results         {dict(sorted(statuses.items()))}",
        f"  appearance status     {dict(sorted(appearance.items()))}",
        f"  official totals       {totals.exact}/{totals.compared} reconstructed exactly ({rate})",
        f"  pool players          appeared {sum(s.appearances > 0 for s in stats)}, with verified average "
        f"{sum(s.average_points is not None for s in stats)}, appearance counts disagreeing "
        f"{sum(s.appearances_agree is False for s in stats)}",
        f"  official detail       fetched for {[d.player.id for d in data.official_details]}"
        + (f"; not fetched (request cap): {data.details_not_fetched}" if data.details_not_fetched else ""),
    ]
    lines += [f"  mismatch player {pid}: reconstructed {r} official {o}" for pid, r, o in totals.mismatches[:10]]
    return lines


def _official_round_documents(data: SeasonData) -> list[dict]:
    """Official per-round points: each player's latest round from the player list, plus every round
    from per-player detail where fetched (both are Sport5's own values)."""
    season_id = data.season.id
    docs = {
        (p.id, p.last_round.round_id): {
            "season_id": season_id, "player_id": p.id, "round_id": p.last_round.round_id,
            "source": OFFICIAL, "points": p.last_round.official_points,
            "stats": {k: v.model_dump() for k, v in p.last_round.official_stats.items()}
            if p.last_round.official_stats is not None else None,
        }
        for p in data.players
        if p.last_round
    }
    _, detail_rounds = official_detail_documents(data.official_details, season_id)
    docs.update({(d["player_id"], d["round_id"]): d for d in detail_rounds})
    return list(docs.values())


def _summary(data: SeasonData, dry_run: bool) -> SyncSummary:
    rec = data.reconstruction
    detail_matches, _ = official_detail_documents(data.official_details, data.season.id)
    return SyncSummary(
        season_id=data.season.id,
        current_round_id=data.season.current_round_id,
        fetched={
            "seasons": 1,
            "rounds": len(data.season.rounds),
            "teams": len(data.teams),
            "fixtures": len(data.fixtures),
            "players": len(data.players),
            "player_match_stats": len(rec.match_points) + len(detail_matches),
            "player_round_stats": len(_official_round_documents(data)) + len(round_documents(rec, data.season.id)),
            "player_season_stats": len(rec.season_stats),
            "player_snapshots": len(data.players),
        },
        dry_run=dry_run,
        reconstruction=_reconstruction_lines(data),
    )


def _add(a: WriteCounts, b: WriteCounts) -> WriteCounts:
    return WriteCounts(inserted=a.inserted + b.inserted, updated=a.updated + b.updated)


async def write_season_data(repo: FantasyRepository, data: SeasonData, synced_at: datetime,
                            clock: Callable[[], datetime] = now_utc) -> SyncSummary:
    season_id = data.season.id
    current_round = data.season.current_round_id
    rec = data.reconstruction
    summary = _summary(data, dry_run=False)
    written, removed = summary.written, summary.removed

    await repo.ensure_indexes()
    # Players deleted by the earlier registration cleanup stay out of the players and season stats collections;
    # match rows are history and are kept, but a match by an excluded player is reported for review.
    # Every other Sport5 player is stored and updated as Sport5 reports it (exclusions lifted by the selection
    # refresh no longer exclude, so restored players stay in the pool). Selectability is NOT changed here: the
    # approved Sport5 selection snapshot changes only through the explicit, reviewed selection refresh; this sync
    # only reports how Sport5 now differs from it. UEFA registration (player_eligibility) is never written here.
    excluded = await repo.excluded_player_ids(season_id)
    pool_players = [p for p in data.players if p.id not in excluded]
    season_stats = {pid: s for pid, s in rec.season_stats.items() if pid not in excluded}
    summary.excluded_players = len(data.players) - len(pool_players)
    played = {d["player_id"] for d in match_documents(rec, season_id)} | {
        d["player_id"] for d in official_detail_documents(data.official_details, season_id)[0]}
    summary.excluded_with_matches = sorted(played & excluded)
    written["rounds"] = await repo.upsert(
        "rounds", [to_document(r, season_id=season_id) for r in data.season.rounds], ("season_id", "id"), synced_at
    )
    written["teams"] = await repo.upsert(
        "teams", [to_document(t, season_id=season_id) for t in data.teams], ("season_id", "id"), synced_at
    )
    written["fixtures"] = await repo.upsert(
        "fixtures", [to_document(f, season_id=season_id) for f in data.fixtures], ("season_id", "id"), synced_at
    )
    written["players"] = await repo.upsert(
        "players", [to_document(p, season_id=season_id, in_pool=True) for p in pool_players], ("season_id", "id"), synced_at
    )
    summary.players_left_pool = await repo.mark_players_left_pool(season_id, synced_at)

    # Official records: upserted only, never swept.
    official_matches, _ = official_detail_documents(data.official_details, season_id)
    official_rounds = await repo.upsert("player_round_stats", _official_round_documents(data), _ROUND_KEY, synced_at)
    official_match_counts = await repo.upsert("player_match_stats", official_matches, _MATCH_KEY, synced_at)

    # Reconstructed records: rewrite this sync's scope, then remove what the scope no longer produces.
    fixtures_in_scope, rounds_in_scope = rec.fixture_ids(), rec.round_ids()
    summary.out_of_scope_fixtures = sorted(
        set(await repo.reconstructed_fixture_ids(season_id)) - set(fixtures_in_scope)
    )
    reconstructed_matches = await repo.upsert("player_match_stats", match_documents(rec, season_id), _MATCH_KEY, synced_at)
    removed["player_match_stats"] = await repo.delete_stale(
        "player_match_stats",
        {"season_id": season_id, "source": RECONSTRUCTED, "fixture_id": {"$in": fixtures_in_scope}},
        synced_at,
    )
    reconstructed_rounds = await repo.upsert("player_round_stats", round_documents(rec, season_id), _ROUND_KEY, synced_at)
    removed["player_round_stats"] = await repo.delete_stale(
        "player_round_stats",
        {"season_id": season_id, "source": RECONSTRUCTED, "round_id": {"$in": rounds_in_scope}},
        synced_at,
    )
    written["player_season_stats"] = await repo.upsert(
        "player_season_stats",
        [to_document(stats, season_id=season_id, player_id=pid) for pid, stats in season_stats.items()],
        ("season_id", "player_id"),
        synced_at,
    )
    removed["player_season_stats"] = await repo.delete_stale("player_season_stats", {"season_id": season_id}, synced_at)
    written["player_match_stats"] = _add(official_match_counts, reconstructed_matches)
    written["player_round_stats"] = _add(official_rounds, reconstructed_rounds)

    # Pool snapshot of the current round: append-only and only before that round's transfer deadline.
    written["player_snapshots"], summary.snapshot_status = await write_pool_snapshot(repo, data, synced_at, clock)
    written["seasons"] = await repo.upsert("seasons", [season_document(data.season)], ("id",), synced_at)

    # Read-only selection preview: the approved snapshot is compared with what Sport5 offers now, never replaced.
    approved = await repo.document(SELECTION, {"season_id": season_id})
    summary.selection_problem = snapshot_problem(approved)
    summary.selection_snapshot_id = (approved or {}).get("snapshot_id")
    offered = snapshot_document(season_id, current_round, data.pool_fetched_at or synced_at, data.players, data.fixtures,
                                written_by="sync_preview", source="Players/GetTeamsAndPlayers + Leagues/Get")
    diff = selection_changes(approved if summary.selection_problem is None else None, offered)
    summary.pending_selectable, summary.pending_unselectable = diff["became_selectable"], diff["became_unselectable"]
    summary.selectable_excluded = sorted(set(offered["selectable_ids"]) & excluded)
    registration = await repo.eligibility(season_id)
    if registration.enforced and summary.selection_problem is None:
        summary.uefa_unregistered_selectable = len(registration.unregistered_ids(approved["selectable_ids"]))
    return summary


async def sync(
    source: FantasyDataService,
    repo: FantasyRepository | None,
    synced_at: datetime,
    max_detail_requests: int = DEFAULT_MAX_DETAIL_REQUESTS,
    detail_delay: float = DETAIL_REQUEST_DELAY_SECONDS,
    clock: Callable[[], datetime] = now_utc,
) -> SyncSummary:
    """Fetch, validate and (unless repo is None: dry run) write the current season."""
    data = fetch_season_data(source, max_detail_requests, detail_delay, clock)
    validate(data)
    if repo is None:
        summary = _summary(data, dry_run=True)
        summary.snapshot_status = snapshot_plan(data, clock)[1] + " (dry run, nothing written)"
        return summary
    return await write_season_data(repo, data, synced_at, clock)


# --- pool snapshots ---------------------------------------------------------------------------

SNAPSHOT_KEY = ("season_id", "round_id", "player_id")
POOL_FIELDS = ("team_id", "position_code", "price", "injured_status_code", "expelled_status_code",
               "missing_status_code", "official_points")


def pool_rows(players: list[Player]) -> list[dict]:
    return sorted(({"player_id": p.id, **{f: getattr(p, f) for f in POOL_FIELDS}} for p in players),
                  key=lambda r: r["player_id"])


def snapshot_plan(data: SeasonData, clock: Callable[[], datetime]) -> tuple[RoundDeadline | None, str]:
    """(deadline, message); deadline is None when the snapshot must not be written."""
    try:
        deadline = season_round_deadline(data.season, data.fixtures)
        now = clock()
        if deadline.passed(now):
            return None, (f"skipped: round {deadline.round_id} deadline {deadline.deadline.isoformat()} has passed "
                          f"(now {now.isoformat()}); stored snapshots unchanged")
        if data.pool_fetched_at is None or data.pool_fetched_at >= deadline.deadline:
            return None, "skipped: the pool was not fetched before the deadline; stored snapshots unchanged"
    except DeadlineUnverifiable as exc:
        return None, f"skipped: deadline cannot be verified ({exc}); stored snapshots unchanged"
    return deadline, f"round {deadline.round_id} deadline {deadline.deadline.isoformat()} not passed: capture allowed"


async def write_pool_snapshot(repo: FantasyRepository, data: SeasonData, synced_at: datetime,
                              clock: Callable[[], datetime] = now_utc) -> tuple[WriteCounts, str]:
    """Append an immutable pool capture and add (never change) per-player snapshot rows.

    - `pool_captures`: one new document per sync before the deadline (capture time = when the pool was
      fetched, processing time = when it was written), with a SHA-256 of its rows. Never updated.
    - `player_snapshots`: rows are inserted only for players without a row for this round; existing rows,
      including their `first_synced_at`, are never modified. Later captures live in `pool_captures`.
    - Nothing is written once the round's transfer deadline has passed or cannot be verified; the check
      is repeated immediately before each write, so a slow or retried sync cannot cross the deadline.
    """
    deadline, status = snapshot_plan(data, clock)
    if deadline is None:
        return WriteCounts(), status
    season_id, round_id = data.season.id, data.season.current_round_id
    rows = pool_rows(data.players)
    rows_sha = canonical_sha256(rows)
    captured = data.pool_fetched_at
    capture_id = sha256_hex(f"{season_id}:{round_id}:{captured.isoformat()}:{rows_sha}")[:32]
    capture = {
        "capture_id": capture_id, "season_id": season_id, "round_id": round_id,
        "captured_at": captured, "captured_at_local": captured.astimezone(deadline.deadline.tzinfo).isoformat(),
        "deadline": deadline.deadline.astimezone(captured.tzinfo), "deadline_local": deadline.deadline.isoformat(),
        "first_kickoff_local": deadline.first_kickoff.isoformat(), "time_zone": str(deadline.deadline.tzinfo),
        "source": {"pool": "Sport5 Players/GetTeamsAndPlayers", "round": "Sport5 Leagues/Get"},
        "player_count": len(rows), "rows_sha256": rows_sha, "players": rows,
        "sync_started_at": synced_at, "written_at": clock(),
    }
    if deadline.passed(clock()):
        return WriteCounts(), "skipped: deadline passed during the sync; nothing written"
    stored = await repo.insert_capture(capture)
    if deadline.passed(clock()):
        return WriteCounts(), f"capture {capture_id} stored; per-player rows skipped (deadline passed during the sync)"
    counts = await repo.insert_missing("player_snapshots", [
        {"season_id": season_id, "round_id": round_id, **r, "first_synced_at": synced_at, "synced_at": synced_at,
         "captured_at": captured, "capture_id": capture_id}
        for r in rows
    ], SNAPSHOT_KEY)
    return counts, (f"capture {capture_id} {'stored' if stored else 'already stored'} "
                    f"({len(rows)} players, captured {capture['captured_at_local']}, deadline {deadline.deadline.isoformat()}); "
                    f"{counts.inserted} new per-player rows, existing rows unchanged")
