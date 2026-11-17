"""Compare reconstructed current-season points with Sport5's official per-player points.

Fetches two public read-only Sport5 endpoints (1 s apart), keeps everything in memory, saves nothing,
and prints only aggregate match counts plus the ids of mismatching players.

Usage (from backend/): python scripts/validate_current_season.py [seasonId]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.scoring import Position, aggregate_season, parse_games, score_match  # noqa: E402

API = "https://dreamteam.sport5.co.il/api"


def fetch(path: str):
    with urllib.request.urlopen(f"{API}/{path}", timeout=60) as resp:
        return json.load(resp)["data"]


def main(season_id: int) -> int:
    games = fetch(f"Leagues/Get?seasonId={season_id}")["games"]
    time.sleep(1)
    pool = [p for team in fetch(f"Players/GetTeamsAndPlayers?seasonId={season_id}") for p in team["players"]]

    positions = {p["id"]: Position(p["position"]) for p in pool}
    official, official_components = {}, {}
    for p in pool:
        stats = p.get("lastSeasonPlayerStats")  # despite its name: current-season cumulative stats
        if stats and stats.get("points") is not None:
            official[p["id"]] = stats["points"]
            raw = stats.get("statsData")
            official_components[p["id"]] = json.loads(raw) if isinstance(raw, str) else (raw or {})

    matches = parse_games(games)
    summaries = aggregate_season((score_match(m, positions) for m in matches), official_points=official)

    compared = exact = 0
    mismatches: list[str] = []
    component_bad: dict[str, int] = {}
    component_total: dict[str, int] = {}
    for pid, s in summaries.items():
        if s.official_points is None:
            continue
        compared += 1
        if s.points == s.official_points:
            exact += 1
        else:
            mismatches.append(f"{pid}: reconstructed={s.points} official={s.official_points}")
        recon: dict[str, int] = {}
        for m in s.matches:
            for key, value in m.components.items():
                recon[key] = recon.get(key, 0) + (value or 0)
        for key, value in recon.items():
            component_total[key] = component_total.get(key, 0) + 1
            if value != (official_components[pid].get(key) or {}).get("Points", 0):
                component_bad[key] = component_bad.get(key, 0) + 1

    print(f"season {season_id}: finished matches={len(matches)} players compared={compared} "
          f"exact totals={exact} ({100 * exact / compared:.1f}%)")
    for key in sorted(component_total):
        print(f"  {key:<17} exact {component_total[key] - component_bad.get(key, 0)}/{component_total[key]}")
    for line in mismatches:
        print("  mismatch", line)
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 12))
