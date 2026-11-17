"""Check reconstructed current-season statistics against Sport5's official data (read-only, saves nothing).

1. Reconstructed season totals vs official totals for every player with official stats, with a
   per-component breakdown of each mismatch.
2. Reconstructed appearances and round points vs Sport5's per-player endpoint (gameStats[].hasPlayed,
   roundsStats) for a small sample of players, 1 s apart.

Usage (from backend/): python scripts/verify_reconstruction.py [sample_size]
"""
from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.ingestion.client import Sport5Client  # noqa: E402
from app.services.fantasy_data import FantasyDataService  # noqa: E402
from app.services.reconstruction import reconstruct  # noqa: E402


def pick_sample(rec, players, size: int) -> list[int]:
    """A spread of cases: mismatches, starters, substitutes, and squad players with no appearance."""
    stats = rec.season_stats
    pool = {p.id: p for p in players}
    starters = [pid for pid, s in stats.items() if pid in pool and s.starts and s.starts == s.appearances]
    subs = [pid for pid, s in stats.items() if pid in pool and s.appearances > s.starts]
    unused = [p.id for p in players if p.official_points is not None and stats[p.id].appearances == 0]
    mismatched = [pid for pid, _, _ in rec.totals.mismatches]
    groups = [mismatched[:2], starters[::max(1, len(starters) // 3)][:2], subs[::max(1, len(subs) // 3)][:2], unused[:2]]
    sample = list(dict.fromkeys(pid for group in groups for pid in group))
    return sample[:size]


def main(sample_size: int) -> int:
    client = Sport5Client(settings.sport5_api_base_url, settings.sport5_timeout_seconds)
    source = FantasyDataService(client, settings.sport5_league_id, settings.sport5_season_id, cache_ttl_seconds=600)
    season_id = source.current_season_id()
    players = source.players()
    games = source.completed_games()
    rec = reconstruct(games, players)
    totals = rec.totals
    statuses = Counter(pm.status.value for pm in rec.match_points)

    print(f"season {season_id}: completed matches {len(games)}, rounds {rec.round_ids()}, match results {dict(statuses)}")
    print(f"official totals reconstructed exactly: {totals.exact}/{totals.compared} ({totals.match_rate:.1%})")
    stats = rec.season_stats
    pool_ids = {p.id for p in players}
    print(
        f"pool players {len(players)}: appeared {sum(stats[i].appearances > 0 for i in pool_ids)}, "
        f"with average {sum(stats[i].average_points is not None for i in pool_ids)}, "
        f"official stats but no appearance {sum(1 for p in players if p.official_points is not None and stats[p.id].appearances == 0)}, "
        f"appeared without official stats {sum(1 for p in players if p.official_points is None and stats[p.id].appearances)}"
    )
    print(f"participants outside the pool: {sorted(set(stats) - pool_ids)}")

    official_stats = {p.id: p.official_stats or {} for p in players}
    for pid, reconstructed, official in totals.mismatches:
        matches = [pm for pm in rec.match_points if pm.player_id == pid]
        diffs = {}
        for key in {k for pm in matches for k in pm.components} | set(official_stats[pid]):
            r = sum(pm.components.get(key) or 0 for pm in matches)
            o = official_stats[pid].get(key).points if key in official_stats[pid] else 0
            if r != o:
                diffs[key] = (r, o)
        detail = [(pm.match_id, pm.minutes, pm.started, pm.status.value, [i.value for i in pm.issues]) for pm in matches]
        print(f"  mismatch {pid}: reconstructed {reconstructed} official {official}; component (recon, official) {diffs}; matches {detail}")

    sample = pick_sample(rec, players, sample_size)
    print(f"\nper-player sample ({len(sample)} requests): appearances and round points vs Sport5 detail")
    agree_apps = agree_rounds = 0
    by_player = {}
    for pm in rec.match_points:
        by_player.setdefault(pm.player_id, {}).setdefault(pm.round_id, []).append(pm)
    for pid in sample:
        time.sleep(1)
        detail = client.get_player_data(season_id, pid)
        has_played = sum(1 for g in detail.game_stats or [] if g.has_played)
        official_rounds = {r.round_id: r.points for r in detail.rounds_stats or []}
        recon_rounds = {
            rid: (sum(m.points for m in ms) if all(m.points is not None for m in ms) else None)
            for rid, ms in by_player.get(pid, {}).items()
        }
        # Sport5 lists unused-substitute rounds with 0 points; reconstruction has no row for them.
        rounds_ok = all(recon_rounds.get(rid, 0) == pts for rid, pts in official_rounds.items()) and set(recon_rounds) <= set(official_rounds)
        apps_ok = has_played == stats[pid].appearances
        agree_apps += apps_ok
        agree_rounds += rounds_ok
        print(f"  {pid}: hasPlayed {has_played} vs reconstructed {stats[pid].appearances} {'OK' if apps_ok else 'DIFF'}; "
              f"rounds official {dict(sorted(official_rounds.items()))} vs reconstructed {dict(sorted(recon_rounds.items()))} "
              f"{'OK' if rounds_ok else 'DIFF'}")
    print(f"sample: appearances agree {agree_apps}/{len(sample)}, round points agree {agree_rounds}/{len(sample)}")
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8))
