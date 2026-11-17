"""Reconstructed fantasy statistics for a previous Sport5 season (manual, `python -m app.cli sync-history`).

Past seasons expose only `Leagues/Get` (fixtures, results, lineups, events); Sport5's official points,
prices, availability and positions for them are not available. So:

- Every completed match is scored twice with the unchanged engine: strictly without positions (a
  player's points are kept as reconstructed only when they do not depend on position), and
  provisionally with the player's current-season position, which is stored separately and labelled
  as an assumption because positions can change between seasons.
- Players are identified by Sport5 id against the current-season pool; players not in it keep their
  id and historical team only (no name or position is invented).
- Nothing official, no prices and no snapshots are written for the past season, and current-season
  records are never touched: every write and sweep is scoped to the past season's id.
- `components` hold only position-independent values (None where the position decides the value);
  values computed with the assumed position go to `provisional_components` / `provisional_points`.
- Sport5 publishes no scoring rules for past seasons, so every reconstructed row names the rule set
  it was scored with (SCORING_RULES) and marks it as not verified for that season.
- Each completed match's raw Sport5 result (lineups, substitutions, every event including shootout
  kicks, totals) is kept verbatim in `fixture_results`, upserted only (never swept).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from app.ingestion import normalize
from app.models.fantasy import Fixture, Player, PlayerSeasonStats, Season, Team
from app.repositories.fantasy import RECONSTRUCTED, FantasyRepository, WriteCounts, season_document, to_document
from app.scoring import DataIssue, EventType, Match, MatchResult, PlayerMatchPoints, Position, ResultStatus, parse_games, score_match
from app.services.fantasy_data import FantasyDataService

POSITION_ASSUMED_ISSUE = "position_assumed_from_current_season"
# Rule set app.scoring implements (Sport5 rules page as of 2026-10-19, validated on season 12 only).
SCORING_RULES = "sport5_ucl_2026-10-19"
RAW_RESULTS_COLLECTION = "fixture_results"
_RAW_KEY = ("season_id", "fixture_id")
_APPEARANCE_ISSUES = frozenset({DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP, DataIssue.STARTER_ALSO_SUBBED_IN, DataIssue.TEAM_UNKNOWN})
_LINEUP_ISSUES = frozenset({DataIssue.INCOMPLETE_LINEUP, DataIssue.MISSING_LINEUP})
_STATUS_RANK = {"ok": 0, "uncertain": 1, "unresolved": 2}
_ROUND_KEY = ("season_id", "player_id", "round_id", "source")
_MATCH_KEY = ("season_id", "player_id", "fixture_id", "source")


class HistorySyncError(Exception):
    """The requested season cannot be synchronized as history; nothing was written."""


@dataclass
class HistoricalMatchPoints:
    strict: PlayerMatchPoints  # scored without any position
    provisional: PlayerMatchPoints  # scored with the current-season position, if known
    match_issues: tuple[DataIssue, ...]
    position_code_assumed: int | None

    @property
    def basis(self) -> str | None:
        if self.strict.points is not None:
            return "position_independent"
        if self.provisional.points is not None:
            return "assumed_current_position"
        return None

    @property
    def provisional_status(self) -> str:
        """Engine status of the result provisional_points uses (strict when resolved, else assumed)."""
        if self.strict.points is not None:
            return self.strict.status.value
        if self.provisional.points is not None:
            return self.provisional.status.value
        return ResultStatus.UNRESOLVED.value

    @property
    def appearance_status(self) -> str:
        doubtful = set(self.strict.issues) & _APPEARANCE_ISSUES or set(self.match_issues) & _LINEUP_ISSUES
        return "uncertain" if doubtful else "unverified"  # no official appearance data for past seasons

    def issues(self) -> list[str]:
        issues = [i.value for i in self.provisional.issues]
        if self.basis == "assumed_current_position":
            issues.append(POSITION_ASSUMED_ISSUE)
        return issues


@dataclass
class HistoricalReconstruction:
    matches: list[Match]
    points: list[HistoricalMatchPoints]
    season_stats: dict[int, PlayerSeasonStats]
    pool_ids: set[int]
    score_mismatches: list[int]  # fixtures whose goal events do not add up to the published score

    def round_ids(self) -> list[int]:
        return sorted({m.round_id for m in self.matches})

    def fixture_ids(self) -> list[int]:
        return sorted(m.match_id for m in self.matches)


def _position(code: int | None) -> Position | None:
    try:
        return Position(code)
    except ValueError:
        return None


def _score_consistent(match: Match) -> bool:
    """Goal events (own goals count for the opponent) must add up to the published score."""
    if match.team_a_goals is None or match.team_b_goals is None:
        return True
    goals = Counter()
    for e in match.events:
        if e.event_type == EventType.GOAL:
            scorer_side = e.team_id
            if e.is_own_goal:
                scorer_side = match.team_b.team_id if e.team_id == match.team_a.team_id else match.team_a.team_id
            goals[scorer_side] += 1
    return (goals[match.team_a.team_id], goals[match.team_b.team_id]) == (match.team_a_goals, match.team_b_goals)


def reconstruct_history(games, current_players: list[Player]) -> HistoricalReconstruction:
    matches = parse_games([normalize.scoring_record(g) for g in games])
    assumed = {p.id: _position(p.position_code) for p in current_players}
    pool_ids = set(assumed)
    points: list[HistoricalMatchPoints] = []
    for match in matches:
        strict: MatchResult = score_match(match, {})
        provisional = {pm.player_id: pm for pm in score_match(match, assumed).players}
        for pm in strict.players:
            position = assumed.get(pm.player_id)
            points.append(HistoricalMatchPoints(
                strict=pm,
                provisional=provisional[pm.player_id],
                match_issues=strict.issues,
                position_code_assumed=int(position) if position is not None else None,
            ))

    by_player: dict[int, list[HistoricalMatchPoints]] = defaultdict(list)
    for hp in points:
        by_player[hp.strict.player_id].append(hp)
    stats = {pid: _season_stats(pid, rows, pid in pool_ids) for pid, rows in by_player.items()}
    return HistoricalReconstruction(
        matches=matches,
        points=points,
        season_stats=stats,
        pool_ids=pool_ids,
        score_mismatches=sorted(m.match_id for m in matches if not _score_consistent(m)),
    )


def _season_stats(player_id: int, rows: list[HistoricalMatchPoints], in_pool: bool) -> PlayerSeasonStats:
    appearances = len(rows)
    strict = [r.strict for r in rows]
    strict_total = sum(p.points for p in strict) if all(p.points is not None for p in strict) else None
    provisional = [r.strict.points if r.strict.points is not None else r.provisional.points for r in rows]
    provisional_total = sum(provisional) if all(p is not None for p in provisional) else None
    all_ok = all(p.status is ResultStatus.OK for p in strict)
    provisional_uncertain = sum(r.provisional_status == ResultStatus.UNCERTAIN.value for r in rows)
    strict_average = strict_total / appearances if strict_total is not None and all_ok else None
    if strict_average is not None:
        reliability = "strict"
    elif provisional_total is None:
        reliability = "unavailable"
    elif provisional_uncertain:
        reliability = "uncertain"
    else:
        reliability = "provisional"
    return PlayerSeasonStats(
        appearances=appearances,
        appearances_source="reconstructed",
        starts=sum(p.started for p in strict),
        minutes=sum(p.minutes for p in strict),
        reconstructed_appearances=appearances,
        reliable_appearances=0,  # never officially verified for past seasons
        uncertain_appearances=sum(r.appearance_status == "uncertain" for r in rows),
        appearances_agree=None,
        official_points=None,
        average_points=None,  # reserved for official points per official appearance
        reconstructed_points=strict_total,
        reconstructed_resolved_points=sum(p.points for p in strict if p.points is not None),
        uncertain_matches=sum(p.status is ResultStatus.UNCERTAIN for p in strict),
        unresolved_matches=sum(p.status is ResultStatus.UNRESOLVED for p in strict),
        reconstruction_matches_official=None,
        provisional_points=provisional_total,
        reconstructed_average_points=strict_average,
        provisional_average_points=provisional_total / appearances if provisional_total is not None else None,
        position_assumed_matches=sum(r.basis == "assumed_current_position" for r in rows),
        provisional_uncertain_matches=provisional_uncertain,
        average_reliability=reliability,
        position_code_assumed=rows[0].position_code_assumed,
        in_current_pool=in_pool,
        team_ids=sorted({p.team_id for p in strict if p.team_id is not None}),
    )


def match_documents(rec: HistoricalReconstruction, season_id: int) -> list[dict]:
    docs = []
    for hp in rec.points:
        pm = hp.strict
        provisional_points = pm.points if pm.points is not None else hp.provisional.points
        docs.append({
            "season_id": season_id,
            "player_id": pm.player_id,
            "fixture_id": pm.match_id,
            "round_id": pm.round_id,
            "source": RECONSTRUCTED,
            "team_id": pm.team_id,
            "position_code": None,  # the player's position in this season is not known
            "position_code_assumed": hp.position_code_assumed,
            "started": pm.started,
            "minutes": pm.minutes,
            "goals_conceded": pm.goals_conceded,
            "components": pm.components,  # None where the value depends on the unknown position
            "provisional_components": pm.components if pm.points is not None else hp.provisional.components,
            "points": pm.points,
            "provisional_points": provisional_points,
            "scoring_rules": SCORING_RULES,
            "scoring_rules_verified": False,
            "points_basis": hp.basis,
            "provisional_status": hp.provisional_status,
            "status": pm.status.value,
            "appearance_status": hp.appearance_status,
            "issues": hp.issues(),
            "match_issues": [i.value for i in hp.match_issues],
        })
    return docs


def round_documents(rec: HistoricalReconstruction, season_id: int) -> list[dict]:
    by_round: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for doc in match_documents(rec, season_id):
        by_round[(doc["player_id"], doc["round_id"])].append(doc)
    docs = []
    for (player_id, round_id), rows in sorted(by_round.items()):
        strict = [r["points"] for r in rows]
        provisional = [r["provisional_points"] for r in rows]
        docs.append({
            "season_id": season_id,
            "player_id": player_id,
            "round_id": round_id,
            "source": RECONSTRUCTED,
            "points": sum(strict) if None not in strict else None,
            "provisional_points": sum(provisional) if None not in provisional else None,
            "resolved_points": sum(p for p in strict if p is not None),
            "matches_played": len(rows),
            "minutes": sum(r["minutes"] for r in rows),
            "fixture_ids": sorted(r["fixture_id"] for r in rows),
            "status": max((r["status"] for r in rows), key=_STATUS_RANK.__getitem__),
            "points_basis": sorted({r["points_basis"] or "unresolved" for r in rows}),
            "reliable_appearance": False,
            "issues": sorted({i for r in rows for i in r["issues"]}),
            "scoring_rules": SCORING_RULES,
            "scoring_rules_verified": False,
        })
    return docs


def raw_result_documents(games, season_id: int) -> list[dict]:
    """Each completed match's Sport5 `resultData`, verbatim (Sport5 field names), with its fixture keys."""
    docs = []
    for g in games:
        extra = g.model_extra or {}
        docs.append({
            "season_id": season_id,
            "fixture_id": g.id,
            "round_id": g.round_id,
            "team_a_id": g.team_a_id,
            "team_b_id": g.team_b_id,
            "team_a_name": extra.get("teamAName"),
            "team_b_name": extra.get("teamBName"),
            "kickoff": g.game_start,
            "source": "sport5_leagues_get",
            "result_data": g.result_data.model_dump(by_alias=True),
        })
    return docs


