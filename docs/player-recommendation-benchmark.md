# Player Recommendation Benchmark (season 12, MD1–MD6)

This is a research evaluation. It changes no application, model, registry, optimizer, frontend or freeze.

Code (none of it is imported by the application):
- `backend/app/prediction/recommendation_tables.py` builds the per-player prediction tables.
- `backend/app/prediction/recommendation_benchmark.py` runs the benchmark.

Private outputs are git-ignored, in `freezes/recommendation_20261210/`:
- `prediction_tables.json`
- `preregistration.txt`
- `recommendation_benchmark.json`, which holds every scenario, every ranked list's metrics and all summaries.
- `top1_concentration.json`

```
python -m app.prediction.recommendation_tables WALK_FORWARD_DIR FREEZES_DIR OUT_DIR
python -m app.prediction.recommendation_benchmark WALK_FORWARD_DIR OUT_DIR/prediction_tables.json OUT_DIR
```

## 1. The application's actual add-player workflow

Inspected at the committed `feature/official-round-points` (`aab22c6`), the newest committed app state. `main`
(`0cc018a`) has the same add flow. Read only; nothing was modified.

| Question | What the code does |
|---|---|
| Clicking "add" | `Pitch`/`Bench` "+" calls `setAddTarget(SlotTarget)` and opens `AddPlayersPanel` (`components/players/AddPlayersPanel.tsx`). |
| Position | `SlotTarget = {kind: "starter" \| "bench", position}`. The panel's position filter starts at the slot's position, but the user can change it. |
| Slot | A bench "+" accepts only its own position (one bench slot per position). A pitch "+" is only a hint: `addPlayer` accepts any position that keeps a legal XI reachable (`lineupError` / `lineupStillCompletable`, lines GK 1, DEF 3–5, MID 3–5, FWD 1–3, 11 starters). |
| Replacement | There is no transfer action. The user removes a player (`removePlayer`) and then fills the empty slot. Transfers are only counted when saving, against the last locked squad (`draft.transferSummary`; the server enforces `transfer_limit_exceeded`). |
| Squad representation | `Squad = {starters: {GK,DEF,MID,FWD: id[]}, bench: {pos: id\|null}, captainId, viceCaptainId}`. Incomplete squads are allowed while editing. |
| Remaining budget | `rules.budget − Σ price of the current squad` (`squad.ts additionError`). The budget is `season.rules.starting_budget`. |
| Club limit | Count of squad players from the same `team_id` must be below `rules.maxPerClub` (`max_players_per_team`). |
| Bench or starting XI | Decided by the clicked "+" (`target.kind`). |
| Already selected | Still listed, marked "בקבוצה" (in the squad). Adding one is rejected ("השחקן כבר נמצא בקבוצה"). |
| Candidate filtering | `filterPlayers`: search, position, team and price filters. **Every player stays listed**, and legality is checked only when "+" is pressed. Selectability (`isSelectable`, registration) exists only as uncommitted work in progress in the main checkout, not in any commit. |
| Recommendation ranking | **None.** The list is sorted by price, most expensive first (`(b.price − a.price) \|\| id`). It also shows season points. |
| Model supplying scores | **None.** No API endpoint serves predictions to the frontend (`lib/api.ts`). |

The server (`app/services/squad_rules.py validate_squad`) validates a squad only when it is saved: budget, club
limit, quotas and transfers.

**Differences from the intended behaviour**

1. No recommended players and no predicted points are shown anywhere.
2. The list is not filtered to legal additions. Budget and club are checked only at click time.
3. The add check is immediate only. It does not check that the remaining empty slots can still be filled; an
   addition that makes the squad uncompletable is reported only at save time.

This benchmark therefore evaluates the intended feature: a top-5 list for the clicked slot, made of players who
are legal now **and** keep the squad completable. It uses the application's own add-check semantics.

## 2. Scenario generation (fixed before any outcome was read; `preregistration.txt`)

**Candidate pool per round.** Players with all of the following:
- a prediction from every one of the 7 advanced models;
- a valid outcome (official, reconstructed_validated_rules or no_appearance);
- a reference price, club and position.

These are the players in the replay's selectable population (MD1–MD4) or the freeze's population (MD5–MD6).
Pool sizes: 1,023 / 1,023 / 1,023 / 1,023 / 1,026 / 1,034. Weighted Average does not restrict the pool (see §4).

