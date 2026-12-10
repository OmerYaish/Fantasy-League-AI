# Historical backtesting feasibility and matchday 5–6 error analysis

Research record, 2026-12-10. It was produced read-only from MongoDB and the two immutable freezes in the private
`freezes/` folder. No database record, freeze or model changed. Player-level data is not reproduced here
beyond a few named examples.

## 1. Which matchdays support which evaluation

A legal-squad backtest needs these inputs, all as they stood **before the deadline**:
- the selectable player population;
- each player's position, price, club and Sport5 availability flags;
- the stage's budget and club limit.

It also needs verified points and confirmed non-appearances after the matchday. The coverage below was audited
for every stored matchday from `prediction_features`, `prediction_targets`, `pool_captures`, `player_snapshots`,
`rounds`, `seasons` and `fixtures`.

Columns:
- **Points rows** are usable target rows / excluded target rows. Excluded rows are provisional,
  unavailable, or no appearance with an incomplete lineup.
- **Rules verified** says whether the points were computed under rules verified for that season.
- **Positions**, **Prices** and **Availability** say whether each was recorded before the deadline.

| Season | Matchday | Fixtures final | Feature rows | Points rows usable / excluded | Rules verified | Positions | Prices | Availability | Class |
|---|---|---|---:|---|---|---|---|---|---|
| 2023/24 | 1 (round 27) | 16/16 | 0 | 241 / 253 | no | none | none | none | **C** |
| 2023/24 | 2 (round 28) | 16/16 | 494 | 291 / 279 | no | none | none | none | **C** |
| 2023/24 | 3 (round 29) | 16/16 | 570 | 402 / 211 | no | none | none | none | **C** |
| 2023/24 | 4 (round 30) | 16/16 | 613 | 386 / 255 | no | none | none | none | **C** |
| 2023/24 | 5 (round 31) | 16/16 | 641 | 363 / 297 | no | none | none | none | **C** |
| 2023/24 | 6 (round 32) | 16/16 | 660 | 449 / 241 | no | none | none | none | **C** |
| 2023/24 | 7 (round 34) | 8/8 | 340 | 267 / 87 | no | none | none | none | **C** |
| 2023/24 | 8 (round 35) | 8/8 | 354 | 255 / 109 | no | none | none | none | **C** |
| 2023/24 | 9 (round 36) | 4/4 | 181 | 100 / 82 | no | none | none | none | **C** |
| 2023/24 | 10 (round 37) | 4/4 | 182 | 132 / 51 | no | none | none | none | **C** |
| 2023/24 | 11 (round 48) | 2/2 | 89 | 58 / 31 | no | none | none | none | **C** |
| 2023/24 | 12 (round 49) | 2/2 | 89 | 64 / 25 | no | none | none | none | **C** |
| 2023/24 | 13 (round 50) | 1/1 | 45 | 25 / 21 | no | none | none | none | **C** |
| 2024/25 | 1 (round 84) | 18/18 | 427 | 454 / 316 | no | none | none | none | **C** |
| 2024/25 | 2 (round 85) | 18/18 | 770 | 511 / 316 | no | none | none | none | **C** |
| 2024/25 | 3 (round 86) | 18/18 | 827 | 572 / 285 | no | none | none | none | **C** |
| 2024/25 | 4 (round 87) | 18/18 | 857 | 631 / 253 | no | none | none | none | **C** |
| 2024/25 | 5 (round 88) | 18/18 | 884 | 573 / 330 | no | none | none | none | **C** |
| 2024/25 | 6 (round 89) | 18/18 | 903 | 571 / 343 | no | none | none | none | **C** |
| 2024/25 | 7 (round 90) | 18/18 | 914 | 609 / 314 | no | none | none | none | **C** |
| 2024/25 | 8 (round 91) | 18/18 | 923 | 573 / 365 | no | none | none | none | **C** |
| 2024/25 | 9 (round 92) | 8/8 | 423 | 286 / 156 | no | none | none | none | **C** |
| 2024/25 | 10 (round 93) | 8/8 | 442 | 338 / 118 | no | none | none | none | **C** |
| 2024/25 | 11 (round 94) | 8/8 | 438 | 328 / 116 | no | none | none | none | **C** |
| 2024/25 | 12 (round 95) | 8/8 | 444 | 330 / 120 | no | none | none | none | **C** |
| 2024/25 | 13 (round 106) | 4/4 | 229 | 159 / 71 | no | none | none | none | **C** |
| 2024/25 | 14 (round 107) | 4/4 | 230 | 161 / 69 | no | none | none | none | **C** |
| 2024/25 | 15 (round 108) | 2/2 | 112 | 79 / 33 | no | none | none | none | **C** |
| 2024/25 | 16 (round 109) | 2/2 | 112 | 73 / 39 | no | none | none | none | **C** |
| 2024/25 | 17 (round 110) | 1/1 | 49 | 22 / 27 | no | none | none | none | **C** |
| 2025/26 | 1 (round 176) | 18/18 | 437 | 444 / 335 | no | none | none | none | **C** |
| 2025/26 | 2 (round 177) | 18/18 | 779 | 553 / 287 | no | none | none | none | **C** |
| 2025/26 | 3 (round 178) | 18/18 | 840 | 533 / 349 | no | none | none | none | **C** |
| 2025/26 | 4 (round 179) | 18/18 | 882 | 627 / 271 | no | none | none | none | **C** |
| 2025/26 | 5 (round 180) | 18/18 | 898 | 578 / 334 | no | none | none | none | **C** |
| 2025/26 | 6 (round 181) | 18/18 | 912 | 595 / 330 | no | none | none | none | **C** |
| 2025/26 | 7 (round 182) | 18/18 | 925 | 633 / 303 | no | none | none | none | **C** |
| 2025/26 | 8 (round 183) | 18/18 | 936 | 621 / 324 | no | none | none | none | **C** |
| 2025/26 | 9 (round 184) | 8/8 | 430 | 286 / 154 | no | none | none | none | **C** |
| 2025/26 | 10 (round 185) | 8/8 | 440 | 309 / 138 | no | none | none | none | **C** |
| 2025/26 | 11 (round 186) | 8/8 | 452 | 325 / 134 | no | none | none | none | **C** |
| 2025/26 | 12 (round 187) | 8/8 | 459 | 307 / 160 | no | none | none | none | **C** |
| 2025/26 | 13 (round 188) | 4/4 | 251 | 181 / 70 | no | none | none | none | **C** |
| 2025/26 | 14 (round 189) | 4/4 | 251 | 176 / 75 | no | none | none | none | **C** |
| 2025/26 | 15 (round 201) | 2/2 | 119 | 93 / 26 | no | none | none | none | **C** |
| 2025/26 | 16 (round 202) | 2/2 | 119 | 105 / 14 | no | none | none | none | **C** |
| 2025/26 | 17 (round 209) | 1/1 | 57 | 55 / 2 | no | none | none | none | **C** |
| 2026/27 | 1 (round 285) | 18/18 | 432 | 755 / 0 | yes | none | none | none | **B** |
| 2026/27 | 2 (round 286) | 18/18 | 755 | 826 / 0 | yes | after deadline | none | none | **B** |
| 2026/27 | 3 (round 287) | 18/18 | 826 | 859 / 0 | yes | after deadline | none | none | **B** |
| 2026/27 | 4 (round 288) | 18/18 | 859 | 887 / 0 | yes | after deadline | none | none | **B** |
| 2026/27 | 5 (round 289) | 18/18 | frozen pre-deadline population (1,030 / 1,034) | verified at evaluation | yes | before deadline | before deadline | before deadline | **A** |
| 2026/27 | 6 (round 290) | 18/18 | frozen pre-deadline population (1,030 / 1,034) | verified at evaluation | yes | before deadline | before deadline | before deadline | **A** |

