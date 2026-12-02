"""Server-side squad validation, independent of anything the client claims.

Mirrors frontend/src/lib/squad.ts (validateSquad) and lineup.ts; shared cases in
shared/squad-validation-cases.json run against both implementations to catch drift.

Only player ids and their places in the squad come from the client. Positions, clubs, prices and pool
membership always come from the stored player records; the client's line placement is a claim checked
against them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.models.fantasy import Player, PositionName, SeasonRules

POSITIONS: tuple[PositionName, ...] = ("GK", "DEF", "MID", "FWD")
POSITION_LABEL = {"GK": "שוער", "DEF": "הגנה", "MID": "קישור", "FWD": "התקפה"}

# Approved product rules, used when the season data does not provide a value (never looser than these).
DEFAULT_STARTERS = 11
DEFAULT_LINES = {"GK": (1, 1), "DEF": (3, 5), "MID": (3, 5), "FWD": (1, 3)}
APPROVED_BUDGET = 120_000_000
APPROVED_MAX_PER_CLUB = 2  # league phase


class SquadLines(BaseModel):
    model_config = ConfigDict(extra="forbid")
    GK: list[StrictInt] = Field(max_length=11)
    DEF: list[StrictInt] = Field(max_length=11)
    MID: list[StrictInt] = Field(max_length=11)
    FWD: list[StrictInt] = Field(max_length=11)


class SquadBench(BaseModel):
    model_config = ConfigDict(extra="forbid")
    GK: StrictInt | None
    DEF: StrictInt | None
    MID: StrictInt | None
    FWD: StrictInt | None


class SquadIn(BaseModel):
    """The canonical squad: player ids per starting line, one substitute per position, captain and vice."""

    model_config = ConfigDict(extra="forbid")
    starters: SquadLines
    bench: SquadBench
    captain_id: StrictInt | None
    vice_captain_id: StrictInt | None

    def player_ids(self) -> list[int]:
        ids = [pid for p in POSITIONS for pid in getattr(self.starters, p)]
        return ids + [pid for p in POSITIONS if (pid := getattr(self.bench, p)) is not None]

    def starter_ids(self) -> list[int]:
        return [pid for p in POSITIONS for pid in getattr(self.starters, p)]

    def canonical(self) -> dict[str, Any]:
        return {
            "starters": {p: list(getattr(self.starters, p)) for p in POSITIONS},
            "bench": {p: getattr(self.bench, p) for p in POSITIONS},
            "captain_id": self.captain_id,
            "vice_captain_id": self.vice_captain_id,
        }

    def formation(self) -> str | None:
        counts = [len(getattr(self.starters, p)) for p in POSITIONS]
        return "-".join(str(n) for n in counts[1:]) if sum(counts) == DEFAULT_STARTERS else None


@dataclass(frozen=True)
class SquadRules:
    starters: int
    lines: dict[str, tuple[int, int]]
    budget: int
    max_per_club: int

    @staticmethod
    def from_season(rules: SeasonRules | None) -> SquadRules:
        lines = dict(DEFAULT_LINES)
        if rules is not None:
            for r in rules.positions:
                if r.position and r.min_starters is not None and r.max_starters is not None:
                    lines[r.position] = (r.min_starters, r.max_starters)
        starters = rules.starters if rules is not None and rules.starters else DEFAULT_STARTERS
        budget = int(rules.starting_budget) if rules is not None and rules.starting_budget else APPROVED_BUDGET
        per_club = rules.max_players_per_team if rules is not None and rules.max_players_per_team else APPROVED_MAX_PER_CLUB
        return SquadRules(starters, lines, budget, per_club)


@dataclass(frozen=True)
class SquadIssue:
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def _millions(amount: float) -> str:
    return f"{amount / 1e6:.1f}"


def validate_squad(squad: SquadIn, players: dict[int, Player], rules: SquadRules) -> list[SquadIssue]:
    """Every rule a squad must meet to be saved. `players`: the season's current player pool by id."""
    issues: list[SquadIssue] = []
    add = lambda code, message: issues.append(SquadIssue(code, message))  # noqa: E731
    ids = squad.player_ids()
    if len(set(ids)) != len(ids):
        add("duplicate_player", "שחקן מופיע בקבוצה יותר מפעם אחת.")

    known = {pid: players[pid] for pid in set(ids) if pid in players}
    if len(known) != len(set(ids)):  # not in the season's current player pool
        add("unknown_player", "שחקן בקבוצה אינו זמין במאגר השחקנים של העונה.")
    if any(p.position is None or p.price is None for p in known.values()):
        add("player_missing_data", "לשחקן בקבוצה חסרים נתוני עמדה או מחיר.")

    for p in POSITIONS:
        if any(pid in known and known[pid].position not in (None, p) for pid in getattr(squad.starters, p)):
            add("wrong_position", f"שחקן מוצב בשורת ה{POSITION_LABEL[p]} אך אינו משחק בעמדה זו.")

    starters = len(squad.starter_ids())
    missing = rules.starters - starters
    if missing > 0:
        add("starters_missing", f"חסרים {missing} שחקנים בהרכב הפותח.")
    elif missing < 0:
        add("too_many_starters", f"יותר מ־{rules.starters} שחקנים בהרכב הפותח.")
    for p in POSITIONS:
        n = len(getattr(squad.starters, p))
        low, high = rules.lines[p]
        if n > high:
            add("line_limit", f"יותר מדי שחקנים בעמדת {POSITION_LABEL[p]} ({n}, מקסימום {high}).")
        elif missing <= 0 and n < low:
            add("line_limit", f"חסר {POSITION_LABEL[p]} בהרכב הפותח (מינימום {low}).")

    empty = [p for p in POSITIONS if getattr(squad.bench, p) is None]
    if empty:
        add("bench_incomplete", f"חסרים מחליפים בספסל: {', '.join(POSITION_LABEL[p] for p in empty)}.")
    for p in POSITIONS:
        pid = getattr(squad.bench, p)
        if pid is not None and pid in known and known[pid].position != p:
            add("wrong_position", f"במקום ה{POSITION_LABEL[p]} בספסל יושב שחקן מעמדה אחרת.")

    starter_ids = set(squad.starter_ids())
    if squad.captain_id is None or squad.captain_id not in starter_ids:
        add("captain_invalid", "יש לבחור קפטן מההרכב הפותח.")
    if squad.vice_captain_id is None or squad.vice_captain_id not in starter_ids:
        add("vice_captain_invalid", "יש לבחור סגן קפטן מההרכב הפותח.")
    if squad.captain_id is not None and squad.captain_id == squad.vice_captain_id:
        add("captain_same_as_vice", "הקפטן וסגן הקפטן חייבים להיות שחקנים שונים.")

    cost = sum(int(round(known[pid].price)) for pid in ids if pid in known and known[pid].price is not None)
    if cost > rules.budget:
        add("over_budget", f"חריגה מהתקציב ב־{_millions(cost - rules.budget)} מ׳.")

    per_club: dict[int, int] = {}
    for pid in ids:
        if pid in known:
            per_club[known[pid].team_id] = per_club.get(known[pid].team_id, 0) + 1
    if any(n > rules.max_per_club for n in per_club.values()):
        add("club_limit", f"יותר מ־{rules.max_per_club} שחקנים מאותה קבוצה.")
    return issues


def squad_cost(squad: SquadIn, players: dict[int, Player]) -> int:
    return sum(int(round(players[pid].price)) for pid in squad.player_ids() if pid in players and players[pid].price is not None)
