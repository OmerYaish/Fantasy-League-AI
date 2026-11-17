"""Algorithm 2: Recent Form + UEFA.

    expected = P(appear) * sum over the matchday's fixtures of ppa * matchup_factor

P(appear) is Algorithm 1 v1.1's `AppearanceEstimator`, unchanged and with the same configuration, so
models differ only in ppa (expected points given an appearance):

    history  = the player's appearances in earlier completed matchdays of the current season, in
               chronological order (from the walk-forward training targets; verified to reproduce
               pd_v1's pre-cutoff aggregates exactly)
    age_i    = number of the player's later appearances (any point quality) in that history
    w_i      = 0.5 ** (age_i / h)            (h = half-life in appearances; h = None means equal weights)
    W        = sum of w_i over appearances with reliable points (official or reconstructed, never
               provisional); x_i = points / matches played
    ewma     = sum(w_i * x_i) / W
    ppa      = (W * ewma + k * anchor) / (W + k)      if W > 0
             = anchor                                 otherwise
    anchor   = previous-season anchor of v1.1: (n_prev * prev_ppg + k_prev * prior) / (n_prev + k_prev),
               the population prior when there is no reliable previous-season appearance.

With h = None (infinite half-life) ppa equals Algorithm 1 v1.1's. Fallbacks: no appearance this or last
season -> abstain (as v1.1); prior unknown and no reliable points -> abstain; result clamped at 0.
`cross_season=True` (exploratory) runs the EWMA over all earlier synced seasons and anchors on the prior.
The half-life and/or UEFA weight can be selected from grids at every evaluated matchday by an inner
walk-forward over the last `selection_window` training matchdays only.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

from .appearance import AppearanceConfig, AppearanceEstimator
from .interface import RowKey, TrainingData, row_key
from .weighted_average import LOSS_EXCLUDED_QUALITIES, Priors, WeightedAverageConfig, matchup_factor, population_priors
from .weighted_average_v11 import _completed_before, _subset, previous_anchor

ALGORITHM_VERSION = "2.0"
RELIABLE_QUALITIES = frozenset({"official", "reconstructed_validated_rules", "reconstructed_rules_unverified"})


@dataclass(frozen=True)
class RecentFormConfig:
    half_life: float | None = 4.0  # in appearances; None = equal weights (Algorithm 1 v1.1 behaviour)
    half_life_grid: tuple[float | None, ...] | None = None
    k: float = 5.0
    prev_shrinkage: bool = True
    k_prev: float = 5.0
    cross_season: bool = False
    appearance: bool = True
    uefa_beta: float = 0.0
    uefa_beta_grid: tuple[float, ...] | None = None
    selection_window: int = 8
    uefa_scale: float = 10.0
    max_adjustment: float = 0.25
    predict_without_player_history: bool = False
    appearance_config: AppearanceConfig = field(default_factory=AppearanceConfig)

    def __post_init__(self):
        if self.half_life is not None and self.half_life <= 0:
            raise ValueError("half_life must be positive or None")
        if self.half_life_grid is not None and (not self.half_life_grid or any(h is not None and h <= 0 for h in self.half_life_grid)):
            raise ValueError("half_life_grid must be a non-empty tuple of positive values or None")
        if self.uefa_beta_grid is not None and (not self.uefa_beta_grid or min(self.uefa_beta_grid) < 0):
            raise ValueError("uefa_beta_grid must be a non-empty tuple of non-negative weights")
        if self.k < 0 or self.k_prev < 0 or self.uefa_beta < 0 or not 0 <= self.max_adjustment < 1 or self.uefa_scale <= 0:
            raise ValueError(f"invalid configuration {self}")

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:10]

    def uefa(self, beta: float) -> WeightedAverageConfig:
        return WeightedAverageConfig(k=self.k, uefa_beta=beta, uefa_scale=self.uefa_scale, max_adjustment=self.max_adjustment)


@dataclass(frozen=True)
class Appearance:
    order: int  # chronological position of the matchday
    season_id: int
    points_per_match: float | None  # None when the points are not reliable


def build_history(training: TrainingData) -> dict[int, list[Appearance]]:
    """Every player's appearances in the training matchdays, oldest first."""
    order = {(m.season_id, m.round_id): i for i, m in enumerate(training.matchdays)}
    history: dict[int, list[Appearance]] = defaultdict(list)
    for t in training.targets:
        if not t.get("appeared"):
            continue
        reliable = t.get("target_quality") in RELIABLE_QUALITIES and t.get("target_points") is not None
        ppm = t["target_points"] / max(1, t.get("matches_played") or 1) if reliable else None
        history[t["player_id"]].append(Appearance(order[(t["season_id"], t["round_id"])], t["season_id"], ppm))
    for apps in history.values():
        apps.sort(key=lambda a: a.order)
    return history


