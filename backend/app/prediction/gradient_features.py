"""Versioned, as-of numeric features for boosting; no learned or future-value imputation."""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping

from app.scoring.models import Position

from .backtest import BacktestIntegrityError, RESULT_DELAY
from .interface import TrainingData

FEATURE_VERSION = "gb_pd_v1_safe_v1"
BASE_FIELDS = (
    "points_avg_known", "prev_points_avg_known", "form_last3_points_avg",
    "team_matches_before", "team_goals_for_per_match", "team_goals_against_per_match",
    "team_clean_sheet_rate", "opp_goals_for_per_match_mean", "opp_goals_against_per_match_mean",
    "n_fixtures", "round_index", "is_knockout", "is_final",
)
APPEARANCE_FIELDS = (
    "apps", "starts", "sub_apps", "minutes", "minutes_per_app", "appearance_rate", "start_rate",
    "team_matches_played_before", "form_last3_team_minutes", "form_last3_team_starts",
    "form_last3_team_matches", "points_known_apps", "points_known_sum", "points_coverage",
    "form_last3_points_complete", "prev_apps", "prev_starts", "prev_minutes",
    "prev_points_known_apps", "prev_points_known_sum", "prev_points_coverage",
    "clean_sheets_60", "prev_clean_sheets_60",
)
EVENT_FIELDS = tuple(f"{prefix}{event}_{stat}" for prefix in ("", "prev_")
                     for event in ("goals", "assists") for stat in ("known_sum", "per_90", "coverage"))
UEFA_FIELDS = ("weighted_strength", "uefa_official_coefficient", "uefa_missing_ranking", "uefa_association_floor")


def number(value: Any) -> float:
    if value is None:
        return math.nan
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BacktestIntegrityError("boosting feature/label must be finite numeric data or explicitly missing")
    return float(value)


def pre_cutoff_pool(row: Mapping[str, Any], source: str) -> bool:
    captured = (row.get("provenance") or {}).get("pool_snapshot_synced_at")
    cutoff = row.get("cutoff_at")
    return (row.get(source) == "pool_snapshot_before_cutoff" and isinstance(captured, datetime)
            and isinstance(cutoff, datetime) and captured < cutoff)


class EventPrefixes:
    """Reconstruct only position-independent event evidence, at EACH feature row's own cutoff."""

    def __init__(self, training: TrainingData):
        fixtures = {(f["season_id"], f["id"]): f for f in training.fixtures}
        allowed = {(m.season_id, m.round_id) for m in training.matchdays}
        for f in fixtures.values():
            if ((f["season_id"], f["round_id"]) not in allowed or not f.get("is_finished")
                    or f.get("kickoff") is None or f["kickoff"] + RESULT_DELAY > training.cutoff_at):
                raise BacktestIntegrityError("boosting event history contains an unfinished/out-of-split fixture")
        grouped = defaultdict(list)
        seen = set()
        for a in training.appearances:
            identity = (a["season_id"], a["fixture_id"], a["player_id"])
            if identity in seen:
                raise BacktestIntegrityError("duplicate boosting event appearance")
            seen.add(identity)
            f = fixtures.get(identity[:2])
            if f is None:
                raise BacktestIntegrityError("boosting appearance has no completed training fixture")
            if a.get("appearance_status") in {"uncertain", "rejected"}:
                continue
            minutes = a.get("minutes")
            if minutes is None:
                continue
            if not 0 <= number(minutes) <= 120:
                raise BacktestIntegrityError("boosting event minutes outside supported range")
            values = []
            for event in ("goals", "assists"):
                events = a.get("events") or {}
                value = events.get(event)
                if event == "goals" and events.get("goals_quality") not in {
                    "raw_events", "position_independent_components_only",
                }:
                    value = None
                if event == "assists" and events.get("goals_quality") == "incomplete_or_unvalidated_goal_stream":
                    value = None
                known = value is not None
                if known and (number(value) < 0 or int(value) != value):
                    raise BacktestIntegrityError("boosting event counts must be nonnegative integers")
                values.extend((float(value) if known else 0.0, float(minutes) if known else 0.0, int(known)))
            grouped[(a["season_id"], a["player_id"])].append(
                (f["kickoff"] + RESULT_DELAY, a["fixture_id"], values))
        self.prefixes = {}
        for identity, rows in grouped.items():
            times, totals = [], [[0.0] * 6]
            for at, _, values in sorted(rows):
                times.append(at)
                totals.append([x + y for x, y in zip(totals[-1], values)])
            self.prefixes[identity] = times, totals

    def features(self, row: Mapping[str, Any]) -> dict[str, float]:
        out = {}
        for prefix, season in (("", row["season_id"]), ("prev_", row.get("prev_season_id"))):
            expected_apps = row.get(f"{prefix}apps")
            history = self.prefixes.get((season, row["player_id"]))
            totals = history[1][bisect_right(history[0], row["cutoff_at"])] if history else [0.0] * 6
            for offset, event in enumerate(("goals", "assists")):
                total, minutes, known = totals[offset * 3:offset * 3 + 3]
                empty = expected_apps == 0
                out[f"{prefix}{event}_known_sum"] = total if known or empty else math.nan
                out[f"{prefix}{event}_per_90"] = 90 * total / minutes if minutes else math.nan
                out[f"{prefix}{event}_coverage"] = (min(1.0, known / expected_apps) if expected_apps
                                                   else 1.0 if empty else math.nan)
        return out


