"""Reconstruct who played and for how long, including the validated lineup repairs."""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import DataIssue, EventType, Match


@dataclass
class PlayerAppearance:
    player_id: int
    team_id: int | None
    minute_on: int
    minute_off: int
    started: bool
    issues: list[DataIssue] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        return max(0, self.minute_off - self.minute_on)


def _listed_team(match: Match, player_id: int) -> int | None:
    for lineup in (match.team_a, match.team_b):
        if player_id in lineup.bench or player_id in lineup.starters:
            return lineup.team_id
    return None


def reconstruct_appearances(match: Match) -> tuple[dict[int, PlayerAppearance], list[DataIssue]]:
    """Return every player who took part in the match, keyed by player id, plus match-level issues.

    Validated repairs (season 12: 674/674 non-minutes components and 671/674 totals exact):
    - substitutions are applied in minute order, whatever order the source lists them in;
    - a player substituted off who is not a listed starter is treated as having started;
    - a listed starter who also appears as an incoming substitute stays a starter.
    Minutes ignore added time (EventExtraTime); extra time counts through total_minutes.
    """
    end = match.total_minutes
    players: dict[int, PlayerAppearance] = {}
    for lineup in (match.team_a, match.team_b):
        for pid in lineup.starters:
            players[pid] = PlayerAppearance(pid, lineup.team_id, 0, end, True)

    match_issues: list[DataIssue] = []
    minutes_in_order = [s.minute for s in match.substitutions]
    if minutes_in_order != sorted(minutes_in_order):
        match_issues.append(DataIssue.SUBSTITUTIONS_UNORDERED)

    for sub in sorted(match.substitutions, key=lambda s: s.minute):  # stable, like the validated JS sort
        out = players.get(sub.player_out)
        if out is None:
            out = PlayerAppearance(sub.player_out, _listed_team(match, sub.player_out), 0, end, True,
                                   [DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP])
            players[sub.player_out] = out
        out.minute_off = sub.minute
        current = players.get(sub.player_in)
        if (current is not None and current.started and current.minute_on == 0
                and DataIssue.SUBBED_OFF_NOT_IN_STARTING_LINEUP not in current.issues):
            current.issues.append(DataIssue.STARTER_ALSO_SUBBED_IN)
            continue
        team = out.team_id if out.team_id is not None else _listed_team(match, sub.player_in)
        players[sub.player_in] = PlayerAppearance(sub.player_in, team, sub.minute, end, False)

    for event in match.events:
        if event.event_type == EventType.RED_CARD:
            p = players.get(event.player_id)
            if p is not None and event.minute < p.minute_off:
                p.minute_off = event.minute

    for p in players.values():
        if p.team_id is None:
            p.issues.append(DataIssue.TEAM_UNKNOWN)
    return players, match_issues
