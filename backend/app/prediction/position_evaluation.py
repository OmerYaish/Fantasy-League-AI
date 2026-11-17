"""Explicit, read-only comparison of strict and retrospective position policies.

The exploratory subclass reuses v3.0's math, but is a separately named/versioned model.
No retrospective position is labelled as a verified snapshot or copied across seasons.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Mapping, Sequence

from app.scoring.models import Position

from .backtest import BacktestInputs, BacktestIntegrityError, GROUPS, format_report, run_backtest
from .event_based import EXPERIMENTS, EventBased, EventBasedConfig
from .interface import RowKey, TrainingData, row_key
from .registry import MODELS

RETROSPECTIVE_SOURCE = "exploratory_current_season_pool"
WARNING = ("EXPLORATORY / RETROSPECTIVE / UNVERIFIED POSITIONS: current-season pool positions may "
           "postdate prediction cutoffs. These results are NOT fully leakage-free historical performance. "
           "'verified' refers only to target scoring rules, not to the exploratory position inputs.")


@dataclass(frozen=True)
class PoolPosition:
    code: int
    captured_at: datetime | None

    def __post_init__(self):
        if self.code not in set(Position):
            raise ValueError("invalid Sport5 fantasy position")


@dataclass(frozen=True)
class CurrentSeasonPool:
    season_id: int
    positions: Mapping[int, PoolPosition]
    excluded_unknown_positions: int = 0


async def load_current_season_pool(repo) -> CurrentSeasonPool:
    seasons = await repo.documents("seasons", {"is_current": True})
    if len(seasons) != 1:
        raise BacktestIntegrityError("exploratory positions require exactly one current Sport5 season")
    season_id = seasons[0]["id"]
    players = await repo.documents("players", {"season_id": season_id, "in_pool": True})
    positions = {
        p["id"]: PoolPosition(p["position_code"], p.get("synced_at"))
        for p in players if p.get("position_code") in set(Position)
    }
    return CurrentSeasonPool(season_id, positions, len(players) - len(positions))


def retrospective_view(inputs: BacktestInputs, pool: CurrentSeasonPool, *, allow_retrospective_positions: bool = False
                       ) -> tuple[BacktestInputs, dict]:
    if not allow_retrospective_positions:
        raise ValueError("retrospective positions require explicit opt-in")
    features = []
    counts = Counter()
    for row in inputs.features:
        position = pool.positions.get(row["player_id"]) if row["season_id"] == pool.season_id else None
        if EventBased._position_is_pre_cutoff(row):
            features.append(row)
            counts["preserved_pre_cutoff_position"] += 1
        elif position is None:
            features.append(row)
            counts["no_same_season_pool_position"] += 1
        else:
            features.append({
                **row, "position_code": position.code, "position_source": RETROSPECTIVE_SOURCE,
                "exploratory_position_provenance": {
                    "quality": "retrospective_unverified", "source_collection": "players",
                    "pool_season_id": pool.season_id, "captured_at": position.captured_at,
                    "original_position_source": row.get("position_source"),
                    "original_position_code": row.get("position_code"),
                },
            })
            counts["retrospective_position"] += 1
    identity = [(pid, p.code, p.captured_at) for pid, p in sorted(pool.positions.items())]
    fingerprint = hashlib.sha256(json.dumps([pool.season_id, identity], default=str).encode()).hexdigest()
    return replace(inputs, features=features), {
        "warning": WARNING, "pool_season_id": pool.season_id, "pool_players": len(pool.positions),
        "excluded_unknown_pool_positions": pool.excluded_unknown_positions,
        "pool_fingerprint": fingerprint, "feature_counts": dict(sorted(counts.items())),
    }


class ExploratoryEventBased(EventBased):
    is_exploratory = True

    def __init__(self, config: EventBasedConfig | None = None, name: str = "EXP_event_v3_1_pool",
                 *, allow_retrospective_positions: bool = False):
        if not allow_retrospective_positions:
            raise ValueError("exploratory event model requires explicit retrospective-position opt-in")
        super().__init__(config, name)
        self.version = f"3.1-exploratory+{self.config.fingerprint}"
        self.description = f"{self.description}; {WARNING}"

    @staticmethod
    def _position_is_pre_cutoff(row: Mapping[str, Any]) -> bool:
        """Override v3.0's acceptance hook, NOT the position's actual provenance or timestamp."""
        provenance = row.get("exploratory_position_provenance") or {}
        return (EventBased._position_is_pre_cutoff(row)
                or (row.get("position_source") == RETROSPECTIVE_SOURCE
                    and row.get("position_code") in set(Position)
                    and provenance.get("quality") == "retrospective_unverified"
                    and provenance.get("source_collection") == "players"
                    and provenance.get("pool_season_id") == row.get("season_id")))

    def fit(self, training: TrainingData) -> None:
        super().fit(training)
        accepted = self.fit_summary["point_in_time_position_appearances"]
        strict_positions = {row_key(r): r["position_code"] for r in training.features
                            if EventBased._position_is_pre_cutoff(r)}
        strict = sum(a.get("position_code") is not None
                     and strict_positions.get(row_key(a)) == a["position_code"] for a in self.apps)
        self.fit_summary.update({
            "point_in_time_position_appearances": strict,
            "retrospective_position_appearances": accepted - strict,
            "evaluation_mode": "exploratory_retrospective_unverified", "warning": WARNING,
        })

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        predictions = super().predict(rows)
        for row in rows:
            self.explanations[row_key(row)].update({
                "evaluation_mode": "exploratory_retrospective_unverified",
                "position_quality": ("retrospective_unverified" if row.get("position_source") == RETROSPECTIVE_SOURCE
                                     else "pre_cutoff_verified" if EventBased._position_is_pre_cutoff(row) else "unknown"),
                "position_provenance": row.get("exploratory_position_provenance"),
            })
        return predictions


def run_position_evaluation(inputs: BacktestInputs, *, pool: CurrentSeasonPool | None = None,
                            allow_retrospective_positions: bool = False, seasons: list[int] | None = None,
                            top_k_size: int = 11, generated_at: datetime | None = None) -> dict:
    if allow_retrospective_positions and pool is None:
        raise ValueError("exploratory evaluation requires a current-season pool")
    if pool is not None and not allow_retrospective_positions:
        raise ValueError("pool positions supplied without explicit exploratory opt-in")
    references = {n: MODELS[n] for n in ("wa_uefa_v1_1", "rf_uefa_v2_0")}
    strict_models = {**references, **{n: MODELS[n] for n in EXPERIMENTS}}
    strict = run_backtest(inputs, strict_models, seasons, top_k_size, generated_at)
    reports = {"strict": strict}
    overlay = None
    if pool is not None:
        exploratory_inputs, overlay = retrospective_view(inputs, pool, allow_retrospective_positions=True)
        factories = {
            f"EXP_{name.replace('event_v3', 'event_v3_1_pool', 1)}":
                (lambda c, n: lambda: ExploratoryEventBased(c, n, allow_retrospective_positions=True))(
                    config, f"EXP_{name.replace('event_v3', 'event_v3_1_pool', 1)}")
            for name, config in EXPERIMENTS.items()
        }
        reports["exploratory"] = run_backtest(exploratory_inputs, {**references, **factories},
                                             seasons, top_k_size, generated_at)
    populations = {}
    for mode, report in reports.items():
        populations[mode] = {}
        first = report["models"][0]["name"]
        for group in GROUPS:
            eligible = report["aggregate"][first][group]["coverage"]["eligible"]
            common = report["common_population"][group][first]["n"]
            populations[mode][group] = {"eligible": eligible, "common_predicted": common,
                                       "common_coverage": common / eligible if eligible else None}
    result = {
        "report_type": "position_policy_comparison", "strict_is_default": True,
        "allow_retrospective_positions": allow_retrospective_positions,
        "warning": WARNING if allow_retrospective_positions else None,
        "position_overlay": overlay, "comparison_populations": populations, "reports": reports,
    }
    result["comparison_fingerprint"] = hashlib.sha256(json.dumps(result, default=str, sort_keys=True).encode()).hexdigest()
    return result


def format_position_evaluation(result: dict) -> list[str]:
    lines = ["Position-policy comparison (read-only; no dataset or MongoDB writes)"]
    for mode, report in result["reports"].items():
        lines += [f"\n=== {mode.upper()} ===", *format_report(report)]
        lines.append(f"  Comparison population: {json.dumps(result['comparison_populations'][mode], sort_keys=True)}")
        for group, models in report["common_population"].items():
            lines.append(f"  {group} common-population metrics:")
            for name, metrics in models.items():
                lines.append(f"    {name}: {json.dumps(metrics, sort_keys=True)}")
    return lines
