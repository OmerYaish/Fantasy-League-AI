# Fixed-weight ensemble experiment: season 12, MD1–MD6

**Where things are:**
- **Branch:** `research/ensemble-experiment`, from `feature/season12-walk-forward` @ bb30bd3.
- **Code:** `backend/app/prediction/ensemble_experiment.py`. It is research only, explicitly invoked, and imported by
  nothing in the application; a test enforces this.
- **Machine-readable output** (private, git-ignored): `freezes/ensemble_20261210/` (`ensemble_experiment.json`,
  `ensemble_summary.json`).

**Verdict.**
- **`ensemble_equal_v1` does not beat the best fixed single model.** It scores 250 against Event's 261 (−11). It beats
  GB v4 by +7, Two-Stage by +15 and WA by +54.
- **Gains appear only in prediction metrics.** It has the lowest MAE, the highest Spearman and the best top-11
  capture, but these do not turn into more legal-squad points than Event.
- **The exploratory `ensemble_consensus_v1` scored 267 (+6 over Event).** That lead disappears when any one of
  MD2, MD3, MD5 or MD6 is omitted, and it rests on a single round (MD5, +14).

**Recommendation:** neither ensemble should replace a single model in the final project. Report the equal ensemble
as a documented negative result. If it is kept at all, keep it only as a pre-registered shadow for matchdays after
MD6.

## 1. Definitions (fixed before any squad score was computed)

**`ensemble_equal_v1`.**
- For every player with a valid prediction from all three members:
  `(gb_v4 + gb_v4_two_stage + event_v3) / 3`, in expected fantasy points.
- There are no fitted weights and no imputation. A player missing from any member is excluded.
- The aggregation functions receive predictions only, never results (tested).

**`ensemble_consensus_v1` (exploratory).**
- For each member, every player in the evaluated population gets the percentile of his prediction across the
  whole population: 1 = highest, 0 = lowest, with average ranks for ties.
- The score is the plain mean of the three percentiles. The algorithm was written into the code before it was run
  and was not revised afterwards.
- The score is dimensionless.
  - It discards the members' point scale, so a gap of 0.1 predicted points near the top can be worth as much as a
    gap of 1 point lower down.
  - The optimizer still sums it over the starting XI, so the selected squad reflects rank agreement, not expected
    points.
  - Its "predicted XI" (about 10.5) is not comparable to points and is not reported as such. MAE, RMSE and bias are
    undefined for it.

**Unchanged for every squad:**
- the exact MILP optimizer and its objective: maximise the starting XI's predicted points, then the bench, then
  lowest player ids;
- 120M budget, at most two players per club, 15 players (11 starters and one substitute per position), seven
  formations;
- Sport5 automatic substitutions;
- no captain, chips, or Bench Score.

## 2. Inputs, coverage and integrity

| MD | Round | Source | Members' coverage (all three) | Four-model common population |
|---|---|---|---:|---:|
| 1 | 285 | walk-forward reference replay | 1,023 | 365 |
| 2 | 286 | walk-forward reference replay | 1,023 | 671 |
| 3 | 287 | walk-forward reference replay | 1,023 | 737 |
| 4 | 288 | walk-forward reference replay | 1,023 | 769 |
| 5 | 289 | original freeze (`74c96a09…92fc`) | 1,026 | 797 |
| 6 | 290 | original freeze (`8666a422…b01e`) | 1,034 | 819 |

**Coverage.** The three members cover practically the whole pool. WA abstains on many players early in the season,
which is why the four-model population is small in MD1–MD3. At MD5, Event lacks 4 of the 1,030 rows (the
position- and price-less players documented in the walk-forward report).

**Checks run on every load:**
- **MD5/MD6:** the payload SHA-256 is recomputed and must equal both the stored and the expected hash, and the
  prediction must be made before the deadline.
- **MD1–MD4:** the replay's own provenance must show:
  - prediction 30 min before the cutoff;
  - training on season-12 matchdays 1…k−1 only;
  - the last training kickoff at least 3 h before the cutoff;
  - availability not captured.
