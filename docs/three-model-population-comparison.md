# Three-model candidate population vs the four-model population: season 12, MD1–MD6

**Where things are:**
- **Branch:** `research/three-model-population`, from `research/ensemble-experiment` @ 0313b9a.
- **Code:** `backend/app/prediction/population_comparison.py`. It is research only, explicitly invoked, and imported
  by nothing in the application. It reuses the ensemble definitions, loaders, optimizer call and scoring from
  `ensemble_experiment.py` unchanged.
- **Machine-readable output** (private, git-ignored): `freezes/population_20261210/population_comparison.json`.

**Verdict.**
- **WA's coverage was not a meaningful restriction.** Dropping WA from the common-population constraint adds
  215–658 players per round, but almost none of them are realistic starters.
- **Every squad from MD2 to MD6 is identical, apart from one equal-ensemble squad in MD2.** All the movement comes
  from MD1, where WA covered only 365 players.
- **The six-round effect is between −1 and +2 points per method,** and the ranking of the methods does not change:
  consensus 266, Event 262, equal ensemble 252, GB v4 245, Two-Stage 235.
- **Each model's own coverage (Population C) equals Population B in every round,** so it adds nothing.
- **The earlier conclusions stand.** Event-Based is the strongest individual model, the equal ensemble does not beat
  it, and the consensus lead remains fragile.

## 1. Motivation and populations

WA abstains on many players early in the season, so requiring a prediction from all four models shrank the
candidate pool to 365 of 1,023 players in MD1. That could have handicapped GB v4, Two-Stage, Event and the
ensembles. Only the population changes in this experiment. WA itself is not removed, retrained or changed, and its
results stay as published.

| Population | Definition | Role |
|---|---|---|
| A | Valid predictions from WA, GB v4, Two-Stage and Event | Historical comparison; reproduced |
| **B** | Valid predictions from GB v4, Two-Stage and Event | **Primary**; identical for all five methods |
| C | Each advanced model's own coverage | Diagnostic |

Every population is limited to valid candidates: players in the season reference with a position, price and club,
and with a verified outcome.
- **MD5/MD6:** the reference is the frozen pool.
- **MD1–MD4:** it is the documented season-level pool, under the user-confirmed fixed prices, positions and
  selectable pool.
- **Exclusions:** at MD5, GB v4, Two-Stage and WA predicted four players (1904, 2137, 2146, 6746) that have no
  position or price in the pool. They entered through appearance history and are excluded everywhere, as before.

**Nothing else changes:**
- the predictions as stored, the walk-forward replays (provenance checked on load) and the original freezes (hash
  verified on load);
- prices, positions, the optimizer and its lexicographic objective, the deterministic tie-break;
- 120M budget, at most two players per club, 15 players (11 starters and one substitute per position), seven
  formations;
- Sport5 automatic substitutions; no captain or chips.

## 2. Coverage

| MD | Source | A | B | C (GB / TS / Event) | Added A→B | GK | DEF | MID | FWD | Added players in any method's top-K* |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---|
| 1 | replay | 365 | 1,023 | 1,023 / 1,023 / 1,023 | 658 | 88 | 211 | 287 | 72 | Event 10, equal ensemble 5, others 0 |
| 2 | replay | 671 | 1,023 | same as B | 352 | 66 | 112 | 135 | 39 | 0 |
| 3 | replay | 737 | 1,023 | same as B | 286 | 64 | 90 | 103 | 29 | 0 |
| 4 | replay | 769 | 1,023 | same as B | 254 | 62 | 79 | 87 | 26 | 0 |
| 5 | freeze | 797 | 1,026 | same as B | 229 | 59 | 70 | 74 | 26 | 0 |
| 6 | freeze | 819 | 1,034 | same as B | 215 | 59 | 61 | 68 | 27 | 0 |

\* Top-K means a method's realistic candidates on Population B: its top 8 GK, 20 DEF, 20 MID and 12 FWD, as in the
within-position study.

**After MD1, none of the added players ranks among any method's realistic candidates.** WA abstains mainly on
players with little or no history, and the advanced models also rate those players low.

