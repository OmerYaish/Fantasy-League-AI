"""Normalized fantasy data models served by the API.

Ids are Sport5's own. `None` always means "not provided / not available", never zero.
Points named `official_*` come from Sport5; reconstructed points (app.scoring) are never mixed in.
Sport5 datetimes carry no timezone and are passed through unchanged.
"""
from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal

from pydantic import BaseModel

PositionName = Literal["GK", "DEF", "MID", "FWD"]


class StatComponent(BaseModel):
    """One `statsData` entry, keyed by Sport5's stat name (e.g. "Goals", "CleanGames")."""

    count: int | None
    points: int | None


class PositionRule(BaseModel):
    position: PositionName | None  # None if Sport5 adds a position code we do not know
    position_code: int
    name: str | None
    min_starters: int | None
    max_starters: int | None
    min_reserves: int | None
    max_reserves: int | None


class SeasonRules(BaseModel):
    starting_budget: float | None
    starters: int | None
    reserves: int | None
    max_players_per_team: int | None
    substitutions_per_round: int | None
    positions: list[PositionRule]
    bonus_types: dict[int, str]  # Sport5 bonus (chip) codes -> Sport5 names


class Round(BaseModel):
    id: int
    index: int | None
    stage_id: int | None
    round_type_code: int | None
    title: str | None
    start: datetime | None
    end: datetime | None
    is_current: bool


class Season(BaseModel):
    id: int
    league_id: int | None
    name: str | None
    is_current: bool | None
    total_rounds: int | None
    current_round_id: int
    transfer_window_start: datetime | None
    transfer_window_end: datetime | None
    next_transfer_window_start: datetime | None
    next_transfer_window_end: datetime | None
    rules: SeasonRules
    rounds: list[Round]


class Team(BaseModel):
    id: int
    name: str | None
    logo_url: str | None
    shirt_url: str | None
    page_url: str | None


class Fixture(BaseModel):
    """A match. team_a/team_b keep Sport5's order; resultData calls team A the host."""

    id: int
    round_id: int
    team_a_id: int
    team_b_id: int
    kickoff: datetime | None
    ended_at: datetime | None
    status_code: int | None  # raw Sport5 gameStatus (observed: 1 scheduled, 6 finished)
    is_finished: bool  # True once Sport5 marks the game finished (gameStatus 6) with result data
    team_a_goals: int | None
    team_b_goals: int | None
    team_a_shootout_goals: int | None
    team_b_shootout_goals: int | None
    skip_points_calculation: bool | None


ReconstructionStatus = Literal["ok", "uncertain", "unresolved"]


class PlayerRoundPoints(BaseModel):
    round_id: int  # Sport5 round id (relationships)
    round_index: int | None = None  # 1-based round number within the season (display)
    official_points: int | None
    official_stats: dict[str, StatComponent] | None = None
    # Sport5 `seasonPoints`; observed to be inconsistent with the per-round sums, so kept raw only
    reported_season_points: int | None = None
    # From app.scoring; reconstructed_points is None when any match in the round is unresolved.
    reconstructed_points: int | None = None
    matches_played: int | None = None
    minutes: int | None = None
    reconstruction_status: ReconstructionStatus | None = None


# How far a reconstructed appearance is backed by Sport5's own data:
#   official   - the per-player endpoint confirms the player played that match (hasPlayed)
#   rejected   - the per-player endpoint says the player did not play: not counted as an appearance
#   verified   - the player's official season appearance count equals the reconstructed count
#   uncertain  - the counts disagree and this match carries an appearance or lineup uncertainty
#   unverified - no official appearance data for the player
# Only "official" and "verified" appearances are reliable inputs.
AppearanceStatus = Literal["official", "rejected", "verified", "uncertain", "unverified"]
RELIABLE_APPEARANCE_STATUSES = frozenset({"official", "verified"})


class PlayerSeasonStats(BaseModel):
    """Season-to-date summary.

    Appearances, starts and minutes are Sport5's official season counts (statsData OpenLineup +
    SubstituteIn, MinutesPlayed) when the player has official stats, otherwise reconstructed counts.
    average_points is only given when it rests on official points and official appearances.
    """

    appearances: int
    appearances_source: Literal["official", "reconstructed"]
    starts: int
    minutes: int
    reconstructed_appearances: int  # excluding matches the per-player endpoint rejects
    reliable_appearances: int  # reconstructed appearances with status official or verified
    uncertain_appearances: int  # reconstructed appearances with status uncertain or unverified
    appearances_agree: bool | None  # official vs reconstructed count; None without official data
    official_points: int | None  # authoritative season total
    average_points: float | None  # official_points / official appearances; None otherwise
    reconstructed_points: int | None  # None when any match is unresolved
    reconstructed_resolved_points: int
    uncertain_matches: int
    unresolved_matches: int
    reconstruction_matches_official: bool | None  # None when either total is unavailable
    # Previous seasons only (no official data; positions of that season unknown):
    provisional_points: int | None = None  # also counts matches scored with the current-season position
    reconstructed_average_points: float | None = None  # only when every match is resolved and ok without positions
    provisional_average_points: float | None = None  # provisional_points / appearances
    position_assumed_matches: int = 0  # matches whose points needed the assumed position
    position_code_assumed: int | None = None  # the player's current-season position, when in the current pool
    in_current_pool: bool | None = None
    team_ids: list[int] = []  # teams the player appeared for that season
    provisional_uncertain_matches: int = 0  # matches whose provisional result is uncertain
    # strict: reconstructed_average_points is set (position-independent, every match ok)
    # provisional: only provisional_average_points, relying on the assumed position, every result ok
    # uncertain: provisional_average_points rests on at least one uncertain result
    # unavailable: no complete season total
    average_reliability: Literal["strict", "provisional", "uncertain", "unavailable"] | None = None


