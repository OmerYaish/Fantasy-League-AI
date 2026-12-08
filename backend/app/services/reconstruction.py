"""Reconstructed per-match, per-round and season statistics from completed matches (app.scoring).

The scoring engine is used as is. Official Sport5 data stays authoritative: season points, and season
appearance counts (statsData OpenLineup + SubstituteIn, which match the per-player endpoint's
hasPlayed). Reconstruction supplies per-match and per-round history; every reconstructed appearance
carries an AppearanceStatus saying how far official data backs it.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from app.ingestion import normalize
from app.ingestion.schemas import RawGame
from app.models.fantasy import (
    RELIABLE_APPEARANCE_STATUSES,
    AppearanceStatus,
    Player,
    PlayerDetail,
    PlayerSeasonStats,
    StatComponent,
)
from app.repositories.fantasy import OFFICIAL, RECONSTRUCTED
from app.scoring import (
    DataIssue,
    MatchResult,
    PlayerMatchPoints,
    Position,
    ResultStatus,
    aggregate_season,
    parse_games,
    score_match,
)

_STATUS_RANK = {ResultStatus.OK: 0, ResultStatus.UNCERTAIN: 1, ResultStatus.UNRESOLVED: 2}
# Issues that put in doubt whether (not how much) a player played.
_APPEARANCE_ISSUES = frozenset({
    DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP,
    DataIssue.STARTER_ALSO_SUBBED_IN,
    DataIssue.TEAM_UNKNOWN,
})
_LINEUP_ISSUES = frozenset({DataIssue.INCOMPLETE_LINEUP, DataIssue.MISSING_LINEUP})

# (player_id, fixture_id) -> Sport5 gameStats[].hasPlayed, from the per-player endpoint
OfficialAppearances = dict[tuple[int, int], bool]


@dataclass
class TotalsCheck:
    """Reconstructed season totals vs Sport5's official totals, for players with official totals."""

    compared: int = 0
    exact: int = 0
    mismatches: list[tuple[int, int | None, int]] = field(default_factory=list)  # (player, reconstructed, official)

    @property
    def match_rate(self) -> float | None:
        return self.exact / self.compared if self.compared else None


@dataclass
class Reconstruction:
    results: list[MatchResult]
    season_stats: dict[int, PlayerSeasonStats]
    totals: TotalsCheck
    appearance_status: dict[tuple[int, int], AppearanceStatus]  # (player_id, fixture_id)

    @property
    def match_points(self) -> list[PlayerMatchPoints]:
        return [pm for r in self.results for pm in r.players]

    def round_ids(self) -> list[int]:
        return sorted({r.round_id for r in self.results})

    def fixture_ids(self) -> list[int]:
        return sorted(r.match_id for r in self.results)


def _position(code: int | None) -> Position | None:
    try:
        return Position(code)
    except ValueError:
        return None


def _count(stats: dict[str, StatComponent] | None, key: str) -> int | None:
    component = (stats or {}).get(key)
    return component.count if component else None


def official_appearances(player: Player) -> tuple[int, int, int] | None:
    """(appearances, starts, minutes) from the player's official season statsData, if present."""
    starts, subs = _count(player.official_stats, "OpenLineup"), _count(player.official_stats, "SubstituteIn")
    if starts is None or subs is None:
        return None
    return starts + subs, starts, _count(player.official_stats, "MinutesPlayed") or 0


def reconstruct(games: list[RawGame], players: list[Player], official: OfficialAppearances | None = None) -> Reconstruction:
    """`games` must already be completed games (FantasyDataService.completed_games)."""
    official = official or {}
    matches = parse_games([normalize.scoring_record(g) for g in games])
    positions = {p.id: _position(p.position_code) for p in players}
    pool = {p.id: p for p in players}
    official_points = {p.id: p.official_points for p in players if p.official_points is not None}
    results = [score_match(m, positions) for m in matches]
    summaries = aggregate_season(results, include_players=positions, official_points=official_points)
    match_issues = {r.match_id: set(r.issues) for r in results}

    totals = TotalsCheck()
    season_stats: dict[int, PlayerSeasonStats] = {}
    statuses: dict[tuple[int, int], AppearanceStatus] = {}
    for pid, s in summaries.items():
        points = official_points.get(pid)
        if points is not None:
            totals.compared += 1
            if s.points == points:
                totals.exact += 1
            else:
                totals.mismatches.append((pid, s.points, points))

        played = [m for m in s.matches if official.get((pid, m.match_id)) is not False]
        counts = official_appearances(pool[pid]) if pid in pool else None
        agree = None if counts is None else counts[0] == len(played)
        doubtful = {
            m.match_id for m in played
            if set(m.issues) & _APPEARANCE_ISSUES or match_issues[m.match_id] & _LINEUP_ISSUES
        }
        for m in s.matches:
            key = (pid, m.match_id)
            if key in official:
                statuses[key] = "official" if official[key] else "rejected"
            elif counts is None:
                statuses[key] = "unverified"
            elif agree or (doubtful and m.match_id not in doubtful):
                statuses[key] = "verified"
            else:
                statuses[key] = "uncertain"
        player_statuses = [statuses[(pid, m.match_id)] for m in played]

        appearances = counts[0] if counts else len(played)
        season_stats[pid] = PlayerSeasonStats(
            appearances=appearances,
            appearances_source="official" if counts else "reconstructed",
            starts=counts[1] if counts else sum(m.started for m in played),
            minutes=counts[2] if counts else sum(m.minutes for m in played),
            reconstructed_appearances=len(played),
            reliable_appearances=sum(st in RELIABLE_APPEARANCE_STATUSES for st in player_statuses),
            uncertain_appearances=sum(st in ("uncertain", "unverified") for st in player_statuses),
            appearances_agree=agree,
            official_points=points,
            average_points=points / counts[0] if counts and counts[0] and points is not None else None,
            reconstructed_points=s.points,
            reconstructed_resolved_points=s.resolved_points,
            uncertain_matches=s.uncertain_matches,
            unresolved_matches=s.unresolved_matches,
            reconstruction_matches_official=None if points is None or s.points is None else s.points == points,
        )
    totals.mismatches.sort()
    return Reconstruction(results=results, season_stats=season_stats, totals=totals, appearance_status=statuses)