- **Model versions:** identical in all rounds (`wa 1.1+faf3261f52`, `gb 4.0+4cd8979b56`, `two-stage 4.0+3b6044c7e6`,
  `event 3.0+9346222839`).
- **Squads:** every squad is re-checked with `check_squad`, and scoring confirms that no captain or chip was
  applied.

**Evidence type.** Every ensemble value is constructed retrospectively, so it is development evidence even for MD5
and MD6, whose inputs are genuine prospective freezes.

### Baseline reproduction (four-model population): exact

| MD | WA | GB v4 | Two-Stage | Event | Equal ensemble | Consensus (exploratory) |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 16 | 36 | 48 | 47 | 48 | 38 |
| 2 | 33 | 49 | 37 | 33 | 47 | 46 |
| 3 | 36 | 35 | 38 | 32 | 33 | 47 |
| 4 | 47 | 40 | 35 | 68 | 38 | 32 |
| 5 | 34 | 45 | 47 | 49 | 47 | 63 |
| 6 | 30 | 38 | 30 | 32 | 37 | 41 |
| **Total** | **196** | **243** | **235** | **261** | **250** | **267** |

**Three-member population (primary ensemble population).**
- Equal ensemble 252 (52, 45, 33, 38, 47, 37); consensus 266.
- GB 245, Two-Stage 235, Event 262.
- The ranking of the models is the same as on the four-model population. The only differences are in MD1 and MD2,
  where WA's coverage restricts the four-model pool.

## 3. Individual prediction quality (four-model population)

Each value is the mean of per-round values: MD1–MD4 / MD5–MD6 / all six.

| Model | MAE | RMSE | Bias | Spearman | Top-11 capture |
|---|---|---|---|---|---|
| WA | 1.610 / 1.334 / 1.518 | 2.678 / 2.180 / 2.512 | −0.59 / −0.29 / −0.49 | 0.289 / 0.445 / 0.341 | 0.25 / 0.25 / 0.25 |
| GB v4 | 1.617 / 1.348 / 1.527 | 2.753 / 2.164 / 2.556 | −0.86 / −0.29 / −0.67 | 0.314 / 0.417 / 0.348 | 0.37 / 0.34 / 0.36 |
| Two-Stage | 1.600 / 1.348 / 1.516 | 2.678 / 2.132 / 2.496 | −0.62 / −0.19 / −0.47 | 0.301 / 0.455 / 0.352 | 0.38 / 0.27 / 0.34 |
| Event | 1.611 / 1.331 / 1.518 | **2.521 / 2.159 / 2.400** | **−0.22 / −0.25 / −0.23** | 0.371 / 0.443 / 0.395 | 0.40 / 0.41 / 0.40 |
| **Equal ensemble** | **1.579 / 1.327 / 1.495** | 2.624 / 2.132 / 2.460 | −0.57 / −0.24 / −0.46 | **0.369 / 0.458 / 0.399** | **0.45 / 0.43 / 0.44** |
| Consensus | – | – | – | 0.353 / 0.461 / 0.389 | 0.40 / 0.40 / 0.40 |

**Per matchday,** the equal ensemble has the lowest MAE in four of six rounds (MD1, MD2, MD3, MD5). Among the four
original models plus itself, it has the highest unrestricted top-11 capture only in MD1 (tied with Event) and MD3.

**Per position** (Spearman over all six rounds, GK / DEF / MID / FWD):

| Model | GK | DEF | MID | FWD |
|---|---:|---:|---:|---:|
| Equal ensemble | 0.45 | 0.28 | 0.46 | 0.48 |
| Event | 0.40 | 0.29 | 0.45 | 0.46 |
| Two-Stage | 0.41 | 0.23 | 0.42 | 0.46 |
| GB | 0.42 | 0.20 | 0.42 | 0.42 |

Averaging inherits the members' forward under-prediction (bias −1.18 for the ensemble, against −0.97 for Event).

**Summary:** a small, expected averaging gain on generic metrics, at Event's level for ranking and slightly better
for MAE. RMSE is worse than Event's because Event's larger spread is shrunk.