**Squad contexts per round.** There are 15, identical for every method and model-independent:
- 3 optimizer squads from the original models' pre-deadline predictions (GB v4, Two-Stage, Event v3), as the
  frozen workflow would have selected them;
- 2 heuristic squads: the most expensive legal squad (price), and form × appearance-rate from MD2 onwards;
- 10 uniformly sampled legal squads. Each has a random formation and fills its slots in random order with a
  random player who keeps the squad completable. Seed `20261210·1000 + round`.

**Scenarios per context.** Seed `20261210·7 + round`.

| Type | Definition | Per context |
|---|---|---|
| Replacement (B) | Each of the 15 players is the outgoing player once. Same slot (starter or bench, same position). The squad is complete after the action. | 15 |
| Empty slot (A) | 3–8 random players removed (an incomplete squad); one removed slot is clicked. | 5 |
| Near complete (C) | 2 random players removed; one is clicked. The remaining money must also fill the other slot. | 5 |

That gives 375 scenarios per round (350 at MD1, where the form heuristic squad does not exist) and 2,225 in total. Every scenario has at least one legal candidate. The median legal set has 318–340 players.

Two constraint subsets are tagged after legality, before outcomes:
- **(D) club limit binding:** at least one otherwise-possible candidate is excluded by the club limit.
- **(E) budget tight:** fewer than half of the target position's non-owned pool is legal.

## 3. Candidate legality

A candidate is legal for scenario *s* when all of the following hold:

1. Its position equals the target slot's position.
2. It is not in the squad. In a replacement, the outgoing player has already been removed and is not himself a
   candidate.
3. Its price is at most `120M − Σ price(squad)`.
4. The squad has fewer than 2 players from its club.
5. After adding it, the remaining open slots can be filled exactly within the remaining budget and club limits.
   This uses `min_completion_cost`, an exact check: greedy lower and upper bounds, and an integer program when
   they differ. It is tested against brute force.

