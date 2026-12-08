"""Convert raw Sport5 payloads (ingestion.schemas) into the app's normalized models. No network access."""
from __future__ import annotations

from datetime import datetime

from app.models.fantasy import (
    Fixture,
    Player,
    PlayerDetail,
    PlayerMatchdayStatistics,
    PlayerRoundPoints,
    PlayerStatistics,
    PositionName,
    PositionRule,
    Round,
    Season,
    SeasonRules,
    StatComponent,
    Team,
    UpcomingFixture,
)
from app.scoring import Position

from .schemas import (
    RawGame,
    RawLeagueRound,
    RawPlayer,
    RawPlayerData,
    RawRoundStats,
    RawSportConfig,
    RawStatComponent,
    RawTeam,
)

# Sport5 gameStatus observed on every completed season-12 game. A game with result data under any
# other status (e.g. still in progress) is not treated as finished.
FINISHED_GAME_STATUS = 6


def position_name(code: int | None) -> PositionName | None:
    """Sport5 position code (1-4) -> internal name; unknown codes map to None (the code is kept separately)."""
    try:
        return Position(code).name  # type: ignore[return-value]
    except ValueError:
        return None


def stats(raw: dict[str, RawStatComponent] | None) -> dict[str, StatComponent] | None:
    if raw is None:
        return None
    return {name: StatComponent(count=c.count, points=c.points) for name, c in raw.items()}


def season(raw: RawLeagueRound) -> Season:
    config = raw.sport_type_basic_config or RawSportConfig()
    rules = SeasonRules(
        starting_budget=raw.season.starting_budget,
        starters=config.maximum_players,
        reserves=config.maximum_reserve_players,
        max_players_per_team=raw.allowed_players_for_each_team,
        substitutions_per_round=raw.available_substitutions,
        positions=[
            PositionRule(
                position=position_name(p.id),
                position_code=p.id,
                name=p.name,
                min_starters=p.min_allowed,
                max_starters=p.max_allowed,
                min_reserves=p.min_allowed_reserve,
                max_reserves=p.max_allowed_reserve,
            )
            for p in config.positions or []
        ],
        bonus_types={int(code): name for code, name in (config.bonus_types or {}).items()},
    )
    return Season(
        id=raw.season.id,
        league_id=raw.season.league_id,
        name=raw.season.name,
        is_current=raw.season.is_current_season,
        total_rounds=raw.season.total_rounds,
        current_round_id=raw.id,
        transfer_window_start=raw.exchange_start_date,
        transfer_window_end=raw.exchange_end_date,
        next_transfer_window_start=raw.next_exchange_start_date,
        next_transfer_window_end=raw.next_exchange_end_date,
        rules=rules,
        rounds=[
            Round(
                id=r.id,
                index=r.round_index,
                stage_id=r.stage_id,
                round_type_code=r.round_type,
                title=r.custom_title,
                start=r.start_date,
                end=r.end_date,
                is_current=r.id == raw.id,
            )
            for r in raw.all_rounds or []
        ],
    )


def team(raw: RawTeam) -> Team:
    return Team(
        id=raw.id,
        name=raw.name,
        logo_url=raw.team_logo_path,
        shirt_url=raw.team_shirt_path,
        page_url=raw.team_page_link,
    )


def is_finished(raw: RawGame) -> bool:
    return raw.game_status == FINISHED_GAME_STATUS and raw.result_data is not None


def scoring_record(raw: RawGame) -> dict:
    """The game in Sport5's own `Leagues/Get` shape, as app.scoring.parse_game expects it."""
    return {
        "id": raw.id,
        "roundId": raw.round_id,
        "teamAId": raw.team_a_id,
        "teamBId": raw.team_b_id,
        "resultData": raw.result_data.model_dump(by_alias=True) if raw.result_data else None,
    }


def fixture(raw: RawGame) -> Fixture:
    result = raw.result_data
    return Fixture(
        id=raw.id,
        round_id=raw.round_id,
        team_a_id=raw.team_a_id,
        team_b_id=raw.team_b_id,
        kickoff=raw.game_start,
        ended_at=raw.game_end,
        status_code=raw.game_status,
        is_finished=is_finished(raw),
        team_a_goals=result.host_goals if result else None,
        team_b_goals=result.guest_goals if result else None,
        team_a_shootout_goals=result.host_penalty if result else None,
        team_b_shootout_goals=result.guest_penalty if result else None,
        skip_points_calculation=raw.skip_points_calculation,
    )


def _round_points(raw: RawRoundStats) -> PlayerRoundPoints:
    return PlayerRoundPoints(
        round_id=raw.round_id, official_points=raw.points, official_stats=stats(raw.stats_data),
        reported_season_points=raw.season_points
    )


def player(raw: RawPlayer) -> Player:
    season_stats = raw.last_season_player_stats
    return Player(
        id=raw.id,
        team_id=raw.team_id,
        name=raw.name,
        position=position_name(raw.position),
        position_code=raw.position,
        price=raw.price,
        shirt_number=raw.shirt_number,
        image_url=raw.image_path,
        injured_status_code=raw.injured_status,
        expelled_status_code=raw.expelled_status,
        missing_status_code=raw.missing_status,
        official_points=season_stats.points if season_stats else None,
        official_stats=stats(season_stats.stats_data) if season_stats else None,
        last_round=_round_points(raw.last_round_player_stats) if raw.last_round_player_stats else None,
    )


def _opponent(game: RawGame | None, team_id: int | None) -> int | None:
    if game is None or team_id is None:
        return None
    if team_id == game.team_a_id:
        return game.team_b_id
    if team_id == game.team_b_id:
        return game.team_a_id
    return None


def player_detail(listed: RawPlayer, raw: RawPlayerData) -> PlayerDetail:
    """`listed` is the player's GetTeamsAndPlayers record; GetPlayerData's own copy omits season stats."""
    matches = [
        PlayerMatchdayStatistics(
            fixture_id=g.game_id,
            round_id=g.game.round_id if g.game else None,
            team_id=g.player_team_id,
            opponent_team_id=_opponent(g.game, g.player_team_id),
            has_played=g.has_played,
            official_points=g.points,
            official_stats=stats(g.stats_data),
        )
        for g in raw.game_stats or []
    ]
    matches.sort(key=lambda m: (m.round_id is None, m.round_id or 0, m.fixture_id))
    appearances = sum(1 for m in matches if m.has_played is True)
    season_points = raw.season_stats.points if raw.season_stats else None

    upcoming = []
    for game in raw.future_games or []:
        opponent = _opponent(game, listed.team_id)
        if opponent is not None:
            upcoming.append(
                UpcomingFixture(fixture=fixture(game), opponent_team_id=opponent, is_home=game.team_a_id == listed.team_id)
            )
    upcoming.sort(key=lambda u: (u.fixture.kickoff or datetime.max, u.fixture.id))

    return PlayerDetail(
        player=player(listed),
        statistics=PlayerStatistics(
            official_points=season_points,
            appearances=appearances,
            average_points=season_points / appearances if appearances and season_points is not None else None,
            official_average_points=raw.avg_points,
            times_selected=raw.times_selected,
            official_stats=stats(raw.season_stats.stats_data) if raw.season_stats else None,
            rounds=sorted((_round_points(r) for r in raw.rounds_stats or []), key=lambda r: r.round_id),
            matches=matches,
        ),
        upcoming_fixtures=upcoming,
    )