## 4. Squad-level results and robustness

### Equal ensemble squads (four-model population; all legal: max two per club, cost 120.0M)

| MD | Formation | Predicted XI | Actual XI | Substitute points | Final | Starters | Bench |
|---|---|---:|---:|---:|---:|---|---|
| 1 | 3-5-2 | 18.57 | 48 | 0 | 48 | 4051, 1451, 1585, 3198, 2834, 1084, 1025, 2958, 3596, 1288, 2812 | 1721, 4577, 4631, 4614 |
| 2 | 3-4-3 | 26.16 | 35 | 12 | 47 | 4423, 1007, 2963, 3137, 2799, 1084, 4200, 4481, 1038, 1288, 2812 | 7074, 6938, 6793, 6942 |
| 3 | 3-4-3 | 32.30 | 32 | 1 | 33 | 6805, 1007, 3198, 6864, 1063, 1458, 954, 2974, 1039, 1440, 1468 | 1373, 6938, 6955, 6942 |
| 4 | 3-4-3 | 35.98 | 38 | 0 | 38 | 1270, 1007, 3135, 7046, 1063, 1458, 4481, 4537, 1440, 1288, 2812 | 7074, 6938, 7268, 6942 |
| 5 | 3-4-3 | 39.31 | 45 | 2 | 47 | 6867, 1901, 3135, 6864, 950, 1458, 1084, 4574, 1440, 1039, 1038 | 7308, 7046, 7051, 5251 |
| 6 | 3-4-3 | 37.40 | 37 | 0 | 37 | 2441, 3135, 1293, 1739, 1025, 4537, 4481, 1084, 1440, 1038, 3178 | 7074, 7046, 6998, 5251 |

Consensus squads are listed in the private JSON. They use the 4-5-1, 3-5-2 and 3-4-3 formations and the full
120.0M every round.

### Paired comparison (four-model population; six rounds, descriptive only)

Differences are challenger minus baseline per matchday. "Omit one MD" is the total difference with each matchday
removed in turn.

| Challenger vs | Per-MD difference (MD1…MD6) | Total | W/L/T | Median | Best / worst | Omit one MD | MD1–4 / MD5–6 |
|---|---|---:|---|---:|---|---|---|
| Equal vs Event | +1, +14, +1, −30, −2, +5 | **−11** | 4/2/0 | +1 | +14 / −30 | −12, −25, −12, **+19**, −9, −16 | −14 / +3 |
| Equal vs GB v4 | +12, −2, −2, −2, +2, −1 | +7 | 2/4/0 | −1.5 | +12 / −2 | −5, +9, +9, +9, +5, +8 | +6 / +1 |
| Equal vs Two-Stage | 0, +10, −5, +3, 0, +7 | +15 | 3/1/2 | +1.5 | +10 / −5 | +15, +5, +20, +12, +15, +8 | +8 / +7 |
| Equal vs WA | +32, +14, −3, −9, +13, +7 | +54 | 4/2/0 | +10 | +32 / −9 | +22 … +63 | +34 / +20 |
| Consensus vs Event | −9, +13, +15, −36, +14, +9 | +6 | 4/2/0 | +11 | +15 / −36 | +15, **−7, −9**, +42, **−8, −3** | −17 / +23 |
| Consensus vs GB v4 | +2, −3, +12, −8, +18, +3 | +24 | 4/2/0 | +2.5 | +18 / −8 | +6 … +32 | +3 / +21 |
| Consensus vs Two-Stage | −10, +9, +9, −3, +16, +11 | +32 | 4/2/0 | +9 | +16 / −10 | +16 … +42 | +5 / +27 |
| Consensus vs equal | −10, −1, +14, −6, +16, +4 | +17 | 3/3/0 | +1.5 | +16 / −10 | +1 … +27 | −3 / +20 |

### Reading the comparison

