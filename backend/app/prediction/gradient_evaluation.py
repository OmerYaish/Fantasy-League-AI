"""Read-only Algorithm 4 comparison; zero-coverage strict events never erase the primary cohort."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from .backtest import BacktestInputs, format_report, run_backtest
from .gradient_boosting import EXPERIMENTS
from .position_evaluation import (
    WARNING, CurrentSeasonPool, ExploratoryEventBased, retrospective_view,
)
from .registry import GB_COMPARISON, MODELS


def run_gradient_evaluation(inputs: BacktestInputs, *, pool: CurrentSeasonPool | None = None,
                            allow_retrospective_positions: bool = False, seasons: list[int] | None = None,
                            top_k_size: int = 11, generated_at: datetime | None = None) -> dict:
    if allow_retrospective_positions != (pool is not None):
        raise ValueError("exploratory event comparison requires both explicit opt-in and a current-season pool")
    factories = {name: MODELS[name] for name in GB_COMPARISON}
    reports = {
        "primary": run_backtest(inputs, factories, seasons, top_k_size, generated_at),
        "strict_event": run_backtest(inputs, {"event_v3": MODELS["event_v3"]}, seasons, top_k_size, generated_at),
    }
    overlay = None
    if pool is not None:
        viewed, overlay = retrospective_view(inputs, pool, allow_retrospective_positions=True)
        exploratory = {
            **factories,
            "EXP_event_v3_1_pool": lambda: ExploratoryEventBased(allow_retrospective_positions=True),
        }
        reports["exploratory"] = run_backtest(viewed, exploratory, seasons, top_k_size, generated_at)
    result = {
        "report_type": "gradient_boosting_comparison", "reports": reports,
        "allow_retrospective_positions": allow_retrospective_positions,
        "position_overlay": overlay, "exploratory_warning": WARNING if pool is not None else None,
        "experiments": list(EXPERIMENTS), "selection": "fixed in advance; no tuning or feature selection on evaluation rounds",
        "comparison_policy": "primary common population excludes strict event; exploratory common population includes EXP event",
    }
    result["comparison_fingerprint"] = hashlib.sha256(
        json.dumps(result, default=str, sort_keys=True).encode()).hexdigest()
    return result


def format_gradient_evaluation(result: dict) -> list[str]:
    lines = ["Gradient Boosting comparison (read-only; fixed configurations)"]
    for mode, report in result["reports"].items():
        lines += [f"\n=== {mode.upper()} ===", *format_report(report)]
        for group, models in report["common_population"].items():
            lines.append(f"  {group} common-population metrics:")
            for name, metrics in models.items():
                lines.append(f"    {name}: {json.dumps(metrics, sort_keys=True)}")
    return lines