Condition 5 separates *immediate legality* (rules 1–4, the app's check) from *completion feasibility*. Every
recommended player is re-checked independently after selection (`validate_recommendation`), which gives the
legal-recommendation rate.

Ranking: the top 5 legal players by the method's pre-deadline value, with ties broken by player id. If fewer
than 5 are legal, all of them are returned.

## 4. Methods

- **Original models** (stored predictions, unchanged):
  - `gb_v4`, `gb_v4_two_stage` and `event_v3`: reference walk-forward replays for MD1–MD4, original hash-verified
    freezes for MD5–MD6.
  - `wa_uefa_v1_1`: stored predictions.
- **Corrected and experimental models**, regenerated in the same replays through their existing research classes,
  with no retraining changes and no tuning:
  - GB+L and TS+L: `ResearchGB(base, historical_labels_v1)`;
  - TS+L+F: `+ verified_points_features_v1`;
  - `event_v4_research`: `EventRecoveredGoals`.
  - MD5–MD6 use capture mode: each freeze's own snapshot, population and availability flags.
  - The same replay refits GB, Two-Stage and Event v3, and the run stops unless they reproduce the stored
    predictions exactly. They did in all six rounds.
- **Weighted Average** covers only 365–819 players per round. It is evaluated separately: every method is
  re-ranked on the legal candidates that WA scores, in the same scenarios.
- **Simple baselines**, all from pre-cutoff features and fixed without fitting:

  | Baseline | Definition |
  |---|---|
  | Recent points | `form_last3_points_avg` |
  | Season points per team match | `points_known_sum / team_matches_played_before` |
  | Playing time | Minutes / (90 × team matches) |
  | Price | Sport5 price |
  | Form × reliability | `form_last3_points_avg × appearance_rate` |

  - All baselines except price need season-12 history, so they are omitted at MD1.
  - Previous-season point averages are not used: they are outcome-censored (see
    `docs/shared-feature-quality-audit.md`).
  - Season-12 points are exact.
- **Sport5 user-average data:** none that is comparable to a single-slot recommendation exists in the data, so
  none is reported.

## 5. Metrics

Each metric is computed for every (method, scenario):

| Metric | Definition |
|---|---|
| Top-1 | Actual points of the first recommendation. |
| Top-3 / Top-5 mean | Mean actual points of the recommended players. |
| Top-3 / Top-5 best | Best actual points among them. This is a potential, not a realized score: the user chooses. |
| Regret | Hindsight-best legal candidate's points minus Top-1. The oracle is evaluation-only. |
| High-scorer recall@5 | Share of legal players scoring 10 or more who appear in the top 5. |
| High-scorer hit@5 | Whether at least one legal player scoring 10 or more appears in the top 5. |
| NDCG@3 / NDCG@5 | Gain = points − the lowest legal points in the scenario. |
| Spearman | Over all legal candidates, with tie-averaged ranks. |
| Pairwise accuracy | Over pairs with different actual points; a predicted tie counts one half. |
| Replacement gain | Top-1 points − outgoing player's points. Same outgoing player for every method. |
| Legal rate | Share of recommendations that pass the independent re-check. |

**Aggregation.** Scenario rows within a round share players and one set of matches, so they are not
independent. Every reported value is the **mean of the six per-round means** (rounds weighted equally), with the
per-round values and their spread.

**Supplementary squad impact.** For replacement scenarios, the outgoing player is replaced by each method's Top-1
in the same slot. The squad is scored with the unchanged `score_squad` (autosubs, no captain), and the change
versus the original squad is reported.

## 6. Results

Every value below is the mean of the six per-round means. MD1 has no season-history baselines. The legal
recommendation rate is **100% for every method in every scenario**.

**Exclusion tags**

- **Club limit:** excluded at least one candidate in 1,966 of 2,225 scenarios, so it binds almost always.
- **Completion infeasibility:** excluded candidates in 73 scenarios.
- **Budget tight:** 114 scenarios.

### 6.1 Overall

| Method | Top-1 | Top-3 mean | Top-5 mean | Top-5 best | Regret | High-scorer hit@5 | NDCG@5 | Spearman | Pairwise | Replacement gain |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **TS+L+F** | **5.01** | 3.47 | 3.06 | 7.41 | **8.58** | 0.34 | 0.437 | 0.440 | 0.711 | **3.02** |
| TS+L | 4.86 | 3.30 | 3.24 | 7.62 | 8.74 | **0.41** | 0.443 | 0.439 | 0.710 | 2.89 |
| GB+L | 3.79 | 3.45 | 3.02 | 7.26 | 9.80 | 0.31 | 0.421 | 0.421 | 0.702 | 1.90 |
| Event v3 | 3.59 | **3.59** | 3.50 | 7.51 | 10.00 | 0.38 | **0.448** | 0.443 | 0.715 | 1.76 |
| Two-Stage | 3.40 | 3.18 | 3.27 | 7.32 | 10.20 | 0.27 | 0.431 | 0.437 | 0.711 | 1.52 |
| Event v4 (research) | 3.26 | 3.35 | **3.57** | **7.90** | 10.34 | 0.33 | 0.439 | 0.445 | 0.716 | 1.43 |
| GB v4 | 3.04 | 3.05 | 3.06 | 6.55 | 10.56 | 0.19 | 0.412 | 0.433 | 0.708 | 1.16 |
| Playing time (baseline) | 3.41 | 3.18 | 2.93 | 6.50 | 10.25 | 0.26 | 0.406 | **0.469** | **0.716** | 1.50 |
| Price (baseline) | 3.16 | 3.33 | 2.85 | 6.86 | 10.43 | 0.31 | 0.387 | 0.349 | 0.655 | 1.28 |
| Form × reliability (baseline) | 3.10 | 2.69 | 2.67 | 6.62 | 10.57 | 0.25 | 0.383 | 0.418 | 0.690 | 1.19 |
| Season points per match (baseline) | 2.54 | 2.44 | 2.50 | 6.42 | 11.13 | 0.20 | 0.361 | 0.421 | 0.692 | 0.66 |
| Recent points (baseline) | 2.36 | 2.31 | 2.48 | 6.42 | 11.31 | 0.33 | 0.358 | 0.387 | 0.676 | 0.54 |

### 6.2 Per matchday (Top-1, and in brackets Top-5 mean)

| Method | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 |
|---|---|---|---|---|---|---|
| GB v4 | 2.32 (2.59) | 4.68 (4.03) | 0.82 (2.77) | 3.98 (3.27) | 3.21 (2.59) | 3.22 (3.13) |
| Two-Stage | 3.11 (3.66) | 4.00 (3.73) | 3.41 (3.22) | 3.83 (3.21) | 2.93 (3.25) | 3.11 (2.54) |
| Event v3 | 5.45 (3.55) | 2.78 (3.57) | 1.76 (2.50) | 6.40 (3.87) | 2.59 (4.40) | 2.57 (3.08) |
| GB+L | 4.20 (2.60) | 6.28 (3.47) | 2.05 (2.75) | 3.14 (3.49) | 4.04 (3.67) | 3.04 (2.16) |
| TS+L | 3.43 (3.05) | 5.29 (3.19) | 3.52 (3.96) | 3.90 (3.28) | 8.66 (3.70) | 4.35 (2.26) |
| TS+L+F | 3.31 (3.03) | 5.99 (2.89) | 3.39 (3.16) | 3.99 (2.97) | 9.01 (3.86) | 4.39 (2.41) |
| Event v4 | 5.45 (3.55) | 0.96 (3.90) | 3.15 (2.96) | 5.68 (4.49) | 1.89 (3.75) | 2.42 (2.75) |

### 6.3 Per position (Top-1 / Top-5 mean / pairwise)

| Method | GK | DEF | MID | FWD |
|---|---|---|---|---|
| GB v4 | 2.81 / 2.15 / .726 | 1.18 / 1.98 / .639 | 3.10 / 3.11 / .734 | 5.70 / 5.14 / .756 |
| Two-Stage | 2.42 / 2.40 / .729 | 1.78 / 2.35 / .638 | 2.82 / 3.04 / .735 | 7.35 / 5.58 / .769 |
| Event v3 | 1.26 / 1.90 / .731 | 2.62 / 2.51 / .660 | 5.10 / 3.96 / .733 | 4.20 / 5.27 / .756 |
| GB+L | **2.85** / 1.64 / .726 | 2.91 / 2.56 / .637 | 2.31 / 2.86 / .727 | 8.19 / 4.78 / .743 |
| TS+L | 2.45 / 1.76 / .727 | 3.81 / 2.36 / .650 | 4.52 / 3.34 / .730 | 8.48 / 5.30 / .756 |
| TS+L+F | 2.57 / 1.57 / .727 | **3.89** / 2.01 / .650 | 4.46 / 3.30 / .731 | **9.11** / 5.11 / .758 |
| Event v4 | 1.11 / 1.90 / .731 | 2.23 / **3.02** / .660 | **5.12** / 3.88 / .733 | 3.20 / 4.96 / .759 |
| Playing time | 1.19 / 1.87 / .725 | 1.17 / 1.86 / .634 | 6.25 / 3.24 / .760 | 3.39 / 4.65 / .761 |

### 6.4 By scenario type, slot and squad source (Top-1)

| Method | Replacement | Empty slot | Near complete | Replacement, starter / bench | Empty slot, starter / bench | Model / heuristic / sampled squads |
|---|---:|---:|---:|---|---|---|
| GB v4 | 2.92 | 3.54 | 2.89 | 2.99 / 2.73 | 3.40 / 3.87 | 2.64 / 2.44 / 3.25 |
| Two-Stage | 3.28 | 4.03 | 3.14 | 3.33 / 3.13 | 3.90 / 4.25 | 3.01 / 2.23 / 3.72 |
| Event v3 | 3.52 | 4.13 | 3.28 | 3.74 / 2.91 | 4.15 / 4.05 | 3.20 / 3.29 / 3.73 |
| GB+L | 3.66 | 4.28 | 3.72 | 3.64 / 3.70 | 3.94 / 5.02 | 2.72 / 3.26 / 4.19 |
| TS+L | 4.65 | 5.46 | 4.90 | 4.78 / 4.29 | 5.29 / 5.90 | **3.48** / 3.56 / 5.50 |
| TS+L+F | **4.78** | **5.65** | **5.09** | 4.88 / 4.48 | 5.47 / 6.12 | 3.35 / **3.76** / **5.73** |
| Event v4 | 3.19 | 3.68 | 3.03 | 3.39 / 2.64 | 3.75 / 3.45 | 3.01 / 3.07 / 3.33 |

The ordering holds in every scenario type, slot kind and context source. The gaps are smallest on the
original-model squads. Those contexts already hold each model's favourite players, so the best candidates are
often owned.

### 6.5 Constrained contexts (Top-1 / Top-5 mean / regret)

| Method | Club limit binding (1,966) | Budget tight (114) |
|---|---|---|
| GB v4 | 2.97 / 3.03 / 10.64 | 0.90 / 0.91 / 4.05 |
| Two-Stage | 3.33 / 3.25 / 10.28 | 1.07 / 1.03 / 3.88 |
| Event v3 | 3.57 / 3.47 / 10.04 | 1.49 / **1.11** / 3.47 |
| GB+L | 3.69 / 3.01 / 9.92 | **1.76** / 1.07 / **3.19** |
| TS+L | 4.73 / 3.22 / 8.88 | 1.45 / 0.98 / 3.50 |
| TS+L+F | **4.90** / 3.04 / **8.71** | 1.44 / 0.98 / 3.51 |
| Event v4 | 3.26 / **3.54** / 10.35 | 1.57 / 1.08 / 3.38 |
| Price (baseline) | 3.14 / 2.83 / 10.47 | 0.12 / 0.25 / 4.83 |

- When the budget is tight, only cheap players remain and every model scores about 1–1.8 points. The corrected
  Two-Stage advantage disappears, and ranking by price fails completely.
- The club-limit subset is nearly the whole benchmark, so it behaves like the overall results.

### 6.6 Weighted Average (its covered legal candidates; 2,218 scenarios)

| Method | Top-1 | Top-5 mean | Regret | Pairwise | Spearman |
|---|---:|---:|---:|---:|---:|
| TS+L+F | **5.03** | 3.07 | **8.28** | .664 | .371 |
| TS+L | 4.87 | 3.26 | 8.43 | .664 | .370 |
| Event v3 | 3.60 | 3.59 | 9.71 | .674 | .391 |
| Event v4 | 3.27 | **3.66** | 10.04 | **.675** | **.394** |
| `wa_uefa_v1_1` | 2.73 | 2.57 | 10.58 | .644 | .327 |

WA is the weakest model on its own population on every metric.

### 6.7 Supplementary: complete-squad impact of the Top-1 replacement

Mean change in the replaced squad's bonus-free score (1,335 replacement scenarios; same outgoing player, same
slot, unchanged autosubs, no captain):

