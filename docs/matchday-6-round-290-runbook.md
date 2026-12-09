# Matchday 6 (season 12, round 290): live scoring runbook

The first matchday with a saved user squad. Everything here is manual: there is no scheduler, and none is
needed. The squad lock is enforced by the API and the database write guard at request time, and the lock is
recorded the first time a page loads during the matchday.

All times are Asia/Jerusalem.

| Event | Time | Source |
|---|---|---|
| Transfer deadline (squad lock) | Tue 8 Dec 2026, 19:15 | Sport5 `exchangeEndDate`; equals the lock computed from the first kickoff |
| First kickoff | Tue 8 Dec, 19:45 | 2 matches; then 7 at 22:00 |
| Last kickoffs | Wed 9 Dec, 22:00 | 7 matches; 18 matches in all |
| Expected last final whistle | about Wed 9 Dec, 23:55 | Only Sport5's confirmed end time counts |
| Editing reopens | Thu 10 Dec, 08:00 | Only after every match is stored as final (step 1) |
| Sport5 points final | Thu 10 Dec, 16:00 | 16:00 on the day after the last match actually ended (`final_after` in the sync report) |
| Next lock (round 291) | Tue 19 Jan 2027, 19:15 | |

## Where to run the commands

Run every command from the `backend` folder of a checkout at `main`. On 9 Dec that was `27207df`, which the
`Fantasy-League-AI-matchday-ui` worktree has checked out (the pitch-points change below is not merged yet). That folder also needs a `backend/.env` with
the Atlas connection. `.env` is git-ignored and must never be committed or printed. Do not run these
commands from a checkout that holds unmerged work.

```powershell
cd "<checkout at main>\backend"
.\.venv\Scripts\Activate.ps1   # or call the venv python by its full path
```

## Before the deadline (by Tue 8 Dec, 19:00)

1. `python -m app.cli rounds-check`
   - Read-only. It must report a verifiable schedule.
   - **Stop** if it says "Schedule NOT verifiable": saving is closed.
2. Optional: the user opens My Team and confirms the squad, captain (C) and vice-captain (V).
   - The squad saved for round 290 is the round-290 entry, at version 5 when this was written.
   - Any save before 19:15 replaces that entry. Saves at or after 19:15 are refused with HTTP 423.

No action is needed at 19:15. From that instant the pitch cards on an open My Team page switch to matchday 6
by themselves and show 0 for every player until official points are captured (see "Pitch cards" below).

## Pitch cards (how they get their numbers)

