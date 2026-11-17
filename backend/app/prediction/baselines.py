"""Framework dummies: they exist only to exercise the backtesting framework.

They are NOT any of the four planned prediction algorithms (Weighted Average + UEFA, Recent Form + UEFA,
Gradient Boosting, Event-Based) and their results must not be presented as such.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence

from .interface import RowKey, TrainingData, row_key

# Target categories a dummy learns from: exact point values only (never provisional or unavailable).
TRAINABLE_QUALITIES = frozenset({"official", "reconstructed_validated_rules", "reconstructed_rules_unverified", "no_appearance"})


def _trainable(training: TrainingData):
    return [t for t in training.targets if t["target_quality"] in TRAINABLE_QUALITIES and t["target_points"] is not None]


class ConstantMeanDummy:
    """Predicts the mean of all trainable past targets for every player. Abstains with no training data."""

    name = "dummy_constant_mean"
    version = "1"
    description = "Framework test dummy: one constant (mean of earlier exact targets) for everyone"
    is_framework_dummy = True

    def __init__(self) -> None:
        self.mean: float | None = None

    def fit(self, training: TrainingData) -> None:
        values = [t["target_points"] for t in _trainable(training)]
        self.mean = sum(values) / len(values) if values else None

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): self.mean for r in rows}


class PlayerMeanDummy:
    """Predicts each player's own mean of trainable past targets (all earlier matchdays, any season);
    players without any falls back to the global mean. Abstains with no training data."""

    name = "dummy_player_mean"
    version = "1"
    description = "Framework test dummy: player's mean of earlier exact targets, global mean as fallback"
    is_framework_dummy = True

    def __init__(self) -> None:
        self.by_player: dict[int, float] = {}
        self.mean: float | None = None

    def fit(self, training: TrainingData) -> None:
        sums: dict[int, list[float]] = defaultdict(list)
        for t in _trainable(training):
            sums[t["player_id"]].append(t["target_points"])
        self.by_player = {p: sum(v) / len(v) for p, v in sums.items()}
        values = [v for vs in sums.values() for v in vs]
        self.mean = sum(values) / len(values) if values else None

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return {row_key(r): self.by_player.get(r["player_id"], self.mean) for r in rows}


DUMMY_MODELS = {m.name: m for m in (ConstantMeanDummy, PlayerMeanDummy)}