**Totals:** **2** fully reproducible legal-squad matchdays (A), **4** partial (B) and **47** unsuitable for
squad-level evaluation (C). Round 291 and later have not been played.

### Why only matchdays 5 and 6 are class A

- **Prices and availability.** Only matchdays 5 and 6 have a Sport5 pool captured before their deadlines:
  - matchday 5: 2026-11-24 08:04 UTC; deadline 19:15 Israel time;
  - matchday 6: 2026-12-08 09:13 UTC; same deadline time.

  Every older row is labelled `not_captured_before_cutoff`. Round 288 has 1,628 player snapshots, but they
  carry no capture time and their first sync is after that round's first kickoff, so they are not
  pre-deadline evidence.
- **Positions.**
  - Seasons 2023/24 to 2025/26 have no stored positions (`unknown`).
  - 2026/27 matchdays 2–4 have positions copied from a pool captured later (`current_season_pool`). That is
    a retrospective reconstruction, and it is never used as pre-deadline information.
- **Budget and club limit.**
  - Verified only for 2026/27: 120M, and 2 per club in the league phase.
  - The older seasons store 135M and 9 per club. Those values were read later and are not proven to apply on
    each historical matchday.
  - 2023/24 used the old group-stage format, which the confirmed stage limits do not cover.
- **Points.**
  - 2026/27 points are verified (official or reconstructed under validated rules).
  - Older seasons' points were reconstructed under rules that were never verified for those seasons.
  - About a third of their rows are excluded, unevenly by position, under-representing defenders,
    goalkeepers and scorers.

