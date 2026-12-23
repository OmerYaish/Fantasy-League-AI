# Final historical feature correction and model evaluation (season 12, MD1–MD6 only)

Research branch `research/final-historical-features`, based on `research/shared-feature-audit` @ `0daf2a9`.

**What this branch does not touch:** production code, registered model versions, the squad optimizer, MongoDB (read-only access only), and the freezes.

**Where things are:**
- Code: `backend/app/prediction/final_feature_evaluation.py` (research only, not imported by the application).
- Tests: `backend/tests/test_final_feature_evaluation.py`.
- Private results (git-ignored): `freezes/final_features_20261210/`, containing:
  - `final_feature_evaluation.json`;
  - `md5_md6_discrepancy_trace.txt`;
  - `points_feature_censoring.json`.

Only MD1–MD6 are used. No later matchday is planned or required.

## 1. Summary

1. **The MD5/MD6 scoring discrepancy is fully explained.**
   - The two sets of scores come from two prediction sources in the same walk-forward run:
     - the **original freeze** predictions: GB 45/38, Two-Stage 47/30, Event 49/32;
     - a **reference-mode replay**: GB 45/38, Two-Stage 39/26, Event 46/33.
   - The reference mode blanks the genuine pre-deadline injury/suspension flags. Flagged players regain full expected points, enter the squads and do not play.
   - The original freezes reproduce exactly: a capture-mode replay with the freezes' own inputs gives 1,030/1,030 and 1,034/1,034 identical predictions and the original squad scores.
   - The reference-mode MD5/MD6 numbers are therefore labelled *not comparable* with the freezes and are not used below.
2. **The points features are censored, and they create a train/predict shift.**
   - In past-season training rows, `points_avg_known` averages only appearances without a goal or clean sheet: mean 1.45 against 2.34 provisional.
   - At prediction time (season 12) the same feature is exact: mean 2.21, with `points_coverage` always 1.0.
   - The model learns "low known average" and "coverage below 1 means the player scores" from censored history, then sees uncensored values.
   - `prev_points_avg_known` stays censored at prediction: 1.41 against 2.19 provisional; for forwards 1.18 against 2.63.
3. **The assumption-free feature correction `verified_points_features_v1` improves calibration but not squads.**
   - It removes the censored points features and keeps position-free history.
   - RMSE falls in **12 of 12** model-rounds, and bias moves toward zero.
   - Legal-squad totals move in opposite directions: GB −29, Two-Stage +27. There is no consistent squad effect.
4. **Feature effect independent of the label correction:**
   - With `historical_labels_v1` labels already applied, adding the feature correction changes RMSE by ≤ 0.006.
   - Squads move GB −11 and Two-Stage +2.
   - Its effect is absorbed by the label correction: **no independent effect**.
5. **The label correction `historical_labels_v1` gives the largest retrospective squad gains.**
   - GB +37 and Two-Stage +50 over MD1–MD6. Two-Stage is better in 4 rounds, worse in 1 (MD1) and tied in 1 (MD6). It stays positive in every leave-one-round-out total.
   - It rests on an **unverifiable assumption** (2026/27 pool position = historical position).
   - It was designed after MD5/MD6 were known.
6. **Recommendation: keep the original registered versions for the submission.**
   - Report the corrected variants as retrospective research findings.
   - Event-Based v3 remains the most defensible single model: it uses no censored fantasy-point labels, its prospective MD5/MD6 freezes are genuine, and it ranks appearing players best in most rounds.

## 2. Scoring discrepancy

**Pipelines compared** (both use `ensemble_experiment.select_squad`, the unchanged exact optimizer):

