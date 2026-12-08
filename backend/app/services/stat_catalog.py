"""Sport5 per-round statistics (`statsData`): native identifiers, stable keys and Hebrew labels.

Sport5 sends one component per category as {"Count": n, "Points": p}: `Count` is how often the event happened
(minutes for MinutesPlayed) and `Points` is Sport5's OWN fantasy points for that category. Both are kept as
given: nothing here computes points. Categories Sport5 adds later are kept with their native identifier
(`sport5:<Native>`) and no label, never dropped.

Absent vs zero vs unknown: a category missing from statsData is "not provided" (count None, available
False); a category present with Count 0 is a real zero; a present category whose Count is null stays None.

Participation follows Sport5's own client rule: a player played in the round when OpenLineup.Count > 0 or
SubstituteIn.Count > 0. Both present and zero means he was listed for the match but did not play.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Participation = Literal["played", "did_not_play", "no_data"]


@dataclass(frozen=True)
class StatDefinition:
    key: str  # stable internal identifier (API and frontend use this)
    native: str  # Sport5's statsData identifier
    label: str  # Hebrew display label
    unit: Literal["count", "minutes"] = "count"
    positions: tuple[str, ...] | None = None  # None: every position; otherwise where Sport5 awards it


# Order is the display order. Labels match the frontend's STAT_LABEL (frontend/src/lib/format.ts).
CATALOG: tuple[StatDefinition, ...] = (
    StatDefinition("minutes_played", "MinutesPlayed", "דקות משחק", "minutes"),
    StatDefinition("started", "OpenLineup", "פתח בהרכב"),
    StatDefinition("substituted_in", "SubstituteIn", "נכנס כמחליף"),
    StatDefinition("substituted_out", "SubstituteOut", "הוחלף"),
    StatDefinition("goals", "Goals", "שערים"),
    StatDefinition("assists", "Assists", "בישולים"),
    StatDefinition("clean_sheets", "CleanGames", "שער נקי", positions=("GK", "DEF")),
    StatDefinition("goals_conceded", "GoalsAbsorbed", "ספיגות", positions=("GK", "DEF")),
    StatDefinition("yellow_cards", "YellowCards", "כרטיס צהוב"),
    StatDefinition("red_cards", "RedCards", "כרטיס אדום"),
    StatDefinition("own_goals", "OwnGoals", "שער עצמי"),
    StatDefinition("penalties_missed", "PenaltiesMissed", "החמצת פנדל"),
    StatDefinition("penalties_saved", "PenaltiesStopped", "עצירת פנדל", positions=("GK",)),
    StatDefinition("penalties_conceded", "CausedPenalty", "גרימת פנדל"),
    StatDefinition("penalties_won", "FailedForPenalty", "סחיטת פנדל"),
)
BY_NATIVE = {d.native: d for d in CATALOG}
UNKNOWN_PREFIX = "sport5:"


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def component(raw: Any) -> tuple[int | None, int | None]:
    """(count, official points) of one native component; non-integers stay None (unknown)."""
    if not isinstance(raw, dict):
        return None, None
    return _int(raw.get("Count", raw.get("count"))), _int(raw.get("Points", raw.get("points")))


def normalize(native: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    """Stable-key view of a native statsData object: {key: {native, count, points}}; unknown categories
    become `sport5:<Native>`. None when Sport5 sent no statsData at all."""
    if native is None:
        return None
    out: dict[str, dict[str, Any]] = {}
    for name, raw in native.items():
        count, points = component(raw)
        definition = BY_NATIVE.get(name)
        out[definition.key if definition else UNKNOWN_PREFIX + name] = {"native": name, "count": count, "points": points}
    return out


def unknown_categories(native: dict[str, Any] | None) -> list[str]:
    return sorted(name for name in (native or {}) if name not in BY_NATIVE)


def participation_from_stats(native: dict[str, Any] | None) -> Participation:
    """Sport5's rule: played when OpenLineup or SubstituteIn has a positive count."""
    if not native:
        return "no_data"
    started, _ = component(native.get("OpenLineup"))
    came_on, _ = component(native.get("SubstituteIn"))
    if (started or 0) > 0 or (came_on or 0) > 0:
        return "played"
    if started == 0 and came_on == 0:
        return "did_not_play"
    return "no_data"  # a participation field is missing or not a number


def statistics_complete(native: dict[str, Any] | None, position: str | None) -> bool:
    return bool(native) and all(
        all(value is not None for value in component(native.get(d.native)))
        for d in CATALOG if d.positions is None or position is None or position in d.positions
    )


def category_points_sum(native: dict[str, Any] | None) -> int | None:
    """Sum of Sport5's own per-category points; None when any category's points are unknown."""
    if not native:
        return None
    total = 0
    for raw in native.values():
        _, points = component(raw)
        if points is None:
            return None
        total += points
    return total


def display(native: dict[str, Any] | None, position: str | None) -> list[dict[str, Any]]:
    """Every catalog category (in display order) plus unknown ones, with availability made explicit."""
    rows = []
    for d in CATALOG:
        present = native is not None and d.native in native
        count, points = component(native.get(d.native)) if present else (None, None)
        rows.append({"key": d.key, "native_key": d.native, "label": d.label, "unit": d.unit, "available": present,
                     "count": count, "official_points": points,
                     "applies_to_position": d.positions is None or position is None or position in d.positions})
    for name in unknown_categories(native):
        count, points = component(native[name])
        rows.append({"key": UNKNOWN_PREFIX + name, "native_key": name, "label": None, "unit": "count", "available": True,
                     "count": count, "official_points": points, "applies_to_position": True})
    return rows