No historical position, price or eligibility value is reconstructed from information after the deadline, and
no missing value is invented.

### Existing individual-prediction backtests

These come from the walk-forward comparison of 2026-11-17, described in
[gradient-boosting-prediction.md](gradient-boosting-prediction.md) and
[event-based-prediction.md](event-based-prediction.md). Every fit trains only on matchdays whose last kickoff
was at least three hours before the evaluated round.

| Evaluation | Matchdays | Rows | Status |
|---|---|---|---|
| Verified 2026/27 matchdays 1–4: WA, gb_v4, gb_v4_two_stage | 4 | 2,872 / 2,872 | Best historical evidence |
| The same rows, strict `event_v3` | 4 | **0** predicted | Not measurable: no positions were recorded before those deadlines |
| Rules-unverified seasons | 46 | 14,515 / 14,758 | Diagnostic only; never pooled with verified results |
| Exploratory `event_v3` with retrospective positions | 4 | 2,859 | Uses information from after the deadline; not leakage-free |
| **Prospective freezes, matchdays 5 and 6** | 2 | 797 / 819 common | The only clean four-model evidence |

Verified results on matchdays 1–4:

| Model | MAE | RMSE | Spearman | Top-11 capture |
|---|---:|---:|---:|---:|
| WA | 1.452 | 2.508 | 0.383 | 0.248 |
| gb_v4 | 1.436 | 2.567 | 0.402 | 0.368 |
| gb_v4_two_stage | 1.443 | 2.510 | 0.389 | 0.376 |

**Known leakage and limitations.**
- WA (and the retired RF) use a final pre-season UEFA ranking that was captured later.
- No historical row has pre-deadline positions, prices or availability.
- The historical population is "appeared earlier", not Sport5's selectable list.
- Evaluation populations differ in size and type, so they are never combined into one leaderboard.

## 2. Matchday 5 and 6 prediction errors

### Exact error decomposition (corrected)

Three models predict an appearance probability and the points expected if the player appears:
`event_v3`, `gb_v4_two_stage` and `wa_uefa_v1_1`. `gb_v4` predicts only expected points and is not decomposed.

Notation:

| Symbol | Meaning |
|---|---|
| `p` | predicted appearance probability |
| `a` | actual appearance (1 if the player appeared, else 0) |
| `mu` | predicted points given appearance |
| `predicted` | the model's expected points |
| `y` | actual points |
| `A`, `C`, `G` | the three error terms below |

For every player:

    predicted − y = (p − a)·mu  +  (a·mu − y)  +  (predicted − p·mu)
                    appearance     conditional     model gap

This identity is implemented and tested in `backend/app/prediction/error_decomposition.py`.