class Player(BaseModel):
    # API-only fields, left out of MongoDB player documents (so no Sport5 sync can ever write them).
    NOT_STORED: ClassVar[frozenset[str]] = frozenset({"portrait_url", "selectable", "selection_status",
                                                      "uefa_registration_status"})

    id: int
    team_id: int
    name: str | None
    position: PositionName | None
    position_code: int | None
    price: float | None
    shirt_number: int | None
    image_url: str | None
    # Local-only UEFA portrait for a verified player match (see app.services.portraits); None otherwise.
    # Never stored with the player: it is attached by the API from a separate mapping file.
    portrait_url: str | None = None
    # Sport5 team-builder selectability (app.services.sport5_selection), attached by the API; None when not attached.
    selectable: bool | None = None
    selection_status: str | None = None
    # UEFA List A/B registration evidence (app.services.player_eligibility): informational only, never decides
    # selectability. None while the season has no registration records.
    uefa_registration_status: str | None = None
    # Raw Sport5 availability codes; their meanings are not documented, so they are not interpreted.
    injured_status_code: int | None
    expelled_status_code: int | None
    missing_status_code: int | None
    official_points: int | None  # None: Sport5 has no season stats for the player yet
    official_stats: dict[str, StatComponent] | None
    last_round: PlayerRoundPoints | None
    season_stats: PlayerSeasonStats | None = None


class SquadPlayer(BaseModel):
    """What the My Team page needs of every pool player (GET /api/squad-players): the same values as `Player`,
    without the per-player statistics, which the page loads one player at a time (GET /api/players/{id})."""
    ATTACHED: ClassVar[frozenset[str]] = frozenset({"portrait_url", "selectable", "selection_status"})  # not stored

    id: int
    team_id: int
    name: str | None
    position: PositionName | None
    price: float | None
    image_url: str | None
    official_points: int | None
    portrait_url: str | None = None
    selectable: bool | None = None
    selection_status: str | None = None


class PlayerMatchdayStatistics(BaseModel):
    fixture_id: int
    round_id: int | None
    team_id: int | None
    opponent_team_id: int | None
    has_played: bool | None  # Sport5's own flag; None for reconstructed rows
    official_points: int | None
    official_stats: dict[str, StatComponent] | None
    started: bool | None = None
    minutes: int | None = None
    reconstructed_points: int | None = None
    reconstructed_components: dict[str, int | None] | None = None
    reconstruction_status: ReconstructionStatus | None = None
    reconstruction_issues: list[str] = []
    appearance_status: AppearanceStatus | None = None


class PlayerStatistics(BaseModel):
    official_points: int | None
    # Live Sport5 detail: matches with gameStats[].hasPlayed == true.
    # Synced data: reconstructed appearances (see PlayerSeasonStats).
    appearances: int | None
    average_points: float | None  # official_points / appearances; None with zero or unknown appearances
    official_average_points: float | None  # Sport5's own avgPoints, as reported
    times_selected: int | None
    official_stats: dict[str, StatComponent] | None
    rounds: list[PlayerRoundPoints]
    matches: list[PlayerMatchdayStatistics]


class UpcomingFixture(BaseModel):
    fixture: Fixture
    opponent_team_id: int
    is_home: bool  # True when the player's team is team A (Sport5's "host")


class PlayerDetail(BaseModel):
    player: Player
    statistics: PlayerStatistics
    upcoming_fixtures: list[UpcomingFixture]


class MatchPlayer(BaseModel):
    """A participant of a finished match, from the stored per-match rows (Sport5 lineups and events).

    Event counts are recovered exactly from the stored per-component points (fixed points per event);
    None means the count cannot be recovered (e.g. goals of a player whose position is unknown).
    Event minutes and substitution pairs are not stored, so they are not available.
    """

    player_id: int
    team_id: int | None
    name: str | None  # None when the player is not in the stored player pool
    position: PositionName | None
    shirt_number: int | None
    image_url: str | None
    started: bool
    minutes: int | None
    goals: int | None
    own_goals: int | None
    assists: int | None
    yellow_cards: int | None
    red_cards: int | None
    penalties_missed: int | None
    penalties_saved: int | None
    appearance_status: AppearanceStatus | None


class MatchDetail(BaseModel):
    fixture: Fixture
    lineups_available: bool  # False until the match is finished and its rows are synchronized
    players: list[MatchPlayer]  # starters first, by position; matches Sport5 rejects for a player are left out
    # Recovered goals (own goals counted for the opponent) add up to the score; None without player rows.
    goals_match_score: bool | None
