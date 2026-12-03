"""Transfer accounting against the last locked squad, following Sport5's Fantasy Champions League rules.

Sport5 (season 12 FAQ and feed): unlimited changes before the league starts, then `availableSubstitutions`
free transfers per matchday (3 in season 12), and unlimited changes at the end of each stage.

- The per-matchday allowance is Sport5's season value (`rules.substitutions_per_round`), never a constant
  here. Missing or invalid: saving is refused rather than guessed. Exceeding it is refused (no point
  deductions, no rollover).
- Stage transitions: Sport5's data has no machine-readable stage boundaries (every round of a season shares
  one stageId and roundType 0; knockout rounds differ only by free-text titles). A window is unlimited only
  for a round listed in VERIFIED_STAGE_START_ROUNDS after its boundary was confirmed from Sport5; none is
  listed yet, so every window after the first lock uses the per-matchday allowance.
- Readiness: VERIFIED_LEAGUE_PHASE_ROUNDS lists the rounds known to be ordinary league-phase matchdays
  (no stage boundary before them). A window before any other round (e.g. a knockout round Sport5 adds
  later) still uses the per-matchday allowance, so nothing is blocked, but it is reported as
  `stage_verified: false` and the lock job prints a readiness warning: it is never presented as a
  verified window until its stage rules are confirmed.
- A transfer is a player in the candidate squad who was absent from the baseline: the squad that applied to
  the most recent locked matchday (services/round_entries.py: that matchday's saved entry, or the latest
  earlier one carried forward). Counting is a set difference of player ids, so it depends on the final
  squad only: removing a player and restoring them costs nothing, and starter/bench moves and captain or
  vice-captain changes are free. Repeated saves never move the baseline; only a new lock does.
- No locked squad yet: initial squad creation. Changes are unlimited until the first lock.
- Missed matchdays: the baseline is the last saved squad carried forward, however old. The user then has the
  normal per-matchday allowance against it; nothing is carried over and nothing is invented for the rounds missed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal

from app.services.round_entries import LockedSquad

# season id -> round ids that START a new Sport5 stage: the window before such a round allows unlimited
# changes. Only add a round after confirming the boundary with Sport5 (see module docstring).
VERIFIED_STAGE_START_ROUNDS: dict[int, frozenset[int]] = {}

# season id -> ordinary league-phase matchdays: the window before each is a normal per-matchday window.
# Season 12 (2026/27): Sport5 lists exactly these 8 rounds, all league-phase matchdays (stage 12, roundType 0,
# no knockout titles); the FAQ's per-matchday allowance applies from the league's start.
VERIFIED_LEAGUE_PHASE_ROUNDS: dict[int, frozenset[int]] = {12: frozenset(range(285, 293))}

WindowKind = Literal["matchday", "stage_transition", "unavailable"]


@dataclass(frozen=True)
class TransferPolicy:
    free_per_matchday: int | None  # Sport5's availableSubstitutions for the season; None: not provided
    stage_start_rounds: frozenset[int] = frozenset()
    league_phase_rounds: frozenset[int] = frozenset()

    @staticmethod
    def for_season(season: Any) -> TransferPolicy:
        value = getattr(getattr(season, "rules", None), "substitutions_per_round", None)
        free = value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
        return TransferPolicy(free, VERIFIED_STAGE_START_ROUNDS.get(season.id, frozenset()),
                              VERIFIED_LEAGUE_PHASE_ROUNDS.get(season.id, frozenset()))

    def stage_verified(self, upcoming_round_id: int | None) -> bool:
        """Whether the stage rules of the window before this round are confirmed (None: no upcoming round)."""
        return (upcoming_round_id is None or upcoming_round_id in self.league_phase_rounds
                or upcoming_round_id in self.stage_start_rounds)

    def unverified_rounds(self, round_ids: Iterable[int]) -> list[int]:
        """Rounds whose preceding window has unconfirmed stage rules: an operational readiness diagnostic."""
        return [r for r in round_ids if not self.stage_verified(r)]

    def window(self, upcoming_round_id: int | None) -> tuple[WindowKind, int | None]:
        """The allowance of the window before `upcoming_round_id`: (kind, limit); limit None = unlimited."""
        if upcoming_round_id is not None and upcoming_round_id in self.stage_start_rounds:
            return "stage_transition", None
        if self.free_per_matchday is None:
            return "unavailable", None
        return "matchday", self.free_per_matchday


def squad_player_ids(squad: dict[str, Any]) -> list[int]:
    starters = [pid for line in squad.get("starters", {}).values() for pid in line]
    return starters + [pid for pid in squad.get("bench", {}).values() if pid is not None]


def players_in(candidate: Iterable[int], baseline: Iterable[int]) -> list[int]:
    before = set(baseline)
    return sorted(set(candidate) - before)


@dataclass(frozen=True)
class TransferStatus:
    mode: Literal["initial", "transfers", "stage_transition"]
    baseline: LockedSquad | None
    used: int
    limit: int | None  # None: unlimited (initial creation, a verified stage transition) or rules unavailable
    players_in: list[int]
    players_out: list[int]
    free_per_matchday: int | None = None
    rules_unavailable: bool = False  # Sport5's allowance is missing: saving with a baseline is refused
    stage_verified: bool = True  # False: the per-matchday allowance applies, but the stage rules are unconfirmed

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(0, self.limit - self.used)

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used > self.limit

    def as_dict(self) -> dict[str, Any]:
        b = self.baseline
        return {
            "mode": self.mode, "free_per_matchday": self.free_per_matchday, "limit": self.limit,
            "rules_unavailable": self.rules_unavailable, "stage_verified": self.stage_verified,
            "used": self.used, "remaining": self.remaining, "players_in": self.players_in, "players_out": self.players_out,
            "baseline": None if b is None else {"round_id": b.round_id, "round_index": b.round_index,
                                                "locked_at": b.locked_at.isoformat(), "squad": b.squad},
        }


def transfer_status(candidate: dict[str, Any] | None, baseline: LockedSquad | None, policy: TransferPolicy,
                    upcoming_round_id: int | None = None) -> TransferStatus:
    free = policy.free_per_matchday
    if baseline is None:
        return TransferStatus("initial", None, 0, None, [], [], free)
    after = squad_player_ids(candidate) if candidate is not None else squad_player_ids(baseline.squad)
    before = squad_player_ids(baseline.squad)
    ins = players_in(after, before)
    outs = sorted(set(before) - set(after))
    kind, limit = policy.window(upcoming_round_id)
    if kind == "stage_transition":
        return TransferStatus("stage_transition", baseline, len(ins), None, ins, outs, free)
    return TransferStatus("transfers", baseline, len(ins), limit, ins, outs, free, rules_unavailable=kind == "unavailable",
                          stage_verified=policy.stage_verified(upcoming_round_id))


def limit_message(status: TransferStatus) -> str:
    where = f"במחזור {status.baseline.round_index}" if status.baseline and status.baseline.round_index else "במחזור הקודם"
    return (f"ניתן לבצע עד {status.limit} העברות למחזור. בקבוצה הזו יש {status.used} שחקנים חדשים "
            f"לעומת הקבוצה שננעלה {where}. החזירו שחקנים מהקבוצה הקודמת כדי לשמור.")