The first analysis wrote the conditional term as `a·(mu − y)`. That form equals `a·mu − y` only when a
non-appearing player scores 0.
- Checked on all 1,030 (matchday 5) and 1,034 (matchday 6) verified players, every non-appearing player scored
  0, so the earlier numbers were arithmetically unaffected: the largest difference between the two forms is 0.0.
- The identity holds for every player with a largest residual of 4e-15.
- The model gap is 0 up to 4e-16, because each of these models predicts exactly `p·mu`.

**Squared errors.** The mean squared error splits as `mean(A²) + mean(C²) + 2·mean(A·C)`; `G` is 0 here. The
earlier write-up ignored the cross term `2·mean(A·C)`, and its "85–90% of the error" claim is withdrawn, because
a share of the squared error is not uniquely attributable to either term. Two statements are exact
counterfactuals:
- **Perfect appearance forecast** (`p = a`, `mu` unchanged): the error becomes `C`, so the MSE becomes `mean(C²)`.
- **Perfect points given appearance** (`mu = y` for players who appeared): the MSE is computed directly.

Common population, all values per player:

| Matchday | Model | MSE | mean(A²) | mean(C²) | 2·mean(A·C) | MSE, perfect appearance | MSE, perfect points given appearance | Mean error (A + C) |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 5 | event_v3 | 4.092 | 0.696 | 3.364 | 0.032 | 3.364 | 0.902 | −0.168 (−0.062 − 0.107) |
| 5 | gb_v4_two_stage | 4.165 | 0.497 | 3.449 | 0.220 | 3.449 | 0.798 | −0.258 (−0.057 − 0.201) |
| 5 | wa_uefa_v1_1 | 4.455 | 0.491 | 3.801 | 0.163 | 3.801 | 0.777 | −0.320 (−0.064 − 0.256) |
| 6 | event_v3 | 5.266 | 0.528 | 4.652 | 0.086 | 4.652 | 0.827 | −0.325 (−0.012 − 0.314) |
| 6 | gb_v4_two_stage | 4.945 | 0.625 | 4.336 | −0.016 | 4.336 | 0.879 | −0.113 (−0.033 − 0.080) |
| 6 | wa_uefa_v1_1 | 5.063 | 0.529 | 4.452 | 0.082 | 4.452 | 0.820 | −0.267 (−0.028 − 0.239) |

**What is exact:**
- Knowing appearance perfectly would have lowered the population MSE by 12–18%.
- Knowing points given appearance perfectly would have lowered it by 78–84%.

**What is interpretation:**
- The bigger opportunity lies in points given appearance.
- That part is mostly genuine outcome noise, not a modelling defect. This is weaker evidence: among appearing
  players with almost the same prediction, actual points have a standard deviation of about 2.1 (matchday 5)
  and 2.5 (matchday 6).

**Starting XIs of the baseline legal squads.** Each cell is predicted − actual = sum(A) + sum(C):

| Model | Matchday 5 | Matchday 6 |
|---|---|---|
| event_v3 | 47.08 − 46 = +0.12 + 0.96 | 41.16 − 32 = −5.66 + 14.82 |
| gb_v4_two_stage | 40.62 − 41 = −3.63 + 3.24 | 41.20 − 30 = −4.77 + 15.97 |
| wa_uefa_v1_1 | 39.34 − 31 = +0.84 + 7.50 | 39.79 − 25 = +2.49 + 12.30 |
| gb_v4 (not decomposable) | 41.21 − 43 | 39.60 − 38 |

On matchday 6 every decomposable XI fell short on points given appearance, while its players appeared more
often than predicted.

### Other observations (two matchdays; descriptive, not established patterns)

- **Ranking.**
  - Overall Spearman is 0.39–0.50, but among players who appeared it is only 0.14–0.33.
  - Much of the ranking skill is separating players who play from players who do not.
- **The appearance estimator is calibrated overall.**
  - Brier score 0.147–0.149; it separates players who play from those who don't well (area under the ROC
    curve 0.82–0.84).
  - About 10.5% of players with `p ≥ 0.8` did not appear (37 of 349, then 36 of 340).
  - It is badly calibrated for injury-flagged players (see section 3).
