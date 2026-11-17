"""UEFA ten-season club coefficients: snapshot parsing and matching to Sport5 teams. No network access.

UEFA's coefficient API only answers its own web front end (it needs the page's embedded key), so the
ranking is captured from the official page as rendered (see backend/data/uefa/) and loaded from
that snapshot. Only the ten-season coefficient is accepted; five-season data is rejected.

Matching is explicit: each Sport5 team (Hebrew name) has a curated English identity (names + country)
in uefa_clubs.SPORT5_TEAM_IDENTITIES; a team matches only when exactly one UEFA club in that country
has one of those names after normalization. Anything else is reported, never guessed.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError, field_validator

from .uefa_clubs import SPORT5_TEAM_IDENTITIES

TEN_YEAR_COEFFICIENT_TYPE = "UEFA men's club ten-season coefficient"


class UefaSnapshotError(Exception):
    """The snapshot is missing, malformed, or not a ten-season club ranking."""


SEASON_LABEL = re.compile(r"^(\d{4})/(\d{2})$")


def season_label(start_year: int) -> str:
    """2024 -> '2024/25'."""
    return f"{start_year}/{(start_year + 1) % 100:02d}"


class UefaClub(BaseModel):
    uefa_club_id: int
    position: int
    name: str
    country: str
    ten_year_coefficient: float
    association_coefficient: float | None = None
    # False when UEFA shows the association value instead of the club's own ten-season sum (a floor).
    equals_ten_season_sum: bool | None = None
    # Points per season as shown by UEFA ("2024/25" -> 24.5); None where UEFA shows "-" (no participation).
    # Older snapshots captured only the total and leave this unset.
    season_points: dict[str, float | None] | None = None
    # As published alongside the table (snapshots with season columns only).
    official_name: str | None = None
    country_code: str | None = None
    ten_season_points_total: float | None = None  # UEFA's own sum of the season columns, before any floor

    @field_validator("ten_year_coefficient", "association_coefficient", mode="before")
    @classmethod
    def _number(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value in ("", "-"):
                raise ValueError("missing coefficient")
        return value

    @field_validator("season_points", mode="before")
    @classmethod
    def _season_points(cls, value):
        if value is None:
            return None
        out = {}
        for label, points in value.items():
            if not SEASON_LABEL.match(label):
                raise ValueError(f"bad season label {label!r}")
            if isinstance(points, str):
                points = points.strip()
                points = None if points in ("", "-") else float(points)
            out[label] = points
        return out

    @property
    def ten_season_sum(self) -> float | None:
        """The club's own sum of the season columns ("-" counts as no points); None without columns."""
        if self.season_points is None:
            return None
        return round(sum(p or 0.0 for p in self.season_points.values()), 3)

    @property
    def title_bonus_points(self) -> float | None:
        """UEFA total minus the season columns (historical-title points under the 2021-24 rules)."""
        if self.ten_season_points_total is None or self.season_points is None:
            return None
        return round(self.ten_season_points_total - self.ten_season_sum, 3)


class UefaSnapshot(BaseModel):
    coefficient_type: str
    ranking_year: int
    seasons_covered: str
    source_url: str
    page_last_updated: str | None = None
    retrieved_at: datetime
    retrieval_method: str | None = None
    total_clubs_in_ranking: int | None = None
    countries_included: list[str] | None = None
    # Season columns in page order (oldest first); set by snapshots that include per-season points.
    season_columns: list[str] | None = None
    capture_checks: dict | None = None
    clubs: list[UefaClub]

    @property
    def page_last_updated_at(self) -> datetime | None:
        """UEFA's 'Last updated' stamp (dd/mm/yyyy HH:MM, as shown on the page)."""
        if not self.page_last_updated:
            return None
        return datetime.strptime(self.page_last_updated.strip(), "%d/%m/%Y %H:%M")

    @property
    def is_final(self) -> bool:
        """True when the ranking year's last season was over when UEFA last updated the page.

        Ranking year Y ends with season (Y-1)/Y; UEFA closes it on 30 June Y. A page last updated
        before then (e.g. the 2027 page captured in November 2026) still contains in-season points.
        """
        updated = self.page_last_updated_at
        return updated is not None and updated >= datetime(self.ranking_year, 6, 30)

    @field_validator("coefficient_type")
    @classmethod
    def _ten_year_only(cls, value: str) -> str:
        if value != TEN_YEAR_COEFFICIENT_TYPE:
            raise ValueError(f"expected {TEN_YEAR_COEFFICIENT_TYPE!r}, got {value!r}")
        return value


def parse_snapshot(data: dict) -> UefaSnapshot:
    try:
        snapshot = UefaSnapshot.model_validate(data)
    except ValidationError as exc:
        raise UefaSnapshotError(f"invalid UEFA snapshot ({exc.error_count()} errors): {exc.errors()[0]['msg']}") from exc
    ids = [c.uefa_club_id for c in snapshot.clubs]
    if not ids:
        raise UefaSnapshotError("snapshot contains no clubs")
    if len(ids) != len(set(ids)):
        raise UefaSnapshotError("duplicate UEFA club ids in snapshot")
    if snapshot.season_columns is not None:
        _validate_season_columns(snapshot)
    return snapshot


