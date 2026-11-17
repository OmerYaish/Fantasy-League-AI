"""Shared interface every prediction model implements.

A model is fitted on `TrainingData` (only matchdays completed before the evaluated matchday's cutoff)
and then predicts expected fantasy points for that matchday's feature rows. Returning None for a row
means "no prediction" (it lowers the model's coverage; it is never scored as zero).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any, Mapping, Protocol, Sequence

RowKey = tuple[int, int, int]  # (season_id, round_id, player_id)


def row_key(row: Mapping[str, Any]) -> RowKey:
    return (row["season_id"], row["round_id"], row["player_id"])


@dataclass(frozen=True)
class MatchdayRef:
    season_id: int
    round_id: int
    round_index: int
    cutoff_at: datetime | None  # earliest kickoff (None when the matchday has no feature rows)
    last_kickoff: datetime  # latest kickoff: its results are known only after this


@dataclass(frozen=True)
class TrainingData:
    """Everything a model may learn from for one evaluated matchday (read-only views)."""

    cutoff_at: datetime  # the evaluated matchday's cutoff; every matchday below finished before it
    matchdays: tuple[MatchdayRef, ...]  # chronological
    features: tuple[Mapping[str, Any], ...]
    targets: tuple[Mapping[str, Any], ...]  # every target row of those matchdays, with its target_quality
    fixtures: tuple[Mapping[str, Any], ...] = ()  # completed training fixtures, never upcoming results
    appearances: tuple[Mapping[str, Any], ...] = ()  # per-fixture event facts; historical positions unchanged

    @property
    def is_empty(self) -> bool:
        return not self.targets


def freeze(rows: Sequence[dict]) -> tuple[Mapping[str, Any], ...]:
    return tuple(MappingProxyType(r) for r in rows)


class PredictionModel(Protocol):
    name: str
    version: str
    description: str
    is_framework_dummy: bool  # True only for the baselines that exist to test the framework

    def fit(self, training: TrainingData) -> None: ...

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]: ...
