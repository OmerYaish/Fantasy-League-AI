# Legal squad optimization (bonus-free)

Code: `backend/app/prediction/squad_optimizer.py` (optimizer, scoring, hindsight optimum) and
`backend/app/prediction/squad_evaluation.py` (read-only evaluation of a freeze).
Command: `python -m app.cli evaluate-squads FREEZE --expected-sha <payload_sha256> [--json PATH]`.

## Rules

- 15 players: 11 starters plus 4 substitutes, one substitute per position.
- Starting lines: GK exactly 1, DEF 3–5, MID 3–5, FWD 1–3.
- Total cost of all 15 players at most the stage budget. The budget comes from the stored Sport5
  season rules (`starting_budget`, 120M for season 12) and is never guessed.
- Club limit for the whole squad, by stage, as confirmed by the project owner (2026-12-04):

  | Stage | Max per club |
  |---|---|
  | League phase | 2 |
  | Knockout play-offs | 3 |
  | Round of 16 | 4 |
  | Quarter-finals | 7 |
  | Semi-finals | 9 |
  | Final | 9 |

- Stage of a round: only league-phase rounds are verified (`VERIFIED_LEAGUE_PHASE_ROUNDS`). For any
  other round the stage and budget must be given explicitly (`rules_for_stage`); otherwise the
  optimizer refuses (`SquadRulesUnavailable`).
- Candidates: the freeze's eligible pre-deadline population with a valid position, price and club, and a
  valid (non-abstained, finite) prediction. A missing prediction excludes the player; it is never 0.
  Injury and other availability flags are not exclusions.

## Objective (policy `xi_then_bench_v1`)

Solved exactly with SciPy `milp` (HiGHS, `mip_rel_gap=0`) in three lexicographic stages:

1. Maximize the predicted ordinary points of the starting XI. There is no captain multiplier and no
   chip (Triple Captain, Double Captains, Bench Score).
2. With stage 1 held at its optimum, maximize the substitutes' predicted points. This is a fixed bench
   policy, the same for every model. It is **not** an estimate of what the bench will contribute.
3. With both held, prefer the lowest player ids (deterministic tie-break).

Each stage is locked at the value recomputed from the integer solution, with a slack of 1e-5 (relative
when larger than 1). Values closer than that are treated as ties. The returned squad is independently
re-checked for legality.

Captain and vice-captain (the two highest-predicted starters) are metadata only. They do not enter
any score.

## Scoring (bonus-free)

- A starter who played scores their points (0 and negative points count as they are).
- For each position, the first starter who did not play is replaced by that position's substitute,
  but only if the substitute played. At most one substitution is made per position.
- Unused substitutes score nothing. No captain multiplier is applied.
- Unknown participation or points make the score `incomplete` (no total), never 0.

Reported separately: predicted XI points, the bench-policy value, actual XI points, actual substitute
contribution and the actual bonus-free total.

The **expected substitute contribution** is a diagnostic only. It is computed for models that output
appearance probabilities (`event_v3`, `gb_v4_two_stage`, `wa_uefa_v1_1`) and assumes independent
appearances. It is not computed for `gb_v4`, which has no appearance probabilities, so it is never used
to rank models.

## Hindsight optimum

The hindsight optimum uses the same rules and candidates with the actual points (non-appearance
counts 0). After substitutions, a squad's score is the points of 11 players of one legal formation from
its 15, so the best legal XI with actual points is an upper bound. The optimizer solves that bound
exactly. When the hindsight squad's real autosub score reaches the bound (`exact`), regret is reported.
Otherwise it is withheld.

## Matchday 5 (season 12, round 289): prospective freeze

Freeze `payload_sha256` `74c96a09548b…` (file SHA unchanged by the evaluation). League phase, budget
120M, max 2 per club. The pool is 1,026 usable players (4 dropped for no position); all 1,026 have a
known outcome. The common population (all four models predicted) has 797 players.

| Rank | Model | Actual total | XI | Subs | Predicted XI | Regret | Formation | Cost |
|---|---|---|---|---|---|---|---|---|
| 1 | event_v3 | **49** | 46 | 3 | 47.08 | 70 | 3-4-3 | 120.0M |
| 2 | gb_v4_two_stage | 47 | 41 | 6 | 40.62 | 72 | 3-4-3 | 120.0M |
| 3 | gb_v4 | 45 | 43 | 2 | 41.21 | 74 | 3-4-3 | 120.0M |
| 4 | wa_uefa_v1_1 | 34 | 31 | 3 | 39.34 | 85 | 3-4-3 | 120.0M |

- Hindsight optimum: **119**, 3-4-3, 120.0M. It is exact, with no excluded outcomes.
- Own populations (1,026 players for the three gradient and event models) gave the same squads.
- Squad overlap with event_v3 is 5–7 players. gb_v4 and wa_uefa_v1_1 share only 1 player.

This is a single matchday, so the ranking is anecdotal. The squad gaps (2–15 points) are within one
or two players' variance.