def _validate_season_columns(snapshot: UefaSnapshot) -> None:
    """Ten consecutive seasons ending with (Y-1)/Y; every club has exactly those columns; the shown
    coefficient is either the club's own total or (floor) the association coefficient.

    The club's own total is UEFA's `ten_season_points_total`: the sum of the season columns, plus,
    under the 2021-24 rules (ranking years up to 2023), points for historical titles. That surplus is
    kept as `title_bonus_points`; a total below the season sum is rejected.
    """
    year = snapshot.ranking_year
    expected = [season_label(y) for y in range(year - 10, year)]
    if snapshot.season_columns != expected:
        raise UefaSnapshotError(f"season columns {snapshot.season_columns} are not the ten seasons {expected[0]}-{expected[-1]}")
    for club in snapshot.clubs:
        if club.season_points is None or list(club.season_points) != expected:
            raise UefaSnapshotError(f"club {club.uefa_club_id} does not have the snapshot's season columns")
        own = club.ten_season_sum
        total = club.ten_season_points_total if club.ten_season_points_total is not None else own
        if total < own - 0.0005:
            raise UefaSnapshotError(f"club {club.uefa_club_id}: season columns sum to {own}, above UEFA's total {total}")
        if abs(total - club.ten_year_coefficient) < 0.0005:
            derived = True
        elif club.association_coefficient is not None and abs(club.association_coefficient - club.ten_year_coefficient) < 0.0005 \
                and club.association_coefficient > total:
            derived = False
        else:
            raise UefaSnapshotError(
                f"club {club.uefa_club_id}: coefficient {club.ten_year_coefficient} is neither its own total {total} "
                f"nor the association floor {club.association_coefficient}"
            )
        if club.equals_ten_season_sum is not None and club.equals_ten_season_sum != derived:
            raise UefaSnapshotError(f"club {club.uefa_club_id}: equals_ten_season_sum contradicts its season columns")
        club.equals_ten_season_sum = derived


def load_snapshot(path: Path) -> UefaSnapshot:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise UefaSnapshotError(f"snapshot not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise UefaSnapshotError(f"snapshot is not valid JSON: {path}") from exc
    return parse_snapshot(data)


def normalize(name: str) -> str:
    """Case-, accent- and punctuation-insensitive form: 'Bodø/Glimt' -> 'bodo glimt'."""
    decomposed = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "O").replace("ı", "i"))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", ascii_only.lower()).strip()


MatchStatus = Literal["matched", "unmatched", "ambiguous", "unknown_team"]


@dataclass
class TeamMatch:
    sport5_team_id: int
    sport5_team_name: str | None
    status: MatchStatus
    club: UefaClub | None = None
    reason: str | None = None
    candidates: tuple[int, ...] = ()


def match_team(sport5_team_id: int, sport5_team_name: str | None, snapshot: UefaSnapshot) -> TeamMatch:
    identity = SPORT5_TEAM_IDENTITIES.get(sport5_team_id)
    if identity is None:
        return TeamMatch(sport5_team_id, sport5_team_name, "unknown_team", reason="no curated identity for this Sport5 team")
    if sport5_team_name is not None and sport5_team_name != identity.sport5_name:
        return TeamMatch(sport5_team_id, sport5_team_name, "unknown_team",
                         reason=f"Sport5 name changed (expected {identity.sport5_name!r})")
    names = {normalize(n) for n in identity.names}
    country = normalize(identity.country)
    candidates = [c for c in snapshot.clubs if normalize(c.country) == country and normalize(c.name) in names]
    if not candidates:
        return TeamMatch(sport5_team_id, sport5_team_name, "unmatched", reason=f"no UEFA club named {identity.names} in {identity.country}")
    if len(candidates) > 1:
        return TeamMatch(sport5_team_id, sport5_team_name, "ambiguous", reason="several UEFA clubs match",
                         candidates=tuple(c.uefa_club_id for c in candidates))
    return TeamMatch(sport5_team_id, sport5_team_name, "matched", club=candidates[0])


def match_teams(teams: dict[int, str | None], snapshot: UefaSnapshot) -> list[TeamMatch]:
    """Match every Sport5 team; a UEFA club claimed by two Sport5 teams makes both ambiguous."""
    matches = [match_team(team_id, name, snapshot) for team_id, name in sorted(teams.items())]
    claimed: dict[int, list[TeamMatch]] = {}
    for m in matches:
        if m.club is not None:
            claimed.setdefault(m.club.uefa_club_id, []).append(m)
    for club_id, group in claimed.items():
        if len(group) > 1:
            for m in group:
                m.status, m.reason, m.candidates, m.club = "ambiguous", "UEFA club mapped to several Sport5 teams", (club_id,), None
    return matches