| Aspect | Original freeze (MD5/MD6) | Retrospective reference replay |
|---|---|---|
| Predictions | stored in the immutable freeze (`predicted_at` 2026-11-24 10:06 / 2026-12-08 11:15) | refitted later, mode `reference` |
| Snapshot | real pool capture before the deadline (`49d6a465…`, `d1bc9628…`) | season-fixed reference, dated cutoff − lead |
| Availability | `pool_snapshot_before_cutoff`: 95 (MD5) / 91 (MD6) players flagged injured/suspended | **blanked** (`not_captured_before_cutoff`) for all |
| Model versions | gb_v4 `4.0+4cd8979b56`, two-stage `4.0+3b6044c7e6`, event `3.0+9346222839` | identical |
| Training | 27,570 / 29,205 targets | identical counts and matchdays |
| Population B | 1,026 / 1,034 | identical sets |
| Prices / positions / clubs | freeze pool | reference; **0 differences** |
| Results, scoring, autosubs, formations | `r{rid}_results.json`, `score_squad`, no captain or chips | identical |

**Why the predictions differ:**
- Two-Stage and Event multiply by an appearance probability that uses the pre-deadline flags. Blanking the flags raises flagged players' values by about 2×.
- **GB v4** is unaffected at MD5: its availability column is all-missing in training and dropped, so its predictions are bit-identical (1,026/1,026). At MD6 it differs by at most 0.57, after learning from MD5's flags, but the squad is the same.
- Some Event differences of ±0.1 shift near-tied players.

**Player-by-player** (full list in `md5_md6_discrepancy_trace.txt`):

| MD | Model | Freeze → replay | Cause |
|---|---|---|---|
| 5 | GB v4 | 45 → 45 | identical squads |
| 5 | Two-Stage | 47 → 39 | Replay starts 1063 and 2834. Both were flagged injured in the freeze, predicted 2.31/2.08 → 4.62/4.16, and did not play. That drops 950 (1 pt), 1468 (5), 2951 (1), and benches 4481 (2), 5251 (2), 7047 (6). XI 41 → 36, autosubs 6 → 3. |
| 5 | Event | 49 → 46 | Replay starts flagged 2834 (2.61 → 4.67, did not play) and 1007 (6) instead of 1060 (did not play) and 3135 (9), a near-tie shift of 0.1 |
| 6 | GB v4 | 38 → 38 | same squad (predictions within 0.57) |
| 6 | Two-Stage | 30 → 26 | Replay starts flagged 1063 and 1288 (did not play), dropping 1458 (5) and 4566 (6). XI 30 → 19, autosubs +7. |
| 6 | Event | 32 → 33 | Replay starts flagged 1288 (3.78 → 7.48, did not play) instead of 1293 (−2) and 4537 (2); benches change; formation 3-5-2 → 3-4-3 |

**Reproducibility of the original evaluations:**
- Capture-mode replays reproduce every original freeze prediction exactly for all three models.
- They give squad scores 45/47/49 (MD5) and 38/30/32 (MD6), equal to the original reports.
- Freeze SHA-256 values are unchanged (§9).
- All MD5/MD6 numbers below use these capture replays, i.e. genuine original freeze inputs.

## 3. Censoring in `points_avg_known` and `prev_points_avg_known`

**Construction** (`prediction_dataset._season_summary`):
- `points_avg_known` is the mean of appearance points that are *known*. For seasons 2, 5 and 8, "known" means no goal and no clean sheet, because those points depend on the unknown historical position.
- The same holds for `points_known_sum`, `points_known_apps` and `points_coverage`, and for `form_last3_points_avg` and `form_last3_points_complete`, built from the last three appearances' known points.
- Their `prev_` twins (`prev_points_known_sum`, `prev_points_known_apps`, `prev_points_avg_known`, `prev_points_coverage`) are computed the same way from the previous season.

**Measurements** (`points_feature_censoring.json`):

| | Past-season training rows (22,429) | Season-12 MD1–MD6 prediction rows (5,391) |
|---|---|---|
| `points_avg_known` missing / mean | 33 % / 1.45 | 36 % / **2.21** (exact) |
| `provisional_points_avg` (assumed position) | 2.34 | 2.21 (equal: no censoring) |
| `points_coverage` mean | 0.50 | **1.00** (always) |
| `prev_points_avg_known` missing / mean | 57 % / 1.47 | 53 % / 1.41 |
| `prev_provisional_points_avg` | 2.36 | 2.19 |
| Forwards, `points_avg_known` (prov.) | 1.31 (3.04) | 3.15 (3.15) |
| Forwards, `prev_points_avg_known` (prov.) | 1.50 (2.94) | 1.18 (2.63) |
| Spearman: censoring gap vs `prev_goals_per_90` | 0.63 | 0.68 |