**Feasibility:** every population allowed a legal squad, and every squad uses 120.0M (Two-Stage MD6: 119.0M) with at
most two players per club.

## 3. Population A reproduction (exact)

| MD | WA | GB v4 | Two-Stage | Event | Equal ensemble | Consensus |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 16 | 36 | 48 | 47 | 48 | 38 |
| 2 | 33 | 49 | 37 | 33 | 47 | 46 |
| 3 | 36 | 35 | 38 | 32 | 33 | 47 |
| 4 | 47 | 40 | 35 | 68 | 38 | 32 |
| 5 | 34 | 45 | 47 | 49 | 47 | 63 |
| 6 | 30 | 38 | 30 | 32 | 37 | 41 |
| **Total** | **196** | **243** | **235** | **261** | **250** | **267** |

## 4. Population B leaderboard (primary)

| MD | GB v4 | Two-Stage | Event | Equal ensemble | Consensus |
|---|---:|---:|---:|---:|---:|
| 1 | 38 | 48 | 48 | 52 | 37 |
| 2 | 49 | 37 | 33 | 45 | 46 |
| 3 | 35 | 38 | 32 | 33 | 47 |
| 4 | 40 | 35 | 68 | 38 | 32 |
| 5 | 45 | 47 | 49 | 47 | 63 |
| 6 | 38 | 30 | 32 | 37 | 41 |
| **Total** | **245** | **235** | **262** | **252** | **266** |
| Mean per MD | 40.8 | 39.2 | 43.7 | 42.0 | 44.3 |

Population C gives exactly the Population B squads and scores for GB v4, Two-Stage and Event, because C equals B.

### Population B squads

**Objectives are on different scales:**
- For GB, Two-Stage, Event and the equal ensemble, "Pred XI" is predicted fantasy points.
- For consensus it is a sum of percentiles (about 10.7). It is not points and must not be compared with the others.

