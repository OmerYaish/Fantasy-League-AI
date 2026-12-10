"""Two-Stage Gradient Boosting with the historical label correction (`gb_v4_two_stage_historical_labels_v1`).

The model selected from the season-12 research (research branches `research/shared-feature-audit` 0daf2a9,
`research/final-historical-features` b1d0e8a, `research/player-recommendation` a406fb8; research identifier
`gb_v4_two_stage__historical_labels_v1`, built there as `ResearchGB("gb_v4_two_stage", "historical_labels_v1")`).

It is the registered `gb_v4_two_stage` configuration, unchanged (features, hyperparameters, `random_state`, the
appearance model), refitted on corrected regression labels. Nothing else: no `verified_points_features_v1`, no
position calibration, no availability gate, no ensemble, no Event v4 change. The four original models are not
touched.

historical_labels_v1 (labels only). Past-season fantasy points are known exactly only when they do not depend on the
player's fantasy position, i.e. for appearances without a goal or clean sheet; the registered models train only on
exact labels, so their past-season regression labels contain no goals or clean sheets (256 of the 258 historical
performances worth 10+ points were excluded). The correction, applied to past-season (rules-unverified) targets:
  - a player with a known fantasy position (`position_code_assumed`: his current pool position, assumed stable
    across seasons as confirmed by the product owner): his provisional points become the regression label;
  - a player without one: his past-season rows leave the regression (the observed labels are a censored subset).
Appearance labels (`appeared`) are untouched, so the Two-Stage appearance model sees exactly the same data, and
season-12 targets (`scoring_rules_verified`) are never changed.

There is no stored binary artifact: like every model in this project the fit is deterministic, and its output is
stored as predictions (app/services/recommendation_predictions.py). Reproducibility is checked against the research
predictions (docs/player-recommendations.md).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace

from .gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS, GradientBoosting
from .interface import TrainingData, freeze

MODEL_ID = "gb_v4_two_stage_historical_labels_v1"
RESEARCH_ID = "gb_v4_two_stage__historical_labels_v1"
BASE_MODEL = "gb_v4_two_stage"
LABEL_POLICY = "historical_labels_v1"


def assumed_position_players(training: TrainingData) -> set[int]:
    """Players whose past-season provisional points could be computed (a current-season pool position exists)."""
    out = {a["player_id"] for a in training.appearances if a.get("position_code_assumed") is not None}
    out |= {r["player_id"] for r in training.features if r.get("position_code_assumed") is not None}
    return out


def relabel_historical(training: TrainingData) -> tuple[TrainingData, dict[str, int]]:
    """historical_labels_v1 applied to the regression labels of past-season targets (see the module docstring)."""
    assumed = assumed_position_players(training)
    out, counts = [], Counter()
    for t in training.targets:
        if t.get("scoring_rules_verified"):
            out.append(t)
            counts["season12_unchanged"] += 1
        elif t["player_id"] not in assumed:
            # target_points None: the row leaves the regression only; `appeared` is kept for the appearance model.
            out.append({**t, "target_points": None, "label_policy": f"{LABEL_POLICY}:excluded_no_assumed_position"})
            counts["excluded_no_assumed_position"] += 1
        elif t.get("target_quality") == "provisional_assumed_position" and t.get("provisional_points") is not None:
            out.append({**t, "target_points": t["provisional_points"], "target_quality": "reconstructed_rules_unverified",
                        "label_policy": f"{LABEL_POLICY}:provisional_assumed_position"})
            counts["provisional_label_used"] += 1
        else:
            out.append(t)
            counts["unchanged"] += 1
    return replace(training, targets=freeze(out)), dict(counts)


class TwoStageHistoricalLabels(GradientBoosting):
    """`gb_v4_two_stage`, same configuration, fitted on historical_labels_v1 regression labels."""

    def __init__(self, name: str = MODEL_ID):
        super().__init__(GB_EXPERIMENTS[BASE_MODEL], name=name)
        self.version = f"{self.version}+{LABEL_POLICY}"
        self.description = "Two-Stage Gradient Boosting with historical label correction (historical_labels_v1)"
        self.relabel_counts: dict[str, int] = {}

    def fit(self, training: TrainingData) -> None:
        relabelled, self.relabel_counts = relabel_historical(training)
        super().fit(relabelled)
        self.fit_summary.update(label_policy=LABEL_POLICY, feature_policy=None, relabel_counts=self.relabel_counts)