- The cards show one matchday: the last locked one until the next lock, then the newly locked one from the
  lock instant (the server's `closes_at`), without a reload. They never fall back to an earlier matchday.
- Values come from `official_round_points` through `GET /api/rounds/{round_id}/points` (one request for the
  squad), the same records `score-round` uses. They no longer come from `players.last_round`.
- A player without reported points shows **0 on the card only**. The record, the API and player details still
  say "not reported", and team scoring treats it as missing, never as zero.
- An open page picks up newly captured points or corrections on its next 10-minute refresh, or on reload.

## During the matchday: after each evening (manual, optional)

Use this after the first evening (Tue 8 Dec, about 00:00) and again after the second evening. It only adds
provisional data; nothing here finalizes the matchday.

1. Check which first-evening fixtures have finished: `python -m app.cli sync --dry-run` and read the
   round-290 fixtures. Only matches with status 6 (finished) have official points.
2. With approval: `python -m app.cli sync`. This refreshes fixture statuses and player metadata. It does not
   capture round points and does not change squads.
3. Dry run the capture: `python -m app.cli sync-round-points --round 290 --dry-run`. Expect:
   - `complete=False` and `unfinished=[...]`, listing the second evening's fixtures. That is normal.
   - Players of finished matches: `played` (`match_sheet_started` / `match_sheet_substitute_in` or
     `round_stats`) or `did_not_play` (`match_sheet_bench_unused`), with points for those who played.
   - Players whose club has not played yet: `no_data`, points empty. **Check** that none of them shows
     `did_not_play` with evidence `round_stats`: that would mean Sport5 already published a zero row for a
     match not yet played. If it happens, stop and don't write.
   - A player of a finished club who was in no matchday squad stays `no_data` until the whole round is
     complete (the "not in any match squad" inference needs every match sheet).
   - `finality: provisional` for every record.
4. With approval, write: `python -m app.cli sync-round-points --round 290 --max-detail-requests 15`.
   - Every record that is not complete asks for a detail request, so all second-evening players would be
     candidates. Squad players go first; a cap of 15 covers the squad and spares Sport5 the rest.
   - Records only move forward: a fuller record replaces a weaker one, a weaker one never replaces a fuller
     one, and a changed value is stored as a new revision.
5. Optional: `python -m app.cli score-round --round 290 --dry-run`. If any squad player needed for the result
   (a starter, a bench player replacing a starter, or the vice-captain) plays on the second evening, the result
   is `incomplete` with no total. That is expected (see "Partial matchdays" below). Write it only if it is
   `provisional` with a total, and only with approval.
6. Check the app: the pitch cards show the captured round-290 points, 0 for everyone else; player details
   show matchday 6 with "partial" or "provisional" notes where data is incomplete.
7. After the second evening, repeat 1–6. When every fixture is finished, continue with "After the matchday".

### Partial matchdays: what the current engine can and cannot do

- `sync-round-points` refuses only a round that has not started. It captures a partial round safely and never
  marks it final.
- `score-round` refuses only a round that has not locked. But team scoring (`services/team_scoring.py`)
  returns `incomplete` with no total whenever a needed player has no participation yet. It cannot tell
  "his match is tomorrow" from "data is missing". Substitutions and captaincy depend on those players, so a
  running total after the first evening needs a scoring change. That change is out of scope here:
  - a `pending` participation for players whose club's fixture is unfinished (derived from fixtures);
  - a separate provisional "running total" that counts known contributions and leaves pending substitution
    and captain decisions open.
- The pitch cards do not depend on `score-round`: they show each player's captured points as soon as step 4
  has run.

## After the matchday

### Step 1: confirm that every match is final

1. `python -m app.cli sync --dry-run`
   - Fetches and validates only; writes nothing.
   - Check that all 18 round-290 fixtures are finished (status 6), each with an end time.
2. With approval: `python -m app.cli sync`
   - Updates fixtures, the season and players.
   - It never changes squads or the approved Sport5 selection snapshot.
   - Two things depend on this step: editing reopening at 08:00, and My Team marking the matchday "ממתין לחישוב". The pitch cards depend on step 2, not on this step.

**Stop** if any match is unfinished, postponed or has no end time. Wait and repeat step 1. Never score a
round that is not complete.

### Step 2: sync the official points (provisional pass, Wed night or Thu morning)

1. Dry run, with no detail requests: `python -m app.cli sync-round-points --round 290 --dry-run`
2. Check the report:
   - `round 290: complete=True`, `unfinished=[]`, `skip_points=[]`, unless Sport5 marked a match as not counted. In that case stop and ask.
   - `match sheets: complete=True` and `missing for fixtures none`, which makes "did not play" reliable.
   - `squad players 15, unresolved 0`.
   - `conflicts 0` and no unknown stat categories. If there are unknown categories, they are stored but should be reviewed.
   - `final_after` is about 2026-12-10T16:00+02:00.
3. With approval, write: `python -m app.cli sync-round-points --round 290`
   - Up to 100 detail requests, one second apart; squad players go first.
   - Exit code 0 means success; 1 means a write conflict, a Sport5 failure or a database error. All are safe to re-run.

Run this **before round 291 starts** (19 Jan). Sport5's bulk feed shows only each player's latest round.
After that, round 290 needs one detail request per player.

### Step 3: check coverage and participation (read-only)

For every squad player, check that a round-290 record exists:
- `participation` is `played` or `did_not_play`, not `no_data`;
- `points` is not empty for every player who played.

The sync report's `participation/evidence` and `completeness` counts summarize this. In the app, each
player's panel shows the matchday-6 history and the per-category table.

**Stop** before writing scores if a squad player has `no_data` or is missing. The score would be
`incomplete` with no total. Re-run step 2 later, or raise `--max-detail-requests` if the report says players
were "over the cap".

### Step 4: scoring dry run

`python -m app.cli score-round --round 290 --dry-run`

Expected:
- One team: `new: provisional, total N (squad from round 290)`.
- Before 16:00 on Thu 10 Dec the result is provisional; after the final sync it is final.

Check by hand against Sport5's rules:
- The 11 starters' official points count.
- A starter who did not play is replaced by the bench player of the same position, if that player played. Only one replacement per position.
- The captain's points are doubled. If the captain did not play at all, the vice-captain's are doubled.
- `incomplete` means some player data is missing. Go back to step 3; never write an incomplete result just to have a number.

### Step 5: write the scores (with approval)

`python -m app.cli score-round --round 290`

- Exit code 0 means success; 1 means a write conflict. Re-run; unchanged inputs are written as `unchanged`.
- Squads are only read. The result goes to `matchday_results`, revision 1.

### Step 6: final refresh (after 16:00 on Thu 10 Dec)

1. `python -m app.cli sync-round-points --round 290 --dry-run`, then the same command without `--dry-run`.
   - Records move to `finality final`, and any Sport5 correction is a new revision.
2. `python -m app.cli score-round --round 290 --dry-run`, then the same command without `--dry-run`.
   - The result shows `corrected` with a new revision, or `unchanged` if Sport5 changed nothing but finality.
   - Either way the status becomes final.

Repeat step 6 whenever Sport5 corrects points later. Each run is idempotent.

### Step 7: check what the user sees

Signed in, on My Team:
- **"נקודות במחזור":** N, with the hint "מחזור 6 · זמני" or "מחזור 6 · סופי".
- **"סה״כ X נק׳":** equal to the round-290 total. Matchdays 1–5 are not entered and are never counted.
- **Pitch cards:** official round-290 points as captured by step 2 (0 for players without reported points).
- **Player panels:** matchday 6 shows Sport5's points, participation and per-category statistics.

As a guest, `GET /api/me/results` returns 401.

## Failure handling

| Situation | What to do |
|---|---|
| A match is postponed or unfinished | Don't score. Editing stays locked: this is the designed behaviour, which fails closed. Resume at step 1 when Sport5 shows it final. |
| Sport5 times out or returns 5xx | The commands retry, then stop with "safe to re-run". Nothing partial is committed per record. Re-run later. |
| Atlas error or connection failure | "interrupted by a database error (safe to re-run)". Re-run. |
| `write_conflicts` or a `conflict` action | Something wrote at the same time. Re-run the same command. |
| Squad player `no_data` or over the cap | Re-run step 2, or raise `--max-detail-requests`. Don't write scores until coverage is complete. |
| Result `incomplete` | Don't write it. If it was already written, the next run after coverage is complete writes a corrected revision. |
| Wrong result already written | Fix the input data by re-syncing. Never edit `matchday_results` by hand. The next `score-round` writes a corrected revision and archives the previous one in `matchday_result_revisions`. |
| "Schedule NOT verifiable" or HTTP 423 when editing during the window | Sport5's stated deadline differs from the fixtures. Editing stays closed until a `sync` makes them agree. Don't override. |
| `score-round` says "has not locked yet" | It was run before 19:15 on 8 Dec. Nothing was written. |

## Never during this runbook

- Edit `fantasy_teams`, round entries, `matchday_results` or `official_round_points` by hand.
- Change scoring rules, transfer rules or the Sport5 selection snapshot.
- Set up scheduled jobs.
- Run write commands without having seen and approved their dry run.
