"""Accuracy and ranking metrics (pure Python, deterministic)."""
from __future__ import annotations

import math
from typing import Sequence


def mae(pred: Sequence[float], actual: Sequence[float]) -> float | None:
    return sum(abs(p - a) for p, a in zip(pred, actual)) / len(pred) if pred else None


def rmse(pred: Sequence[float], actual: Sequence[float]) -> float | None:
    return math.sqrt(sum((p - a) ** 2 for p, a in zip(pred, actual)) / len(pred)) if pred else None


def average_ranks(values: Sequence[float]) -> list[float]:
    """1-based ranks, ties get the mean of the ranks they span."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(pred: Sequence[float], actual: Sequence[float]) -> float | None:
    """Pearson correlation of tie-averaged ranks; None with fewer than 3 rows or a constant side."""
    if len(pred) < 3:
        return None
    rp, ra = average_ranks(pred), average_ranks(actual)
    mp, ma = sum(rp) / len(rp), sum(ra) / len(ra)
    cov = sum((x - mp) * (y - ma) for x, y in zip(rp, ra))
    vp = sum((x - mp) ** 2 for x in rp)
    va = sum((y - ma) ** 2 for y in ra)
    if vp == 0 or va == 0:
        return None
    return cov / math.sqrt(vp * va)


def top_k(pred: Sequence[float], actual: Sequence[float], keys: Sequence, k: int) -> dict | None:
    """Top-k by prediction (ties broken by key, deterministic) against the actual top k.

    precision: share of the predicted top k whose actual points reach the actual k-th best value
    (so ties at the boundary count as hits); capture: actual points of the predicted top k divided
    by the best possible k-player total (None when that total is not positive).
    """
    n = len(pred)
    if n < k or k <= 0:
        return None
    chosen = sorted(range(n), key=lambda i: (-pred[i], keys[i]))[:k]
    best = sorted(actual, reverse=True)[:k]
    threshold = best[-1]
    hits = sum(actual[i] >= threshold for i in chosen)
    total_best = sum(best)
    got = sum(actual[i] for i in chosen)
    return {"k": k, "precision": hits / k, "points": got, "best_points": total_best,
            "capture": got / total_best if total_best > 0 else None}
