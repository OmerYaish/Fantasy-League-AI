"""Exact decomposition of a prediction error into an appearance part and a points-given-appearance part.

For a player with predicted points `predicted`, predicted appearance probability `p`, predicted points given
appearance `mu`, actual appearance indicator `a` (0 or 1) and actual fantasy points `y`:

    predicted - y = (p - a) * mu            appearance part      A
                  + (a * mu - y)            conditional part     C
                  + (predicted - p * mu)    model gap            G   (0 when the model predicts p * mu)

This is an arithmetic identity for every player, including players who did not appear (then C = -y, which is 0
because a non-appearing player scores nothing in Sport5) and players with zero or negative points. An earlier
analysis wrote C as a * (mu - y); that equals a * mu - y only when (1 - a) * y = 0, so the identity above is used.

Squared errors: mean((A + C + G)^2) = mean(A^2) + mean(C^2) + mean(G^2) + 2 mean(AC) + 2 mean(AG) + 2 mean(CG).
The cross terms are reported, never dropped, and no share of the squared error is attributed to a single part:
such shares are not unique when the cross term is non-zero. Two statements ARE exact counterfactuals:
- with a perfect appearance forecast (p = a, mu unchanged) the error would be C + G, so its mean square is
  mean((C + G)^2);
- with perfect points given appearance for players who appeared (mu = y when a = 1, mu unchanged otherwise) the
  error would be (p - a) * mu' + G with mu' as described, computed directly.
Everything else (for example "appearance errors matter less") is interpretation, labelled as such in reports.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping

IDENTITY_TOLERANCE = 1e-9


@dataclass(frozen=True)
class Decomposition:
    total: float
    appearance: float
    conditional: float
    model_gap: float

    @property
    def residual(self) -> float:
        return self.total - (self.appearance + self.conditional + self.model_gap)


def decompose(predicted: float, p: float, appeared: bool, mu: float, actual: float) -> Decomposition:
    """Exact parts of `predicted - actual` (see the module docstring). Pure."""
    for name, v in (("predicted", predicted), ("p", p), ("mu", mu), ("actual", actual)):
        if v is None or not math.isfinite(v):
            raise ValueError(f"{name} must be a finite number")
    if not 0.0 <= p <= 1.0:
        raise ValueError("p must be a probability")
    a = 1.0 if appeared else 0.0
    return Decomposition(total=predicted - actual, appearance=(p - a) * mu, conditional=a * mu - actual,
                         model_gap=predicted - p * mu)


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def summarize(parts: Iterable[Decomposition], oracle_conditional_totals: Iterable[float] | None = None) -> dict:
    """Means, mean squares and every cross term of a list of decompositions; the identity is checked per row."""
    rows = list(parts)
    if not rows:
        return {"n": 0}
    worst = max(abs(d.residual) for d in rows)
    if worst > IDENTITY_TOLERANCE:
        raise ArithmeticError(f"decomposition identity violated by {worst}")
    A = [d.appearance for d in rows]
    C = [d.conditional for d in rows]
    G = [d.model_gap for d in rows]
    T = [d.total for d in rows]
    out = {
        "n": len(rows), "identity_max_abs_residual": worst,
        "mean_error": _mean(T), "mean_appearance": _mean(A), "mean_conditional": _mean(C), "mean_model_gap": _mean(G),
        "mse": _mean([t * t for t in T]),
        "mean_square_appearance": _mean([x * x for x in A]),
        "mean_square_conditional": _mean([x * x for x in C]),
        "mean_square_model_gap": _mean([x * x for x in G]),
        "cross_appearance_conditional": 2 * _mean([x * y for x, y in zip(A, C)]),
        "cross_appearance_model_gap": 2 * _mean([x * y for x, y in zip(A, G)]),
        "cross_conditional_model_gap": 2 * _mean([x * y for x, y in zip(C, G)]),
        "mse_with_perfect_appearance": _mean([(c + g) ** 2 for c, g in zip(C, G)]),
    }
    if oracle_conditional_totals is not None:
        oc = list(oracle_conditional_totals)
        out["mse_with_perfect_points_given_appearance"] = _mean([x * x for x in oc])
    recomposed = (out["mean_square_appearance"] + out["mean_square_conditional"] + out["mean_square_model_gap"]
                  + out["cross_appearance_conditional"] + out["cross_appearance_model_gap"] + out["cross_conditional_model_gap"])
    if abs(recomposed - out["mse"]) > 1e-6 * max(1.0, out["mse"]):
        raise ArithmeticError("squared-error decomposition does not add up")
    return out


def decompose_predictions(predictions: Mapping[int, Mapping], outcomes: Mapping[int, tuple[bool, float]], ids: Iterable[int]) -> dict:
    """Decompose one model's frozen predictions (`expected_points`, `appearance_probability`,
    `points_given_appearance`) against verified outcomes {player: (appeared, points)} for `ids`. Models without an
    appearance probability are reported as not decomposable (never given a made-up one)."""
    parts, oracle, skipped = [], [], 0
    for pid in sorted(ids):
        r = predictions[pid]
        p, mu = r.get("appearance_probability"), r.get("points_given_appearance")
        if p is None or mu is None:
            skipped += 1
            continue
        appeared, y = outcomes[pid]
        d = decompose(r["expected_points"], p, appeared, mu, y)
        parts.append(d)
        mu_oracle = y if appeared else mu
        oracle.append(r["expected_points"] - p * mu + (p - (1.0 if appeared else 0.0)) * mu_oracle
                      + ((1.0 if appeared else 0.0) * mu_oracle - y))
    if skipped and parts:
        raise ValueError("a model must give an appearance probability for all or none of its predictions")
    if not parts:
        return {"decomposable": False, "n": skipped}
    return {"decomposable": True, **summarize(parts, oracle)}


__all__ = ["Decomposition", "decompose", "summarize", "decompose_predictions"]
