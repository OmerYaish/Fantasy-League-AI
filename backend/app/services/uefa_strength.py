"""Pre-season UEFA club strength for every Sport5 team of every synced season (manual,
`python -m app.cli sync-uefa-history`).

Inputs are final UEFA ten-season rankings captured with their per-season columns
(backend/data/uefa/ten_year_rankings/*_seasons.json). For a target season starting in year Y, only the
ranking of year Y is used: it closes with season (Y-1)/Y, i.e. it contains only seasons completed
before the target season starts. A ranking that is not final (e.g. the 2027 ranking captured during
2026/27) is never used, and no other source (the older `uefa_club_coefficients` collection or its
snapshot) is read.

Two values are kept apart:
- the official ten-season coefficient exactly as UEFA shows it (own total, or the association floor);
- our three-season weighted strength: 50% of the last completed season, 30% of the one before, 20% of
  the one before that, from the club's season columns ("-" = no UEFA participation = 0 points).

A club absent from the ranking earned no UEFA points in its ten seasons: its official coefficient is
not published (None), its weighted strength is 0 and it is flagged `absent_from_ranking`.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.ingestion.uefa import UefaSnapshot, load_snapshot, match_team, normalize, season_label
from app.ingestion.uefa_clubs import SPORT5_SAME_CLUB, SPORT5_TEAM_IDENTITIES
from app.repositories.fantasy import FantasyRepository, WriteCounts

SNAPSHOTS_COLLECTION = "uefa_ranking_snapshots"
RANKINGS_COLLECTION = "uefa_club_rankings"
STRENGTH_COLLECTION = "uefa_club_strength_preseason"

FEATURE_VERSION = "uefa_preseason_v1"
WEIGHTED_FORMULA = "w3_50_30_20"
WEIGHTS = (0.5, 0.3, 0.2)  # most recent completed season first


class UefaStrengthError(Exception):
    """Inputs cannot produce leak-free, unambiguous pre-season values; nothing was written."""


@dataclass
class LoadedSnapshot:
    snapshot: UefaSnapshot
    file_name: str
    sha256: str


def load_ranking_snapshots(directory: Path) -> dict[int, LoadedSnapshot]:
    """Every `*_seasons.json` snapshot in `directory`, one per ranking year."""
    loaded: dict[int, LoadedSnapshot] = {}
    for path in sorted(directory.glob("*_seasons.json")):
        body = path.read_bytes()
        snap = load_snapshot(path)
        if snap.season_columns is None:
            raise UefaStrengthError(f"{path.name} has no season columns")
        if snap.ranking_year in loaded:
            raise UefaStrengthError(f"two snapshots for ranking year {snap.ranking_year}")
        loaded[snap.ranking_year] = LoadedSnapshot(snap, path.name, hashlib.sha256(body).hexdigest())
    return loaded


def identity_version() -> str:
    """Hash of the curated identities, so stored values name the mapping they were built with."""
    data = {str(k): [v.sport5_name, v.country, list(v.names)] for k, v in sorted(SPORT5_TEAM_IDENTITIES.items())}
    data["same_club"] = {str(k): v for k, v in sorted(SPORT5_SAME_CLUB.items())}
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def weighted_strength(season_points: dict[str, float | None], target_start_year: int) -> tuple[float, list[dict]]:
    """50/30/20 over the three seasons completed before the target season."""
    used = []
    for offset, weight in zip((1, 2, 3), WEIGHTS):
        label = season_label(target_start_year - offset)
        if label not in season_points:
            raise UefaStrengthError(f"season {label} missing from the club's columns")
        points = season_points[label]
        used.append({"season": label, "weight": weight, "points": points, "participated": points is not None})
    return round(sum(u["weight"] * (u["points"] or 0.0) for u in used), 4), used


def _check_preseason_snapshot(loaded: LoadedSnapshot, target_start_year: int) -> None:
    """The only allowed snapshot: ranking year == target start year, final, ending before the target season."""
    snap = loaded.snapshot
    target = season_label(target_start_year)
    if snap.ranking_year != target_start_year:
        raise UefaStrengthError(f"ranking {snap.ranking_year} cannot serve season {target}")
    if not snap.is_final:
        raise UefaStrengthError(f"ranking {snap.ranking_year} is not final (last updated {snap.page_last_updated})")
    if snap.season_columns[-1] != season_label(target_start_year - 1) or target in snap.season_columns:
        raise UefaStrengthError(f"ranking {snap.ranking_year} contains seasons not completed before {target}")


@dataclass
class SeasonTeams:
    sport5_season_id: int
    start_year: int
    teams: dict[int, str | None]  # Sport5 team id -> Sport5 name


@dataclass
class StrengthBuild:
    docs: list[dict]
    unavailable: list[str] = field(default_factory=list)  # target seasons without a usable ranking
    problems: list[str] = field(default_factory=list)


def build_preseason_strength(snapshots: dict[int, LoadedSnapshot], seasons: list[SeasonTeams]) -> StrengthBuild:
    build = StrengthBuild(docs=[])
    version = identity_version()
    club_of_team: dict[int, set[int]] = defaultdict(set)
    # A team's UEFA identity must be the same in every snapshot it appears in.
    for loaded in snapshots.values():
        for season in seasons:
            for team_id, name in season.teams.items():
                m = match_team(team_id, name, loaded.snapshot)
                if m.status in ("ambiguous", "unknown_team"):
                    build.problems.append(f"team {team_id} ({name}) {m.status} in ranking {loaded.snapshot.ranking_year}: {m.reason}")
                elif m.club is not None:
                    club_of_team[team_id].add(m.club.uefa_club_id)
    for team_id, clubs in club_of_team.items():
        if len(clubs) > 1:
            build.problems.append(f"team {team_id} matches different UEFA clubs across rankings: {sorted(clubs)}")
    teams_of_club: dict[int, set[int]] = defaultdict(set)
    for team_id, clubs in club_of_team.items():
        for c in clubs:
            teams_of_club[c].add(team_id)
    for club_id, team_ids in teams_of_club.items():
        canonical = {SPORT5_SAME_CLUB.get(t, t) for t in team_ids}
        if len(canonical) > 1:
            build.problems.append(f"UEFA club {club_id} claimed by Sport5 teams {sorted(team_ids)} not declared as the same club")
    all_teams = {t for s in seasons for t in s.teams}
    if never := sorted(t for t in all_teams if t not in club_of_team):
        build.problems.append(f"teams found in no ranking: {never}")
    if build.problems:
        return build

    for season in seasons:
        target = season_label(season.start_year)
        loaded = snapshots.get(season.start_year)
        if loaded is None:
            build.unavailable.append(f"season {season.sport5_season_id} ({target}): no ranking {season.start_year} captured")
            continue
        _check_preseason_snapshot(loaded, season.start_year)
        snap = loaded.snapshot
        by_id = {c.uefa_club_id: c for c in snap.clubs}
        association = {normalize(c.country): c.association_coefficient for c in snap.clubs}
        for team_id, name in sorted(season.teams.items()):
            identity = SPORT5_TEAM_IDENTITIES[team_id]
            (uefa_club_id,) = club_of_team[team_id]
            club = by_id.get(uefa_club_id)
            doc = {
                "sport5_season_id": season.sport5_season_id,
                "target_season": target,
                "sport5_team_id": team_id,
                "sport5_team_name": name,
                "canonical_sport5_team_id": SPORT5_SAME_CLUB.get(team_id, team_id),
                "uefa_club_id": uefa_club_id,
                "uefa_country": identity.country,
                "feature_version": FEATURE_VERSION,
                "identity_version": version,
                "ranking_year": snap.ranking_year,
                "as_of": snap.page_last_updated_at,
                "seasons_covered": snap.seasons_covered,
                "snapshot_file": loaded.file_name,
                "snapshot_sha256": loaded.sha256,
                "source_url": snap.source_url,
                "retrieved_at": snap.retrieved_at,
                "weighted_formula": WEIGHTED_FORMULA,
            }
            if club is None:
                doc.update({
                    "ranking_presence": "absent_from_ranking",
                    "uefa_club_name": None,
                    "official_ten_year_coefficient": None,  # not published for clubs outside the ranking
                    "official_ten_season_points_total": None,
                    "association_coefficient": association.get(normalize(identity.country)),
                    "association_floor_applied": None,
                    "title_bonus_points": None,
                    "season_points": None,
                    "weighted_strength": 0.0,
                    "weighted_seasons": [
                        {"season": season_label(season.start_year - o), "weight": w, "points": None, "participated": False}
                        for o, w in zip((1, 2, 3), WEIGHTS)
                    ],
                    "seasons_participated_last3": 0,
                })
            else:
                strength, used = weighted_strength(club.season_points, season.start_year)
                doc.update({
                    "ranking_presence": "ranked",
                    "uefa_club_name": club.name,
                    "uefa_position": club.position,
                    "official_ten_year_coefficient": club.ten_year_coefficient,
                    "official_ten_season_points_total": club.ten_season_points_total,
                    "association_coefficient": club.association_coefficient,
                    "association_floor_applied": not club.equals_ten_season_sum,
                    "title_bonus_points": club.title_bonus_points,
                    "season_points": club.season_points,
                    "weighted_strength": strength,
                    "weighted_seasons": used,
                    "seasons_participated_last3": sum(u["participated"] for u in used),
                })
            build.docs.append(doc)
    return build


def snapshot_documents(snapshots: dict[int, LoadedSnapshot]) -> tuple[list[dict], list[dict]]:
    meta, rows = [], []
    for year, loaded in sorted(snapshots.items()):
        s = loaded.snapshot
        meta.append({
            "ranking_year": year, "snapshot_sha256": loaded.sha256, "snapshot_file": loaded.file_name,
            "coefficient_type": s.coefficient_type, "seasons_covered": s.seasons_covered, "season_columns": s.season_columns,
            "source_url": s.source_url, "page_last_updated": s.page_last_updated, "page_last_updated_at": s.page_last_updated_at,
            "retrieved_at": s.retrieved_at, "retrieval_method": s.retrieval_method, "is_final": s.is_final,
            "total_clubs_in_ranking": len(s.clubs), "capture_checks": s.capture_checks,
        })
        for c in s.clubs:
            rows.append({
                "ranking_year": year, "snapshot_sha256": loaded.sha256, "uefa_club_id": c.uefa_club_id,
                "position": c.position, "name": c.name, "official_name": c.official_name, "country": c.country,
                "country_code": c.country_code, "ten_year_coefficient": c.ten_year_coefficient,
                "ten_season_points_total": c.ten_season_points_total, "ten_season_sum": c.ten_season_sum,
                "title_bonus_points": c.title_bonus_points, "association_coefficient": c.association_coefficient,
                "association_floor_applied": not c.equals_ten_season_sum, "season_points": c.season_points,
                "is_final": s.is_final,
            })
    return meta, rows


@dataclass
class UefaHistorySummary:
    build: StrengthBuild
    snapshots: dict[int, LoadedSnapshot]
    written: dict[str, WriteCounts] = field(default_factory=dict)
    dry_run: bool = False

    def format(self) -> str:
        out = ["UEFA pre-season club strength" + (" (dry run, nothing written)" if self.dry_run else "")]
        for year, l in sorted(self.snapshots.items()):
            s = l.snapshot
            out.append(f"  ranking {year}  {s.seasons_covered}  {len(s.clubs)} clubs  "
                       f"{'final' if s.is_final else 'IN-SEASON (never used pre-season)'}  updated {s.page_last_updated}  sha {l.sha256[:12]}")
        by_season = defaultdict(list)
        for d in self.build.docs:
            by_season[(d["sport5_season_id"], d["target_season"])].append(d)
        for (sid, target), docs in sorted(by_season.items()):
            presence = Counter(d["ranking_presence"] for d in docs)
            floors = sum(bool(d["association_floor_applied"]) for d in docs)
            out.append(f"  season {sid:<3} {target}  ranking {docs[0]['ranking_year']}  teams {len(docs)}  {dict(presence)}  floors {floors}")
            absent = [f"{d['sport5_team_id']}" for d in docs if d["ranking_presence"] != "ranked"]
            if absent:
                out.append(f"      absent from ranking (weighted strength 0): {absent}")
        out += [f"  unavailable  {u}" for u in self.build.unavailable]
        for name, w in self.written.items():
            out.append(f"  wrote {name:<28} {w.inserted} new, {w.updated} updated")
        return "\n".join(out)


STRENGTH_KEY = ("sport5_season_id", "sport5_team_id", "feature_version")
SNAPSHOT_KEY = ("ranking_year", "snapshot_sha256")
RANKING_KEY = ("ranking_year", "snapshot_sha256", "uefa_club_id")


async def sync_uefa_history(
    snapshots: dict[int, LoadedSnapshot], seasons: list[SeasonTeams], repo: FantasyRepository | None, synced_at: datetime
) -> UefaHistorySummary:
    build = build_preseason_strength(snapshots, seasons)
    if build.problems:
        raise UefaStrengthError("; ".join(build.problems))
    summary = UefaHistorySummary(build=build, snapshots=snapshots, dry_run=repo is None)
    if repo is None:
        return summary
    await repo.ensure_indexes()
    meta, rows = snapshot_documents(snapshots)
    summary.written[SNAPSHOTS_COLLECTION] = await repo.upsert(SNAPSHOTS_COLLECTION, meta, SNAPSHOT_KEY, synced_at)
    summary.written[RANKINGS_COLLECTION] = await repo.upsert(RANKINGS_COLLECTION, rows, RANKING_KEY, synced_at)
    summary.written[STRENGTH_COLLECTION] = await repo.upsert(STRENGTH_COLLECTION, build.docs, STRENGTH_KEY, synced_at)
    return summary
