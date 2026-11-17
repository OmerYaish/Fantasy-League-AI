"""Algorithm 3: event expectations for the next matchday, using Champions League facts only.

All event rates are conditional on time on pitch. Appearance probability enters allocations and
the final expectation once, not twice. Missing roster mass is left unallocated, never redistributed
to an unlikely lone candidate. See docs/event-based-prediction.md for formulas and limitations.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Mapping, Sequence

from app.ingestion.uefa_clubs import SPORT5_SAME_CLUB
from app.scoring import rules
from app.scoring.models import Position

from .appearance import AppearanceConfig, AppearanceEstimator
from .backtest import BacktestIntegrityError, RESULT_DELAY, check_training
from .interface import MatchdayRef, RowKey, TrainingData, row_key
from .weighted_average import WeightedAverageConfig, matchup_factor

ALGORITHM_VERSION = "3.0"
LINEAR_EVENTS = {
    "yellow_cards": rules.YELLOW_CARD_POINTS,
    "red_cards": rules.RED_CARD_POINTS,
    "own_goals": rules.OWN_GOAL_POINTS,
    "penalties_missed": rules.PENALTY_MISSED_POINTS,
    "penalties_saved": rules.PENALTY_SAVED_POINTS,
    "penalties_caused": rules.PENALTY_CAUSED_POINTS,
    "penalties_won": rules.PENALTY_WON_POINTS,
}


def poisson_probability(mean: float, count: int) -> float:
    if not math.isfinite(mean) or mean < 0 or count < 0 or not isinstance(count, int):
        raise ValueError("Poisson mean must be finite/nonnegative and count a nonnegative integer")
    if mean == 0:
        return float(count == 0)
    return math.exp(-mean + count * math.log(mean) - math.lgamma(count + 1))


def poisson_excess(mean: float) -> float:
    """E[max(0, N-1)] for N~Poisson(mean): both multi-goal bonus and conceded penalty."""
    if not math.isfinite(mean) or mean < 0:
        raise ValueError("Poisson mean must be finite and nonnegative")
    return max(0.0, mean + math.expm1(-mean))


def _club(team: int) -> int:
    return SPORT5_SAME_CLUB.get(team, team)


def fixture_appearance_probability(matchday_probability: float, n_fixtures: int) -> float:
    """Equal independent fixture marginals whose probability of any appearance equals shared P."""
    if not 0 <= matchday_probability <= 1 or n_fixtures < 1:
        raise ValueError("invalid matchday appearance probability or fixture count")
    return 1.0 if matchday_probability == 1 else -math.expm1(math.log1p(-matchday_probability) / n_fixtures)


@dataclass(frozen=True)
class EventBasedConfig:
    uefa_beta: float = 0.0
    minutes_model: str = "historical"
    team_smoothing: float = 5.0
    rate_smoothing_minutes: float = 450.0
    minutes_smoothing: float = 3.0
    minutes_half_life: float = 4.0
    discipline: bool = True
    appearance_config: AppearanceConfig = field(default_factory=AppearanceConfig)

    def __post_init__(self):
        values = (self.team_smoothing, self.rate_smoothing_minutes, self.minutes_smoothing, self.minutes_half_life)
        if (any(not math.isfinite(v) or v <= 0 for v in values)
                or not math.isfinite(self.uefa_beta) or self.uefa_beta < 0
                or self.minutes_model not in {"simple", "historical"}):
            raise ValueError(f"invalid event model configuration {self}")

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:10]


def scoring_expectation(position: Position, minutes: Mapping[int, float], goals_per_minute: float,
                        assists_per_minute: float, opponent_goals: float,
                        event_rates: Mapping[str, float]) -> dict[str, float]:
    """Points conditional on appearing, integrated over the minutes distribution.

    A homogeneous Poisson process approximates goals during the player's on-pitch interval.
    No truncation or simulation error: all nonlinear expectations below have closed forms.
    """
    points = {"minutes": 0.0, "goals": 0.0, "assists": 0.0, "clean_sheet": 0.0, "goals_conceded": 0.0}
    points.update({e: 0.0 for e in event_rates})
    for m, weight in minutes.items():
        g, conceded = goals_per_minute * m, opponent_goals * m / 90
        points["minutes"] += weight * rules.minutes_points(m)
        points["goals"] += weight * (rules.GOAL_POINTS[position] * g + poisson_excess(g))
        points["assists"] += weight * rules.ASSIST_POINTS * assists_per_minute * m
        if position in rules.CLEAN_SHEET_POSITIONS:
            points["clean_sheet"] += weight * rules.clean_sheet_points(m, 0, position) * math.exp(-conceded)
            points["goals_conceded"] -= weight * poisson_excess(conceded)
        for event, rate in event_rates.items():
            points[event] += weight * LINEAR_EVENTS[event] * rate * m
    return points


class EventBased:
    is_framework_dummy = False

    def __init__(self, config: EventBasedConfig | None = None, name: str = "event_v3"):
        self.config = config or EventBasedConfig()
        self.name = name
        self.version = f"{ALGORITHM_VERSION}+{self.config.fingerprint}"
        self.description = f"Event-based CL Poisson model ({self.config.minutes_model} minutes, UEFA beta={self.config.uefa_beta})"
        self.appearance = AppearanceEstimator(self.config.appearance_config)
        self.fit_summary: dict = {}
        self.explanations: dict[RowKey, dict] = {}
        self.cutoff = None
        self.fixtures: list[Mapping[str, Any]] = []
        self.apps: list[Mapping[str, Any]] = []
        self.players: dict[int, list[Mapping[str, Any]]] = {}
        self.teams: dict[int, list[tuple[float, float]]] = {}
        self.league = self.home = self.away = None
        self.scorer_fraction = 1.0
        self.assist_fraction: float | None = None
        self.populations: dict[int | None, list[Mapping[str, Any]]] = {}
        self.rate_priors: dict[tuple[int | None, str], float | None] = {}
        self.minute_priors: dict[int | None, tuple[float, dict[bool, dict[int, float]]]] = {}
        self.minute_means: dict[int | None, float] = {}
        self.population_basis: dict[int | None, str] = {}

    def fit(self, training: TrainingData) -> None:
        check_training(training, MatchdayRef(-1, -1, -1, training.cutoff_at, training.cutoff_at))
        allowed = {(m.season_id, m.round_id) for m in training.matchdays}
        for f in training.fixtures:
            if ((f["season_id"], f["round_id"]) not in allowed or not f.get("is_finished")
                    or f.get("kickoff") is None or f["kickoff"] + RESULT_DELAY > training.cutoff_at):
                raise BacktestIntegrityError("event training fixture not completed before cutoff")
        self.cutoff = training.cutoff_at
        self.explanations = {}
        self.appearance = AppearanceEstimator(self.config.appearance_config)
        self.appearance.fit(training)
        self.fixtures = sorted([f for f in training.fixtures
                                if f.get("team_a_goals") is not None and f.get("team_b_goals") is not None],
                               key=lambda f: (f["kickoff"], f["season_id"], f["id"]))
        known = {(f["season_id"], f["id"]): f for f in training.fixtures}
        if any((a["season_id"], a["fixture_id"]) not in known for a in training.appearances):
            raise BacktestIntegrityError("event appearance outside completed training fixtures")
        self.apps = sorted([a for a in training.appearances
                            if a.get("minutes") is not None and 0 <= a["minutes"] <= 120
                            and a.get("appearance_status") not in {"uncertain", "rejected"}],
                           key=lambda a: (known[(a["season_id"], a["fixture_id"])]["kickoff"],
                                          a["season_id"], a["fixture_id"], a["player_id"]))
        self.players, self.teams = defaultdict(list), defaultdict(list)
        for a in self.apps:
            self.players[a["player_id"]].append(a)
        self.populations, self.rate_priors, self.minute_priors = {}, {}, {}
        self.minute_means, self.population_basis = {}, {}
        position_history = {
            row_key(r): r["position_code"] for r in training.features
            if self._position_is_pre_cutoff(r)
        }
        def historical_position(a):
            position = a.get("position_code")
            return position if position_history.get(row_key(a)) == position else None

        for position in (None, *Position):
            matching = [a for a in self.apps if position is not None and historical_position(a) == position]
            population = matching or self.apps
            self.populations[position] = population
            self.population_basis[position] = "position" if matching else "all_positions"
            for event in ("goals", "assists", *LINEAR_EVENTS):
                labelled = [a for a in population if (a.get("events") or {}).get(event) is not None]
                minutes = sum(a["minutes"] for a in labelled)
                self.rate_priors[(position, event)] = sum(a["events"][event] for a in labelled) / minutes if minutes else None
            if population:
                self.minute_means[position] = sum(a["minutes"] for a in population) / len(population)
                role_dist = {}
                for started in (True, False):
                    group = [a for a in population if bool(a.get("started")) == started] or population
                    dist: dict[int, float] = defaultdict(float)
                    for a in group:
                        dist[a["minutes"]] += 1 / len(group)
                    role_dist[started] = dict(dist)
                self.minute_priors[position] = (sum(bool(a.get("started")) for a in population) / len(population), role_dist)
        for f in self.fixtures:
            self.teams[_club(f["team_a_id"])].append((f["team_a_goals"], f["team_b_goals"]))
            self.teams[_club(f["team_b_id"])].append((f["team_b_goals"], f["team_a_goals"]))
        self.league = self.home = self.away = None
        self.assist_fraction, self.scorer_fraction = None, 1.0
        if self.fixtures:
            n = len(self.fixtures)
            # A numerical floor only for an all-zero synthetic/training sample, not a goal prior.
            self.home = max(0.05, sum(f["team_a_goals"] for f in self.fixtures) / n)
            self.away = max(0.05, sum(f["team_b_goals"] for f in self.fixtures) / n)
            self.league = (self.home + self.away) / 2
            complete = [f for f in self.fixtures if f.get("event_goals") is not None]
            goals = sum(f["event_goals"] for f in complete)
            if goals:
                self.scorer_fraction = sum(f["scorer_goals"] for f in complete) / goals
                self.assist_fraction = sum(f["assisted_goals"] for f in complete) / goals
        self.fit_summary = {
            "completed_fixtures": len(self.fixtures), "event_appearances": len(self.apps),
            "appearance_training_rows": self.appearance.training_rows, "home_goals": self.home, "away_goals": self.away,
            "scorer_fraction": self.scorer_fraction, "assist_fraction": self.assist_fraction,
            "scorer_fraction_source": ("complete_raw_goal_streams" if self.assist_fraction is not None
                                       else "unadjusted_fallback"),
            "missing_assist_fraction": self.assist_fraction is None,
            "minutes_model": self.config.minutes_model, "uefa_beta": self.config.uefa_beta,
            "excluded_appearance_rows": len(training.appearances) - len(self.apps),
            "appearance_quality_counts": {str(q): sum(a.get("appearance_status") == q for a in self.apps)
                                          for q in sorted({a.get("appearance_status") for a in self.apps}, key=str)},
            "event_source_counts": {str(q): sum(a.get("events", {}).get("events_source") == q for a in self.apps)
                                    for q in sorted({a.get("events", {}).get("events_source") for a in self.apps}, key=str)},
            "point_in_time_position_appearances": sum(historical_position(a) is not None for a in self.apps),
        }

    @staticmethod
    def _position_is_pre_cutoff(row: Mapping[str, Any]) -> bool:
        captured = (row.get("provenance") or {}).get("pool_snapshot_synced_at")
        cutoff = row.get("cutoff_at")
        return (row.get("position_code") in set(Position)
                and row.get("position_source") == "pool_snapshot_before_cutoff"
                and captured is not None and cutoff is not None and captured < cutoff)

    def _population(self, position: int | None) -> list[Mapping[str, Any]]:
        return self.populations.get(position, self.populations.get(None, []))

    def minutes_distribution(self, row: Mapping[str, Any]) -> dict[int, float]:
        population = self._population(row.get("position_code"))
        if not population:
            return {}
        own = self.players.get(row["player_id"], [])
        k = self.config.minutes_smoothing
        pos = row.get("position_code") if row.get("position_code") in self.minute_priors else None
        if self.config.minutes_model == "simple":
            prior = self.minute_means[pos]
            mean = (sum(a["minutes"] for a in own) + k * prior) / (len(own) + k)
            return {round(mean): 1.0}
        weights = [(a, 0.5 ** (i / self.config.minutes_half_life)) for i, a in enumerate(reversed(own))]
        mass = sum(w for _, w in weights)
        start_prior, role_dist = self.minute_priors[pos]
        start = (sum(w * bool(a.get("started")) for a, w in weights) + k * start_prior) / (mass + k)
        prior_dist: dict[int, float] = defaultdict(float)
        for started, share in ((True, start), (False, 1 - start)):
            for m, weight in role_dist[started].items():
                prior_dist[m] += share * weight
        dist: dict[int, float] = defaultdict(float)
        for m, w in prior_dist.items():
            dist[m] += k * w / (mass + k)
        for a, w in weights:
            dist[a["minutes"]] += w / (mass + k)
        return dict(sorted(dist.items()))

    def rate(self, row: Mapping[str, Any], event: str) -> float | None:
        position = row.get("position_code") if row.get("position_code") in self.populations else None
        prior = self.rate_priors.get((position, event))
        if prior is None:
            return None
        own = [a for a in self.players.get(row["player_id"], []) if (a.get("events") or {}).get(event) is not None]
        k = self.config.rate_smoothing_minutes
        return (sum(a["events"][event] for a in own) + k * prior) / (sum(a["minutes"] for a in own) + k)

    def team_goals(self, row: Mapping[str, Any], fixture: Mapping[str, Any]) -> tuple[float, float] | None:
        if self.league is None:
            return None
        k = self.config.team_smoothing
        def strengths(team):
            matches = self.teams.get(_club(team), ())
            return tuple((sum(v[i] for v in matches) + k * self.league) / (len(matches) + k) / self.league
                         for i in (0, 1))
        attack, defense = strengths(row["team_id"])
        opp_attack, opp_defense = strengths(fixture["opponent_team_id"])
        if fixture.get("neutral_venue_possible") or fixture.get("is_home") is None:
            own_base = opp_base = self.league
        else:
            own_base, opp_base = (self.home, self.away) if fixture["is_home"] else (self.away, self.home)
        factor, _ = matchup_factor(row, fixture, WeightedAverageConfig(uefa_beta=self.config.uefa_beta))
        own = own_base * attack * opp_defense * factor
        opp = opp_base * opp_attack * defense * (2 - factor)
        return min(6.0, max(0.05, own)), min(6.0, max(0.05, opp))

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        self.explanations = {}
        state = {}
        for row in rows:
            if self.cutoff is not None and row.get("cutoff_at") != self.cutoff:
                raise BacktestIntegrityError("event prediction cutoff differs from fitted cutoff")
            source = row.get("max_source_kickoff")
            if source is not None and source >= self.cutoff:
                raise BacktestIntegrityError("event prediction source at or after cutoff")
            p = self.appearance.predict(row)
            n = len(row.get("fixtures") or ())
            q = fixture_appearance_probability(p, n) if p is not None and n else p
            context = row if self._position_is_pre_cutoff(row) else {**row, "position_code": None}
            dist = self.minutes_distribution(context)
            mean = sum(m * w for m, w in dist.items())
            rates = {e: self.rate(context, e) for e in ("goals", "assists", *LINEAR_EVENTS)}
            state[row_key(row)] = (p, q, dist, mean, rates)
        # Denominators include unknown-position candidates using pooled rates, but not assumed positions.
        masses: dict[tuple, dict[str, float]] = defaultdict(
            lambda: {"goals": 0.0, "assists": 0.0, "goals_floor": 0.0, "assists_floor": 0.0})
        for row in rows:
            _, q, _, mean, rates = state[row_key(row)]
            for f in row.get("fixtures") or ():
                key = (row["season_id"], f["fixture_id"], _club(row["team_id"]))
                for event in ("goals", "assists"):
                    conditional_mass = mean * (rates[event] or 0)
                    masses[key][event] += (q or 0) * conditional_mass
                    masses[key][f"{event}_floor"] = max(masses[key][f"{event}_floor"], conditional_mass)
        predictions = {}
        for row in rows:
            key = row_key(row)
            p, q, dist, mean, rates = state[key]
            reason = None
            if p is None or not dist or self.league is None:
                reason = "abstain_no_completed_training_data"
            elif row.get("position_code") not in set(Position):
                reason = "abstain_unknown_position"
            elif not self._position_is_pre_cutoff(row):
                reason = "abstain_position_not_point_in_time"
            elif not row.get("fixtures"):
                reason = "abstain_no_fixtures"
            elif rates["goals"] is None:
                reason = "abstain_no_goal_events"
            if reason:
                self.explanations[key] = {"reason": reason, "position_source": row.get("position_source")}
                predictions[key] = None
                continue
            components: dict[str, float] = defaultdict(float)
            fixture_details = []
            total_goals = total_assists = total_minutes = total_conceded = 0.0
            no_clean_sheet = 1.0
            omitted = [e for e, v in rates.items() if v is None]
            if self.assist_fraction is None:
                omitted.append("team_assist_fraction")
            for f in row["fixtures"]:
                own, opponent = self.team_goals(row, f)
                mass = masses[(row["season_id"], f["fixture_id"], _club(row["team_id"]))]
                goal_denominator = max(self.league, mass["goals"], mass["goals_floor"])
                assist_denominator = max(self.league, mass["assists"], mass["assists_floor"])
                goal_scale = own * self.scorer_fraction / goal_denominator
                assist_scale = own * (self.assist_fraction or 0) / assist_denominator
                goal_rate = rates["goals"] * goal_scale
                assist_rate = (rates["assists"] or 0) * assist_scale
                event_rates = {e: rates[e] for e in LINEAR_EVENTS if rates[e] is not None
                               and (self.config.discipline or e not in {"yellow_cards", "red_cards"})}
                if row["position_code"] != Position.GK:
                    event_rates.pop("penalties_saved", None)
                conditional = scoring_expectation(Position(row["position_code"]), dist, goal_rate,
                                                  assist_rate, opponent, event_rates)
                for event, points in conditional.items():
                    components[event] += q * points
                cs = q * sum(w * math.exp(-opponent * m / 90) for m, w in dist.items()
                             if m >= rules.FULL_MINUTES_THRESHOLD)
                # This diagnostic matches pd_v1's position-independent clean_sheet_60 target.
                no_clean_sheet *= 1 - cs
                goals, assists = q * mean * goal_rate, q * mean * assist_rate
                total_goals += goals
                total_assists += assists
                total_minutes += q * mean
                conceded = q * mean * opponent / 90
                total_conceded += conceded
                fixture_details.append({
                    "fixture_id": f["fixture_id"], "opponent_team_id": f["opponent_team_id"],
                    "team_goals": own, "opponent_goals": opponent, "team_clean_sheet_probability": math.exp(-opponent),
                    "goals": goals, "assists": assists, "clean_sheet_60_probability": cs,
                    "minutes": q * mean, "goals_conceded": conceded,
                    "unallocated_goal_fraction": 1 - mass["goals"] / goal_denominator,
                    "uefa_adjustment_available": matchup_factor(
                        row, f, WeightedAverageConfig(uefa_beta=self.config.uefa_beta))[1],
                })
            raw_points = sum(components.values())
            if not math.isfinite(raw_points):
                raise ValueError(f"non-finite event prediction for {key}")
            points = max(0.0, raw_points)
            self.explanations[key] = {
                "team_id": row["team_id"], "appearance_probability": p,
                "fixture_appearance_probability": q,
                "minutes_given_appearance": mean, "minutes_distribution": dist, "minutes": total_minutes,
                "matchday_minutes_given_appearance": total_minutes / p if p else 0.0,
                "goals": total_goals, "assists": total_assists, "clean_sheet_60_probability": 1 - no_clean_sheet,
                "goals_conceded": total_conceded,
                "components": dict(components), "nonnegative_floor_adjustment": points - raw_points,
                "expected_points": points, "fixtures": fixture_details, "omitted_components": omitted,
                "position_source": row.get("position_source"), "team_source": row.get("team_source"),
                "team_conflict": row.get("team_conflict", False),
                "uefa_source": row.get("team_uefa_source"), "uefa_point_in_time": row.get("team_uefa_point_in_time"),
                "history_appearances": len(self.players.get(row["player_id"], ())),
                "population_basis": self.population_basis[row["position_code"]],
                "points_history_quality": row.get("points_history_quality"),
                "scorer_fraction_source": self.fit_summary["scorer_fraction_source"],
            }
            predictions[key] = points
        return predictions

    def predict_appearance(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): self.appearance.predict(r) for r in rows}

    def predict_events(self) -> dict[RowKey, dict]:
        return {k: v for k, v in self.explanations.items() if "expected_points" in v}


RELEASE_CONFIG = EventBasedConfig()
EXPERIMENTS = {
    "event_v3": RELEASE_CONFIG,
    "event_v3_uefa": replace(RELEASE_CONFIG, uefa_beta=0.1),
    "event_v3_simple": replace(RELEASE_CONFIG, minutes_model="simple"),
    "event_v3_simple_uefa": replace(RELEASE_CONFIG, minutes_model="simple", uefa_beta=0.1),
    "event_v3_no_discipline": replace(RELEASE_CONFIG, discipline=False),
}
