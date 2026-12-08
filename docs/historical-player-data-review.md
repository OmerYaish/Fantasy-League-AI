# Historical official player data: development handoff

## Scope and safety

This work addresses historical player-details data and the initial-transfer hint in two independent
commits, based on `origin/main` at `d585d4416600abfe606b823417ad40603a65d324`.
Sport5 is the only authority for displayed points and statistics. Reconstructed match events and
predictions must never fill missing official values. Goal attribution, own goals, match scores,
transfer rules, saved squads and prediction logic are outside this change.

The investigation and historical capture dry runs are read-only. A live backfill is a separate
operation requiring approval after its exact request and write plan is disclosed. Saved-squad
rescoring, generic historical synchronization, push and merge remain outside the scope.

## What was actually captured

Season 12, completed matchdays 1-5 (round IDs 285-289), before any backfill:

| Matchday | Known participants | Full modern round-stat records | Participants with legacy totals only | Participants without captured points | Non-participants |
|---|---:|---:|---:|---:|---:|
| 1 | 553 | 0 | 53 | 500 | 1,088 |
| 2 | 558 | 0 | 62 | 496 | 1,082 |
| 3 | 565 | 0 | 335 | 230 | 1,076 |
| 4 | 557 | 0 | 557 | 0 | 1,083 |
| 5 | 553 | 553 | 0 | 0 | 1,087 |

Participation was checked against complete official match sheets, not inferred from missing statistics.
The cohort joins the current official pool, match-sheet players and stored official identities; its
size varies slightly by round. These are capture counts, not assertions about historical pool membership.
The non-participant counts describe the audited cohort, not necessarily stored round records.

`official_round_points` contains 1,639 documents for MD5 only: 553 played and 1,086 did not play.
One additional audited MD5 non-participant has no modern record. Legacy `player_round_stats` contains
70/71/351/598/592 official totals for MD1-5; those totals also include non-participants. There are only
5/3/2/3/5 legacy official per-match payloads. Some legacy match metadata is inconsistent and must not
be attached blindly to a round.

**Uncaptured is not upstream-unavailable.** Two initial `GetPlayerData` probes returned all 15 native
categories for played rounds. Player 873 had complete detail for all five rounds. Musiala (1304) had
MD1 = 7 and MD5 = 1, with no round rows for the intervening missed rounds. Neither current prices,
predicted values nor reconstructed statistics establish missing official results.

## Root causes and code changes

- The new player-round API read only `official_round_points`, ignoring older official totals and
  official per-match categories. A read-only compatibility layer now exposes those captures, explicitly
  scoped by season, player and `source=official`. Modern records remain authoritative, including nulls
  and non-participation. Legacy capture times and finality are not invented.
- The legacy ingestion path discarded round `statsData` during normalization and persistence.
  Official category values now survive both detail and bulk ingestion and repository reads.
- The API dropped captured per-match category data. The modal now has separate official match
  breakdowns; sparse match breakdowns are not relabelled as complete round statistics.
- Empty, missing or unknown required categories no longer make played records complete/final.
  Old misleading completeness flags are checked without writing on reads.
- A detail game without an embedded `game` can be matched using the verified round fixture IDs.
  Invalid legacy fixture-to-round associations are withheld and reported as conflicts.
- The short category view retains categories with unknown captured values instead of hiding them.
  Real zeroes, missing values, unused players and unknown participation remain distinct.
- `--include-match-details` explicitly requests per-match enrichment and historical participants
  absent from the current pool. One player request serves all selected rounds. Detail requests remain
  capped, paced and retry-bounded. Dry-run coverage includes stronger retained stored records.

## Independent transfer-label fix

The initial-creation hint is `בניית קבוצה — העברות ללא הגבלה`.
The transfer hint is allowed to wrap and is visible on mobile, where the previous shared hint styling
hid it entirely. Other header hints keep their previous styling. No transfer counts, limits or rules change.

## Safe backfill procedure

From `backend`, first inspect the no-detail plan (two Sport5 requests, no database writes):

```powershell
python -m app.cli sync-round-points --round 285 --round 286 --round 287 --round 288 --round 289 --include-match-details --dry-run --max-detail-requests 0
```

The initial plan identified 780 unique player histories. A full dry run at that cap normally needs
782 Sport5 requests including the two shared feeds; retries can increase that to at most 2,346.
Detail calls are one second apart by default. The no-detail plan projected 6,562 new official-round
documents and retained all 1,639 existing records. It cannot predict corrections introduced by
histories it has not fetched.

The full read-only dry run completed with exactly 782 requests, zero retries/failures and zero writes.
Every identified participant had complete required official round statistics:
553/558/565/557/553 for MD1-5. The exact proposed database changes were:

| Collection | Proposed change |
|---|---:|
| `official_round_points` | 6,562 inserts and 574 existing MD5 updates |
| `official_round_point_revisions` | 574 archived previous versions |
| `official_round_sync_runs` | 1 inserted execution log |

These are official data captures and per-match enrichments, not changes to football events or scores.
No missing participant data was confirmed upstream in the audited request population.

After disclosure of these exact counts, the user delegated the execution decision. The selected
operation is a narrowly scoped official-points backfill: refresh the capture, require the same plan,
and verify that stored official revisions have not changed before the first write. This code commit
does not itself execute a sync. Check the execution handoff and the
`official_round_sync_runs` entry with `operation=approved_historical_official_backfill` before assuming
the database gaps are filled. Applying the exact plan results in 8,201 modern official-round records.
Reverting a Git commit does not undo captured database data; the 574 previous records are archived.

The full read-only dry-run results must be reviewed before live synchronization. A future live run
can differ if Sport5 corrects data or another process updates Atlas. Obtain explicit approval for
the fresh request plan and database changes. Only `official_round_points`, its revision archive and
the official sync-run log belong to that operation. Do not run generic historical synchronization
or `score-round`, and do not alter training data, squads or stored user results.

## Instructions for the next prompt-writing assistant

1. Establish which isolated worktree and commits contain these fixes; do not assume they are on main.
2. Read this report and request the final dry-run counts and validation/browser results from the
   development handoff. Remaining missing MongoDB data is not repaired merely by committing code.
3. If a backfill is desired, explicitly distinguish permission for Sport5 reads from permission for
   Atlas writes. Ask for the exact collections, request cap and projected insert/update/revision counts.
4. Preserve official-only display, existing non-participation semantics and all saved user data.
   Do not reopen the disproved Pavlovic own-goal report or change match attribution.
5. Keep the two fixes independently revertible. Do not push, merge, add server-configuration commits,
   or begin prediction-model development without a separate request.

For manual review against Atlas, use the external read-only review launcher supplied in the session
handoff. Do not replace it with an unguarded server: even the transfer-window GET can create indexes
and observed-lock markers. The application still uses real stored Sport5 data; only database mutations
are blocked. Keep occupied development ports and unrelated browser profiles untouched.
