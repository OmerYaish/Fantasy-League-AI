# Prospective Evaluation — Matchday 5 (Season 12, Round 289)

**This is a strictly prospective evaluation.** All predictions were generated and frozen before the
Sport5 transfer deadline, from data captured before that deadline, and scored only after every
fixture had finished. No model was refitted, recalibrated or re-run after the deadline. It is kept
separate from the historical walk-forward backtests (matchdays 1–4 and earlier seasons), which use
reconstructed or retrospective inputs and a different candidate-population definition.

One matchday is a single sample. These results are evidence, not a model selection.

## 1. Frozen input provenance

| Item | Value |
|---|---|
| Season / round / matchday | 12 / 289 / 5 |
| Transfer deadline (verified live) | 2026-11-24 19:15 Asia/Jerusalem (UTC+02:00); first kickoff 19:45 |
| Freeze artifact | `freezes/freeze_s12_r5_20261124T100643+0200_74c96a09548b.json` (kept locally, not in Git) |
| Prediction time | 2026-11-24 10:06:43 +02:00 (9 h 08 min before the deadline) |
| **payload_sha256** | `74c96a09548b1c5ea5693c4161d5f24504ac2d3d8dedac5129efff9f567392fc` |
| file_sha256 | `e402b370ec437f5e857bc0b35f704e3cd66778c04f24b94a2dc4ee36426fd45c` |
| Pool capture | `49d6a4655e29356131511a9b3724313b`, captured 2026-11-24 10:04:47 +02:00, 1,629 players (append-only `pool_captures`) |
| Training data | 51 completed matchdays (latest: season 12 matchday 4; latest source kickoff 2026-11-04 22:00) |
| Dataset version | pd_v1 (round-5 features built in memory; stored pd_v1 not modified) |
| Code | Git commit `b5f4693d1dcdf298d4fb1fb29808f69dd64af11c`, clean working tree |
| Evaluation | 2026-11-26 12:14 +02:00 after the authorized post-matchday sync; `evaluate-freeze` with the expected payload hash; all hashes and model versions verified |

Models (fixed registered configurations):

| Model | Version | Role |
|---|---|---|
| `wa_uefa_v1_1` | 1.1+faf3261f52 | Weighted Average + UEFA, reference baseline |
| `gb_v4` | 4.0+4cd8979b56 | Gradient Boosting |
| `gb_v4_two_stage` | 4.0+3b6044c7e6 | Two-Stage Gradient Boosting (shared appearance model × conditional points) |
| `event_v3` | 3.0+9346222839 | Event-Based, **strict**: only positions from the pre-deadline capture |

## 2. Population, targets and abstentions

- Candidates: 1,633 feature rows; **1,030 eligible**; 603 excluded as stale pool entries (Sport5
  `missing_status_code` 2); 0 duplicate identities.
- Positions: 1,026 from the pre-deadline capture, 4 unknown. Availability flags: 1,026 from the
  pre-deadline capture (91 players flagged injured).
- Targets: all 1,030 in the verified-rules group — 586 official Sport5 points and 444 established
  non-appearances. No provisional, unavailable or missing targets.
- All 18 fixtures finished with complete lineups; 553 reconstructed appearances, all resolved.
- Two players appeared from outside the frozen population (Sport5 IDs 7596 and 7597, 1 point each);
  they were added to Sport5's pool after the capture. They are reported, never scored as zero.

| Model | Predicted | Abstentions |
|---|---|---|
| `wa_uefa_v1_1` | 801 / 1,030 | 229 — players with no appearance history this season or last (20 of them played, 32 points in total) |
| `gb_v4` | 1,030 | 0 |
| `gb_v4_two_stage` | 1,030 | 0 |
| `event_v3` | 1,026 | 4 — unknown pre-deadline position (none of them played) |

## 3. Metrics

Top-K: the model's K highest predictions, ties broken by player ID. **Capture** = actual points of
those K players ÷ the best possible K-player total from the **same frozen population** (oracle:
64 for K=5, 111 for K=10, 120 for K=11 — identical for the full and the common population).
**Regret** = oracle total − captured points. Top-K lists are rankings, not legal Sport5 squads
(no budget, position or club constraints are applied).

### Primary comparison — common population (797 players predicted by all four models)