**Direction and extent:**
- The bias is downward and largest for scorers. The gap between provisional and known averages correlates 0.63–0.68 with goal rate.
- For the current-season features, the bias exists **only in training rows**, which creates a distribution shift. Past rows teach the model that coverage below 1 signals a scorer and that averages are low; every season-12 row has coverage 1.0 and higher averages.
- `prev_points_avg_known` is censored in both training and prediction.

**Association with season-12 outcomes** (Spearman with the round's points, valid targets):

| Feature | ρ |
|---|---|
| `prev_points_avg_known` | 0.17 |
| `prev_provisional_points_avg` | 0.26 |
| `prev_goals_per_90` | 0.25 |
| `appearance_rate` | 0.39 |

**Use in fitted schemas:**
- All ten fields are active in the original GB v4 and Two-Stage schemas in every round.
- Permutation importance (audit branch) is small: `form_last3_points_avg` ≤ 0.016 MAE; `prev_points_known_sum` and `prev_points_coverage` ≤ 0.006.
- Their main influence is on the overall level (bias), not the ranking.
- Weighted Average uses the two averages as its anchor and is not refitted here; it is a baseline.

## 4. Correction policies considered

| Policy | Verdict |
|---|---|
| **A** keep the censored features | the registered baseline |
| **B** drop unreliable historical points averages, keep trustworthy history | **implemented as `verified_points_features_v1`**: every points-derived history feature (the ten above) is set to missing when its source season has unverified scoring (2, 5, 8). Season-12 current-season points are kept, being exact. Same masking in training and prediction; nothing imputed. |
| **C** position-independent components | Already present in the schema: minutes, appearances, starts, goals, assists, clean sheets (counts and per-90), team/opponent rates. Policy B therefore *is* "B + C": the model relies on these. A rebuilt "position-free points average" would be a fixed linear combination of the same counts, which adds no information for a tree model, so it is not built. |
| **D** bounded / partially observed scoring | Rejected. Per appearance, the bounds over the four positions are a deterministic function of goals, clean sheets, goals conceded and minutes, all already features, so they carry no new information. Any point estimate inside the bounds needs a position prior. That is the `historical_labels_v1` assumption, which is kept separate. |

`historical_labels_v1` (from the audit branch) uses the current pool position for past-season labels. It is reported **only as an assumption-based sensitivity analysis**.

## 5. Experimental matrix (pre-registered in the module docstring; no tuning)

The design is 2 × 2 per base model, with identical hyperparameters (`EXPERIMENTS[base]`), architecture, optimizer and population:

| | Original features (F0) | `verified_points_features_v1` (F1) |
|---|---|---|
| **Original labels (L0)** | registered `gb_v4` / `gb_v4_two_stage` | `…__verified_points_features_v1` |
| **`historical_labels_v1` (L1)** | `…__historical_labels_v1` | `…__historical_labels_v1__verified_points_features_v1` |

- **Protocol:**
  - MD1–MD4: reference-mode walk-forward replays.
  - MD5–MD6: capture-mode replays from the original freezes.
  - In every round, only matchdays finished 3 h before the cutoff are used, and the target round is asserted absent.
- **Population:** the GB ∩ Two-Stage ∩ Event common population (1,023 / 1,023 / 1,023 / 1,023 / 1,026 / 1,034), with valid results.
- **Baselines** reproduced exactly in all six rounds. Event v3 is the unchanged reference.

**Training coverage:**

| | Past-season training rows (MD1) | Appearing past labels | Mean appearing past label | Goal share | Active columns (MD1 → MD6) |
|---|---:|---:|---:|---:|---|
| GB L0 | 14,760 | 6,040 | 1.46 | 0 % | 72 → 102 |
| GB L1 | 13,987 | 8,431 | 2.56 | 10.6 % | 72 → 102 |
| Two-Stage L0 | 6,040 | 6,040 | 1.46 | 0 % | 72 → 100 |
| Two-Stage L1 | 8,431 | 8,431 | 2.56 | 10.6 % | 72 → 100 |

- F1 leaves row counts unchanged. It removes 17 columns at MD1 (feature and indicator), 14 at MD2 and 6 from MD3, as season-12 current-season points start to carry values.
- Season-12 labels are identical in all variants: 432 → 4,505 rows from MD2 to MD6.

## 6. Individual prediction quality

RMSE / bias, population as above:

| MD | GB L0F0 | GB L0F1 | GB L1F0 | GB L1F1 | TS L0F0 | TS L0F1 | TS L1F0 | TS L1F1 | Event |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2.397 / −0.80 | 2.394 / −0.80 | 2.202 / +0.13 | 2.202 / +0.12 | 2.288 / −0.40 | 2.287 / −0.40 | 2.204 / +0.27 | 2.206 / +0.28 | 2.168 / +0.10 |
| 2 | 2.454 / −0.72 | 2.401 / −0.57 | 2.300 / −0.04 | 2.304 / −0.04 | 2.406 / −0.51 | 2.328 / −0.09 | 2.318 / −0.00 | 2.317 / +0.03 | 2.298 / −0.14 |
| 3 | 2.273 / −0.53 | 2.198 / −0.05 | 2.159 / +0.06 | 2.162 / +0.07 | 2.223 / −0.32 | 2.161 / +0.03 | 2.153 / +0.07 | 2.159 / +0.09 | 2.146 / −0.04 |
| 4 | 2.317 / −0.50 | 2.261 / −0.08 | 2.251 / −0.00 | 2.252 / −0.00 | 2.290 / −0.29 | 2.263 / +0.00 | 2.253 / +0.07 | 2.253 / +0.08 | 2.213 / −0.06 |
| 5 | 1.872 / −0.28 | 1.847 / +0.02 | 1.845 / +0.05 | 1.845 / +0.07 | 1.818 / −0.21 | 1.792 / +0.01 | 1.807 / −0.00 | 1.803 / +0.01 | 1.803 / −0.13 |
| 6 | 1.993 / −0.18 | 1.975 / −0.06 | 2.005 / −0.02 | 2.004 / +0.01 | 1.991 / −0.09 | 1.980 / −0.06 | 1.984 / −0.01 | 1.980 / −0.01 | 2.054 / −0.26 |

Ranking, as Spearman among appearing realistic candidates (MD1…MD6) and 10+ scorers in the model's own top-K (MD1–MD6 total of 72):

| Model | Spearman, realistic appearing | 10+ captured |
|---|---|---:|
| GB L0F0 | .09 .27 .11 .03 −.05 .30 | 19 |
| GB L0F1 | .15 .22 .15 −.01 −.04 .39 | 15 |
| GB L1F0 | .26 .27 .27 −.00 .14 .32 | 20 |
| GB L1F1 | .27 .27 .29 .02 .12 .29 | 18 |
| TS L0F0 | .22 .12 .24 .04 −.04 .17 | 21 |
| TS L0F1 | .25 .28 .32 .08 .07 .26 | 21 |
| TS L1F0 | .44 .23 .33 .02 .10 .30 | 19 |
| TS L1F1 | .42 .20 .33 .02 .11 .30 | 19 |
| Event | .42 .31 .38 .10 .17 .20 | 23 |

**Reading:**
- **F1 alone:**
  - lowers RMSE in all 12 GB and Two-Stage model-rounds;
  - removes most of the bias from MD3 on (at MD1 there are no current-season points to correct);
  - improves Two-Stage's realistic ranking in all six rounds;
  - for GB it is mixed.
- **L1** removes bias from MD1 and gives the largest ranking gains early.
- Combining them adds nothing measurable over L1.
- MAE rises with every bias correction: about half the population scores 0, so MAE rewards predicting near zero. RMSE and bias are the relevant criteria.
- No variant captures more high scorers than Event.

## 7. Legal-squad points

Unchanged exact optimizer; league-phase rules; budget 120M; max 2 per club; bonus-free; normal autosubs; no captain or chips. All 54 squads are legal: 15 players, cost ≤ 120.0M, ≤ 2 per club.

| MD | GB L0F0 | GB L0F1 | GB L1F0 | GB L1F1 | TS L0F0 | TS L0F1 | TS L1F0 | TS L1F1 | Event |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 38 | 29 | 29 | 24 | 48 | 39 | 36 | 31 | 48 |
| 2 | 49 | 30 | 59 | 59 | 37 | 55 | 50 | 57 | 33 |
| 3 | 35 | 48 | 42 | 41 | 38 | 30 | 58 | 57 | 32 |
| 4 | 40 | 32 | 53 | 56 | 35 | 41 | 53 | 40 | 68 |
| **MD1–MD4** | **162** | 139 | 183 | 180 | **158** | 165 | 197 | 185 | **181** |
| 5 (freeze inputs) | 45 | 36 | 62 | 54 | 47 | 56 | 58 | 67 | 49 |
| 6 (freeze inputs) | 38 | 41 | 37 | 37 | 30 | 41 | 30 | 35 | 32 |
| **MD5–MD6** | **83** | 77 | 99 | 91 | **77** | 97 | 88 | 102 | **81** |
| **MD1–MD6** | **245** | 216 | 282 | 271 | **235** | 262 | 285 | 287 | **262** |

- **Squad changes** (players out of 15, vs the same base): F1 3–11; L1 7–12.
- **Formation changes:**
  - GB F1: 5 rounds, e.g. 3-4-3 → 3-5-2 or 4-5-1;
  - Two-Stage F1: 3 rounds;
  - L1: 1 round (GB MD6).
- **Predicted starting-XI objective:** rises with bias correction, from GB L0 9.1 to L1 44.6 at MD1. A higher objective reflects the level shift, not better squads.
- Autosub counts and points per squad are in the JSON (`n_substitutions`, `substitute_points`).

## 8. Effects separated, and robustness

**Feature effect, holding labels fixed** (F1 − F0):

| | MD1–MD4 | MD5–MD6 | Rounds +/− |
|---|---|---|---|
| GB, original labels | −23 | −6 | 2 / 4 |
| Two-Stage, original labels | +7 | +20 | 4 / 2 |
| GB, corrected labels | −3 | −8 | 1 / 3 (2 ties) |
| Two-Stage, corrected labels | −12 | +14 | 3 / 3 |

The signs disagree between models and blocks, so there is **no consistent independent squad effect**. The consistent effect is on calibration (RMSE and bias).

**Label effect, holding features fixed** (L1 − L0):

| | MD1–MD4 | MD5–MD6 | Rounds +/− |
|---|---|---|---|
| GB, original features | +21 | +16 | 4 / 2 |
| Two-Stage, original features | +39 | +11 | 4 / 1 |
| GB, corrected features | +41 | +14 | — |
| Two-Stage, corrected features | +20 | +5 | — |

**Leave-one-round-out total gains vs baseline:**

| Variant | Range | Largest single-round share of the gain |
|---|---|---|
| GB L1F0 | +20 … +46 | 46 % |
| TS L1F0 | +30 … +62 | 40 % |
| TS L1F1 | +32 … +69 | 38 % |
| TS L0F1 | +9 … +36 | 67 % |
| GB L0F1 | −42 … −10 (always worse) | — |

**Caveats:**
- MD1 is worse than baseline for **every** variant of both models.
- With 4–6 rounds, no difference here is statistically established. Per-round squad differences of ±10–20 points are typical of single hauls and of optimizer near-ties.

**Uncertainty and assumptions:**
- L1 assumes historical position = 2026/27 pool position. This cannot be checked: no past-season official points or positions exist.
- L1 was defined after MD5/MD6 had motivated it.
- F1 assumes nothing beyond the recorded scoring-verification flags, which a test checks against the targets.
- All variant results are **retrospective**, including MD5/MD6 on freeze inputs. None is a prospective validation.

## 9. Integrity

**Reproduction:**
- Baselines are reproduced exactly in every round: MD1–MD4 against the stored walk-forward predictions, MD5–MD6 against the original freezes (values identical for all players).
- Original freeze squad scores are reproduced.

**Unchanged files:**
- Freeze SHA-256: MD5 `e402b370…`, MD6 `3aa55368…`, ledger `584d009d…`; all 49 private files unchanged.
- Optimizer, registry and model modules unchanged (no diff against `research/shared-feature-audit` or `main`).

**Checks run:**
- No post-cutoff sources: the replay builder raises on any source at or after a cutoff, and the target-round absence is asserted.
- MongoDB was read only.
- Other worktrees and the dirty main checkout are unchanged.

**Tests:** `tests/test_final_feature_evaluation.py` (12 tests) checks:
- the masking rules;
- no imputation;
- that a no-policy wrapper equals the registered model;
- registered hyperparameters;
- that Two-Stage appearance probabilities are unchanged by the feature policy;
- determinism;
- leave-one-round-out arithmetic;
- isolation.

The full backend suite passes.

## 10. Decision

| Model | MD1–MD6 squad points (MD1–4 / MD5–6) | Input reliability | Assumptions | Reproducibility | Overfitting risk | Suitability for submission |
|---|---|---|---|---|---|---|
| Original GB v4 | 245 (162 / 83) | censored past labels and features (documented defect) | none beyond the registered design | exact; genuine prospective MD5/MD6 freezes | low (fixed in advance) | keep as registered |
| Original Two-Stage | 235 (158 / 77) | same | same | exact; genuine freezes | low | keep as registered |
| **Original Event v3** | **262 (181 / 81)** | no fantasy-point labels; event rates from raw streams | UEFA preseason values (retrospective capture) | exact; genuine freezes | low | **most defensible primary model** |
| Two-Stage `historical_labels_v1` | 285 (197 / 88) | uses provisional points | **unverifiable position assumption** | exact (deterministic) | medium (designed after MD5/MD6) | report as research only |
| GB `historical_labels_v1` | 282 (183 / 99) | same | same | exact | medium | report as research only |
| Two-Stage `verified_points_features_v1` | 262 (165 / 97) | only verified points + position-free history | none | exact | low–medium | research only: calibration better, squads inconsistent across models |
| GB `verified_points_features_v1` | 216 (139 / 77) | same | none | exact | low–medium | not recommended (worse squads) |
| Two-Stage L1 + F1 | 287 (185 / 102) | as L1 | position assumption | exact | medium–high (best of 4 cells) | research only |

**Recommendation:**
- Preserve the original registered versions, with Event v3 as the primary model.
- Document the censoring defect, the reproduced discrepancy explanation and these variants as retrospective findings.
- The evidence does not justify a model change before submission:
  - the gains rest either on an unverifiable assumption (L1) or on a correction whose squad effect has inconsistent signs (F1);
  - no correction is prospectively validated;
  - selecting the highest retrospective total (L1 + F1) would be selection on the evaluation set.

## 11. Limitations

- Six rounds; MD1–MD4 use reference positions and prices with blanked availability.
- Squad points are high-variance.
- Weighted Average was not refitted.
- The feature policy relies on the existing `scoring_rules_verified` flags.
- Event v3's UEFA input is a retrospective capture of pre-season values.

## 12. Reproduction

```
cd backend
python -m app.prediction.final_feature_evaluation <freezes>/walk_forward_s12_20261210b <freezes> <freezes>/final_features_20261210
python -m unittest tests.test_final_feature_evaluation
```

Read-only on MongoDB. The output is created exclusively and is never overwritten.