| MD | Method | Formation | Pred XI | Actual XI | Substitute points | Final | Cost (M) | Starting XI | Bench |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| 1 | GB | 3-5-2 | 9.06 | 38 | 0 | 38 | 120.0 | 1270, 1452, 3135, 2947, 1458, 934, 2958, 953, 1869, 1038, 1288 | 887, 6706, 4631, 7076 |
| 1 | TS | 3-5-2 | 13.27 | 48 | 0 | 48 | 120.0 | 945, 1452, 1293, 3164, 1025, 2952, 975, 1273, 954, 1288, 1468 | 3016, 4465, 3176, 4614 |
| 1 | Event | 3-4-3 | 37.38 | 48 | 0 | 48 | 120.0 | 1589, 1451, 1267, 3198, 1084, 2834, 1025, 3596, 1288, 2812, 1603 | 2950, 6740, 2874, 4701 |
| 1 | Equal | 3-5-2 | 18.66 | 50 | 2 | 52 | 120.0 | 1589, 1451, 2947, 3198, 1381, 1084, 1025, 2958, 3596, 1288, 2812 | 4087, 6740, 4477, 7076 |
| 1 | Consensus | 3-5-2 | (10.76 rank) | 37 | 0 | 37 | 120.0 | 1270, 1452, 2947, 3164, 2957, 1458, 1025, 2958, 1078, 1288, 1038 | 1589, 6740, 6716, 7076 |
| 2 | GB | 3-4-3 | 20.46 | 49 | 0 | 49 | 120.0 | 999, 1293, 3136, 4465, 1025, 1078, 4537, 4200, 1038, 1440, 1039 | 6750, 6990, 5978, 6942 |
| 2 | TS | 3-4-3 | 22.58 | 37 | 0 | 37 | 120.0 | 7120, 1007, 3190, 1212, 2799, 4200, 1273, 954, 1288, 1038, 1039 | 6750, 4324, 7026, 6942 |
| 2 | Event | 4-3-3 | 42.89 | 33 | 0 | 33 | 120.0 | 2805, 2963, 1267, 1007, 2947, 1084, 3128, 2974, 1038, 1288, 2812 | 7074, 6946, 6793, 6942 |
| 2 | Equal | 3-4-3 | 26.24 | 45 | 0 | 45 | 120.0 | 4423, 1007, 2963, 6944, 2799, 1084, 4200, 1025, 1038, 1288, 2812 | 7074, 6938, 6793, 7265 |
| 2 | Consensus | 3-5-2 | (10.65 rank) | 46 | 0 | 46 | 120.0 | 999, 1007, 1293, 1212, 2799, 1277, 4200, 2958, 4540, 1039, 4177 | 7074, 6946, 6793, 6942 |
| 3 | GB | 3-4-3 | 31.11 | 35 | 0 | 35 | 120.0 | 999, 4142, 1007, 4468, 1598, 1063, 4574, 1458, 1468, 1440, 4566 | 7074, 6938, 6955, 6942 |
| 3 | TS | 3-4-3 | 35.61 | 37 | 1 | 38 | 120.0 | 3341, 1007, 6864, 3059, 1063, 954, 1458, 1025, 1468, 1039, 1440 | 7074, 6938, 7026, 6942 |
| 3 | Event | 3-4-3 | 42.14 | 31 | 1 | 32 | 120.0 | 6791, 6701, 3198, 6884, 934, 3142, 2974, 3226, 1039, 1440, 1038 | 1373, 7046, 6955, 6942 |
| 3 | Equal | 3-4-3 | 32.30 | 32 | 1 | 33 | 120.0 | 6805, 1007, 3198, 6864, 1063, 1458, 954, 2974, 1039, 1440, 1468 | 1373, 6938, 6955, 6942 |
| 3 | Consensus | 3-4-3 | (10.72 rank) | 46 | 1 | 47 | 120.0 | 945, 1007, 3198, 2968, 1063, 4574, 1458, 3142, 1039, 4105, 4177 | 7074, 6938, 6955, 6942 |
| 4 | GB | 3-4-3 | 36.35 | 38 | 2 | 40 | 120.0 | 4423, 1007, 3009, 1070, 1063, 1458, 2951, 4481, 1440, 1288, 1468 | 7074, 6938, 7051, 7112 |
| 4 | TS | 3-4-3 | 37.05 | 35 | 0 | 35 | 120.0 | 4473, 1007, 3135, 1070, 1063, 4481, 2951, 1458, 1440, 1288, 2812 | 7074, 6938, 7051, 6942 |
| 4 | Event | 4-3-3 | 42.52 | 68 | 0 | 68 | 120.0 | 1270, 7046, 2963, 1451, 7047, 1084, 2834, 4537, 1440, 2812, 1038 | 7308, 6993, 7268, 6942 |
| 4 | Equal | 3-4-3 | 35.98 | 38 | 0 | 38 | 120.0 | 1270, 1007, 3135, 7046, 1063, 1458, 4481, 4537, 1440, 1288, 2812 | 7074, 6938, 7268, 6942 |
| 4 | Consensus | 3-4-3 | (10.72 rank) | 32 | 0 | 32 | 120.0 | 1270, 1007, 3135, 3198, 4481, 4537, 1458, 1025, 1440, 1288, 2812 | 7048, 7046, 7268, 7112 |
| 5 | GB | 3-4-3 | 41.21 | 43 | 2 | 45 | 120.0 | 6867, 3009, 7047, 1901, 1063, 4574, 1458, 950, 1440, 1288, 4105 | 7074, 7079, 6915, 6942 |
| 5 | TS | 3-4-3 | 40.62 | 41 | 6 | 47 | 120.0 | 6867, 6864, 1070, 3009, 1458, 954, 2951, 950, 1440, 1039, 1468 | 6996, 7047, 4481, 5251 |
| 5 | Event | 3-4-3 | 47.08 | 46 | 3 | 49 | 120.0 | 6867, 3135, 1901, 6864, 1084, 950, 1060, 4481, 1038, 1039, 1440 | 7308, 7046, 7054, 6942 |
| 5 | Equal | 3-4-3 | 39.31 | 45 | 2 | 47 | 120.0 | 6867, 1901, 3135, 6864, 950, 1458, 1084, 4574, 1440, 1039, 1038 | 7308, 7046, 7051, 5251 |
| 5 | Consensus | 3-4-3 | (10.77 rank) | 63 | 0 | 63 | 120.0 | 6867, 1901, 3135, 1007, 950, 1458, 1025, 4200, 1440, 1039, 1468 | 7308, 7046, 7268, 6942 |
| 6 | GB | 3-4-3 | 39.60 | 38 | 0 | 38 | 120.0 | 2441, 1739, 4468, 1007, 1458, 4268, 4481, 954, 1440, 1038, 4566 | 7048, 7060, 2951, 873 |
| 6 | TS | 3-4-3 | 41.20 | 30 | 0 | 30 | 119.0 | 2441, 1739, 4465, 4468, 954, 2951, 1025, 1458, 1440, 1038, 4566 | 999, 7060, 4128, 5251 |
| 6 | Event | 3-5-2 | 41.16 | 32 | 0 | 32 | 120.0 | 1270, 1293, 1267, 3135, 1084, 1025, 3596, 4537, 4481, 1038, 1039 | 7074, 7046, 7054, 5251 |
| 6 | Equal | 3-4-3 | 37.40 | 37 | 0 | 37 | 120.0 | 2441, 3135, 1293, 1739, 1025, 4537, 4481, 1084, 1440, 1038, 3178 | 7074, 7046, 6998, 5251 |
| 6 | Consensus | 3-4-3 | (10.80 rank) | 41 | 0 | 41 | 120.0 | 2441, 3135, 1007, 1293, 1025, 4481, 4537, 1458, 1440, 3178, 873 | 1105, 7047, 1596, 5251 |

