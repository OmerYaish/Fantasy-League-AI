# Season 12 (2026/27) walk-forward backtest, MD1–MD6

Run on 2026-12-10 with `app/prediction/walk_forward.py` (read-only) on branch `feature/season12-walk-forward`.
Machine-readable outputs, private and git-ignored, are in `freezes/walk_forward_s12_20261210b/`. That folder holds
predictions, results kept in separate files, metrics, squads and the player reference.

## 1. Evidence classes

| Rounds | Label | What it is |
|---|---|---|
| MD5, MD6 | **strict prospective** | The original freezes, unchanged: MD5 payload `74c96a09…`, MD6 payload `8666a422…`. Predictions are read from the freezes; nothing is re-run. |
| MD1–MD4 | **reference walk-forward** | Each round replayed as of 30 minutes before its first kickoff, with models refitted only on rounds completed before that time. Positions, prices and clubs come from the season reference (owner-confirmed invariance, see [the reference report](https://github.com/OmerYaish/Fantasy-League-AI/blob/bb30bd3d7f6744d4e19d6a6aa61685d26c49df2a/docs/season12-player-reference.md)). Historical availability is **unknown** and labelled so. |
| MD5, MD6 replays | **retrospective** | The same reference replay for MD5/MD6, made after the fact. Reported separately and never mixed into the strict rows. |

The replay is validated against the genuine freezes. Replaying MD5 and MD6 from their own frozen snapshots
and populations (capture mode) reproduces **every** frozen `expected_points` of all four models exactly (max
abs. difference 0.0, 1,030 and 1,034 players), on the same training matchdays and target counts (27,570 and 29,205).

## 2. Rules and method

- Rules: Sport5 league phase, from the stored season rules and the verified league-phase rounds 285–292.
  - Budget 120M.
  - At most 2 players per club across all 15.
  - 11 starters plus 4 substitutes, one substitute per position.
  - GK 1, DEF 3–5, MID 3–5, FWD 1–3: the seven legal formations.
- Optimizer: the existing exact MILP (`squad_optimizer.optimize_squad`), unchanged.
  - It maximises the starters' predicted points, then the bench, then breaks ties by lowest id.
  - No captain, chips or bonuses.
  - Normal Sport5 autosubs.
  - `availability_gate_v1` is **not** used: baseline policy.
- Models: the registered `wa_uefa_v1_1` 1.1+faf3261f52, `gb_v4` 4.0+4cd8979b56, `gb_v4_two_stage` 4.0+3b6044c7e6 and
  `event_v3` 3.0+9346222839. They are unchanged: same versions as the freezes, with no tuning and no new hyperparameters.
- Primary comparison: the **common population**, meaning players every model predicted. Own-population results are reported
  next to it.
- Missing results are never zero. Every eligible player in MD1–MD6 had a verified result (see §4). Non-appearance
  counts as 0 points in scoring, because Sport5 scores it that way.

## 3. Chronology (per matchday)

1. **Cutoff** = earliest kickoff (Israel time): MD1 2026-09-08 19:45, MD2 10-13 19:45, MD3 10-20 19:45,
   MD4 11-03 19:45, MD5 11-24 19:45, MD6 12-08 19:45. The simulated prediction time is 30 minutes earlier.
2. **Training** = stored pd_v1 matchdays whose last kickoff + 3 h precedes the cutoff, plus completed rounds missing from
   pd_v1. Those are rebuilt at their own cutoffs exactly as freezes do; only MD6 needed this, for MD5. Every later round and
   the target round are removed from the inputs before fitting (`strip_after`), and `check_training` asserts this.
   - MD1: the last training matchday is 2025/26 round 17 (final, 2026-05-30), with 24,243 targets.
   - MD2: up to MD1, 24,998 targets.
   - MD3: up to MD2, 25,824 targets.
   - MD4: up to MD3, 26,683 targets.
3. **Target features** are built in memory by the unchanged pd_v1 builder. It raises on any source at or after the cutoff,
   and `check_feature_rows` re-checks every row.
4. **Predict**: all four models, before any result is attached.
5. **Evaluate**: results of the round are attached only afterwards. They are written to separate `r*_results.json` files.

## 4. Results completeness

All 18 fixtures of every round are finished. All 1,023–1,034 eligible players have a verified target
(`official` or `reconstructed_validated_rules` points, or `no_appearance`). None is unavailable, provisional or
lineup-doubt.

| Round | Appeared with points ≠ 0 | Appeared, 0 points | Did not appear | Missing/unreliable | Appeared but outside population |
|---|---:|---:|---:|---:|---:|
| MD1 | 511 | 42 | 470 | 0 | 0 |
| MD2 | 511 | 47 | 465 | 0 | 0 |
| MD3 | 526 | 38 | 459 | 0 | 1 |
| MD4 | 518 | 38 | 467 | 0 | 1 |
| MD5 | 526 | 25 | 475 | 0 | 2 |
| MD6 | 510 | 39 | 485 | 0 | 1 |

Target quality: MD1–MD3 mix official and rule-validated reconstructed points (official Sport5 round points were only
partly stored for early rounds). MD4–MD6 are fully official.

## 5. Model coverage

| Round | Eligible | WA | GB v4 | GB Two-Stage | Event-Based (strict) | Common |
|---|---:|---:|---:|---:|---:|---:|
| MD1 (ref) | 1,023 | 365 | 1,023 | 1,023 | 1,023 | 365 |
| MD2 (ref) | 1,023 | 671 | 1,023 | 1,023 | 1,023 | 671 |
| MD3 (ref) | 1,023 | 737 | 1,023 | 1,023 | 1,023 | 737 |
| MD4 (ref) | 1,023 | 769 | 1,023 | 1,023 | 1,023 | 769 |
| MD5 (freeze) | 1,030 (1,026 usable) | 801 | 1,030 | 1,030 | 1,026 | 797 |
| MD6 (freeze) | 1,034 | 819 | 1,034 | 1,034 | 1,034 | 819 |

WA abstains for players without in-season appearances, so the MD1 common population is only 365 players. MD1
common-population squads are drawn from that smaller pool for every model. They are not comparable in size to later rounds.

**Strict Event-Based on MD1–MD4.** The model accepts a position only when `position_source ==
"pool_snapshot_before_cutoff"` and the snapshot timestamp precedes the cutoff. The reference rows are passed to the
unchanged builder as a pool snapshot dated 30 minutes before the cutoff, so strict `event_v3` predicts **all 1,023 players**
in each round, where historically it covered 0 of 2,872. Its event logic is not modified. The position basis is the
owner-confirmed invariance, **not** an observed pre-deadline capture. The replay records this in every row's provenance
(`position_basis`). No other input blocked a strict prediction. GB v4 and Two-Stage receive the same target-round position
features. Their training rows keep the retrospective `current_season_pool` label and therefore ignore position, exactly as in
the freezes.

## 6. Historical availability

Sport5 injured, suspended and missing flags were not captured before MD1–MD4, and they change between rounds. The
replay never copies them from another round. Every MD1–MD4 row is labelled `availability_source =
not_captured_before_cutoff` with all flags `None`, the label the models already treat as "unknown". The shared
appearance estimator then uses history only (`not_used`); unknown players are **not** marked healthy. The `gb_v4` MD5 predictions did not change without
the flags; its MD6 rank correlation did.

The cost of not knowing availability is measured on MD5/MD6. There, the original freeze (true pre-deadline flags) and the
reference replay (flags unknown) differ essentially only in availability; MD5 also differs by 4 unusable rows:

| Common population | WA | GB v4 | Two-Stage | Event |
|---|---:|---:|---:|---:|
| MD5 squad: freeze / replay | 34 / 22 | 45 / 45 | 47 / 39 | 49 / 46 |
| MD6 squad: freeze / replay | 30 / 26 | 38 / 38 | 30 / 26 | 32 / 33 |
| MD5 Spearman: freeze / replay | .454 / .373 | .417 / .417 | .489 / .407 | .501 / .431 |
| MD6 Spearman: freeze / replay | .436 / .375 | .417 / .379 | .422 / .351 | .386 / .314 |
| MD5 appearance Brier: freeze / replay | .149 / .179 | — | .149 / .179 | .149 / .179 |

MD1–MD4 are therefore evaluated **without** information the live freezes had. Their absolute scores understate the
appearance-aware models (WA, Two-Stage, Event) relative to `gb_v4`.

## 7. Individual accuracy per matchday (common population)

| Round | Model | n | MAE | RMSE | Spearman | Bias | Top-11 capture | App. Brier | App. AUC |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MD1 ref | WA | 365 | 1.555 | 2.730 | .196 | −0.83 | .23 | .219 | .615 |
| | GB v4 | | 1.639 | 2.866 | .239 | −1.18 | .35 | — | — |
| | Two-Stage | | 1.538 | 2.715 | .258 | −0.83 | .43 | .219 | .615 |
| | Event | | **1.518** | **2.420** | **.357** | −0.29 | **.65** | .219 | .615 |
| MD2 ref | WA | 671 | 1.785 | 2.829 | .240 | −0.68 | .19 | .187 | .683 |
| | GB v4 | | **1.780** | 2.899 | .226 | −0.96 | **.49** | — | — |
| | Two-Stage | | 1.792 | 2.842 | .197 | −0.72 | .41 | .187 | .683 |
| | Event | | 1.795 | **2.703** | **.287** | −0.27 | .32 | .187 | .683 |
| MD3 ref | WA | 737 | 1.524 | 2.586 | .325 | −0.47 | .23 | .161 | .763 |
| | GB v4 | | 1.514 | 2.629 | .345 | −0.69 | .36 | — | — |
| | Two-Stage | | **1.509** | 2.570 | .336 | −0.48 | **.39** | .161 | .763 |
| | Event | | 1.546 | **2.473** | **.389** | −0.17 | .26 | .161 | .763 |
| MD4 ref | WA | 769 | 1.578 | 2.567 | .393 | −0.38 | .34 | .169 | .788 |
| | GB v4 | | **1.535** | 2.616 | .444 | −0.63 | .28 | — | — |
| | Two-Stage | | 1.563 | 2.584 | .411 | −0.43 | .28 | .169 | .788 |
| | Event | | 1.586 | **2.490** | **.451** | −0.18 | **.37** | .169 | .788 |
| MD5 freeze | WA | 797 | 1.306 | 2.111 | .454 | −0.32 | .23 | .149 | .822 |
| | GB v4 | | 1.326 | 2.102 | .417 | −0.34 | .25 | — | — |
| | Two-Stage | | **1.294** | 2.041 | .489 | −0.26 | .30 | .149 | .822 |
| | Event | | 1.295 | **2.023** | **.501** | −0.17 | **.50** | .149 | .822 |
| MD6 freeze | WA | 819 | **1.362** | 2.250 | **.436** | −0.27 | .27 | .147 | .836 |
| | GB v4 | | 1.370 | 2.225 | .417 | −0.24 | **.43** | — | — |
| | Two-Stage | | 1.403 | **2.224** | .422 | −0.11 | .25 | .147 | .836 |
| | Event | | 1.366 | 2.295 | .386 | −0.33 | .33 | .147 | .836 |

The three appearance-aware models share one appearance estimator, so their Brier and AUC are identical.
Own-population figures (all eligible players a model predicted) are in `r*_metrics.json`. On its own population GB v4
has the lowest MAE in every round, for example MD4: GB 1.222, Two-Stage 1.292, Event 1.343, WA 1.578 (WA's population is smaller).

**Cumulative (pooled common-population rows per round)**

| Set | Label | n | WA MAE / RMSE / ρ | GB v4 | Two-Stage | Event |
|---|---|---:|---|---|---|---|
| MD1–MD4 | reference walk-forward | 2,542 | 1.614 / 2.668 / .295 | 1.609 / 2.734 / .300 | **1.604** / 2.669 / .299 | 1.620 / **2.533** / **.373** |
| MD5–MD6 | strict prospective | 1,616 | 1.334 / 2.182 / .444 | 1.349 / 2.165 / .415 | 1.349 / **2.135** / **.452** | **1.331** / 2.165 / .443 |
| MD1–MD6 | mixed (ref + freeze), labelled | 4,158 | 1.505 / 2.490 / .353 | 1.508 / 2.528 / .334 | 1.505 / 2.476 / .357 | 1.508 / **2.397** / **.396** |
| MD1–MD6 | all reference (MD5–6 retrospective) | 4,158 | 1.527 / 2.502 / .323 | **1.512** / 2.533 / .328 | 1.529 / 2.489 / .322 | 1.530 / **2.412** / **.370** |

MAE is a near tie everywhere: the spread is under 0.02 pooled. Event-Based has the lowest RMSE and the best rank correlation in
every pooled set except MD5–MD6 strict, where Two-Stage is slightly better on both (2.135 and .452 against 2.165 and .443). Event also has the best Spearman in every MD1–MD4 round.

## 8. Squad points (bonus-free, common population, exact optimizer, autosubs)

| Matchday | Evidence | WA | GB v4 | GB Two-Stage | Event-Based | Hindsight optimum (exact) |
|---|---|---:|---:|---:|---:|---:|
| MD1 | reference walk-forward | 16 | 36 | **48** | 47 | 112 |
| MD2 | reference walk-forward | 33 | **49** | 37 | 33 | 141 |
| MD3 | reference walk-forward | 36 | 35 | **38** | 32 | 142 |
| MD4 | reference walk-forward | 47 | 40 | 35 | **68** | 141 |
| MD5 | **strict freeze** | 34 | 45 | 47 | **49** | 119 |
| MD6 | **strict freeze** | 30 | **38** | 30 | 32 | 129 |
| **Total (mixed, labelled)** | | 196 | 243 | 235 | **261** | 784 |
| Share of hindsight | | 25.0% | 31.0% | 30.0% | 33.3% | |
| MD1–MD4 subtotal | reference | 132 | 160 | 158 | **180** | 536 |
| MD5–MD6 subtotal | strict | 64 | **83** | 77 | 81 | 248 |
| MD5 / MD6 retrospective replays | retrospective | 22 / 26 | 45 / 38 | 39 / 26 | 46 / 33 | 119 / 129 |
| All-reference total (MD5–6 retrospective) | retrospective | 180 | 243 | 223 | **259** | 784 |

Note: on MD5–MD6 strict, GB v4 has 83 and Event-Based 81. Event's six-round lead comes from MD4 (68 points); without MD4,
GB v4 leads 203 to 193.

- Regret equals the hindsight optimum minus the score, between 64 and 110 points per round for every model. The hindsight optimum is exact
  (the autosub score equals the upper bound) in all 6 rounds.
- Own-population squads are the same except MD1: WA 16, GB 38, Two-Stage 48, Event 48 (WA abstains for 658 players).
- Every squad is legal: cost ≤ 120M, at most 2 per club, one bench player per position, a legal formation.
- Shuffled-input re-solves gave identical squads for every model and round.

**No unqualified six-matchday winner.** The leader changes from round to round: Two-Stage in MD1 and MD3, GB v4 in MD2 and MD6, Event in MD4 and MD5.
Event-Based leads both six-round totals, but the evidence classes differ. Its per-round margins over GB v4 are +11, −16, −3,
+28, +4 and −6: a mean of +3 with a standard deviation of about 15. This is far from a demonstrated difference over six rounds.

## 9. Formations and key picks

- Formations are mostly 3-4-3. Exceptions are MD1 (WA 4-5-1, GB and Two-Stage 3-5-2, Event 4-4-2), MD2 Event 4-3-3, MD4 WA 3-5-2 and
  Event 4-3-3, and MD6 Event 3-5-2. Every squad spends the full budget except the MD6 Two-Stage squad (119M).
- The models converge on the same premium forwards: Mbappé, Kane, Haaland, Álvarez and Dembélé. Event also picks Raphinha.
  - Most large misses are premium starters who **did not play**: Yamal (MD5 and MD6), Kane (MD5 and MD6), Haaland (MD3), Doué (MD1 and MD5)
    and Raphinha (MD2).
  - Each such miss costs a full starter slot when the bench cannot cover it.
- The MD4 Event squad (68) had 0 non-appearing starters. Its starters included Raphinha 12 and Mbappé 6.
- Hindsight XIs are made of different one-off hauls every round: Barcola 19, Foden 22, Jørgensen 19, Jurásek 19 and Thauvin 19.
  At most 2 of the 11 hindsight starters were in any model's squad.

## 10. Error causes (corrected decomposition with cross terms)

Counterfactual MSE on the common population. Exact statements: "perfect appearance" replaces the appearance probability
by the outcome; "perfect conditional" replaces points-given-appearance by the realised points.

| Round | WA MSE → perfect app. / perfect cond. | Two-Stage | Event |
|---|---|---|---|
| MD1 | 7.45 → 6.29 / 1.57 | 7.37 → 6.17 / 1.56 | 5.85 → 4.29 / 2.01 |
| MD2 | 8.00 → 7.04 / 1.31 | 8.08 → 7.15 / 1.27 | 7.31 → 6.22 / 1.54 |
| MD3 | 6.69 → 5.89 / 1.10 | 6.60 → 5.76 / 1.08 | 6.11 → 5.10 / 1.34 |
| MD4 | 6.59 → 5.82 / 0.84 | 6.68 → 5.94 / 0.79 | 6.20 → 5.34 / 0.98 |
| MD5 (freeze) | 4.45 → 3.80 / 0.78 | 4.17 → 3.45 / 0.80 | 4.09 → 3.36 / 0.90 |
| MD6 (freeze) | 5.06 → 4.45 / 0.82 | 4.94 → 4.34 / 0.88 | 5.27 → 4.65 / 0.83 |

Knowing appearance perfectly removes 11–27% of the squared error. Knowing points given appearance perfectly removes 74–87%.
**Errors are mainly conditional** (how many points a player scores when he plays), not non-appearance. That holds in
every round and for every appearance-aware model. GB v4 has no appearance probability and is not decomposed. No
percentage attribution is made beyond these exact counterfactuals.

**Position bias** (own population, mean predicted − actual):

| | GK | DEF | MID | FWD |
|---|---:|---:|---:|---:|
| MD1–MD4 ref: WA | −0.05 | −0.27 | −0.67 | −1.29 |
| GB v4 | −0.05 | −0.39 | −0.85 | −1.17 |
| Two-Stage | +0.21 | −0.13 | −0.59 | −0.94 |
| Event | +0.56 | +0.18 | −0.22 | −0.61 |
| MD5–MD6 freeze: WA | −0.22 | −0.29 | −0.22 | −0.66 |
| GB v4 | −0.02 | −0.22 | −0.21 | −0.51 |
| Two-Stage | +0.04 | −0.10 | −0.18 | −0.41 |
| Event | +0.01 | −0.20 | −0.15 | −0.56 |

Forwards are under-predicted by every model in every period. Midfielders are under-predicted by every model, and the effect is stronger
early in the season. Event over-predicts goalkeepers early (+0.56).

**Top projections** (top 20 per round, non-appearance = 0): MD1–MD4 actual / predicted = 1.31 (WA), 1.78 (GB),
1.62 (Two-Stage), 1.19 (Event). Early-season top projections are **under**-estimated. MD5–MD6: 0.93, 0.88, 0.90 and 1.03 —
slight over-estimation, except Event. 9–15 of the 80 early top-20 slots did not play, and 2–5 of the 40 later ones.

**High-upside players.** There were 72 performances of 10 points or more. Only 7 players did it twice (Haaland, Raphinha, Guirassy, Kane, Doué, Nico Paz
and Mbappé), and the models mostly ranked them high. Event put the most of the 72 in its top 50 (21; Two-Stage 19, GB 18,
WA 15 with 5 unpredicted). Event therefore ranks high scorers best. Even so, most hauls come from different mid-priced
players every round, and no model anticipates them.

## 11. Answers

1. **Best on average:** none clearly. Event-Based has the best RMSE and Spearman pooled and the highest totals, but MAE is tied and
   squad margins are noise-level over six rounds.
2. **Leader changes between rounds:** yes, every one or two rounds, across three models.
3. **Ranks high scorers best:** Event-Based (Spearman best in 5 of 6 rounds on the common population; most 10+ hauls in its top 50).
4. **Error source:** conditional points, not non-appearance (§10). Non-appearance of premium starters still drives the
   biggest single squad losses.
5. **Position bias:** consistent under-prediction of forwards (and early midfielders) by all models.
6. **Top projections overestimated?** No, not systematically. They were under-estimated early and roughly calibrated by MD5–MD6.
7. **Same high-upside players missed?** No. The repeated high scorers are mostly selected. The misses are one-off hauls by different players.
8. **Does the fixed data change earlier conclusions?**
   - Partly. The earlier MD1–MD4 study (2,872 rows, all pool players, no prices, strict Event coverage 0) found GB v4 and Two-Stage
     best at top-11 capture. It also found the exploratory Event variant best at ranking.
   - With the season reference, strict Event becomes evaluable on MD1–MD4. Its ranking advantage holds (pooled ρ .373 vs about .30).
   - Legal squads can now be backtested. In those, the GB models' top-11 advantage does not translate into a consistent squad lead.
   - MD5/MD6 show that pre-deadline availability changed the appearance-aware models' squads by −1 to +12 points, positive in 5 of 6 cases.
9. **Most promising improvement:** reduce the conditional-points error, which accounts for 74–87% of MSE, especially the forward/midfield
   shrinkage. Candidate: a position-level calibration of points given appearance, fitted only on training rounds
   inside the walk-forward. Validate it on MD1–MD4 replays and MD7+ prospectively, not on MD5/MD6.
   On the data side, keep capturing availability before every deadline: on MD5/MD6 the flags changed squad points by −1 to +12 (+3 to +12 on MD5),
   with no model change. Nothing was tuned here.

## 12. Leakage audit and limitations

Enforced at run time; any violation raises an error and produces nothing:
- Training: only matchdays with last kickoff + 3 h ≤ cutoff. Later rounds and the target round are stripped from the inputs, and
  `check_training` is asserted. The run also explicitly checks that no target-round result reached training.
- Features: built by the pd_v1 builder, which raises on any source at or after the cutoff. `check_feature_rows` re-checks the
  cutoff, the source kickoff and the snapshot timestamps.
- Results: attached only after all four models predicted, and stored in separate files.
- Population: players first captured after a round's cutoff are excluded (11 later additions).
- Replay fidelity: capture mode reproduces both genuine freezes' predictions exactly.

Limitations, deliberately not "fixed" by leaking:
- Positions, prices and clubs for MD1–MD4 come from captures taken later (2026-11-04 onward). Their validity rests on the
  owner's invariance statement; prices are never model inputs. Players who left the pool before 2026-11-04, or were
  "not in roster" by the 2026-12-04 approved selection, cannot appear in early rounds: survivorship that is harmless if the
  pool was truly fixed.
- Historical availability is unknown for MD1–MD4 (§6), so MD1–MD4 are not directly comparable to the strict MD5/MD6 freezes.
- Inherited pd_v1 limitations: retrospective UEFA club strength (final rankings captured in Nov 2026); duplicate-identity
  detection uses the current pool; reconstructed (rule-validated) points for part of MD1–MD3.
- MD1 has a 365-player common population, because of WA coverage.
- Six rounds are too few for significance. All squad differences here are within round-to-round noise.
- Performance: the formation-scan diagnostic sometimes spends minutes in a single HiGHS solve (once more than 20 minutes). Results
  are identical when it finishes.

## 13. Tests and integrity

- New `tests/test_walk_forward.py` (12 tests) covers:
  - reference consistency, conflicts, missing values and late additions never back-filled;
  - availability blanking;
  - chronological stripping;
  - missing results never zero;
  - AUC, Brier and the decomposition;
  - solver order independence.
- `error_decomposition.py` and its tests are carried over unchanged from `feature/availability-gate-v1`.
- Full backend suite: 807 tests pass.
- Freezes, ledger and every earlier MD5/MD6 report are byte-identical (sha256 checked before and after).
- pd_v1 is unchanged (29,594 features / 27,570 targets). Nothing was written to MongoDB. Model versions are unchanged.
- The other session's checkout is unchanged (porcelain status and file hashes are identical).

## 14. Reproduce

```
cd backend
python -m app.prediction.walk_forward_run <new private output dir> <freezes dir>
```

It is read-only on MongoDB and takes about 12 minutes. The output folder must not exist yet.