| Model | MAE | RMSE | Spearman | Top-5 pts (capture / regret) | Top-10 pts (capture / regret) | Top-11 pts (capture / regret) |
|---|---:|---:|---:|---|---|---|
| `wa_uefa_v1_1` | 1.303 | 2.107 | 0.453 | 8 (0.125 / 56) | 26 (0.234 / 85) | 27 (0.225 / 93) |
| `gb_v4` | 1.324 | 2.098 | 0.417 | 15 (0.234 / 49) | 28 (0.252 / 83) | 30 (0.250 / 90) |
| `gb_v4_two_stage` | **1.291** | 2.037 | 0.489 | 27 (0.422 / 37) | 34 (0.306 / 77) | 36 (0.300 / 84) |
| `event_v3` (strict) | 1.293 | **2.020** | **0.501** | **29 (0.453 / 35)** | **47 (0.423 / 64)** | **60 (0.500 / 60)** |

### Each model's own predicted population

| Model | Rows | Coverage | MAE | RMSE | Spearman |
|---|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 801 | 0.778 | 1.298 | 2.102 | 0.457 |
| `gb_v4` | 1,030 | 1.000 | 1.070 | 1.864 | 0.532 |
| `gb_v4_two_stage` | 1,030 | 1.000 | **1.046** | 1.811 | 0.583 |
| `event_v3` | 1,026 | 0.996 | 1.059 | **1.800** | **0.586** |

Own-population MAE is lower than the common-population MAE because it includes many easy
non-playing zeros; models should be compared on the common population. Top-K results are the same in
both populations.

## 4. Recommendations (frozen prediction → actual points)

Names from the Sport5 pool (Sport5 ID in parentheses). The first 5 and 10 entries are each model's
Top-5 and Top-10. Rankings are exactly as frozen.

**`wa_uefa_v1_1` — top 11 actual 27 (predicted 41.1)**
1. Nico Paz (950), Como — 4.28 → 1
2. Anastasios Douvikas (6963), Como — 4.19 → 2
3. Fabián Ruiz (1463), PSG — 4.05 → 2
4. Raphinha (1084), Barcelona — 3.98 → 1 (14 min)
5. Erling Haaland (1039), Man City — 3.76 → 2
6. Ousmane Dembélé (1468), PSG — 3.61 → 5
7. Phil Foden (1060), Man City — 3.58 → 0 (did not play)
8. Carlos Augusto (1751), Inter — 3.48 → 6
9. Donyell Malen (1599), Roma — 3.43 → 5
10. Nicolò Tresoldi (4566), Club Brugge — 3.39 → 2
11. Aleksei Batrakov (6754), Galatasaray — 3.33 → 1

**`gb_v4` — top 11 actual 30 (predicted 43.5)**
1. Lamine Yamal (1063), Barcelona — 4.45 → 0 (did not play; flagged injured before the deadline)
2. Kylian Mbappé (1440), Real Madrid — 4.43 → 14
3. Harry Kane (1288), Bayern München — 4.41 → 0 (did not play; flagged injured before the deadline)
4. Carlos Forbs (4574), Club Brugge — 4.36 → 2
5. Vitinha (1458), PSG — 4.21 → −1
6. Nicolò Tresoldi (4566), Club Brugge — 3.99 → 2
7. Joaquin Seys (3009), Club Brugge — 3.74 → 0
8. Nico Paz (950), Como — 3.55 → 1
9. Luis Suárez (4105), Sporting CP — 3.52 → 9
10. Serhou Guirassy (2812), Dortmund — 3.50 → 1
11. Fabián Ruiz (1463), PSG — 3.36 → 2

**`gb_v4_two_stage` — top 11 actual 36 (predicted 42.9)**
1. Kylian Mbappé (1440), Real Madrid — 4.77 → 14
2. Erling Haaland (1039), Man City — 4.52 → 2
3. Ousmane Dembélé (1468), PSG — 4.13 → 5
4. Vitinha (1458), PSG — 3.87 → −1
5. Federico Valverde (954), Real Madrid — 3.82 → 7
6. Nicolò Tresoldi (4566), Club Brugge — 3.81 → 2
7. Alexis Mac Allister (2951), Liverpool — 3.81 → 1
8. Serhou Guirassy (2812), Dortmund — 3.59 → 1
9. Nico Paz (950), Como — 3.57 → 1
10. Fermín López (1078), Barcelona — 3.50 → 2
11. Carlos Forbs (4574), Club Brugge — 3.48 → 2