@dataclass
class HistoricalSeasonData:
    season: Season
    teams: list[Team]
    fixtures: list[Fixture]
    reconstruction: HistoricalReconstruction
    current_season_id: int
    completed_games: list = field(default_factory=list)  # raw Sport5 games behind the reconstruction


@dataclass
class HistorySummary:
    season_id: int
    lines: list[str]
    written: dict[str, WriteCounts] = field(default_factory=dict)
    removed: dict[str, int] = field(default_factory=dict)
    dry_run: bool = False

    def format(self) -> str:
        out = [f"Historical season {self.season_id}" + (" (dry run, nothing written)" if self.dry_run else "")]
        out += self.lines
        for name, counts in self.written.items():
            stale = f", {self.removed[name]} stale removed" if name in self.removed else ""
            out.append(f"  wrote {name:<20} {counts.inserted} new, {counts.updated} updated{stale}")
        return "\n".join(out)


def fetch_historical_season(history: FantasyDataService, current: FantasyDataService) -> HistoricalSeasonData:
    """`history` is configured with the past season id; `current` follows the league's current season."""
    current_season_id = current.current_season_id()
    if history.current_season_id() == current_season_id:
        raise HistorySyncError(f"season {current_season_id} is the current season; use `python -m app.cli sync`")
    season = history.season()
    current_players = current.players()
    games = history.completed_games()
    return HistoricalSeasonData(
        season=season,
        teams=history.league_teams(),
        fixtures=history.fixtures(),
        reconstruction=reconstruct_history(games, current_players),
        current_season_id=current_season_id,
        completed_games=games,
    )