def ewma(appearances: Sequence[Appearance], half_life: float | None) -> tuple[float, float | None]:
    """(W, weighted mean of reliable points). Age counts every later appearance, reliable or not."""
    total_w = total = 0.0
    for age, a in enumerate(reversed(appearances)):
        if a.points_per_match is None:
            continue
        w = 1.0 if half_life is None else 0.5 ** (age / half_life)
        total_w += w
        total += w * a.points_per_match
    return total_w, (total / total_w if total_w else None)


def form_points_given_appearance(row: Mapping[str, Any], history: Sequence[Appearance], cfg: RecentFormConfig,
                                 half_life: float | None, priors: Priors) -> tuple[float | None, str]:
    has_history = (row.get("apps") or 0) > 0 or (row.get("prev_apps") or 0) > 0
    if not has_history and not cfg.predict_without_player_history:
        return None, "abstain_no_player_history"
    if cfg.cross_season:
        window = list(history)
        anchor, basis = priors.points_per_appearance, "population_prior"
    else:
        window = [a for a in history if a.season_id == row["season_id"]]
        n_prev = row.get("prev_points_known_apps") or 0
        anchor, basis = previous_anchor(n_prev, row.get("prev_points_avg_known") if n_prev else None, priors.points_per_appearance, cfg)
    w, mean = ewma(window, half_life)
    if w > 0:
        if anchor is None:
            return mean, "recent_form_only"
        return (w * mean + cfg.k * anchor) / (w + cfg.k), f"recent_form+{basis}"
    if anchor is None:
        return None, "abstain_no_prior"
    return anchor, basis


class _State:
    """Everything fitted from one TrainingData (shared by prediction and inner selection)."""

    def __init__(self, training: TrainingData, cfg: RecentFormConfig):
        self.priors = population_priors(training)
        self.history = build_history(training)
        self.appearance = AppearanceEstimator(cfg.appearance_config)
        if cfg.appearance:
            self.appearance.fit(training)

    def expected(self, row: Mapping[str, Any], cfg: RecentFormConfig, half_life: float | None, beta: float) -> float | None:
        ppa, _ = form_points_given_appearance(row, self.history.get(row["player_id"], ()), cfg, half_life, self.priors)
        fixtures = row.get("fixtures") or ()
        if ppa is None or not fixtures:
            return None
        uefa = cfg.uefa(beta)
        total = sum(ppa * matchup_factor(row, f, uefa)[0] for f in fixtures)
        if cfg.appearance:
            p = self.appearance.predict(row)
            if p is None:
                return None
            total *= p
        total = max(0.0, total)
        return total if math.isfinite(total) else None