All 30 squads have 15 distinct players and at most two players per club, and use 119.0–120.0M. No captain or chip
was applied.

## 5. Population effect (B − A)

| Method | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 | Six-round effect |
|---|---:|---:|---:|---:|---:|---:|---:|
| GB v4 | +2 | 0 | 0 | 0 | 0 | 0 | **+2** |
| Two-Stage | 0 | 0 | 0 | 0 | 0 | 0 | **0** |
| Event | +1 | 0 | 0 | 0 | 0 | 0 | **+1** |
| Equal ensemble | +4 | −2 | 0 | 0 | 0 | 0 | **+2** |
| Consensus | −1 | 0 | 0 | 0 | 0 | 0 | **−1** |

### What changed

**MD1**, where WA covered only 365 players:
- **GB:** predicted XI +0.015; one starter swapped (1458 in, 1397 out); new candidates only on the bench; +2.
- **Two-Stage:** identical squad.
- **Event:**
  - two added players start (1589 and 1603, replacing 4051 and 1585);
  - formation 4-4-2 → 3-4-3;
  - predicted XI +0.26; actual +1.
- **Equal ensemble:**
  - three starters changed, including the new player 1589;
  - predicted XI +0.09;
  - actual +4, including 2 more substitute points.
- **Consensus:**
  - two starters changed; added players only on the bench;
  - formation 4-5-1 → 3-5-2;
  - −1.

**MD2:** only the equal ensemble changed.
- One added player (7265) took a bench place, which freed budget and moved two starters (1025 and 6944 in, 3137 and
  4481 out).
- The predicted XI improved by 0.08, but the actual score fell by 2.
- The cause is luck: the Population A squad had collected 12 automatic-substitution points.

**MD3–MD6:** the starting XI, bench and formation are identical for every method. Consensus's percentile objective
moves slightly (+0.05 to +0.18), because percentiles are recomputed over the larger population, but its squads do not
change.

**Coverage effect vs forecasting effect.** Every difference in the table above is a coverage effect: identical
predictions, a larger pool. It is small and has no consistent sign. The forecasting comparison is how methods differ
on the same population; it is essentially the same on A and on B (§6). A larger population did not raise actual
points in any systematic way, because the optimizer's best squads are built from players already present in
Population A.

