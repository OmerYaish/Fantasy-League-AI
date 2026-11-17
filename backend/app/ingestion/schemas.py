"""Pydantic models of the raw Sport5 API payloads (shapes observed 2026-11-04, season 12).

Only fields used downstream are declared; everything else is kept in `model_extra` (extra="allow").
Required fields are the identifiers we cannot work without, so a payload missing them fails validation.
JSON-encoded string fields (`statsData`, `resultData`) are decoded here.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict
from pydantic.alias_generators import to_camel, to_pascal


def _decode_json_string(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value) if value.strip() else None
    return value


class _Raw(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")


class _RawPascal(BaseModel):
    model_config = ConfigDict(alias_generator=to_pascal, populate_by_name=True, extra="allow")


class RawStatComponent(_RawPascal):
    count: int | None = None
    points: int | None = None


StatsData = Annotated[dict[str, RawStatComponent] | None, BeforeValidator(_decode_json_string)]


class RawGameResult(_RawPascal):
    """Decoded `resultData`. Events and lineups stay in model_extra; the scoring engine parses them."""

    host_goals: int | None = None
    guest_goals: int | None = None
    host_penalty: int | None = None
    guest_penalty: int | None = None
    status: int | None = None
    total_minutes: int | None = None


class RawLeague(_Raw):
    id: int
    name: str | None = None
    url_name: str | None = None
    current_season_id: int | None = None
    active: bool | None = None


class RawTeam(_Raw):
    id: int
    name: str | None = None
    team_logo_path: str | None = None
    team_shirt_path: str | None = None
    team_page_link: str | None = None


class RawSeasonStats(_Raw):
    points: int | None = None
    stats_data: StatsData = None


class RawRoundStats(_Raw):
    round_id: int
    points: int | None = None
    season_points: int | None = None
    stats_data: StatsData = None


class RawPlayer(_Raw):
    id: int
    team_id: int
    name: str | None = None
    price: float | None = None
    shirt_number: int | None = None
    position: int | None = None
    image_path: str | None = None
    injured_status: int | None = None
    expelled_status: int | None = None
    missing_status: int | None = None
    last_round_player_stats: RawRoundStats | None = None
    last_season_player_stats: RawSeasonStats | None = None


class RawTeamWithPlayers(RawTeam):
    players: list[RawPlayer] | None = None


class RawGame(_Raw):
    id: int
    round_id: int
    team_a_id: int
    team_b_id: int
    game_status: int | None = None
    game_start: datetime | None = None
    game_end: datetime | None = None
    result_data: Annotated[RawGameResult | None, BeforeValidator(_decode_json_string)] = None
    skip_points_calculation: bool | None = None


class RawRound(_Raw):
    id: int
    round_type: int | None = None
    stage_id: int | None = None
    round_index: int | None = None
    custom_title: str | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None


class RawSeason(_Raw):
    id: int
    league_id: int | None = None
    name: str | None = None
    starting_budget: float | None = None
    total_rounds: int | None = None
    is_current_season: bool | None = None


class RawPositionConfig(_Raw):
    id: int
    name: str | None = None
    min_allowed: int | None = None
    max_allowed: int | None = None
    min_allowed_reserve: int | None = None
    max_allowed_reserve: int | None = None


class RawSportConfig(_Raw):
    positions: list[RawPositionConfig] | None = None
    maximum_players: int | None = None
    maximum_reserve_players: int | None = None
    bonus_types: dict[str, str] | None = None


class RawLeagueRound(_Raw):
    """`Leagues/Get` payload: the current round plus the season, its rounds, fixtures and teams."""

    id: int
    season_id: int
    start_date: datetime | None = None
    end_date: datetime | None = None
    exchange_start_date: datetime | None = None
    exchange_end_date: datetime | None = None
    next_exchange_start_date: datetime | None = None
    next_exchange_end_date: datetime | None = None
    available_substitutions: int | None = None
    allowed_players_for_each_team: int | None = None
    season: RawSeason
    sport_type_basic_config: RawSportConfig | None = None
    games: list[RawGame] | None = None
    teams: list[RawTeam] | None = None
    all_rounds: list[RawRound] | None = None


class RawGameStats(_Raw):
    game_id: int
    player_team_id: int | None = None
    has_played: bool | None = None
    points: int | None = None
    stats_data: StatsData = None
    game: RawGame | None = None


class RawPlayerData(_Raw):
    """`Players/GetPlayerData` payload."""

    player: RawPlayer
    season_stats: RawSeasonStats | None = None
    rounds_stats: list[RawRoundStats] | None = None
    game_stats: list[RawGameStats] | None = None
    future_games: list[RawGame] | None = None
    times_selected: int | None = None
    avg_points: float | None = None
