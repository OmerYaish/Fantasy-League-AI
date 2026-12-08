"""Read-only compatibility for official player details; never used for scoring or prediction targets."""
from __future__ import annotations

from typing import Any

from app.repositories.fantasy import FantasyRepository
from app.repositories.scoring import OfficialPointsStore
from app.services.official_points import checked_quality, combine
from app.services.stat_catalog import participation_from_stats, statistics_complete


async def player_history(repo: FantasyRepository, db: Any, season_id: int, player_id: int,
                         round_id: int | None = None) -> list[dict[str, Any]]:
    query = {"season_id": season_id, "player_id": player_id, "source": "official"}
    if round_id is not None:
        query["round_id"] = round_id
    store = OfficialPointsStore(db)
    if round_id is None:
        modern = await store.for_player(season_id, player_id)
    else:
        doc = await store.get(season_id=season_id, player_id=player_id, round_id=round_id)
        modern = [doc] if doc is not None else []
    rounds = await repo.documents("player_round_stats", query)
    matches = await repo.documents("player_match_stats", query)
    fixture_rounds = {f.id: f.round_id for f in await repo.fixtures(season_id)} if matches else {}
    games: dict[int, list[dict[str, Any]]] = {}
    invalid: dict[int, list[str]] = {}
    for match in matches:
        # Older imports can mislabel a match's round. Never attach those categories to the wrong matchday.
        if fixture_rounds.get(match["fixture_id"]) != match["round_id"]:
            invalid.setdefault(match["round_id"], []).append(
                f"Legacy official fixture {match['fixture_id']} has no matching stored round; match statistics withheld")
            continue
        games.setdefault(match["round_id"], []).append({
            "fixture_id": match["fixture_id"], "team_id": match.get("team_id"),
            "has_played": match.get("has_played"), "points": match.get("points"),
            "native_stats": match.get("stats"),
        })
    legacy = {d["round_id"]: d for d in rounds}
    out = {}
    for rid in sorted(set(legacy) | set(games) | set(invalid)):
        row = legacy.get(rid, {})
        native = row.get("stats")
        match_rows = sorted(games.get(rid, []), key=lambda g: g["fixture_id"])
        signals = [(participation_from_stats(native), "legacy_round_stats")]
        match_conflicts = []
        played = False
        for game in match_rows:
            flag = game["has_played"]
            state, _, clashes = combine([
                (("played" if flag else "did_not_play") if isinstance(flag, bool) else None, "has_played"),
                (participation_from_stats(game["native_stats"]), "legacy_match_stats"),
            ])
            played |= state == "played"
            match_conflicts.extend(f"Fixture {game['fixture_id']}: {clash}" for clash in clashes)
        # A played match proves round participation; a sparse set of unused matches does not prove absence.
        if played:
            signals.append(("played", "legacy_match_stats"))
        participation, evidence, conflicts = combine(signals)
        points = row.get("points")
        complete = participation == "did_not_play" or (
            participation == "played" and points is not None and statistics_complete(native, None))
        out[rid] = {
            "round_id": rid, "points": points, "native_stats": native, "games": match_rows,
            "participation": participation, "evidence": evidence,
            "conflicts": conflicts + match_conflicts + invalid.get(rid, []),
            "stats_row": "present" if row else "unknown",
            "completeness": "complete" if complete else (
                "partial" if points is not None or native or match_rows else "no_data"),
            "source": "legacy_official", "captured_at": row.get("captured_at"),
            "finality": None, "round_complete": None, "revision": None,
        }
    for captured in modern:
        doc = checked_quality(captured)
        rid = doc["round_id"]
        # A modern record remains authoritative, including explicit nulls and non-participation.
        matches_by_id = {g["fixture_id"]: g for g in games.get(rid, [])}
        matches_by_id.update({g["fixture_id"]: g for g in doc.get("games") or []})
        out[rid] = {**doc, "games": [matches_by_id[fid] for fid in sorted(matches_by_id)],
                    "conflicts": (doc.get("conflicts") or []) + invalid.get(rid, [])}
    return [out[rid] for rid in sorted(out)]