## 6. Robustness on Population B (six rounds, descriptive only)

The strongest individual advanced model on B is **Event (262)**. In the table, a difference is the method minus
Event per matchday, and "omit one MD" is the total difference with each matchday removed in turn.

| Method vs Event | Per-MD difference (MD1…MD6) | Total | W/L/T | Median | Best / worst | Omit one MD |
|---|---|---:|---|---:|---|---|
| Consensus | −11, +13, +15, −36, +14, +9 | +4 | 4/2/0 | +11 | +15 / −36 | +15, −9, −11, +40, −10, −5 |
| Equal ensemble | +4, +12, +1, −30, −2, +5 | −10 | 4/2/0 | +2.5 | +12 / −30 | −14, −22, −11, +20, −8, −15 |
| GB v4 | −10, +16, +3, −28, −4, +6 | −17 | 3/3/0 | −0.5 | +16 / −28 | −7, −33, −20, +11, −13, −23 |
| Two-Stage | 0, +4, +6, −33, −2, −2 | −27 | 2/3/1 | −1 | +6 / −33 | −27, −31, −33, +6, −25, −25 |

**Rankings by six-round total:**

| Scope | Ranking |
|---|---|
| Population A, all six rounds | Consensus 267 > Event 261 > equal 250 > GB 243 > Two-Stage 235 > WA 196 |
| Population B, all six rounds | Consensus 266 > Event 262 > equal 252 > GB 245 > Two-Stage 235 |
| B without MD4 | Consensus > equal > GB > Two-Stage > **Event (last)** |
| B without MD5 | Event > equal > consensus > GB > Two-Stage |
| B without MD1 | Consensus > Event > GB > equal > Two-Stage |
| B without MD2, MD3 or MD6 | Event first |

The ranking orders are the same on Population A.

**Reading the rankings:**
- **The only stable result is that Two-Stage is last among the advanced methods.**
- **Event's lead over the other individual models depends on MD4.**
- **The consensus lead over Event:**
  - is +4 on B and +6 on A;
  - reverses when any of MD2, MD3, MD5 or MD6 is omitted;
  - rests mainly on MD5 (+14).
- **The equal ensemble:**
  - beats GB by +7 (the lead flips to −7 without MD1) and Two-Stage by +17 (positive in every omission);
  - trails Event by 10 (positive only without MD4).
- **No significance is claimed.** Six rounds, four of them reconstructions, cannot support it.

## 7. Prediction quality on Population B

Each value is the mean of per-round values: MD1–MD4 / MD5–MD6 / all six.

| Method | MAE | RMSE | Bias | Spearman | Kendall τb | Top-11 capture |
|---|---|---|---|---|---|---|
| GB v4 | 1.259 / 1.098 / 1.205 | 2.360 / 1.932 / 2.218 | −0.64 / −0.23 / −0.50 | 0.411 / 0.536 / 0.453 | 0.322 / 0.419 / 0.354 | 0.36 / 0.34 / 0.35 |
| Two-Stage | 1.303 / 1.093 / 1.233 | 2.302 / 1.905 / 2.169 | −0.38 / −0.15 / −0.30 | 0.388 / 0.563 / 0.447 | 0.302 / 0.439 / 0.348 | 0.36 / 0.27 / 0.33 |
| Event | 1.371 / 1.083 / 1.275 | **2.206** / 1.928 / **2.114** | **−0.04** / −0.20 / **−0.09** | 0.416 / 0.553 / 0.461 | 0.319 / 0.430 / 0.356 | 0.38 / 0.41 / 0.39 |
| Equal ensemble | 1.288 / **1.079** / 1.218 | 2.265 / **1.905** / 2.145 | −0.35 / −0.19 / −0.30 | 0.419 / 0.563 / 0.467 | 0.321 / 0.439 / 0.360 | **0.42 / 0.43 / 0.43** |
| Consensus (rank metrics only) | – | – | – | **0.421 / 0.565 / 0.469** | **0.322 / 0.440 / 0.362** | 0.38 / 0.40 / 0.38 |

