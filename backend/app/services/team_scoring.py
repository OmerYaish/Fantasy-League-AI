"""A user's matchday score from Sport5's official player points (Step 17E.2). Pure: no I/O, no clock.

Player points are Sport5's own (official_round_points); this module only applies the team rules from
Sport5's rules page (fantasyleague.sport5.co.il, "חוקי המשחק", read 2026-12-03):
- The eleven starters score their official points.
- A starter who did not play is replaced by the bench player of the SAME position (one per position), if
  that bench player played. With one bench player per position only the first non-playing starter of that
  position (in saved line order) is replaced; others score nothing. Unused bench players score nothing.
- The captain's points are doubled, negative points included. If the captain did not play at all, the
  vice-captain's points are doubled instead (automatically, once). A bench substitute never inherits it.
- Chips (triple captain, double captains, bench score, extra transfers) do not exist in this game.

Participation is Sport5's explicit data. A player who played and scored 0 counts 0; a player who did not
play is substituted. Missing points or unknown participation for anyone the result depends on makes the
result `incomplete` with no total: nothing is guessed or turned into zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

RULES_VERSION = "sport5-ucl-2026-12-03"
POSITIONS = ("GK", "DEF", "MID", "FWD")
Status = Literal["final", "provisional", "incomplete"]


@dataclass(frozen=True)
class PlayerInput:
    """One player's official round data, as stored in official_round_points."""
    points: int | None
    participation: str  # played | did_not_play | no_data
    evidence: str
    finality: str  # provisional | final

    @property
    def played(self) -> bool | None:
        """True / False from Sport5's explicit evidence (stats, hasPlayed, match sheets); None for no_data."""
        return {"played": True, "did_not_play": False}.get(self.participation)

    @staticmethod
    def of(doc: dict[str, Any]) -> "PlayerInput":
        return PlayerInput(doc.get("points"), doc.get("participation", "no_data"), doc.get("evidence", ""),
                           doc.get("finality", "provisional"))


@dataclass
class PlayerLine:
    player_id: int
    position: str
    role: Literal["starter", "bench"]
    is_captain: bool
    is_vice_captain: bool
    participation: str | None  # None: no official record captured
    official_points: int | None
    counted: bool  # contributes to the total
    multiplier: int  # 2 for the effective captain, else 1 (0 when not counted)
    contribution: int | None  # official_points * multiplier when counted
    replaced_by: int | None = None  # bench player who came in for this starter
    replaces: int | None = None  # starter this bench player replaced

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class TeamScore:
    status: Status
    total: int | None
    lines: list[PlayerLine]
    substitutions: list[dict[str, Any]]
    captain_id: int | None
    vice_captain_id: int | None
    effective_captain_id: int | None
    captain_bonus: int | None  # the extra points from the multiplier (the doubled player's points once more)
    vice_captain_activated: bool
    missing: list[dict[str, Any]] = field(default_factory=list)  # why the result is incomplete
    rules_version: str = RULES_VERSION

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "total": self.total, "players": [line.as_dict() for line in self.lines],
                "substitutions": self.substitutions, "captain_id": self.captain_id, "vice_captain_id": self.vice_captain_id,
                "effective_captain_id": self.effective_captain_id, "captain_bonus": self.captain_bonus,
                "vice_captain_activated": self.vice_captain_activated, "missing": self.missing,
                "rules_version": self.rules_version}


def score(squad: dict[str, Any], inputs: dict[int, PlayerInput]) -> TeamScore:
    """squad: {"starters": {pos: [ids]}, "bench": {pos: id|None}, "captain_id", "vice_captain_id"}."""
    starters = [(pos, pid) for pos in POSITIONS for pid in (squad.get("starters") or {}).get(pos, [])]
    bench = {pos: pid for pos, pid in (squad.get("bench") or {}).items() if pid is not None}
    captain, vice = squad.get("captain_id"), squad.get("vice_captain_id")
    missing: list[dict[str, Any]] = []

    def known(pid: int, why: str) -> PlayerInput | None:
        """The player's input when the result needs it; records why when it is not usable."""
        data = inputs.get(pid)
        if data is None:
            missing.append({"player_id": pid, "reason": "no_official_record", "needed_for": why})
            return None
        if data.played is None:
            missing.append({"player_id": pid, "reason": f"participation_{data.participation}", "needed_for": why})
            return None
        if data.played and data.points is None:
            missing.append({"player_id": pid, "reason": "points_missing", "needed_for": why})
            return None
        if not data.played and data.points not in (None, 0):
            missing.append({"player_id": pid, "reason": "points_without_participation", "needed_for": why})
            return None
        return data

    def line(pid: int, pos: str, role: Literal["starter", "bench"]) -> PlayerLine:
        data = inputs.get(pid)
        return PlayerLine(pid, pos, role, pid == captain, pid == vice, data.participation if data else None,
                          data.points if data else None, False, 0, None)

    lines = {pid: line(pid, pos, "starter") for pos, pid in starters}
    lines.update({pid: line(pid, pos, "bench") for pos, pid in bench.items()})
    played: dict[int, bool | None] = {}
    for pos, pid in starters:
        data = known(pid, "starter")
        played[pid] = data.played if data else None

    substitutions: list[dict[str, Any]] = []
    for pos in POSITIONS:
        out = next((pid for p, pid in starters if p == pos and played.get(pid) is False), None)
        sub = bench.get(pos)
        if out is None or sub is None:
            continue
        data = known(sub, f"substitute for {out}")
        if data is None:
            continue
        played[sub] = data.played
        if data.played:
            substitutions.append({"position": pos, "out": out, "in": sub})
            lines[out].replaced_by, lines[sub].replaces = sub, out

    effective = None
    if captain is not None and played.get(captain) is True:
        effective = captain
    elif captain is not None and played.get(captain) is False and vice is not None:
        data = known(vice, "vice-captain") if vice not in played else inputs.get(vice)
        if played.get(vice, data.played if data else None) is True:
            effective = vice
    for pid, ln in lines.items():
        counted = (ln.role == "starter" and played.get(pid) is True) or (ln.role == "bench" and ln.replaces is not None)
        ln.counted = counted
        ln.multiplier = (2 if pid == effective else 1) if counted else 0
        ln.contribution = ln.official_points * ln.multiplier if counted and ln.official_points is not None else (0 if not counted else None)

    ordered = [lines[pid] for _, pid in starters] + [lines[pid] for pos in POSITIONS if (pid := bench.get(pos)) is not None]
    if missing:
        return TeamScore("incomplete", None, ordered, substitutions, captain, vice, None, None, False, missing)
    total = sum(ln.contribution or 0 for ln in ordered)
    bonus = (lines[effective].official_points or 0) if effective is not None else 0
    # Every record the result depends on: counted players and those whose absence triggered a decision.
    used = [inputs[pid] for pid in played if pid in inputs]
    status: Status = "final" if used and all(i.finality == "final" for i in used) else "provisional"
    return TeamScore(status, total, ordered, substitutions, captain, vice, effective, bonus,
                     effective is not None and effective == vice)