def validate_history(data: HistoricalSeasonData) -> None:
    problems = []
    if data.season.id == data.current_season_id or data.season.is_current:
        problems.append(f"season {data.season.id} is flagged as current")
    if not data.reconstruction.matches:
        problems.append("no completed matches")
    if not data.teams:
        problems.append("no teams")
    round_ids = {r.id for r in data.season.rounds}
    if unknown := sorted(set(data.reconstruction.round_ids()) - round_ids):
        problems.append(f"matches reference unknown rounds {unknown[:5]}")
    team_ids = {t.id for t in data.teams}
    if unknown := sorted({t for f in data.fixtures for t in (f.team_a_id, f.team_b_id)} - team_ids):
        problems.append(f"fixtures reference unknown teams {unknown[:5]}")
    if problems:
        raise HistorySyncError("; ".join(problems))


def _summary_lines(data: HistoricalSeasonData) -> list[str]:
    rec = data.reconstruction
    stats = rec.season_stats
    matched = [pid for pid in stats if pid in rec.pool_ids]
    unmatched = sorted(pid for pid in stats if pid not in rec.pool_ids)
    no_position = sorted(pid for pid in matched if stats[pid].position_code_assumed is None)
    statuses = Counter(hp.strict.status.value for hp in rec.points)
    basis = Counter(hp.basis or "unresolved" for hp in rec.points)
    index = {r.id: r.index for r in data.season.rounds}
    return [
        f"  season name           {data.season.name} (current season is {data.current_season_id})",
        f"  completed matches     {len(rec.matches)} in {len(rec.round_ids())} rounds "
        f"(rounds {min(index.get(r) or 0 for r in rec.round_ids())}-{max(index.get(r) or 0 for r in rec.round_ids())})",
        f"  score check           {len(rec.matches) - len(rec.score_mismatches)}/{len(rec.matches)} matches' goal events add up to the result"
        + (f"; mismatches {rec.score_mismatches[:10]}" if rec.score_mismatches else ""),
        f"  participants          {len(stats)}: in current pool {len(matched)}, not in current pool {len(unmatched)}",
        f"  missing positions     {len(unmatched)} not in current pool (no position known); {len(no_position)} in pool with unknown position code"
        + (f" {no_position[:10]}" if no_position else ""),
        f"  match rows            {len(rec.points)}; strict status {dict(sorted(statuses.items()))}",
        f"  points basis          {dict(sorted(basis.items()))}",
        f"  appearances           {sum(s.appearances for s in stats.values())} total; uncertain {sum(s.uncertain_appearances for s in stats.values())}",
        f"  season totals         reconstructed (position-independent) {sum(s.reconstructed_points is not None for s in stats.values())} players; "
        f"provisional {sum(s.provisional_points is not None for s in stats.values())} players",
        f"  averages              reconstructed {sum(s.reconstructed_average_points is not None for s in stats.values())} players; "
        f"provisional {sum(s.provisional_average_points is not None for s in stats.values())} players (includes the reconstructed ones)",
        f"  average reliability   all {dict(sorted(Counter(s.average_reliability for s in stats.values()).items()))}; "
        f"current pool {dict(sorted(Counter(s.average_reliability for p, s in stats.items() if p in rec.pool_ids).items()))}",
        f"  raw results           {len(data.completed_games)} completed matches kept verbatim in {RAW_RESULTS_COLLECTION}",
        "  note                  reconstructed, not verified against official Sport5 historical totals; "
        f"scored with {SCORING_RULES} rules, not verified for this season",
    ]


