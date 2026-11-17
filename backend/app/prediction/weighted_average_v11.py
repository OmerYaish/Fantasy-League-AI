"""Algorithm 1, version 1.1: Weighted Average + UEFA with appearance probability and anchor shrinkage.

Version 1.0 (`weighted_average.py`) is left unchanged. Per fixture of the matchday:

    anchor   = (n_prev * prev_ppg + k_prev * prior) / (n_prev + k_prev)      [prev_shrinkage]
             = prev_ppg if n_prev >= 1 else prior                             [version 1.0 rule]
    ppa      = (n * current_ppg + k * anchor) / (n + k)                        points given an appearance
    expected = P(appear) * sum over fixtures of ppa * matchup_factor          [appearance]
             = sum over fixtures of ppa * matchup_factor                       [version 1.0 rule]

n, n_prev count only appearances with reliable (known) points; provisional points are never used.
The prior is the mean points per appearance over exact targets of earlier completed matchdays.
P(appear) comes from `appearance.AppearanceEstimator`, fitted on earlier matchdays only.
The UEFA weight is either fixed (`uefa_beta`) or selected from `uefa_beta_grid` at every evaluated
matchday by an inner walk-forward over the last `selection_window` training matchdays (each scored
with priors and an appearance model fitted on matchdays completed before it).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, replace
from datetime import timedelta
from typing import Any, Mapping, Sequence

from .appearance import AppearanceConfig, AppearanceEstimator
from .interface import RowKey, TrainingData, row_key
from .weighted_average import (
    LOSS_EXCLUDED_QUALITIES,
    RESULT_DELAY_HOURS,
    Priors,
    WeightedAverageConfig,
    matchup_factor,
    population_priors,
)

ALGORITHM_VERSION = "1.1"


@dataclass(frozen=True)
class WeightedAverageV11Config:
    k: float = 5.0
    prev_shrinkage: bool = True
    k_prev: float = 5.0
    appearance: bool = True
    uefa_beta: float = 0.0
    uefa_beta_grid: tuple[float, ...] | None = None  # when set, the weight is selected on earlier matchdays
    selection_window: int = 8
    uefa_scale: float = 10.0
    max_adjustment: float = 0.25
    predict_without_player_history: bool = False
    appearance_config: AppearanceConfig = field(default_factory=AppearanceConfig)

    def __post_init__(self):
        if self.k < 0 or self.k_prev < 0 or self.uefa_beta < 0 or not 0 <= self.max_adjustment < 1 or self.uefa_scale <= 0:
            raise ValueError(f"invalid configuration {self}")
        if self.uefa_beta_grid is not None and (not self.uefa_beta_grid or min(self.uefa_beta_grid) < 0):
            raise ValueError("uefa_beta_grid must be a non-empty tuple of non-negative weights")

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:10]

    def uefa(self, beta: float) -> WeightedAverageConfig:
        """The matchup-factor settings in the form `matchup_factor` expects."""
        return WeightedAverageConfig(k=self.k, uefa_beta=beta, uefa_scale=self.uefa_scale, max_adjustment=self.max_adjustment)


def previous_anchor(n_prev: int, prev_ppg: float | None, prior: float | None, cfg: WeightedAverageV11Config) -> tuple[float | None, str]:
    if cfg.prev_shrinkage:
        if n_prev > 0 and prev_ppg is not None:
            if prior is None:
                return prev_ppg, "previous_season_unshrunk_no_prior"
            return (n_prev * prev_ppg + cfg.k_prev * prior) / (n_prev + cfg.k_prev), "previous_season_shrunk"
        return prior, "population_prior"
    if n_prev >= 1 and prev_ppg is not None:
        return prev_ppg, "previous_season"
    return prior, "population_prior"


def points_given_appearance(row: Mapping[str, Any], cfg: WeightedAverageV11Config, priors: Priors) -> tuple[float | None, str]:
    """Expected points per appearance (before the matchup factor), or None with the reason."""
    has_history = (row.get("apps") or 0) > 0 or (row.get("prev_apps") or 0) > 0
    if not has_history and not cfg.predict_without_player_history:
        return None, "abstain_no_player_history"
    n = row.get("points_known_apps") or 0
    cur = row.get("points_avg_known") if n else None
    n_prev = row.get("prev_points_known_apps") or 0
    prev = row.get("prev_points_avg_known") if n_prev else None
    anchor, basis = previous_anchor(n_prev, prev, priors.points_per_appearance, cfg)
    if n and cur is not None:
        if anchor is None:
            return cur, "current_only"
        return (n * cur + cfg.k * anchor) / (n + cfg.k), f"current+{basis}"
    if anchor is None:
        return None, "abstain_no_prior"
    return anchor, basis


def expected_points(row: Mapping[str, Any], cfg: WeightedAverageV11Config, priors: Priors,
                    appearance: AppearanceEstimator | None, beta: float) -> float | None:
    ppa, _ = points_given_appearance(row, cfg, priors)
    fixtures = row.get("fixtures") or ()
    if ppa is None or not fixtures:
        return None
    uefa = cfg.uefa(beta)
    total = sum(ppa * matchup_factor(row, f, uefa)[0] for f in fixtures)
    if cfg.appearance:
        p = appearance.predict(row) if appearance is not None else None
        if p is None:
            return None
        total *= p
    total = max(0.0, total)
    return total if math.isfinite(total) else None


def _completed_before(training: TrainingData, cutoff) -> set[tuple[int, int]]:
    return {(m.season_id, m.round_id) for m in training.matchdays if m.last_kickoff + timedelta(hours=RESULT_DELAY_HOURS) <= cutoff}


def _subset(training: TrainingData, cutoff, done: set) -> TrainingData:
    return TrainingData(cutoff, tuple(m for m in training.matchdays if (m.season_id, m.round_id) in done),
                        tuple(r for r in training.features if (r["season_id"], r["round_id"]) in done),
                        tuple(t for t in training.targets if (t["season_id"], t["round_id"]) in done))


class WeightedAverageUefaV11:
    is_framework_dummy = False

    def __init__(self, config: WeightedAverageV11Config | None = None, name: str = "wa_uefa_v1_1"):
        self.config = config or WeightedAverageV11Config()
        self.name = name
        self.version = f"{ALGORITHM_VERSION}+{self.config.fingerprint}"
        c = self.config
        uefa = f"beta selected from {c.uefa_beta_grid}" if c.uefa_beta_grid else f"beta={c.uefa_beta}"
        self.description = (f"Weighted Average + UEFA v1.1 (k={c.k}, appearance={'on' if c.appearance else 'off'}, "
                            f"prev shrinkage={'k_prev=' + str(c.k_prev) if c.prev_shrinkage else 'off'}, {uefa})")
        self.priors = Priors(None, None, 0)
        self.appearance = AppearanceEstimator(c.appearance_config)
        self.beta = c.uefa_beta
        self.fit_summary: dict | None = None

    def fit(self, training: TrainingData) -> None:
        cfg = self.config
        self.priors = population_priors(training)
        self.appearance = AppearanceEstimator(cfg.appearance_config)
        if cfg.appearance:
            self.appearance.fit(training)
        selection = None
        if cfg.uefa_beta_grid:
            self.beta, selection = self._select_beta(training)
        self.fit_summary = {"prior_points_per_appearance": self.priors.points_per_appearance,
                            "appearance_training_rows": self.appearance.training_rows,
                            "appearance_overall_rate": self.appearance.overall,
                            "uefa_beta": self.beta, "uefa_selection": selection}

    def _select_beta(self, training: TrainingData) -> tuple[float, dict]:
        cfg = self.config
        grid = cfg.uefa_beta_grid
        by_md: dict[tuple[int, int], list] = {}
        for r in training.features:
            by_md.setdefault((r["season_id"], r["round_id"]), []).append(r)
        targets = {row_key(t): t for t in training.targets}
        inner = [m for m in training.matchdays if (m.season_id, m.round_id) in by_md and m.cutoff_at is not None][-cfg.selection_window:]
        err = {b: 0.0 for b in grid}
        cnt = {b: 0 for b in grid}
        for md in inner:
            sub = _subset(training, md.cutoff_at, _completed_before(training, md.cutoff_at))
            priors = population_priors(sub)
            app = AppearanceEstimator(cfg.appearance_config)
            if cfg.appearance:
                app.fit(sub)
            for r in by_md[(md.season_id, md.round_id)]:
                t = targets.get(row_key(r))
                if t is None or t["target_quality"] in LOSS_EXCLUDED_QUALITIES or t.get("target_points") is None:
                    continue
                for b in grid:
                    p = expected_points(r, cfg, priors, app, b)
                    if p is not None:
                        err[b] += abs(p - t["target_points"])
                        cnt[b] += 1
        scored = sorted((err[b] / cnt[b], b) for b in grid if cnt[b])
        chosen = scored[0][1] if scored else min(grid)  # no evidence: the smallest (most neutral) weight
        return chosen, {"inner_matchdays": len(inner), "mae_by_beta": {str(b): e for e, b in scored}}

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): expected_points(r, self.config, self.priors, self.appearance, self.beta) for r in rows}

    def predict_appearance(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        if not self.config.appearance:
            return {}
        return {row_key(r): self.appearance.predict(r) for r in rows}


# Ablations (fixed, reproducible configurations). "original" = version 1.0 behaviour: k=5, beta=0.2.
ABLATIONS: dict[str, WeightedAverageV11Config] = {
    "wa11_original_rules": WeightedAverageV11Config(prev_shrinkage=False, appearance=False, uefa_beta=0.2),
    "wa11_plus_appearance": WeightedAverageV11Config(prev_shrinkage=False, appearance=True, uefa_beta=0.2),
    "wa11_plus_shrinkage": WeightedAverageV11Config(prev_shrinkage=True, appearance=False, uefa_beta=0.2),
    "wa11_plus_both": WeightedAverageV11Config(prev_shrinkage=True, appearance=True, uefa_beta=0.2),
    "wa11_improved_uefa_b0.05": WeightedAverageV11Config(uefa_beta=0.05),
    "wa11_improved_uefa_b0.1": WeightedAverageV11Config(uefa_beta=0.1),
    "wa11_improved_no_uefa": WeightedAverageV11Config(uefa_beta=0.0),
}
# Release candidate: both improvements, UEFA weight chosen on earlier matchdays from {0, 0.05, 0.1}.
RELEASE_CONFIG = WeightedAverageV11Config(uefa_beta_grid=(0.0, 0.05, 0.1))
