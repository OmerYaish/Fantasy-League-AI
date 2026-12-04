# Legal squad optimization (bonus-free)

Code: `backend/app/prediction/squad_optimizer.py` (optimizer, formation scan, scoring, hindsight optimum) and
`backend/app/prediction/squad_evaluation.py` (read-only evaluation of a freeze).

```powershell
python -m app.cli evaluate-squads FREEZE --expected-sha <payload_sha256> [--json PATH] [--stage STAGE --budget N]
```

Results: [md5-squad-evaluation.md](md5-squad-evaluation.md) (matchday 5).

## Rules

- 15 players: 11 starters plus 4 substitutes, exactly one substitute per position.
- Starting lines: GK exactly 1, DEF 3–5, MID 3–5, FWD 1–3, 11 in total.
- These lines allow exactly seven formations: **3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2, 5-4-1**
  (`legal_formations`). None is preferred; the objective picks among them.
- The total cost of all 15 players must be within the stage budget.
- Club limit across all 15 players (not only starters), by stage, as confirmed by the project owner (2026-12-04):

  | Stage | Max per club |
  |---|---|
  | League phase | 2 |
  | Knockout play-offs | 3 |
  | Round of 16 | 4 |
  | Quarter-finals | 7 |
  | Semi-finals | 9 |
  | Final | 9 |

- **Stage and budget** are taken from verified data and never guessed (`resolve_round_rules`):
  - A round listed in `VERIFIED_LEAGUE_PHASE_ROUNDS` (season 12: rounds 285–292) is league phase. Its budget is the
    stored Sport5 `starting_budget` (120M).
  - Any other round needs `--stage` and, for non-league stages, `--budget`. Without them the command refuses.
  - A `--stage` that contradicts a verified league-phase round is refused.
- **Candidates:**
  - The freeze's eligible pre-deadline population with a valid position, price and club.
  - The player also needs a valid (non-abstained, finite) prediction. A missing prediction excludes the player; it
    is never 0.
  - Registration evidence collected after the freeze is not applied retroactively.
  - Injury and other availability flags are not exclusions.

## Objective (policy `xi_then_bench_v1`)

The model has binary variables `starter[i]` and `substitute[i]` for each candidate. Its constraints are the ranges above:

- at most one role per player;
- 11 starters;
- the line ranges, with GK pinned to 1;
- one substitute per position;
- the budget over all 15;
- the club cap over all 15.

No constraint names a formation. SciPy `milp` (HiGHS, `mip_rel_gap=0`) solves it exactly in three lexicographic stages:

1. Maximize the predicted ordinary points of the starting XI. There is no captain multiplier and no chip
   (Triple Captain, Double Captains, Bench Score).
2. With stage 1 held at its optimum, maximize the substitutes' predicted points. This is a fixed bench policy, the
   same for every model, and **not** an estimate of what the bench will contribute.
3. With both held, minimize the sum of the selected players' id ranks (deterministic tie-break).

Each stage is locked at the value recomputed from the integer solution, minus a slack of 1e-5 × max(1, |value|).
That is about 0.0004 points for a 40-point XI. The returned squad is independently re-checked for legality.

Captain and vice-captain (the two highest-predicted starters) are metadata only. They do not enter any score.

### How formation ties are handled

- Formations whose best predicted XI is within the slack of the best are **tied**.
- Among tied formations, stage 2 picks the one whose bench projects highest, then stage 3 the lowest ids.
- Formation is never chosen by name, variable order or actual results.
- Candidates are sorted by player id before the model is built, so input order does not matter.

### Seven-formation validation

`formation_scan` re-optimizes the full squad, bench included, once per legal formation with that formation pinned.
Each run uses the same candidates, rules and objective. It then checks two things:

- the free optimum equals the best fixed-formation optimum, within the slack;
- the free formation is among the tied best.

It reports a verdict of either `strict optimum` or a tie decided by the bench policy and ids. `evaluate-squads`
runs it for every model and population, and attaches each formation's actual score only as an ex-post diagnostic.

## Scoring (bonus-free)

- A starter who played scores their points; 0 and negative points count as they are.
- For each position, the first starter who did not play is replaced by that position's substitute, if the substitute
  played. At most one substitution is made per position.
- Unused substitutes score nothing. No captain multiplier or chip is applied.
- Unknown participation or points make the score `incomplete` (no total), never 0.

Reported separately: predicted XI points, the bench-policy value, actual XI points, actual substitute contribution
and the actual bonus-free total.

The **expected substitute contribution** is a diagnostic only. It uses independent appearance probabilities, which
`event_v3`, `gb_v4_two_stage` and `wa_uefa_v1_1` provide and `gb_v4` does not. It is never used for ranking.

## Hindsight optimum

The hindsight squad uses the same rules and candidates, but with actual points (a non-appearance counts 0).

- After substitutions, a squad's score is the points of 11 players of one legal formation from its 15. So the best
  legal XI with actual points, solved exactly, is an upper bound.
- When the hindsight squad's real autosub score reaches that bound it is `exact`, and regret is reported. Otherwise
  regret is withheld.
- The evaluation also cross-checks the bound with a seven-formation scan on actual points.

## Matchday 6 (season 12, round 290)

Round 290 is a verified league-phase round, so the command applies 2 per club, the 120M budget and all seven
formations automatically. Freezing happens before the deadline (8 December 2026, 19:15 Israel time) with the existing
`freeze-predictions` command. After the matchday is complete in the database, run:

```powershell
python -m app.cli evaluate-squads ..\freezes\<matchday 6 freeze file> --expected-sha <its payload_sha256> --json ..\freezes\md6_squads.json
```

- Squads are optimized from the frozen predictions only.
- Results are read in memory, and only after the deadline and the last fixture.
- The `--json` file is created exclusively (never overwritten) and belongs with the private freeze artifacts, not
  in git.

For knockout rounds, add `--stage knockout_playoff|round_of_16|quarter_final|semi_final|final --budget <confirmed budget>`.
The club limit follows the stage table automatically.