class FeatureEncoder:
    def __init__(self, training: TrainingData, *, uefa: bool, appearance: bool):
        self.events = EventPrefixes(training)
        self.uefa, self.appearance = uefa, appearance
        self.raw_names = (*BASE_FIELDS, *EVENT_FIELDS, "home_fraction", "neutral_fraction",
                          *(f"position_{p}" for p in Position),
                          *(APPEARANCE_FIELDS if appearance else ()),
                          *(("injured_status_code", "expelled_status_code", "missing_status_code") if appearance else ()),
                          *((f"{side}_{field}" for side in ("team", "opp") for field in UEFA_FIELDS) if uefa else ()))
        self.feature_names = tuple(name for raw in self.raw_names for name in (raw, f"{raw}__missing"))

    def values(self, row: Mapping[str, Any]) -> dict[str, float]:
        cutoff = row.get("cutoff_at")
        if not isinstance(cutoff, datetime):
            raise BacktestIntegrityError("boosting feature row has no prediction cutoff")
        source = row.get("max_source_kickoff")
        if source is not None and source >= cutoff:
            raise BacktestIntegrityError("boosting feature source at or after its own cutoff")
        out = {k: number(row.get(k)) for k in (*BASE_FIELDS, *(APPEARANCE_FIELDS if self.appearance else ()))}
        out.update(self.events.features(row))
        fixtures = row.get("fixtures") or ()
        for name, field in (("home_fraction", "is_home"), ("neutral_fraction", "neutral_venue_possible")):
            values = [number(f.get(field)) for f in fixtures]
            out[name] = sum(values) / len(values) if values else math.nan
        position = row.get("position_code") if pre_cutoff_pool(row, "position_source") else None
        for p in Position:
            out[f"position_{p}"] = float(position == p) if position in set(Position) else math.nan
        if self.appearance:
            verified = pre_cutoff_pool(row, "availability_source")
            for field in ("injured_status_code", "expelled_status_code", "missing_status_code"):
                out[field] = number(row.get(field)) if verified else math.nan
        if self.uefa:
            for field in UEFA_FIELDS:
                out[f"team_{field}"] = (number(row.get(f"team_{field}"))
                                        if row.get("team_uefa_point_in_time") is True else math.nan)
                values = [number(f.get(f"opp_{field}")) if f.get("opp_uefa_point_in_time") is True else math.nan
                          for f in fixtures]
                # Do not silently average only the known opponents of a multi-fixture matchday.
                out[f"opp_{field}"] = sum(values) / len(values) if values else math.nan
        return out

    def transform(self, rows) -> list[list[float]]:
        matrix = []
        for row in rows:
            values = self.values(row)
            vector = []
            for name in self.raw_names:
                value = values[name]
                vector.extend((value, float(math.isnan(value))))
            matrix.append(vector)
        return matrix
