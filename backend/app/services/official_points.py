"""Official Sport5 fantasy points and statistics per player and matchday (Step 17E.2): pure logic.

Sport5 is the only authority for a player's points: every value here is copied from Sport5, never computed.

Sources, per round R:
- Bulk `Players/GetTeamsAndPlayers` (one request for every player): `lastRoundPlayerStats` is the player's most
  recent round WITH a stats row. roundId == R: R's points and statsData. roundId < R (or none this season):
  Sport5 has no stats row for R (`stats_row: absent`). roundId > R: the bulk feed says nothing about R.
- Detail `Players/GetPlayerData` (one request per player): `roundsStats` and `gameStats` (per match `hasPlayed`).
- Match sheets in `Leagues/Get` (`resultData.GameCompositionModel`, one per finished match): each club's
  starters (`Play`), named bench (`Bench`) and substitutions (`Subs`).

Participation is `played`, `did_not_play` or `no_data`, always from explicit Sport5 evidence:
- statsData OpenLineup/SubstituteIn (Sport5's own client rule), per-match hasPlayed, or the match sheet
  (started / came on / named on the bench and unused);
- `did_not_play` for a player on NO match sheet only when every match of the round is finished and every
  club's sheet is present (the sheets then list everyone who was in a matchday squad). A missing stats row
  alone never means "did not play".
- Sources that disagree give `no_data` with evidence `conflict`. No evidence gives `no_data`.

Completeness: `complete` (participation known and, for a player who played, Sport5's points and statsData
present), `partial` (participation known, points or statistics still missing), `no_data`.

Finality: Sport5 exposes no finality flag. Its rules say final points are published by 16:00 Israel time the
day after the round's last match, and it may still correct them. Policy: a record is `final` only when it is
`complete`, every match of the round is finished, and the record itself was CAPTURED from Sport5 at or after
16:00 on the day after the last match's `gameEnd` (elapsed time alone never upgrades stored data). Anything
else is `provisional`. A later change is a new revision, final or not.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Literal

from app.core.canonical import canonical_sha256
from app.models.fantasy import Fixture
from app.services.deadlines import sport5_zone
from app.services.stat_catalog import Participation, participation_from_stats, statistics_complete

BULK = "Players/GetTeamsAndPlayers"
DETAIL = "Players/GetPlayerData"
FINAL_LOCAL_TIME = time(16, 0)  # Sport5: final points by 16:00 the day after the round's last match

Finality = Literal["provisional", "final"]
Completeness = Literal["complete", "partial", "no_data"]
StatsRow = Literal["present", "absent", "unknown"]
SheetEntry = Literal["started", "substitute_in", "bench_unused"]
_RANK = {"no_data": 0, "partial": 1, "complete": 2}


def checked_quality(doc: dict[str, Any]) -> dict[str, Any]:
    """Older records could mark empty/partial statsData complete. Never upgrade a capture's finality."""
    if doc.get("participation") == "played" and (
        doc.get("points") is None or not statistics_complete(doc.get("native_stats"), doc.get("position"))
    ):
        return {**doc, "completeness": "partial", "finality": "provisional"}
    return doc


@dataclass(frozen=True)
class RoundStatus:
    round_id: int
    complete: bool  # every match of the round is finished
    final_after: datetime | None  # 16:00 Israel time the day after the last match's gameEnd
    fixture_ids: tuple[int, ...]
    unfinished_fixture_ids: tuple[int, ...]
    skip_points_fixture_ids: tuple[int, ...]  # Sport5's skipPointsCalculation flag
    team_ids: frozenset[int]
    sheets: dict[int, SheetEntry] = field(default_factory=dict)  # player id -> match-sheet entry
    sheets_complete: bool = False  # round complete and both clubs' sheets present for every match
    missing_sheet_fixture_ids: tuple[int, ...] = ()

    def finality(self, captured_at: datetime, completeness: Completeness) -> Finality:
        ready = self.complete and self.final_after is not None and captured_at >= self.final_after
        return "final" if ready and completeness == "complete" else "provisional"

    def as_dict(self) -> dict[str, Any]:
        return {"round_id": self.round_id, "complete": self.complete,
                "final_after": self.final_after.isoformat() if self.final_after else None,
                "fixture_ids": list(self.fixture_ids), "unfinished_fixture_ids": list(self.unfinished_fixture_ids),
                "skip_points_fixture_ids": list(self.skip_points_fixture_ids), "sheets_complete": self.sheets_complete,
                "missing_sheet_fixture_ids": list(self.missing_sheet_fixture_ids), "sheet_players": len(self.sheets)}