**Per-position Spearman over six rounds** (GK / DEF / MID / FWD):

| Method | GK | DEF | MID | FWD |
|---|---:|---:|---:|---:|
| GB | 0.41 | 0.30 | 0.51 | 0.58 |
| Two-Stage | 0.41 | 0.30 | 0.51 | 0.60 |
| Event | 0.39 | 0.35 | 0.50 | 0.56 |
| Equal | 0.40 | 0.34 | 0.52 | 0.58 |
| Consensus | 0.41 | 0.34 | 0.52 | 0.59 |

Kendall per position follows the same order.

**Metrics are not comparable to the Population A report.** Population B adds hundreds of mostly non-playing,
low-predicted players. They lower MAE, raise Spearman and Kendall, and do not change the selected squads.

**Comparison on the same population:**
- GB has the lowest MAE pooled over all six rounds; Event has the lowest RMSE and the smallest bias.
- The equal ensemble and consensus rank best overall (Spearman about 0.47).
- No method ranks noticeably better than another within a position.
- None of these differences translates consistently into squad points.

### How consensus differs from averaging points

Consensus replaces each model's points with a global percentile across all positions.
- **No information on magnitude.** A forward predicted 5.0 and one predicted 3.0 can both sit near the 99th
  percentile, so the optimizer is almost indifferent between them.
- **Different use of the budget.** Near the top of the pool the percentile scale is flat, so the optimizer stops
  trading points for price the way the point-valued methods do.
- **Little change in shape.** Its starting XIs on B use 3-5-2 twice and 3-4-3 four times, much like the others.
- **Its objective (sum of percentiles) is not an expected score.** Any squad-level advantage it shows cannot be
  traced to forecasting accuracy.

## 8. Findings on the questions asked

1. **High-quality candidates added:** only in MD1, where Event gains 10 and the equal ensemble 5 realistic
   candidates. In MD2–MD6 there are none.
2. **Selected starting XIs:**
   - MD1: changed for four of five methods.
   - MD2: changed for the equal ensemble only.
   - MD3–MD6: unchanged.
3. **Predicted objective:** +0.01 to +0.26 points where squads changed (weakly larger by construction).
4. **Actual points:** +2, 0, +1, +2 and −1 over six rounds, for GB, Two-Stage, Event, equal and consensus.
5. **Best individual model:** unchanged (Event).
6. **Consensus against Event:** still ahead (+4, down from +6) and still fragile.
7. **Ensemble against individual models:** unchanged. It trails Event and beats GB and Two-Stage.
8. **Positions and formations:** unchanged after MD1. In MD1, Event moved 4-4-2 → 3-4-3 and consensus 4-5-1 → 3-5-2.

**Why the rankings don't move.** The players WA abstains on are, after MD1, ones the advanced models also rate far
outside their realistic candidates. The budget (every squad spends about 120M) and the two-per-club limit, not
pool size, determine the optimal squads.

## 9. Limitations

- **Six rounds; MD1–MD4 are reconstructions.** They use the season-level pool and prices, and availability was not
  captured.
- **Only the four original models are prospective, and only in MD5–MD6.** The ensembles and this population change
  are retrospective in every round. The experiment is development evidence, not independent prospective
  validation.
- **MD1 effects** may reflect the reconstruction's flat appearance prior as much as the population.

## 10. Recommendation

- **Use Population B (the three-model common population) for the project's comparison of advanced models.** It is
  the more principled choice, because WA's abstentions should not constrain the other models. Report Population A
  only as the historical baseline that includes WA.
- **State clearly that the change is immaterial in practice.** On Population B:
  - Event 262, equal ensemble 252, GB v4 245, Two-Stage 235;
  - consensus 266 as an exploratory, fragile result.

  The same conclusions hold as before.
- **For the final project, Event-Based remains the most defensible single prediction model.** It is the best
  individual model on both populations, although its lead depends on MD4. Present the ensembles as tested
  alternatives without a demonstrated advantage. The definitive comparison needs matchdays after MD6, scored
  prospectively.
