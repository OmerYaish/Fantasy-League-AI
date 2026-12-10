# Season 12 (2026/27) player reference — provenance

Built read-only by `app.prediction.walk_forward.load_season_reference` on 2026-12-10. The full table (player id,
name, club, position, price, first capture) is in the private output folder
(`freezes/walk_forward_s12_20261210b/player_reference.json`, git-ignored: it contains Sport5 data, whose
terms restrict reuse; do not redistribute it).

## Basis

The project owner confirmed that Sport5 fantasy **prices, positions and the selectable pool did not change**
during the 2026/27 season. The reference treats that as the premise. It still checks every stored source against
it, so any inconsistency would exclude the player rather than be resolved silently.

| Item | Source |
|---|---|
| Selectable population | Approved Sport5 selection snapshot `s12_r290_20261204T192432Z_65f96c5e` (rule `sport5_team_builder_v1`, captured 2026-12-04 19:24 UTC): 1,034 selectable, 603 not in roster (missing status 2), 0 clubs without a round |
| Player id, position, price, club | Every stored Sport5 pool source (all must agree) |
| Names | `players` collection (display only) |

Stored sources compared (all of them before the respective round deadlines):

| Source | Captured (UTC) | Rows | Selectable players present |
|---|---|---:|---:|
| legacy `player_snapshots` round 288 | 2026-11-04 15:22 | 1,628 | 1,023 |
| legacy `player_snapshots` round 289 | 2026-11-16 16:41 | 1,628 | — |
| `pool_captures` 289 `49d6a465` | 2026-11-24 08:04 | 1,629 | 1,026 |
| `pool_captures` 290 `cb62a71c` | 2026-11-26 10:12 | 1,635 | 1,032 |
| `pool_captures` 290 `d1bc9628` | 2026-12-08 09:13 | 1,638 | 1,034 |
| `pool_captures` 291 `c398f115` | 2026-12-10 10:34 | 1,638 | 1,034 |
| `pool_captures` 291 `c3a01330` | 2026-12-10 10:51 | 1,638 | 1,034 |
| `players` (current) | — | 1,603 | 1,034 |

## Verification results

- **Position, price and club agree in every source for all 1,034 selectable players** (0 conflicts and 0 missing values).
  This is consistent with the owner's statement.
- Missing status is 0 (playing) for every selectable player in every source.
- The reference contains 120 GK, 353 DEF, 444 MID and 117 FWD across 36 clubs, priced 3.0M–15.0M.
- **11 selectable players were added to the Sport5 pool after the earliest stored source** (2 first seen 2026-11-16,
  1 on 11-24, 6 on 11-26, 2 on 12-08): ids 6789, 7343, 7344, 7596–7601, 7607 and 7608. These are later additions or
  corrections, not part of the pool at MD1–MD4. The replay never back-fills them: a player is included in a round only if he is
  in the earliest source or in a source captured before that round's cutoff.
  - MD1–MD4 therefore use 1,023 players.
  - MD5 uses 1,026: exactly the original freeze's usable rows. That freeze lists 1,030 eligible rows, but 4 of them
    (ids 1904, 2137, 2146 and 6746) entered through appearance history. They have no position or price and are not in the
    current approved selection, so they never enter squads.
  - MD6 uses 1,034.
- The fixed selectable pool (1,034) is distinct from the raw API pool (1,603–1,638 rows, including 603 "not in
  roster" entries). Only the former is used for predictions and squads.

## Limitations

- The earliest stored source (2026-11-04) is later than every MD1–MD4 cutoff (8 Sep, 13 Oct, 20 Oct and 3 Nov 2026, 19:45 Israel time). Invariance before that date is the
  owner's statement and cannot be checked against data. A player removed from the pool before 2026-11-04 could not be
  seen.
- Sport5 does not expose transfers during the league phase. Clubs agree across all sources, so no club change was
  observed.
- Availability flags (injured, expelled, missing) are **not** part of the reference. They change from round to round, and the
  reference never carries them across rounds (see the backtest report).
