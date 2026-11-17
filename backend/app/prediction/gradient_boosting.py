"""Algorithm 4: deterministic histogram boosting with fixed, leakage-safe feature policies."""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from importlib.metadata import version
from typing import Any, Mapping, Sequence

from .appearance import AppearanceConfig, AppearanceEstimator
from .backtest import BacktestIntegrityError, GROUPS, RESULT_DELAY, check_feature_rows, target_group
from .gradient_features import FEATURE_VERSION, FeatureEncoder, number, pre_cutoff_pool
from .interface import RowKey, TrainingData, freeze, row_key

ALGORITHM_VERSION = "4.0"


@dataclass(frozen=True)
class GradientBoostingConfig:
    uefa: bool = True
    appearance_features: bool = True
    two_stage: bool = False
    max_iter: int = 80
    learning_rate: float = 0.05
    max_leaf_nodes: int = 15
    max_depth: int = 3
    min_samples_leaf: int = 20
    l2_regularization: float = 10.0
    max_bins: int = 63
    min_training_rows: int = 20
    random_state: int = 0
    appearance_config: AppearanceConfig = field(default_factory=AppearanceConfig)

    def __post_init__(self):
        if (self.max_iter < 1 or self.learning_rate <= 0 or not math.isfinite(self.learning_rate)
                or self.max_leaf_nodes < 2 or self.max_depth < 1 or self.min_samples_leaf < 1
                or self.l2_regularization < 0 or not math.isfinite(self.l2_regularization)
                or not 2 <= self.max_bins <= 255 or self.min_training_rows < 1):
            raise ValueError("invalid gradient boosting configuration")
        if self.two_stage and not self.appearance_features:
            raise ValueError("two-stage experiment requires appearance features")

    @property
    def fingerprint(self) -> str:
        payload = {"config": asdict(self), "feature_version": FEATURE_VERSION}
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:10]


def validate_training(training: TrainingData) -> None:
    days = {(m.season_id, m.round_id): m for m in training.matchdays}
    if any(m.last_kickoff + RESULT_DELAY > training.cutoff_at for m in days.values()):
        raise BacktestIntegrityError("boosting training matchday is not complete before prediction cutoff")
    for collection in (training.features, training.targets):
        identities = [row_key(r) for r in collection]
        if len(identities) != len(set(identities)):
            raise BacktestIntegrityError("duplicate boosting training rows")
        if any((r["season_id"], r["round_id"]) not in days for r in collection):
            raise BacktestIntegrityError("boosting training row outside completed matchdays")
    versions = {r.get("dataset_version") for r in (*training.features, *training.targets)}
    if len(versions) > 1:
        raise BacktestIntegrityError("inconsistent boosting dataset versions")
    for row in training.features:
        md = days[(row["season_id"], row["round_id"])]
        if row.get("cutoff_at") is None or row["cutoff_at"] >= training.cutoff_at:
            raise BacktestIntegrityError("boosting training contains a current/future feature cutoff")
        check_feature_rows([dict(row)], md.cutoff_at, row.get("dataset_version"))


def availability_view(row: Mapping[str, Any]) -> dict:
    """The shared appearance estimator trusts its source label; require its timestamp too."""
    out = dict(row)
    if not pre_cutoff_pool(row, "availability_source"):
        out.update(availability_source="not_captured_before_cutoff", injured_status_code=None,
                   expelled_status_code=None, missing_status_code=None)
    return out