**`event_v3` (strict) — top 11 actual 60 (predicted 50.1)**
1. Raphinha (1084), Barcelona — 5.56 → 1 (14 min)
2. Julián Álvarez (1038), Atlético Madrid — 5.48 → 5
3. Erling Haaland (1039), Man City — 5.23 → 2
4. Kylian Mbappé (1440), Real Madrid — 5.12 → 14
5. Vinícius Júnior (934), Real Madrid — 4.53 → 7
6. Nico Paz (950), Como — 4.51 → 1
7. Phil Foden (1060), Man City — 4.22 → 0 (did not play)
8. Ousmane Dembélé (1468), PSG — 4.08 → 5
9. Achraf Hakimi (1451), PSG — 3.87 → 3
10. Álex Grimaldo (3135), Atlético Madrid — 3.76 → 9
11. Anthony Gordon (1025), Barcelona — 3.69 → 13

Top-11 overlap (shared players): WA–GB 3, WA–Two-Stage 4, WA–Event 5, GB–Two-Stage 6, GB–Event 2,
Two-Stage–Event 4. Only Nico Paz appears in all four lists.

**Highest actual scorers and each model's rank** (WA / GB / Two-Stage / Event; all were in the frozen population):

| Player | Points | Ranks |
|---|---:|---|
| Kylian Mbappé (Real Madrid) | 14 | 12 / 2 / 1 / 4 |
| Bruno Fernandes (Man Utd) | 13 | 39 / 26 / 72 / 94 |
| Anthony Gordon (Barcelona) | 13 | 165 / 36 / 18 / 11 |
| Antonio Nusa (Leipzig) | 13 | 119 / 92 / 102 / 226 |
| Alexander Isak (Liverpool) | 11 | 216 / 510 / 338 / 419 |
| Cucho Hernández (Betis) | 11 | 489 / 661 / 583 / 592 (one earlier appearance) |
| Jude Bellingham (Real Madrid) | 9 | 130 / 41 / 59 / 26 |
| Alisson (Liverpool) | 9 | 493 / 240 / 208 / 124 |
| Álex Grimaldo (Atlético) | 9 | 102 / 78 / 30 / 10 |
| Luis Suárez (Sporting CP) | 9 | 13 / 9 / 12 / 24 |

## 5. Error analysis (common population)

| Actual outcome | Rows | WA MAE / bias | GB MAE / bias | Two-Stage MAE / bias | Event MAE / bias |
|---|---:|---|---|---|---|
| Did not appear (0) | 266 | 0.74 / +0.74 | 0.78 / +0.78 | 0.76 / +0.76 | 0.87 / +0.87 |
| Appeared, negative | 21 | 3.10 / +3.10 | 2.98 / +2.98 | 3.07 / +3.07 | 2.76 / +2.76 |
| Appeared, 0 | 25 | 1.37 / +1.37 | 1.41 / +1.41 | 1.51 / +1.51 | 1.27 / +1.27 |
| 1–2 | 370 | 0.59 / −0.07 | 0.63 / −0.15 | 0.61 / −0.02 | 0.61 / +0.08 |
| 3–5 | 38 | 2.98 / −2.98 | 2.99 / −2.99 | 2.84 / −2.84 | 2.70 / −2.63 |
| 6–9 | 71 | 4.90 / −4.90 | 4.81 / −4.81 | 4.67 / −4.67 | 4.53 / −4.53 |
| 10+ | 6 | 10.48 / −10.48 | 10.22 / −10.22 | 10.07 / −10.07 | 10.01 / −10.01 |
| Overall bias | 797 | −0.32 | −0.33 | −0.26 | −0.17 |

Measured findings:

- **High scorers are hard to anticipate for every model.** Players with 6+ points were under-predicted
  by about 4.5–10 points. Event-Based gave them the highest mean prediction (2.01 vs 1.74 for GB and
  1.89 for Two-Stage) and had the best Spearman among players who appeared (0.326 vs 0.275 / 0.272),
  but it also missed most hauls (e.g. Bruno Fernandes, Antonio Nusa, Alexander Isak).
- **Appearance probability** (shared estimator used by WA, Two-Stage and Event): Brier 0.133 vs 0.249
  for a constant base rate; players given ≥ 0.8 appeared 89% of the time, yet 37 such players did not
  play (e.g. Phil Foden, Rúben Dias, Pau Cubarsí).