class RecentFormUefa:
    is_framework_dummy = False

    def __init__(self, config: RecentFormConfig | None = None, name: str = "rf_uefa_v2_0"):
        self.config = config or RecentFormConfig()
        self.name = name
        self.version = f"{ALGORITHM_VERSION}+{self.config.fingerprint}"
        c = self.config
        hl = f"half-life selected from {c.half_life_grid}" if c.half_life_grid else f"half-life={c.half_life}"
        uefa = f"beta selected from {c.uefa_beta_grid}" if c.uefa_beta_grid else f"beta={c.uefa_beta}"
        self.description = (f"Recent Form + UEFA v2.0 ({hl}, k={c.k}, appearance={'on' if c.appearance else 'off (diagnostic)'}, "
                            f"{uefa}{', cross-season EWMA' if c.cross_season else ''})")
        self.state: _State | None = None
        self.half_life = c.half_life
        self.beta = c.uefa_beta
        self.fit_summary: dict | None = None

    def fit(self, training: TrainingData) -> None:
        cfg = self.config
        self.state = _State(training, cfg)
        selection = None
        if cfg.half_life_grid or cfg.uefa_beta_grid:
            (self.half_life, self.beta), selection = self._select(training)
        self.fit_summary = {"half_life": self.half_life, "uefa_beta": self.beta, "selection": selection,
                            "prior_points_per_appearance": self.state.priors.points_per_appearance}

    def _select(self, training: TrainingData):
        cfg = self.config
        grid = [(h, b) for h in (cfg.half_life_grid or (cfg.half_life,)) for b in (cfg.uefa_beta_grid or (cfg.uefa_beta,))]
        by_md: dict[tuple[int, int], list] = {}
        for r in training.features:
            by_md.setdefault((r["season_id"], r["round_id"]), []).append(r)
        targets = {row_key(t): t for t in training.targets}
        inner = [m for m in training.matchdays if (m.season_id, m.round_id) in by_md and m.cutoff_at is not None][-cfg.selection_window:]
        err, cnt = defaultdict(float), defaultdict(int)
        for md in inner:
            state = _State(_subset(training, md.cutoff_at, _completed_before(training, md.cutoff_at)), cfg)
            for r in by_md[(md.season_id, md.round_id)]:
                t = targets.get(row_key(r))
                if t is None or t["target_quality"] in LOSS_EXCLUDED_QUALITIES or t.get("target_points") is None:
                    continue
                for i, (h, b) in enumerate(grid):
                    p = state.expected(r, cfg, h, b)
                    if p is not None:
                        err[i] += abs(p - t["target_points"])
                        cnt[i] += 1
        scored = sorted((err[i] / cnt[i], i) for i in cnt)
        # No evidence yet: the first grid entry (listed most conservative first) is used.
        chosen = grid[scored[0][1]] if scored else grid[0]
        return chosen, {"inner_matchdays": len(inner),
                        "mae_by_setting": {f"h={grid[i][0]},b={grid[i][1]}": e for e, i in scored}}

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): self.state.expected(r, self.config, self.half_life, self.beta) for r in rows}

    def predict_appearance(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        if not self.config.appearance:
            return {}
        return {row_key(r): self.state.appearance.predict(r) for r in rows}


HALF_LIFE_GRID: tuple[float | None, ...] = (None, 8.0, 4.0, 2.0, 1.0)  # equal weights first (most conservative)
BETA_GRID = (0.0, 0.05, 0.1)

# Controlled experiments (B-E); A is Algorithm 1 v1.1 (`wa_uefa_v1_1`).
EXPERIMENTS: dict[str, RecentFormConfig] = {
    "rf_v2_no_uefa": RecentFormConfig(half_life_grid=HALF_LIFE_GRID, uefa_beta=0.0),                     # B
    "rf_uefa_v2_0": RecentFormConfig(half_life_grid=HALF_LIFE_GRID, uefa_beta_grid=BETA_GRID),            # C (release)
    "rf_v2_diag_no_appearance": RecentFormConfig(half_life_grid=HALF_LIFE_GRID, appearance=False),        # D (diagnostic)
    "rf_v2_cross_season": RecentFormConfig(half_life_grid=HALF_LIFE_GRID, cross_season=True),              # exploratory
}
for _h in HALF_LIFE_GRID:  # E: fixed half-lives (exploratory sensitivity, evaluated on the full period)
    EXPERIMENTS[f"rf_v2_fixed_h{'inf' if _h is None else f'{_h:g}'}"] = RecentFormConfig(half_life=_h, uefa_beta=0.0)
