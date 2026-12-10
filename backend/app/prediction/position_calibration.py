"""position_calibration_v1: an optional, research-only position correction of predicted points.

Never applied implicitly: nothing in the prediction pipeline, freezes or API imports this module. A caller must
fit it explicitly on out-of-sample residuals from rounds completed before the evaluated round, and apply it to that
round's predictions. Model outputs, eligibility, positions and appearance probabilities are left unchanged.

Methods (fixed in advance; no tuned hyperparameters):
- `none`: predictions unchanged.
- `additive`: a per-position offset delta.
  - Models with an appearance probability p and conditional points mu: delta = mean(actual - mu) over players who
    appeared, and the corrected expectation is p * (mu + delta).
  - Models without that decomposition (gb_v4): delta = mean(actual - predicted) over all players, added to the
    prediction (no decomposition inputs are invented).
- `multiplicative`: a per-position factor m = sum(actual) / sum(mu) over players who appeared (sum(actual) / sum(predicted)
  over all players without decomposition), applied as p * mu * m or predicted * m. Undefined (no correction) when the
  denominator is not positive.
- `shrinkage`: the additive offset shrunk toward 0 by empirical Bayes across positions. The sampling variance of each
  offset is clustered by round (variance of per-round mean residuals / rounds), so it needs at least two training rounds;
  the prior variance is max(0, mean(delta^2) - mean(se^2)) across positions. With fewer than two rounds, no correction.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean, variance
from typing import Iterable, Mapping

POLICY = "position_calibration_v1"
METHODS = ("none", "additive", "multiplicative", "shrinkage")
POSITIONS = ("GK", "DEF", "MID", "FWD")


@dataclass(frozen=True)
class Residual:
    """One out-of-sample prediction with its verified outcome (from a round completed before the evaluated round)."""
    round_id: int
    position: str
    predicted: float
    actual: float
    appeared: bool
    p: float | None = None
    mu: float | None = None


@dataclass
class Calibration:
    method: str
    decomposed: bool
    params: dict[str, float] = field(default_factory=dict)  # position -> offset or factor
    support: dict[str, dict] = field(default_factory=dict)  # position -> n, rounds, raw estimate, se
    training_rounds: tuple[int, ...] = ()
    policy: str = POLICY

    def apply(self, position: str, predicted: float, p: float | None = None, mu: float | None = None) -> float:
        """Corrected expected points; positions without a parameter are returned unchanged."""
        if self.method == "none" or position not in self.params:
            return predicted
        v = self.params[position]
        if self.decomposed:
            if p is None or mu is None:
                raise ValueError("a decomposed calibration needs the appearance probability and conditional points")
            return p * (mu * v if self.method == "multiplicative" else mu + v)
        return predicted * v if self.method == "multiplicative" else predicted + v

    def as_dict(self) -> dict:
        return {"policy": self.policy, "method": self.method, "decomposed": self.decomposed, "params": self.params,
                "support": self.support, "training_rounds": list(self.training_rounds)}


def fit(residuals: Iterable[Residual], method: str, decomposed: bool, before_round: int | None = None,
        round_order: Mapping[int, int] | None = None) -> Calibration:
    """Fit on residuals only. If `before_round` is given, every residual must come from a round ordered strictly
    before it (`round_order`: round -> chronological index; defaults to the round id), else ValueError."""
    if method not in METHODS:
        raise ValueError(f"unknown method {method}")
    rows = list(residuals)
    if before_round is not None:
        order = round_order or {}
        key = lambda r: order.get(r, r)
        late = sorted({r.round_id for r in rows if key(r.round_id) >= key(before_round)})
        if late:
            raise ValueError(f"residuals from rounds {late} are not before round {before_round}")
    if decomposed:
        rows = [r for r in rows if r.appeared and r.mu is not None]
        base = lambda r: r.mu
    else:
        base = lambda r: r.predicted
    rounds = tuple(sorted({r.round_id for r in rows}))
    cal = Calibration(method, decomposed, training_rounds=rounds)
    if method == "none" or not rows:
        return cal
    by_pos: dict[str, list[Residual]] = defaultdict(list)
    for r in rows:
        by_pos[r.position].append(r)
    raw, se2 = {}, {}
    for pos, rs in by_pos.items():
        if method == "multiplicative":
            denom = sum(base(r) for r in rs)
            if denom > 0:
                raw[pos] = sum(r.actual for r in rs) / denom
        else:
            raw[pos] = mean(r.actual - base(r) for r in rs)
            per_round = defaultdict(list)
            for r in rs:
                per_round[r.round_id].append(r.actual - base(r))
            means = [mean(v) for v in per_round.values()]
            se2[pos] = variance(means) / len(means) if len(means) >= 2 else None
        cal.support[pos] = {"n": len(rs), "rounds": len({r.round_id for r in rs}), "raw": raw.get(pos),
                            "se": se2.get(pos) ** 0.5 if se2.get(pos) is not None else None}
    if method in ("additive", "multiplicative"):
        cal.params = raw
        return cal
    usable = {p: raw[p] for p in raw if se2.get(p) is not None}
    if not usable:
        return cal  # fewer than two training rounds: no correction
    prior = max(0.0, mean(v * v for v in usable.values()) - mean(se2[p] for p in usable))
    for pos, d in usable.items():
        weight = prior / (prior + se2[pos]) if prior + se2[pos] > 0 else 0.0
        cal.params[pos] = d * weight
        cal.support[pos]["shrinkage_weight"] = weight
    cal.support["_prior_variance"] = {"value": prior}
    return cal


__all__ = ["POLICY", "METHODS", "POSITIONS", "Residual", "Calibration", "fit"]
