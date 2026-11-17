"""Appearance probability: P(player appears in the matchday), from pre-cutoff information only.

Three explainable steps:

1. Smoothed season appearance rate
       season_rate = (apps + m * segment_rate) / (team_matches_before + m)
   where segment_rate is the observed appearance rate, in the training data, of candidates with the
   same history segment (this and/or last season / none). A player whose team has played no match yet
   gets the segment rate.
2. Calibration table: the observed appearance frequency in the training data for the bucket
   (season-rate band, recent-minutes band, previous-season appearances band), Beta-smoothed toward
   the season-rate band, which is smoothed toward the overall rate.
3. Availability: only flags from a Sport5 pool snapshot taken before the cutoff count. Expelled or
   stale/removed (missing_status 2) -> lower bound; injured -> multiplied by `injured_multiplier`.

The result is clamped to [p_min, p_max]. With no training data the estimator returns None.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Mapping

from .backtest import history_segment
from .interface import TrainingData, row_key

SEASON_EDGES = (0.1, 0.3, 0.5, 0.7, 0.9)  # bands: <0.1, 0.1-0.3, ..., >=0.9


@dataclass(frozen=True)
class AppearanceConfig:
    season_smoothing: float = 3.0  # m: pseudo-matches at the segment rate
    table_smoothing: float = 10.0  # Beta pseudo-count toward the parent bucket
    injured_multiplier: float = 0.5
    p_min: float = 0.01
    p_max: float = 0.99

    def __post_init__(self):
        if not (self.season_smoothing > 0 and self.table_smoothing > 0 and 0 <= self.injured_multiplier <= 1
                and 0 <= self.p_min < self.p_max <= 1):
            raise ValueError(f"invalid appearance configuration {self}")


def season_band(rate: float) -> int:
    return sum(rate >= e for e in SEASON_EDGES)


def recent_band(row: Mapping[str, Any]) -> str:
    n3 = row.get("form_last3_team_matches") or 0
    if not n3:
        return "no_recent_matches"
    share = (row.get("form_last3_team_minutes") or 0) / (90 * n3)
    starts = (row.get("form_last3_team_starts") or 0) / n3
    if share == 0:
        return "no_minutes"
    if starts >= 2 / 3:
        return "regular_starter"
    return "low_minutes" if share < 1 / 3 else "rotation"


def previous_band(row: Mapping[str, Any]) -> str:
    n = row.get("prev_apps") or 0
    return "prev_0" if n == 0 else "prev_1_2" if n <= 2 else "prev_3_5" if n <= 5 else "prev_6plus"


def appearance_label(target: Mapping[str, Any]) -> bool | None:
    """Observed appearance, or None when the label is doubtful (incomplete lineup)."""
    if target.get("target_quality") == "no_appearance_lineup_incomplete":
        return None
    return bool(target.get("appeared"))


class AppearanceEstimator:
    def __init__(self, config: AppearanceConfig | None = None):
        self.config = config or AppearanceConfig()
        self.overall: float | None = None
        self.segment_rates: dict[str, float] = {}
        self.band_rates: dict[int, float] = {}
        self.cell_rates: dict[tuple, float] = {}
        self.training_rows = 0

    # --- fitting --------------------------------------------------------------------------------
    def fit(self, training: TrainingData) -> None:
        targets = {row_key(t): t for t in training.targets}
        labelled = []
        for r in training.features:
            t = targets.get(row_key(r))
            y = appearance_label(t) if t is not None else None
            if y is not None:
                labelled.append((r, y))
        self.training_rows = len(labelled)
        if not labelled:
            self.overall = None
            return
        a = self.config.table_smoothing
        self.overall = sum(y for _, y in labelled) / len(labelled)
        seg = Counter(), Counter()
        for r, y in labelled:
            s = history_segment(r)
            seg[0][s] += 1
            seg[1][s] += y
        self.segment_rates = {s: (seg[1][s] + a * self.overall) / (seg[0][s] + a) for s in seg[0]}
        band, cell = (Counter(), Counter()), (Counter(), Counter())
        for r, y in labelled:
            b = season_band(self.season_rate(r))
            key = (b, recent_band(r), previous_band(r))
            band[0][b] += 1
            band[1][b] += y
            cell[0][key] += 1
            cell[1][key] += y
        self.band_rates = {b: (band[1][b] + a * self.overall) / (band[0][b] + a) for b in band[0]}
        self.cell_rates = {k: (cell[1][k] + a * self.band_rates[k[0]]) / (cell[0][k] + a) for k in cell[0]}

    # --- prediction -----------------------------------------------------------------------------
    def season_rate(self, row: Mapping[str, Any]) -> float:
        seg = self.segment_rates.get(history_segment(row), self.overall or 0.0)
        m = self.config.season_smoothing
        return ((row.get("apps") or 0) + m * seg) / ((row.get("team_matches_played_before") or 0) + m)

    def explain(self, row: Mapping[str, Any]) -> dict | None:
        if self.overall is None:
            return None
        rate = self.season_rate(row)
        b = season_band(rate)
        key = (b, recent_band(row), previous_band(row))
        p = self.cell_rates.get(key, self.band_rates.get(b, self.overall))
        availability = "not_used"
        if row.get("availability_source") == "pool_snapshot_before_cutoff":
            if row.get("expelled_status_code") == 1 or row.get("missing_status_code") == 2:
                p, availability = self.config.p_min, "unavailable"
            elif row.get("injured_status_code") == 1:
                p, availability = p * self.config.injured_multiplier, "injured"
            else:
                availability = "available"
        p = min(self.config.p_max, max(self.config.p_min, p))
        return {"probability": p, "season_rate": rate, "bucket": key, "availability": availability}

    def predict(self, row: Mapping[str, Any]) -> float | None:
        e = self.explain(row)
        return None if e is None else e["probability"]