- **Position.**
  - Every model underpredicted forwards on both matchdays, by 0.47–0.88 points per player.
  - The failing XI line changed between rounds: midfield on matchday 5, goalkeepers and defenders on matchday 6.
- **Shared errors and concentration.**
  - The models share their errors: residual correlation is 0.95–0.99.
  - Their top-50 lists still overlap by only 17–35 players.
  - On matchday 6 the five clubs with the largest summed residuals held 42–46% of the summed per-club error.
  - The club-level rank correlation was 0.61 on matchday 5 but 0.04 on matchday 6.
- **High scorers.** Matchday 6's two 19-point players were ranked between 75 and 760 by every model.

## 3. Sport5 availability flags

**Field meanings.** These come from Sport5's own team-builder bundle (`fantasyleague.sport5.co.il`, read
2026-12-10):

| Stored field | Sport5 enum |
|---|---|
| `injured_status_code` | 0 Healthy, 1 Injured |
| `expelled_status_code` | 0 Playing, 1 Expelled (suspended) |
| `missing_status_code` | 0 Playing, 1 Missing, 2 NotInRoster, 10 PlayerTeamNotInCurrentRound |

- **No "doubtful" or "uncertain" status.** Sport5 has none; its flags are binary badges.
- **Sport5's own random-team helper** accepts only Healthy, Playing and Playing players.
- **Already handled by selectability.** NotInRoster (2) and 10 (club without a counted game) are handled by
  `app.services.sport5_selection`: no eligible frozen row carries them, so the gate does not filter them again.
- **Missing (1)** never occurs in any stored capture.

**Every value in the five pre-deadline captures:**

| Status | Matchday 5 capture | Matchday 6 capture |
|---|---:|---:|
| Healthy, playing | 931 | 944 |
| Injured | 91 | 88 |
| Expelled | 4 | 3 |
| NotInRoster | 573 | 573 |
| Injured + NotInRoster | 27 | 27 |
| Expelled + NotInRoster | 3 | 3 |

Outcomes for the eligible frozen players. All have verified results. Flags come from the frozen pre-deadline
snapshot only.

| Matchday | Flag | Players | Appeared | Started | Points (max) |
|---|---|---:|---:|---:|---|
| 5 | Injured | 91 | 4 | 1 | 8 (5) |
| 5 | Expelled | 4 | 0 | 0 | 0 |
| 5 | No snapshot row (unknown) | 4 | 0 | 0 | 0 |
| 5 | Available | 931 | 547 | 394 | 1,251 (14) |
| 6 | Injured | 88 | 2 | 0 | 2 (1) |
| 6 | Expelled | 3 | 0 | 0 | 0 |
| 6 | Available | 943 | 547 | 396 | 1,260 (19) |

**The earlier "6 of 179" is reproduced:** 4 + 2 injured players appeared, out of 91 + 88. Expelled players are a
separate category, with 0 of 7 appearing.
- The six who did appear played 14–67 minutes, only one started, and they scored 1–5 points.
- The two matchdays are not independent: 66 flagged players were flagged on both, giving 120 distinct players
  across 186 flagged player-matchdays.

Meanwhile the shared appearance estimator gives injured players about 0.42. `gb_v4` has no appearance model:
- on matchday 5 it ranked 7 flagged players in its top 100;
- it started two of them, Lamine Yamal and Harry Kane;
- neither appeared.

`availability_gate_v1` ([availability-gate-v1.md](availability-gate-v1.md)) is the experimental response.

## 4. Limits of these conclusions

- **Too few matchdays.** Squad-level evidence is two matchdays (eight squads). Individual-level evidence is about
  1,600 player-matchdays, correlated within clubs and fixtures.
- **Not independent evidence.** Both matchdays motivated the gate, so they cannot validate it.
- **Different populations.** Matchday 5's population had no Sport5 selection filter; matchday 6 used the approved
  selection.
- **No further evidence before submission.** No historical matchday can add squad-level evidence, and the next
  real matchday falls after the project submission.