def match_sheet(composition: dict[str, Any] | None) -> dict[str, dict[int, SheetEntry]] | None:
    """{"Team1": {pid: entry}, "Team2": {...}} from a GameCompositionModel; None when a club's sheet is missing."""
    if not isinstance(composition, dict):
        return None
    came_on = {s.get("PlayerIn") for s in composition.get("Subs") or [] if isinstance(s, dict)}
    out: dict[str, dict[int, SheetEntry]] = {}
    for key in ("Team1", "Team2"):
        team = composition.get(key)
        if not isinstance(team, dict) or not team.get("Play"):
            return None
        sheet: dict[int, SheetEntry] = {pid: "started" for pid in team["Play"]}
        for pid in team.get("Bench") or []:
            sheet[pid] = "substitute_in" if pid in came_on else "bench_unused"
        out[key] = sheet
    return out


def round_status(round_id: int, fixtures: list[Fixture],
                 compositions: dict[int, dict[str, Any] | None] | None = None) -> RoundStatus:
    """Fixtures must carry aware datetimes; compositions: fixture id -> GameCompositionModel (finished matches).
    A finished match without an end time leaves final_after unknown."""
    mine = [f for f in fixtures if f.round_id == round_id]
    unfinished = tuple(sorted(f.id for f in mine if not f.is_finished))
    complete = bool(mine) and not unfinished
    final_after = None
    if complete and all(f.ended_at is not None for f in mine):
        last = max(f.ended_at for f in mine).astimezone(sport5_zone())  # type: ignore[type-var,union-attr]
        final_after = datetime.combine(last.date() + timedelta(days=1), FINAL_LOCAL_TIME, tzinfo=sport5_zone())
    sheets: dict[int, SheetEntry] = {}
    missing = []
    for f in mine:
        if not f.is_finished:
            continue
        sheet = match_sheet((compositions or {}).get(f.id))
        if sheet is None:
            missing.append(f.id)
            continue
        for entries in sheet.values():
            sheets.update(entries)
    return RoundStatus(round_id, complete, final_after, tuple(sorted(f.id for f in mine)), unfinished,
                       tuple(sorted(f.id for f in mine if f.skip_points_calculation)),
                       frozenset({f.team_a_id for f in mine} | {f.team_b_id for f in mine}),
                       sheets, complete and not missing, tuple(sorted(missing)))


def from_sheet(status: RoundStatus, player_id: int) -> tuple[Participation | None, str]:
    entry = status.sheets.get(player_id)
    if entry in ("started", "substitute_in"):
        return "played", f"match_sheet_{entry}"
    if entry == "bench_unused":
        return "did_not_play", "match_sheet_bench_unused"
    if status.sheets_complete:
        return "did_not_play", "not_in_any_match_squad"  # every club's full matchday squad is listed
    return None, ""


def combine(signals: list[tuple[Participation | None, str]]) -> tuple[Participation, str, list[str]]:
    """Agreeing explicit signals give participation; a disagreement or no signal gives no_data."""
    known = [(p, e) for p, e in signals if p is not None and p != "no_data"]
    if not known:
        return "no_data", "no_evidence", []
    values = {p for p, _ in known}
    if len(values) > 1:
        return "no_data", "conflict", [" vs ".join(f"{e}={p}" for p, e in known)]
    return known[0][0], "+".join(e for _, e in known), []


@dataclass
class OfficialRecord:
    season_id: int
    round_id: int
    player_id: int
    team_id: int | None
    position: str | None
    points: int | None
    participation: Participation
    evidence: str
    stats_row: StatsRow
    native_stats: dict[str, Any] | None  # Sport5's statsData for the round, as sent
    games: list[dict[str, Any]] | None  # per match, from the detail endpoint
    source: str
    captured_at: datetime
    round_complete: bool = False
    finality: Finality = "provisional"
    conflicts: list[str] = field(default_factory=list)

    @property
    def completeness(self) -> Completeness:
        if self.participation == "no_data":
            return "no_data"
        if self.participation == "played" and (self.points is None or not statistics_complete(self.native_stats, self.position)):
            return "partial"
        return "complete"

    def content(self) -> dict[str, Any]:
        """What Sport5 said: the part whose change is a correction (a new revision)."""
        return {"points": self.points, "participation": self.participation, "evidence": self.evidence,
                "stats_row": self.stats_row, "native_stats": self.native_stats, "games": self.games}

    def content_hash(self) -> str:
        return canonical_sha256(self.content())

    def document(self) -> dict[str, Any]:
        return {"season_id": self.season_id, "round_id": self.round_id, "player_id": self.player_id,
                "team_id": self.team_id, "position": self.position, **self.content(),
                "completeness": self.completeness, "source": self.source, "captured_at": self.captured_at,
                "round_complete": self.round_complete, "finality": self.finality, "conflicts": self.conflicts,
                "content_hash": self.content_hash()}