- **Plain Gradient Boosting and injury flags:** Lamine Yamal and Harry Kane carried Sport5's injury
  flag in the pre-deadline capture, but `gb_v4` ranked them #1 and #3; neither played. Models using the
  shared appearance estimator (which down-weights injured players) did not place them in their top 11.
  *Hypothesis:* GB has never seen a training row with a genuine pre-deadline availability flag (no
  completed historical matchday has one), so it cannot learn the flag's effect.
- Top-11 results depend on a few hauls: Event-Based's 60 points rest largely on Mbappé (14),
  Anthony Gordon (13), Álex Grimaldo (9) and Vinícius (7).

## 6. Interpretation

- **Event-Based's first leakage-safe result:** with genuine pre-deadline positions it reached 99.6%
  coverage and was best on RMSE, Spearman and every Top-K measure, while tying Two-Stage on MAE.
  This is consistent in direction with the earlier retrospective-position experiment, which could not
  be trusted as leakage-free.
- **Two-Stage Gradient Boosting is the principal competitor:** lowest MAE, second-best ranking and
  Top-K, and better than both WA v1.1 and plain GB on every common-population measure.
- **Why one matchday cannot establish superiority:** 797 common rows come from a single round with
  correlated outcomes (18 fixtures); Top-K totals swing with one or two hauls; the MAE difference
  between Two-Stage and Event-Based is 0.002. Ranking leaders changed between the historical
  backtests and this round.
- **Keep historical and prospective results separate:** historical matchdays 1–4 used reconstructed or
  retrospective inputs and a candidate population without pool-only players, whereas this round's
  frozen population includes about 270 pool-only candidates with no history. Absolute metrics are
  therefore not comparable across the two groups, and they must never be pooled into one table.

## 7. Data-quality limitations

- Two appearing players were not in the frozen population (added to the pool after the capture).
- Four eligible players had no pre-deadline position (Event-Based abstained; none played).
- Seven known small differences between reconstructed and official season totals remain (unrelated to
  round 289 targets, which used official points where published).
- The freeze artifact itself is stored locally (`freezes/`, not in Git) because it contains the full
  player-level data; its payload hash above identifies it.

## 8. Training-data freshness for later prospective rounds (resolved)

**Issue (found 2026-11-26):** the freeze trained on the stored pd_v1 targets, and pd_v1 is deliberately
not rebuilt, so it ends at matchday 4. A matchday-6 freeze would have trained WA, GB and Two-Stage on
the same 27,570 targets as the matchday-5 freeze, while their features already contained matchday-5
appearances and Event-Based learned from per-fixture history that included matchday 5.

**Fix:** `freeze-predictions` now adds, in memory only, every round that was fully completed before
both the target round's cutoff and the prediction time but is missing from stored pd_v1 targets:

- Its feature rows are rebuilt with the same pd_v1 builder **as of that round's own cutoff**, using the
  round's latest append-only pool capture taken before that round's own deadline (otherwise only legacy
  snapshot rows captured before its cutoff). No current price, position, injury flag or team record is
  used. Snapshot timestamps are compared on the Sport5 (Israel) clock.
- Its target rows come from the same builder with their original quality labels; missing targets are
  never invented or set to zero; stored rows of the round are replaced, never duplicated.
- Stored pd_v1 and the walk-forward backtests are unchanged; the models, their versions and
  hyperparameters are unchanged. The freeze payload records the base pd_v1 fingerprint, the added
  rounds, row counts, target-quality breakdown, snapshot provenance, the training cutoff and the
  extended training fingerprint (additive fields; older freezes still load).

**Validation (read-only matchday-6 trial, 2026-11-26):** matchday 5 contributed 1,633 feature rows and
1,635 target rows (588 official, 1,047 no-appearance); training targets rose from 27,570 to 29,205.
The rebuilt matchday-5 rows match, field for field, the features the original matchday-5 freeze used
before its deadline (0 differences over its 1,030 eligible players; latest source 2026-11-04 22:00).
Coverage is unchanged (WA 823, GB 1,036, Two-Stage 1,036, Event 1,032 of 1,036).

**Effect on the evaluation protocol:** the matchday-5 freeze and its evaluation are unchanged. From
matchday 6 on, each freeze automatically trains on all valid completed matchdays through the same fixed
learning procedure; this changes the training data, not the algorithms.