| Method | Score change |
|---|---:|
| TS+L+F | +2.70 |
| TS+L | +2.60 |
| GB+L | +1.62 |
| Event v3 | +1.56 |
| Playing time (baseline) | +1.39 |
| Two-Stage | +1.26 |
| Event v4 | +1.26 |
| Price (baseline) | +1.24 |
| GB v4 | +1.01 |

These are isolated single swaps. They are not a transfer strategy, and nothing executed a transfer.

## 7. Robustness and effective sample size

**Top-1 rests on few distinct players.** In a given round and position, scenarios differ mostly in budget and
club occupancy, so a method's first pick is usually the same player. Measured on replacement scenarios
(`top1_concentration.json`), each method puts first:

- 7.5–8.2 distinct players per round and position;
- the single most frequent player in **68–70%** of scenarios.

Top-1 therefore effectively compares about **24 player outcomes per method** (6 rounds × 4 positions), not
thousands of scenarios.

**Summed points of each method's most frequent first pick, over those 24 round-positions**

| Method | Total | GK | DEF | MID | FWD |
|---|---:|---:|---:|---:|---:|
| TS+L+F | **142** | 18 | 27 | 30 | 67 |
| TS+L | 137 | 18 | 27 | 30 | 62 |
| GB+L | 111 | 20 | 18 | 14 | 59 |
| Two-Stage | 98 | 17 | 10 | 19 | 52 |
| GB v4 | 84 | 20 | 6 | 19 | 39 |
| Event v3 | 82 | 7 | 16 | 35 | 24 |
| Event v4 | 70 | 6 | 13 | 35 | 16 |

