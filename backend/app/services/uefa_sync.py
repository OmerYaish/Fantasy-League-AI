"""Manual sync of UEFA ten-season club coefficients into `uefa_club_coefficients` (one document per
ranking year and Sport5 team). Unmatched or ambiguous teams are stored with no coefficient rather
than an invented one. Writes only this collection, by idempotent upserts."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from app.ingestion.uefa import TeamMatch, UefaSnapshot, match_teams
from app.repositories.fantasy import FantasyRepository, WriteCounts

COLLECTION = "uefa_club_coefficients"
KEY = ("ranking_year", "sport5_team_id")


class UefaSyncError(Exception):
    """The UEFA data cannot be stored as-is; nothing was written."""


@dataclass
class UefaSyncSummary:
    snapshot: UefaSnapshot
    matches: list[TeamMatch]
    written: WriteCounts | None = None
    dry_run: bool = False
    lines: list[str] = field(default_factory=list)

    def format(self) -> str:
        s = self.snapshot
        status = Counter(m.status for m in self.matches)
        matched = [m for m in self.matches if m.club]
        floors = [m for m in matched if m.club.equals_ten_season_sum is False]
        out = [
            f"UEFA ten-season club coefficients {s.ranking_year} ({s.seasons_covered})" + (" (dry run, nothing written)" if self.dry_run else ""),
            f"  source                {s.source_url}",
            f"  page last updated     {s.page_last_updated}; retrieved {s.retrieved_at.isoformat()}",
            f"  Sport5 teams          {len(self.matches)}: {dict(sorted(status.items()))}",
            f"  coefficient coverage  {len(matched)}/{len(self.matches)}",
        ]
        out += [f"  {m.status:<20}  team {m.sport5_team_id} {m.sport5_team_name}: {m.reason}"
                + (f" candidates {list(m.candidates)}" if m.candidates else "") for m in self.matches if not m.club]
        if floors:
            out.append("  association floor     " + ", ".join(f"{m.club.name} {m.club.ten_year_coefficient:.3f}" for m in floors)
                       + " (UEFA shows the association value, not the club's own ten-season sum)")
        if self.written:
            out.append(f"  wrote {COLLECTION}  {self.written.inserted} new, {self.written.updated} updated")
        return "\n".join(out)


def documents(snapshot: UefaSnapshot, matches: list[TeamMatch], sport5_season_id: int) -> list[dict]:
    docs = []
    for m in matches:
        club = m.club
        docs.append({
            "ranking_year": snapshot.ranking_year,
            "sport5_team_id": m.sport5_team_id,
            "sport5_team_name": m.sport5_team_name,
            "sport5_season_id": sport5_season_id,
            "match_status": m.status,
            "match_note": m.reason,
            "uefa_club_id": club.uefa_club_id if club else None,
            "uefa_club_name": club.name if club else None,
            "uefa_country": club.country if club else None,
            "uefa_position": club.position if club else None,
            "ten_year_coefficient": club.ten_year_coefficient if club else None,  # None = unavailable
            "association_floor_applied": (club.equals_ten_season_sum is False) if club else None,
            "seasons_covered": snapshot.seasons_covered,
            "source_url": snapshot.source_url,
            "page_last_updated": snapshot.page_last_updated,
            "retrieved_at": snapshot.retrieved_at,
        })
    return docs


def validate(matches: list[TeamMatch]) -> None:
    claimed = Counter(m.club.uefa_club_id for m in matches if m.club)
    if dupes := [club_id for club_id, n in claimed.items() if n > 1]:
        raise UefaSyncError(f"UEFA clubs mapped to several Sport5 teams: {dupes}")


async def sync_uefa(
    snapshot: UefaSnapshot,
    teams: dict[int, str | None],
    sport5_season_id: int,
    repo: FantasyRepository | None,
    synced_at: datetime,
) -> UefaSyncSummary:
    matches = match_teams(teams, snapshot)
    validate(matches)
    summary = UefaSyncSummary(snapshot=snapshot, matches=matches, dry_run=repo is None)
    if repo is not None:
        await repo.ensure_indexes()
        summary.written = await repo.upsert(COLLECTION, documents(snapshot, matches, sport5_season_id), KEY, synced_at)
    return summary