- **Is the result dominated by MD4?** Yes, against Event. The equal ensemble beats Event in four of six rounds
  (median +1), but Event's MD4 squad (68) outweighs everything. Without MD4 the ensemble would lead by +19; with it,
  the ensemble trails by 11.
- **Against GB v4 the lead is not robust.** The +7 comes almost entirely from MD1 (+12): the ensemble loses four of
  six rounds, and omitting MD1 turns +7 into −5.
- **Against Two-Stage** the lead survives omitting any single round (+5 to +20), but it is small.
- **The consensus lead over Event is fragile:**
  - it turns negative when any one of four matchdays is omitted;
  - it comes from MD5 (63 against 49) together with MD2 and MD3;
  - it would be much larger without MD4 (−36).
- **No significance is claimed.** Six rounds with shared players cannot support it.

## 5. Selection and error analysis (four-model population)

**Different from each baseline over six rounds (out of 66 starters):**

| | vs GB v4 | vs Two-Stage | vs Event | vs WA |
|---|---|---|---|---|
| Equal: starters replaced | 40 | 32 | 25 | 51 |
| Equal: points gained / points lost | 121 / 125 | 107 / 100 | 75 / 97 | 184 / 132 |
| Consensus: starters replaced | 37 | 35 | 45 | 55 |
| Consensus: points gained / points lost | 130 / 103 | 149 / 111 | 183 / 174 | 232 / 149 |

**Does the ensemble change selections substantially?** Moderately. It is closest to Event: 41 of 66 starters are
shared with Event, against 34 with Two-Stage and 26 with GB.

**Do the new players score better than the removed ones?**
- Against Event: no (75 against 97).
- Against GB and Two-Stage: about even (121 against 125, 107 against 100).

**Does it reduce reliance on one model's extreme predictions?** No.
- Event's predictions have the widest spread, so equal averaging gives Event the largest effective influence on
  the ranking. This is observed, not shown to be causal.
- 34 of the 66 ensemble starters were in at most one member's own XI (5 in none, 29 in one). Only 8 were in all
  three.
- The mean spread of member predictions for ensemble starters (1.0–2.75 per round) is similar to the spread among
  Event's own starters.

**Are appearance errors reduced?** No. Starters who did not play: equal 7, Event 7, GB 6, Two-Stage 4, consensus 3,
WA 13.

**Are high scorers selected more often?** Starters scoring 10+ points: equal 5, Event 6, Two-Stage 5, GB 3,
consensus 6. Scoring 8+: equal 9, Event 10, consensus 10.

**Is the gain from better ranking or a different composition?** The equal ensemble's better Spearman and top-11
capture did not produce more squad points than Event. Squad outcomes are dominated by a few starters per round:
- its MD2 lead over Event (+14) includes 12 substitute points;
- its MD4 deficit is Event's 68-point squad.

I treat these as composition effects of a handful of players, not as evidence of improved ranking.

## 6. Limitations

- **Six rounds**, four of them reconstructions (season-wide prices, positions and pool; no captured availability).
  The ensemble itself is retrospective in every round.
- **The consensus score is not in points.** Its optimizer objective is a sum of percentiles. The definition was
  fixed in advance, but it is still one of many reasonable rank aggregations, and its result should not be
  generalised.
- **Point differences of ±10 per round are within normal variance.** Model scores range from 16 to 68 in a single
  matchday.
- **No tuning was performed,** but choosing these three members drew on knowledge that they were the stronger
  models in MD1–MD6.

## 7. Recommendation

- **Do not include `ensemble_equal_v1` as the project's selection model.** It improves generic prediction metrics
  slightly, but over six rounds it trails the best fixed single model (Event) by 11 legal-squad points. Its wins
  against GB v4 and Two-Stage are small or depend on one round.
- **It is reasonable to mention it in the project** as a tested, pre-registered negative result: better MAE and
  Spearman, no better squads.
- **`ensemble_consensus_v1` is not evidence of an improvement.** Its +6 over Event depends on single rounds.
- **The only defensible way to learn more** is to freeze both definitions now, unchanged, and evaluate them
  prospectively from MD7 onward next to the four original models.