**TS+L+F head-to-head on those picks (wins–losses, ties)**

| Opponent | Record |
|---|---|
| Event v3 | 15–7 (2 ties) |
| Event v4 | 16–8 |
| GB v4 | 10–5 (9 ties) |
| GB+L | 6–3 (15 ties) |
| Two-Stage | 7–6 (11 ties) |
| TS+L | 1–0 (23 ties) |

- Against original Two-Stage the record is essentially even. The +44 total comes from a few picks, mainly MD5
  MID (13 vs −1) and MD1 FWD (17 vs 9).
- Leave one round out, TS+L+F has the highest Top-1 mean in all six cases, with TS+L second.
- MD5 contributes the largest single-round gap (Top-1 9.0 vs 2.6–4.0 for the original models).
- Per-round Top-1 winners: Event v3 2, TS+L+F 2, GB+L 1, TS+L 1.
- Per-round Top-5-mean winners are spread across five models.

**Whole-list ranking does not separate the models.**

- Pairwise accuracy is 0.702–0.716 and Spearman 0.421–0.445 for every advanced model.
- The **playing-time baseline equals or beats them** (0.716 / 0.469). Most of the full-list ranking signal is who
  plays.
- The models differ mainly at the very top of the list.

## 8. Limitations

- MD1–MD4 are reconstructed walk-forward replays. MD5–MD6 use the original freeze inputs. All corrected and
  experimental models are retrospective; they never ran prospectively.
