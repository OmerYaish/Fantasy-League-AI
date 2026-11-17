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

from app.models.fantasy import Fixture, Player, PlayerDetail, Season, Team
from app.repositories.fantasy import (
    OFFICIAL,
    RECONSTRUCTED,
    FantasyRepository,
    WriteCounts,
    season_document,
    to_document,
)
from app.services.fantasy_data import FantasyDataService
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
        lines.extend(self.reconstruction)
        return "\n".join(lines)


def fetch_season_data(
    source: FantasyDataService,
    max_detail_requests: int = DEFAULT_MAX_DETAIL_REQUESTS,
    detail_delay: float = DETAIL_REQUEST_DELAY_SECONDS,
) -> SeasonData:
    players = source.players()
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


async def write_season_data(repo: FantasyRepository, data: SeasonData, synced_at: datetime) -> SyncSummary:
    season_id = data.season.id
    current_round = data.season.current_round_id
    rec = data.reconstruction
    summary = _summary(data, dry_run=False)
    written, removed = summary.written, summary.removed

    await repo.ensure_indexes()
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
        "players", [to_document(p, season_id=season_id, in_pool=True) for p in data.players], ("season_id", "id"), synced_at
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
        [to_document(stats, season_id=season_id, player_id=pid) for pid, stats in rec.season_stats.items()],
        ("season_id", "player_id"),
        synced_at,
    )
    removed["player_season_stats"] = await repo.delete_stale("player_season_stats", {"season_id": season_id}, synced_at)
    written["player_match_stats"] = _add(official_match_counts, reconstructed_matches)
    written["player_round_stats"] = _add(official_rounds, reconstructed_rounds)

    # Price/availability/points state as last observed while `round_id` was Sport5's current round;
    # one document per player per round, so earlier rounds' snapshots are kept for backtesting.
    written["player_snapshots"] = await repo.upsert(
        "player_snapshots",
        [
            {
                "season_id": season_id,
                "round_id": current_round,
                "player_id": p.id,
                "team_id": p.team_id,
                "position_code": p.position_code,
                "price": p.price,
                "injured_status_code": p.injured_status_code,
                "expelled_status_code": p.expelled_status_code,
                "missing_status_code": p.missing_status_code,
                "official_points": p.official_points,
            }
            for p in data.players
        ],
        ("season_id", "round_id", "player_id"),
        synced_at,
        on_insert={"first_synced_at": synced_at},
    )
    written["seasons"] = await repo.upsert("seasons", [season_document(data.season)], ("id",), synced_at)
    return summary


async def sync(
    source: FantasyDataService,
    repo: FantasyRepository | None,
    synced_at: datetime,
    max_detail_requests: int = DEFAULT_MAX_DETAIL_REQUESTS,
    detail_delay: float = DETAIL_REQUEST_DELAY_SECONDS,
) -> SyncSummary:
    """Fetch, validate and (unless repo is None: dry run) write the current season."""
    data = fetch_season_data(source, max_detail_requests, detail_delay)
    validate(data)
    if repo is None:
        return _summary(data, dry_run=True)
    return await write_season_data(repo, data, synced_at)