def _native(raw_stats: Any) -> dict[str, Any] | None:
    """Lossless dict of a parsed statsData (pydantic components keep unknown fields as extras)."""
    if raw_stats is None:
        return None
    return {name: (c.model_dump(by_alias=True) if hasattr(c, "model_dump") else c) for name, c in raw_stats.items()}


def from_bulk(season_id: int, status: RoundStatus, raw_player: Any, position: str | None, captured_at: datetime) -> OfficialRecord:
    rid = status.round_id
    last = raw_player.last_round_player_stats
    has_row = last is not None and last.round_id == rid
    stats_row: StatsRow = "present" if has_row else ("absent" if last is None or last.round_id < rid else "unknown")
    native = _native(last.stats_data) if has_row else None
    signals: list[tuple[Participation | None, str]] = [from_sheet(status, raw_player.id)]
    if has_row:
        signals.insert(0, (participation_from_stats(native), "round_stats"))
    participation, evidence, conflicts = combine(signals)
    return OfficialRecord(season_id, rid, raw_player.id, raw_player.team_id, position, last.points if has_row else None,
                          participation, evidence, stats_row, native, None, BULK, captured_at, conflicts=conflicts)


def from_detail(season_id: int, status: RoundStatus, detail: Any, position: str | None, captured_at: datetime) -> OfficialRecord:
    rid = status.round_id
    player = detail.player
    row = next((r for r in detail.rounds_stats or [] if r.round_id == rid), None)
    games = [g for g in detail.game_stats or []
             if (g.game is not None and g.game.round_id == rid)
             or (g.game is None and g.game_id in status.fixture_ids)]
    native = _native(row.stats_data) if row is not None else None
    game_rows = sorted(({"fixture_id": g.game_id, "team_id": g.player_team_id, "has_played": g.has_played,
                         "points": g.points, "native_stats": _native(g.stats_data)} for g in games),
                       key=lambda g: g["fixture_id"]) or None
    flags = [g["has_played"] for g in game_rows or []]
    from_flags: Participation | None = ("played" if any(f is True for f in flags) else
                                        "did_not_play" if flags and all(f is False for f in flags) else None)
    signals: list[tuple[Participation | None, str]] = [
        (participation_from_stats(native) if native is not None else None, "round_stats"),
        (from_flags, "has_played"), from_sheet(status, player.id)]
    participation, evidence, conflicts = combine(signals)
    points = row.points if row is not None else (sum(g["points"] for g in game_rows)
                                                 if game_rows and all(isinstance(g["points"], int) for g in game_rows) else None)
    stats_row: StatsRow = "present" if row is not None or game_rows else "absent"
    return OfficialRecord(season_id, rid, player.id, player.team_id, position, points, participation, evidence, stats_row,
                          native, game_rows, DETAIL, captured_at, conflicts=conflicts)


def finalize(record: OfficialRecord, status: RoundStatus) -> OfficialRecord:
    record.round_complete = status.complete
    record.finality = status.finality(record.captured_at, record.completeness)
    return record


Change = Literal["new", "corrected", "unchanged", "status_only", "kept_stronger"]


def compare(stored: dict[str, Any] | None, record: OfficialRecord) -> Change:
    """How a fresh record relates to the stored one. A record that says less (lower completeness) never
    replaces what is stored."""
    if stored is None:
        return "new"
    if _RANK[record.completeness] < _RANK.get(checked_quality(stored).get("completeness", "no_data"), 0):
        return "kept_stronger"
    if stored.get("content_hash") != record.content_hash():
        return "corrected"
    if (stored.get("finality"), stored.get("round_complete"), stored.get("completeness")) != (
        record.finality, record.round_complete, record.completeness
    ):
        return "status_only"
    return "unchanged"