- Six rounds and about 24 effective first picks per method. Differences of about 1 point in Top-1 are within the
  variation of single player outcomes.
- Scenario contexts are synthetic, though built from real prices, clubs and pre-deadline predictions. No real user
  squads or choices were available, so **realized user outcomes (D) are not measured**. Top-3 and Top-5 best are
  potentials, not realized scores.
- The pitch "+" in the app also accepts other positions. This benchmark fixes the clicked slot's position, which
  is the intended recommendation behaviour.
- Transfer-count limits are not part of the add check. They apply at save time and do not change which player is
  best for a slot.

## 9. Conclusions and recommendation

1. **Top-1 (the most prominent recommendation).** Corrected Two-Stage is best: TS+L+F 5.01 and TS+L 4.86 against
   ≤ 3.79 for every other model.
   - This holds across every scenario type, slot, context source, the WA population and every leave-one-round-out
     cut.
   - It has the lowest regret, the largest replacement gain (+3.0 vs +1.8 for Event v3) and the largest squad
     impact (+2.7).
   - So the model with the highest historical full-squad total (TS+L+F, 287) also gives the best position-specific
     first recommendation.
   - The advantage rests on about 24 distinct picks. It is concentrated in FWD and DEF, plus MD5.
2. **Top-3/Top-5 lists.** The corrected models are *not* best here.
   - Event v3 and Event v4 have the best Top-3 and Top-5 mean, Top-5 best and NDCG.
   - TS+L has the best high-scorer hit@5 (0.41).
   - TS+L+F's second to fifth picks are weak (Top-5 mean 3.06, below Two-Stage's 3.27).
3. **Positions.**
   - Corrected Two-Stage dominates FWD and DEF.
   - Event v3/v4 and the playing-time baseline are best for MID.
   - GB variants are best for GK.
4. **Baselines.**
   - Every advanced model beats every simple baseline on Top-1, regret and NDCG.
   - On whole-list rank correlation, playing time is as good as the models.
   - Price ranking fails when the budget is tight.
5. **Recommendation for the submitted project.**
   - Power the recommendation list with **corrected Two-Stage, `gb_v4_two_stage` + `historical_labels_v1`
     (TS+L)**:
     - it is effectively tied with TS+L+F on Top-1 (4.86 vs 5.01, the most frequent first pick scores the same in 23 of 24 round-positions);
     - it is better across the shown list (Top-5 mean 3.24 vs 3.06, hit@5 0.41 vs 0.34, NDCG@5 0.443 vs 0.437);
     - it needs one fewer correction policy.
   - TS+L+F is the alternative if the single first pick is all that matters.
   - In both cases this requires registering a new, retrospectively validated model version. The registry,
     production pipeline and frontend were not changed in this research.
   - Event v3 is the defensible choice if only currently registered models may be used: best Top-3/Top-5 list
     quality and second-best ranking metrics. Its Top-1 is clearly weaker.

## 10. Tests and integrity

- `backend/tests/test_recommendation_benchmark.py` covers:
  - position, budget, club and already-owned filtering;
  - the outgoing player removed before checks and not re-recommended;
  - empty-slot completion feasibility;
  - exact completion cost against brute force, including binding club limits;
  - deterministic order and ties, and Top-K with fewer candidates;
  - legal replacement scenarios and seeded scenario and squad generation;
  - outcome-free signatures of scenario and ranking functions;
  - the common pool requiring every advanced model;
  - baseline omission;
  - metric formulas with ties, and round-weighted summaries;
  - freeze hash verification;
  - isolation from the application.
- Research allow-lists in the earlier isolation tests were extended for the two new modules.
- No MongoDB writes, no Sport5 sync, and no changes to production models, the registry, the API, the frontend,
  the optimizer or the freezes.
