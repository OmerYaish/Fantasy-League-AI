"""Algorithm 1: Weighted Average + UEFA.

Per fixture of the matchday:

    base   = n/(n+k) * current_ppg + k/(n+k) * anchor
    points = max(0, base * matchup_factor)

and a matchday with several fixtures sums its fixtures.

- n: the player's current-season appearances with reliable (known) points before the cutoff.
  Appearances whose points are unknown (past seasons: position-dependent) are not evidence at all.
- current_ppg: reliable points per appearance this season, before the cutoff.
- anchor: previous-season reliable points per appearance when the player has at least
  `prev_min_apps` such appearances; otherwise the population prior.
- population prior (fallback): mean points per appearance over every exact target of matchdays in the
  training data (official, validated reconstructed, rules-unverified reconstructed; never provisional),
  i.e. only information completed before the cutoff.
- A player with no appearance this season and none last season has no player evidence: the model
  abstains (configurable). With no training data at all, the prior is unknown and the model abstains
  whenever it needs it.
- matchup_factor = 1 + clamp(beta * d, -max_adjustment, +max_adjustment) with
  d = (s_team - s_opp) / (s_team + s_opp + scale) from the 50/30/20 UEFA weighted strengths.
  It is exactly 1 when either club is absent from its UEFA ranking (`*_uefa_missing_ranking`; a
  ranked club's genuine 0.0 is used as is) or a strength is unknown.

Isolated, explicitly labelled experiments (never the default): `history="provisional_experiment"`
uses provisional (assumed-position) points as history; `availability_scaling` multiplies by a smoothed
appearance rate. Both are reported separately.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, replace
from typing import Any, Mapping, Sequence

from .interface import RowKey, TrainingData, row_key

ALGORITHM_VERSION = "1.0"
EXACT_APPEARANCE_QUALITIES = frozenset({"official", "reconstructed_validated_rules", "reconstructed_rules_unverified"})
LOSS_EXCLUDED_QUALITIES = frozenset({"provisional_assumed_position", "unavailable", "no_appearance_lineup_incomplete"})
RESULT_DELAY_HOURS = 3


@dataclass(frozen=True)
class WeightedAverageConfig:
    k: float = 5.0
    uefa_beta: float = 0.2  # 0 disables the UEFA adjustment
    uefa_scale: float = 10.0
    max_adjustment: float = 0.25
    prev_min_apps: int = 1
    predict_without_player_history: bool = False
    history: str = "reliable"  # or "provisional_experiment" (isolated experiment)
    availability_scaling: bool = False  # isolated experiment
    availability_smoothing: float = 2.0

    def __post_init__(self):
        if self.k < 0 or self.uefa_beta < 0 or not 0 <= self.max_adjustment < 1 or self.uefa_scale <= 0:
            raise ValueError(f"invalid configuration {self}")
        if self.history not in ("reliable", "provisional_experiment"):
            raise ValueError(f"unknown history mode {self.history}")

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:10]


def matchup_factor(row: Mapping[str, Any], fixture: Mapping[str, Any], cfg: WeightedAverageConfig) -> tuple[float, bool]:
    """(factor, reliable). Neutral (1.0, False) when relative strength is not reliably known."""
    s_team, s_opp = row.get("team_weighted_strength"), fixture.get("opp_weighted_strength")
    if (cfg.uefa_beta == 0 or s_team is None or s_opp is None
            or row.get("team_uefa_missing_ranking") is not False or fixture.get("opp_uefa_missing_ranking") is not False):
        return 1.0, False
    d = (s_team - s_opp) / (s_team + s_opp + cfg.uefa_scale)
    adj = max(-cfg.max_adjustment, min(cfg.max_adjustment, cfg.uefa_beta * d))
    return 1.0 + adj, True


@dataclass
class Priors:
    points_per_appearance: float | None
    appearance_rate: float | None
    exact_appearances: int


def population_priors(training: TrainingData) -> Priors:
    per_app, appeared, candidates = [], 0, 0
    for t in training.targets:
        if t.get("in_feature_universe"):
            candidates += 1
            appeared += bool(t.get("appeared"))
        if t.get("appeared") and t.get("target_quality") in EXACT_APPEARANCE_QUALITIES and t.get("target_points") is not None:
            per_app.append(t["target_points"] / max(1, t.get("matches_played") or 1))
    return Priors(sum(per_app) / len(per_app) if per_app else None, appeared / candidates if candidates else None, len(per_app))


def _history(row: Mapping[str, Any], cfg: WeightedAverageConfig) -> tuple[int, float | None, int, float | None]:
    """(n, current_ppg, n_prev, previous_ppg) under the configured history mode."""
    n, cur = row.get("points_known_apps") or 0, row.get("points_avg_known")
    n_prev, prev = row.get("prev_points_known_apps") or 0, row.get("prev_points_avg_known")
    if cfg.history == "provisional_experiment":
        if row.get("provisional_points_avg") is not None:
            n, cur = row.get("apps") or 0, row["provisional_points_avg"]
        if row.get("prev_provisional_points_avg") is not None:
            n_prev, prev = row.get("prev_apps") or 0, row["prev_provisional_points_avg"]
    return n, (cur if n else None), n_prev, (prev if n_prev else None)


def predict_row(row: Mapping[str, Any], cfg: WeightedAverageConfig, priors: Priors) -> tuple[float | None, str]:
    """(expected points or None, basis label)."""
    n, cur, n_prev, prev = _history(row, cfg)
    has_history = (row.get("apps") or 0) > 0 or (row.get("prev_apps") or 0) > 0
    if not has_history and not cfg.predict_without_player_history:
        return None, "abstain_no_player_history"
    if n_prev >= cfg.prev_min_apps and prev is not None:
        anchor, basis = prev, "previous_season"
    else:
        anchor, basis = priors.points_per_appearance, "population_prior"
    if n and cur is not None:
        base = cur if anchor is None else (n * cur + cfg.k * anchor) / (n + cfg.k)
        basis = f"current+{basis}" if anchor is not None else "current_only"
    elif anchor is None:
        return None, "abstain_no_prior"
    else:
        base = anchor
    fixtures = row.get("fixtures") or ()
    if not fixtures:
        return None, "abstain_no_fixture"
    total = sum(base * matchup_factor(row, f, cfg)[0] for f in fixtures)
    if cfg.availability_scaling:
        p0 = priors.appearance_rate if priors.appearance_rate is not None else 0.0
        m = cfg.availability_smoothing
        total *= ((row.get("apps") or 0) + m * p0) / ((row.get("team_matches_played_before") or 0) + m)
    total = max(0.0, total)
    return (total, basis) if math.isfinite(total) else (None, "abstain_non_finite")


class WeightedAverageUefa:
    """Algorithm 1 with fixed, versioned parameters."""

    is_framework_dummy = False

    def __init__(self, config: WeightedAverageConfig | None = None, name: str = "wa_uefa"):
        self.config = config or WeightedAverageConfig()
        self.name = name
        self.version = f"{ALGORITHM_VERSION}+{self.config.fingerprint}"
        experiments = [x for x in ("provisional history" if self.config.history != "reliable" else "",
                                   "availability scaling" if self.config.availability_scaling else "") if x]
        self.description = (f"Weighted Average + UEFA (k={self.config.k}, beta={self.config.uefa_beta}, "
                            f"max_adj={self.config.max_adjustment})" + (f" EXPERIMENT: {', '.join(experiments)}" if experiments else ""))
        self.priors = Priors(None, None, 0)
        self.fit_summary: dict | None = None

    def fit(self, training: TrainingData) -> None:
        self.priors = population_priors(training)
        self.fit_summary = {"prior_points_per_appearance": self.priors.points_per_appearance,
                            "prior_appearance_rate": self.priors.appearance_rate, "config": asdict(self.config)}

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): predict_row(r, self.config, self.priors)[0] for r in rows}


def _completed_before(training: TrainingData, cutoff) -> set[tuple[int, int]]:
    from datetime import timedelta
    return {(m.season_id, m.round_id) for m in training.matchdays
            if m.last_kickoff + timedelta(hours=RESULT_DELAY_HOURS) <= cutoff}


class CalibratedWeightedAverageUefa:
    """Algorithm 1 whose k and UEFA beta are chosen, at every evaluated matchday, by an inner
    walk-forward over the last `window` training matchdays only (each scored with a prior built from
    matchdays completed before it). The full candidate population with exact targets is the loss."""

    is_framework_dummy = False
    K_GRID = (1.0, 3.0, 5.0, 10.0, 20.0)
    BETA_GRID = (0.0, 0.1, 0.2, 0.4)

    def __init__(self, base: WeightedAverageConfig | None = None, window: int = 8, name: str = "wa_uefa_calibrated"):
        self.base = base or WeightedAverageConfig()
        self.window = window
        self.name = name
        self.version = f"{ALGORITHM_VERSION}-cal+{self.base.fingerprint}-w{window}"
        self.description = f"Weighted Average + UEFA, k in {self.K_GRID} and beta in {self.BETA_GRID} calibrated on the last {window} earlier matchdays"
        self.model = WeightedAverageUefa(self.base)
        self.fit_summary: dict | None = None

    def fit(self, training: TrainingData) -> None:
        candidates = [replace(self.base, k=k, uefa_beta=b) for k in self.K_GRID for b in self.BETA_GRID]
        features_by_md: dict[tuple[int, int], list] = {}
        for r in training.features:
            features_by_md.setdefault((r["season_id"], r["round_id"]), []).append(r)
        targets = {row_key(t): t for t in training.targets}
        inner = [m for m in training.matchdays if (m.season_id, m.round_id) in features_by_md and m.cutoff_at is not None][-self.window:]
        errors = [0.0] * len(candidates)
        counts = [0] * len(candidates)
        for md in inner:
            done = _completed_before(training, md.cutoff_at)
            prior = population_priors(TrainingData(md.cutoff_at, (), (), tuple(t for t in training.targets if (t["season_id"], t["round_id"]) in done)))
            for r in features_by_md[(md.season_id, md.round_id)]:
                t = targets.get(row_key(r))
                if t is None or t["target_quality"] in LOSS_EXCLUDED_QUALITIES or t.get("target_points") is None:
                    continue
                for i, cfg in enumerate(candidates):
                    p, _ = predict_row(r, cfg, prior)
                    if p is not None:
                        errors[i] += abs(p - t["target_points"])
                        counts[i] += 1
        scored = [(errors[i] / counts[i], i) for i in range(len(candidates)) if counts[i]]
        chosen = candidates[min(scored)[1]] if scored else self.base
        self.model = WeightedAverageUefa(chosen, name=self.name)
        self.model.fit(training)
        self.fit_summary = {"chosen_k": chosen.k, "chosen_beta": chosen.uefa_beta, "inner_matchdays": len(inner),
                            "inner_mae": min(scored)[0] if scored else None,
                            "prior_points_per_appearance": self.model.priors.points_per_appearance}

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return self.model.predict(rows)