def players_needing_official_detail(rec: Reconstruction, players: list[Player]) -> list[int]:
    """Pool players whose reconstruction conflicts with their official season data, most suspect first."""
    pool = {p.id for p in players}
    conflicts = [
        (s.appearances_agree is not False, pid)
        for pid, s in rec.season_stats.items()
        if pid in pool and (s.appearances_agree is False or s.reconstruction_matches_official is False)
    ]
    return [pid for _, pid in sorted(conflicts)]


def official_appearance_map(details: list[PlayerDetail]) -> OfficialAppearances:
    return {
        (d.player.id, m.fixture_id): m.has_played
        for d in details
        for m in d.statistics.matches
        if m.has_played is not None
    }


def official_detail_documents(details: list[PlayerDetail], season_id: int) -> tuple[list[dict], list[dict]]:
    """Official per-match and per-round rows from Sport5's per-player endpoint."""
    matches = [
        {
            "season_id": season_id,
            "player_id": d.player.id,
            "fixture_id": m.fixture_id,
            "round_id": m.round_id,
            "source": OFFICIAL,
            "team_id": m.team_id,
            "has_played": m.has_played,
            "points": m.official_points,
            "stats": {k: v.model_dump() for k, v in (m.official_stats or {}).items()},
        }
        for d in details
        for m in d.statistics.matches
    ]
    rounds = [
        {"season_id": season_id, "player_id": d.player.id, "round_id": r.round_id, "source": OFFICIAL,
         "points": r.official_points,
         "stats": {k: v.model_dump() for k, v in r.official_stats.items()} if r.official_stats is not None else None}
        for d in details
        for r in d.statistics.rounds
    ]
    return matches, rounds


def match_documents(rec: Reconstruction, season_id: int) -> list[dict]:
    return [
        {
            "season_id": season_id,
            "player_id": pm.player_id,
            "fixture_id": pm.match_id,
            "round_id": pm.round_id,
            "source": RECONSTRUCTED,
            "team_id": pm.team_id,
            "position_code": int(pm.position) if pm.position is not None else None,
            "started": pm.started,
            "minutes": pm.minutes,
            "goals_conceded": pm.goals_conceded,
            "components": pm.components,
            "points": pm.points,
            "status": pm.status.value,
            "appearance_status": rec.appearance_status[(pm.player_id, pm.match_id)],
            "issues": [i.value for i in pm.issues],
            "match_issues": [i.value for i in result.issues],
        }
        for result in rec.results
        for pm in result.players
    ]


def round_documents(rec: Reconstruction, season_id: int) -> list[dict]:
    """Per-round sums of reconstructed matches, leaving out matches Sport5 says the player did not play."""
    by_round: dict[tuple[int, int], list[PlayerMatchPoints]] = defaultdict(list)
    for pm in rec.match_points:
        if rec.appearance_status[(pm.player_id, pm.match_id)] != "rejected":
            by_round[(pm.player_id, pm.round_id)].append(pm)
    docs = []
    for (player_id, round_id), matches in sorted(by_round.items()):
        resolved = all(m.points is not None for m in matches)
        appearance = [rec.appearance_status[(player_id, m.match_id)] for m in matches]
        docs.append(
            {
                "season_id": season_id,
                "player_id": player_id,
                "round_id": round_id,
                "source": RECONSTRUCTED,
                "points": sum(m.points for m in matches) if resolved else None,
                "resolved_points": sum(m.points for m in matches if m.points is not None),
                "matches_played": len(matches),
                "minutes": sum(m.minutes for m in matches),
                "fixture_ids": sorted(m.match_id for m in matches),
                "status": max((m.status for m in matches), key=_STATUS_RANK.__getitem__).value,
                "reliable_appearance": all(a in RELIABLE_APPEARANCE_STATUSES for a in appearance),
                "issues": sorted({i.value for m in matches for i in m.issues}),
            }
        )
    return docs