async def write_history(repo: FantasyRepository, data: HistoricalSeasonData, synced_at: datetime) -> HistorySummary:
    season_id = data.season.id
    rec = data.reconstruction
    summary = HistorySummary(season_id=season_id, lines=_summary_lines(data))
    written, removed = summary.written, summary.removed

    await repo.ensure_indexes()
    written["rounds"] = await repo.upsert("rounds", [to_document(r, season_id=season_id) for r in data.season.rounds], ("season_id", "id"), synced_at)
    written["teams"] = await repo.upsert("teams", [to_document(t, season_id=season_id) for t in data.teams], ("season_id", "id"), synced_at)
    written["fixtures"] = await repo.upsert("fixtures", [to_document(f, season_id=season_id) for f in data.fixtures], ("season_id", "id"), synced_at)
    written[RAW_RESULTS_COLLECTION] = await repo.upsert(
        RAW_RESULTS_COLLECTION, raw_result_documents(data.completed_games, season_id), _RAW_KEY, synced_at
    )
    written["player_match_stats"] = await repo.upsert("player_match_stats", match_documents(rec, season_id), _MATCH_KEY, synced_at)
    removed["player_match_stats"] = await repo.delete_stale(
        "player_match_stats", {"season_id": season_id, "source": RECONSTRUCTED, "fixture_id": {"$in": rec.fixture_ids()}}, synced_at
    )
    written["player_round_stats"] = await repo.upsert("player_round_stats", round_documents(rec, season_id), _ROUND_KEY, synced_at)
    removed["player_round_stats"] = await repo.delete_stale(
        "player_round_stats", {"season_id": season_id, "source": RECONSTRUCTED, "round_id": {"$in": rec.round_ids()}}, synced_at
    )
    written["player_season_stats"] = await repo.upsert(
        "player_season_stats",
        [to_document(s, season_id=season_id, player_id=pid) for pid, s in rec.season_stats.items()],
        ("season_id", "player_id"),
        synced_at,
    )
    removed["player_season_stats"] = await repo.delete_stale("player_season_stats", {"season_id": season_id}, synced_at)
    # Written last: marks the historical sync as complete. Sport5 flags it as not current, so the API
    # keeps serving the current season.
    written["seasons"] = await repo.upsert("seasons", [season_document(data.season)], ("id",), synced_at)
    return summary


async def sync_history(
    history: FantasyDataService, current: FantasyDataService, repo: FantasyRepository | None, synced_at: datetime
) -> HistorySummary:
    data = fetch_historical_season(history, current)
    validate_history(data)
    if repo is None:
        return HistorySummary(season_id=data.season.id, lines=_summary_lines(data), dry_run=True)
    return await write_history(repo, data, synced_at)