class GradientBoosting:
    is_framework_dummy = False

    def __init__(self, config: GradientBoostingConfig | None = None, name: str = "gb_v4"):
        self.config = config or GradientBoostingConfig()
        self.name = name
        self.version = f"{ALGORITHM_VERSION}+{self.config.fingerprint}"
        self.description = (
            f"Histogram Gradient Boosting; {FEATURE_VERSION}; pre-cutoff-only positions/availability/UEFA; "
            f"UEFA={self.config.uefa}, appearance features={self.config.appearance_features}, "
            f"two stage={self.config.two_stage}; fixed parameters, no random validation split")
        self.encoder: FeatureEncoder | None = None
        self.estimator = None
        self.columns: tuple[int, ...] = ()
        self.intercept_only = False
        self.appearance: AppearanceEstimator | None = None
        self.cutoff = None
        self.fit_summary: dict | None = None
        self.explanations: dict[RowKey, dict] = {}
        self.abstention = "abstain_not_fitted"

    def fit(self, training: TrainingData) -> None:
        from sklearn.dummy import DummyRegressor
        from sklearn.ensemble import HistGradientBoostingRegressor
        from threadpoolctl import threadpool_limits

        self.estimator, self.appearance, self.encoder = None, None, None
        self.columns, self.intercept_only = (), False
        self.explanations = {}
        self.cutoff = training.cutoff_at
        validate_training(training)
        self.encoder = FeatureEncoder(training, uefa=self.config.uefa, appearance=self.config.appearance_features)
        targets = {row_key(t): t for t in training.targets}
        examples, labels = [], []
        qualities, excluded = Counter(), Counter()
        for row in sorted(training.features, key=row_key):
            target = targets.get(row_key(row))
            if target is None:
                excluded["missing_target"] += 1
                continue
            group = target_group(target)
            if group not in GROUPS:
                excluded[group] += 1
                continue
            if self.config.two_stage and target.get("appeared") is not True:
                excluded["not_observed_appearing"] += 1
                continue
            value = number(target["target_points"])
            if not math.isfinite(value):
                raise BacktestIntegrityError("boosting training target is not finite")
            examples.append(row)
            labels.append(value)
            qualities[group] += 1
        matrix = self.encoder.transform(examples)
        self.fit_summary = {
            "feature_version": FEATURE_VERSION, "config": asdict(self.config),
            "feature_names": self.encoder.feature_names, "training_rows": len(examples),
            "training_target_groups": dict(qualities), "excluded_training": dict(sorted(excluded.items())),
            "training_cutoff": training.cutoff_at,
            "libraries": {p: version(p) for p in ("scikit-learn", "numpy", "scipy", "threadpoolctl")},
            "early_stopping": False, "threads": 1,
            "missing_feature_counts": {name: sum(math.isnan(row[i * 2]) for row in matrix)
                                       for i, name in enumerate(self.encoder.raw_names)},
        }
        if self.config.two_stage:
            self.appearance = AppearanceEstimator(self.config.appearance_config)
            contradictory = {row_key(t) for t in training.targets
                             if t.get("appeared") is False and t.get("target_points") not in (None, 0)}
            labelled = tuple(t for t in training.targets
                             if isinstance(t.get("appeared"), bool) and row_key(t) not in contradictory)
            safe = freeze([availability_view(r) for r in training.features])
            self.appearance.fit(replace(training, features=safe, targets=labelled))
            self.fit_summary["appearance_training_rows"] = self.appearance.training_rows
            self.fit_summary["contradictory_nonappearance_labels_excluded"] = len(contradictory)
        self.abstention = ("abstain_insufficient_conditional_targets" if self.config.two_stage
                           else "abstain_insufficient_training_targets")
        if len(examples) < self.config.min_training_rows:
            return
        if self.appearance is not None and self.appearance.overall is None:
            self.abstention = "abstain_no_appearance_labels"
            return
        # Missingness indicators preserve presence information when a numeric column is constant.
        self.columns = tuple(i for i, column in enumerate(zip(*matrix))
                             if len({v for v in column if not math.isnan(v)}) > 1)
        self.intercept_only = not self.columns
        self.fit_summary.update({
            "active_feature_names": [self.encoder.feature_names[i] for i in self.columns],
            "dropped_no_variation_features": [n for i, n in enumerate(self.encoder.feature_names) if i not in self.columns],
            "fit_kind": "intercept_only_no_variable_features" if self.intercept_only else "histogram_gradient_boosting",
        })
        params = {k: getattr(self.config, k) for k in (
            "max_iter", "learning_rate", "max_leaf_nodes", "max_depth", "min_samples_leaf",
            "l2_regularization", "max_bins", "random_state")}
        self.estimator = (DummyRegressor(strategy="mean") if self.intercept_only else
                          HistGradientBoostingRegressor(loss="squared_error", early_stopping=False, **params))
        with threadpool_limits(limits=1):
            self.estimator.fit(self._selected(matrix), labels)
        self.fit_summary["iterations"] = 0 if self.intercept_only else self.estimator.n_iter_

    def _selected(self, matrix: list[list[float]]) -> list[list[float]]:
        return [[1.0] for _ in matrix] if self.intercept_only else [[r[i] for i in self.columns] for r in matrix]

    def _check_rows(self, rows) -> None:
        for row in rows:
            if self.cutoff is None or row.get("cutoff_at") != self.cutoff:
                raise BacktestIntegrityError("boosting prediction row differs from fitted cutoff")

    def predict_appearance(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        self._check_rows(rows)
        return {row_key(r): self.appearance.predict(availability_view(r)) if self.appearance is not None else None
                for r in rows}

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        from threadpoolctl import threadpool_limits

        self._check_rows(rows)
        self.explanations = {}
        if not rows:
            return {}
        # Validate as-of features even when training is too sparse to predict.
        matrix = self.encoder.transform(rows) if self.encoder is not None else None
        if self.estimator is None:
            self.explanations = {row_key(r): {"reason": self.abstention} for r in rows}
            return {row_key(r): None for r in rows}
        with threadpool_limits(limits=1):
            estimates = self.estimator.predict(self._selected(matrix))
        probabilities = self.predict_appearance(rows)
        out = {}
        for row, estimate in zip(rows, estimates):
            p = probabilities[row_key(row)] if self.config.two_stage else 1.0
            if p is None or not math.isfinite(float(estimate)):
                raise BacktestIntegrityError("fitted boosting model returned an invalid prediction")
            raw = float(estimate) * p
            out[row_key(row)] = max(0.0, raw)
            self.explanations[row_key(row)] = {
                "regression_points": float(estimate), "appearance_probability": p if self.config.two_stage else None,
                "conditional_regression": self.config.two_stage, "nonnegative_floor_adjustment": max(0.0, raw) - raw,
                "feature_version": FEATURE_VERSION,
            }
        return out


EXPERIMENTS = {
    "gb_v4": GradientBoostingConfig(),
    "gb_v4_no_uefa": GradientBoostingConfig(uefa=False),
    "gb_v4_no_appearance": GradientBoostingConfig(appearance_features=False),
    "gb_v4_two_stage": GradientBoostingConfig(two_stage=True),
}
