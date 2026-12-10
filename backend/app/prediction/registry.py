"""Named model factories available to the backtest CLI."""
from __future__ import annotations

from typing import Callable

from .baselines import DUMMY_MODELS
from .interface import PredictionModel
from .weighted_average import CalibratedWeightedAverageUefa, WeightedAverageConfig, WeightedAverageUefa
from .weighted_average_v11 import ABLATIONS, RELEASE_CONFIG, WeightedAverageUefaV11
from .recent_form import EXPERIMENTS as RF_EXPERIMENTS, RecentFormUefa
from .event_based import EXPERIMENTS as EVENT_EXPERIMENTS, EventBased
from .gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS, GradientBoosting


def _wa(name: str, **params) -> Callable[[], PredictionModel]:
    return lambda: WeightedAverageUefa(WeightedAverageConfig(**params), name=name)


MODELS: dict[str, Callable[[], PredictionModel]] = dict(DUMMY_MODELS)
MODELS["wa_uefa"] = _wa("wa_uefa")  # Algorithm 1, default parameters (k=5, beta=0.2)
MODELS["wa_no_uefa"] = _wa("wa_no_uefa", uefa_beta=0.0)  # same model without the UEFA factor (ablation)
MODELS["wa_uefa_calibrated"] = lambda: CalibratedWeightedAverageUefa()
# Sensitivity grid (fixed parameters).
for _k in CalibratedWeightedAverageUefa.K_GRID:
    for _b in CalibratedWeightedAverageUefa.BETA_GRID:
        MODELS[f"wa_k{_k:g}_b{_b:g}"] = _wa(f"wa_k{_k:g}_b{_b:g}", k=_k, uefa_beta=_b)
# Isolated experiments: never compared as the algorithm itself.
MODELS["EXP_wa_uefa_provisional_history"] = _wa("EXP_wa_uefa_provisional_history", history="provisional_experiment")
MODELS["EXP_wa_uefa_availability"] = _wa("EXP_wa_uefa_availability", availability_scaling=True)
MODELS["EXP_wa_uefa_no_history_prior"] = _wa("EXP_wa_uefa_no_history_prior", predict_without_player_history=True)

# Algorithm 1 version 1.1 (version 1.0 entries above are unchanged).
MODELS["wa_uefa_v1_1"] = lambda: WeightedAverageUefaV11(RELEASE_CONFIG, name="wa_uefa_v1_1")
for _name, _cfg in ABLATIONS.items():
    MODELS[_name] = (lambda c, n: (lambda: WeightedAverageUefaV11(c, name=n)))(_cfg, _name)

# Algorithm 2 (Recent Form + UEFA) version 2.0: controlled experiments B-E; `rf_uefa_v2_0` is the release.
for _name, _cfg in RF_EXPERIMENTS.items():
    MODELS[_name] = (lambda c, n: (lambda: RecentFormUefa(c, name=n)))(_cfg, _name)

for _name, _cfg in EVENT_EXPERIMENTS.items():
    MODELS[_name] = (lambda c, n: (lambda: EventBased(c, name=n)))(_cfg, _name)

for _name, _cfg in GB_EXPERIMENTS.items():
    MODELS[_name] = (lambda c, n: (lambda: GradientBoosting(c, name=n)))(_cfg, _name)

DEFAULT_MODELS = ("dummy_constant_mean", "dummy_player_mean", "wa_uefa", "wa_uefa_v1_1")
RF_COMPARISON = ("dummy_constant_mean", "dummy_player_mean", "wa_uefa_v1_1", "wa11_improved_no_uefa", *RF_EXPERIMENTS)
V11_COMPARISON = ("dummy_constant_mean", "dummy_player_mean", "wa_uefa", "wa_no_uefa", "wa_uefa_v1_1", *ABLATIONS)
EVENT_COMPARISON = ("dummy_constant_mean", "dummy_player_mean", "wa_uefa_v1_1", "rf_uefa_v2_0", *EVENT_EXPERIMENTS)
GB_COMPARISON = ("wa_uefa_v1_1", "rf_uefa_v2_0", *GB_EXPERIMENTS)

# The selected production model for player recommendations (app/prediction/historical_labels.py): the registered
# `gb_v4_two_stage` configuration refitted on historical_labels_v1 regression labels. A separate version; the four
# original models above are unchanged.
from .historical_labels import MODEL_ID as _TSHL_ID, TwoStageHistoricalLabels  # noqa: E402

MODELS[_TSHL_ID] = lambda: TwoStageHistoricalLabels()
