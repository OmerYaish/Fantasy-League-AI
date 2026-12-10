# Position-based prediction calibration — research (season 12, MD1–MD6)

Run 2026-12-10 on branch `research/position-calibration` (based on `feature/season12-walk-forward` @ bb30bd3).
Machine-readable results, private and git-ignored, are in `freezes/position_calibration_20261210/`:
`position_error_audit.json`, `forward_bias_tests.json` and `position_calibration_study.json`.

**Conclusion: do not adopt position calibration.** The forward under-prediction is real and appears in every round and every model. But it is a
right-tail effect: the median error is about 0. It is not significant among realistic starting-XI candidates, and correcting it improves individual
metrics without improving legal squads. The exact optimizer already fields the maximum three forwards in most squads.

## 1. Evidence and conventions

| Rounds | Predictions | Status |
|---|---|---|
| MD1–MD4 | reference walk-forward replays (`docs/season12-walk-forward-backtest.md`) | retrospective reconstruction, chronologically strict; availability unknown |
| MD5–MD6 | original freezes (payloads `74c96a09…`, `8666a422…`), unchanged | genuinely prospective |

- **Sign convention: error = predicted − actual.** Negative means under-prediction.
- Ordinary Sport5 points only: no captain multiplier or chips. Non-appearance counts as 0 points.
- Positions are the season reference (Sport5 fantasy positions).
- "Full" means each model's own predicted population; "common" means the players all four models predicted.

All six rounds informed the hypothesis: the forward finding came from the six-round report. **No round in this study is an independent test.**
MD5/MD6 are exploratory diagnostics only, and their original scores (WA 34/30, GB 45/38, Two-Stage 47/30, Event 49/32) stand unchanged.

## 2. Position-level accuracy (full population)

Mean predicted, mean actual, bias, MAE, RMSE, median error, 10th/90th error percentiles, and the conditional bias among
players who appeared (mean points given appearance − actual; models with an appearance probability only). Six-round per-round tables for both full and common
populations are in `position_error_audit.json`.

| Period | Pos | Model | n (appeared) | Pred | Actual | Bias | MAE | RMSE | Median | p10 / p90 | Conditional bias |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| MD1–4 | GK | WA | 188 (118) | 1.02 | 1.07 | −0.05 | 1.46 | 2.18 | +0.39 | −4.5 / +1.7 | −0.09 |
| | | GB v4 | 468 (147) | 0.44 | 0.49 | −0.05 | 0.75 | 1.50 | +0.10 | −0.9 / +1.0 | — |
| | | Two-Stage | 468 (147) | 0.70 | 0.49 | +0.21 | 0.91 | 1.51 | +0.30 | −0.7 / +1.2 | +0.08 |
| | | Event | 468 (147) | 1.04 | 0.49 | +0.56 | 1.10 | 1.57 | +0.58 | −0.2 / +1.9 | +0.65 |
| | DEF | WA | 912 (626) | 1.03 | 1.29 | −0.27 | 1.75 | 2.69 | +0.34 | −4.6 / +1.9 | −0.34 |
| | | GB v4 | 1,404 (768) | 0.60 | 1.00 | −0.39 | 1.34 | 2.38 | +0.10 | −4.3 / +1.3 | — |
| | | Two-Stage | 1,404 (768) | 0.86 | 1.00 | −0.13 | 1.42 | 2.35 | +0.30 | −4.0 / +1.5 | −0.28 |
| | | Event | 1,404 (768) | 1.18 | 1.00 | +0.18 | 1.51 | 2.29 | +0.53 | −3.2 / +2.1 | +0.25 |
| | MID | WA | 1,152 (826) | 1.21 | 1.88 | −0.67 | 1.44 | 2.52 | −0.05 | −3.9 / +1.2 | −0.85 |
| | | GB v4 | 1,764 (1,039) | 0.66 | 1.50 | −0.85 | 1.25 | 2.34 | −0.09 | −3.8 / +0.6 | — |
| | | Two-Stage | 1,764 (1,039) | 0.92 | 1.50 | −0.59 | 1.24 | 2.26 | +0.09 | −3.5 / +0.9 | −0.96 |
| | | Event | 1,764 (1,039) | 1.29 | 1.50 | −0.22 | 1.28 | 2.14 | +0.42 | −3.2 / +1.4 | −0.31 |
| | FWD | WA | 290 (230) | 1.31 | 2.59 | −1.29 | 1.99 | 3.37 | −0.15 | −4.9 / +1.2 | −1.40 |
| | | GB v4 | 456 (277) | 0.75 | 1.92 | −1.17 | 1.59 | 3.01 | −0.07 | −4.7 / +0.6 | — |
| | | Two-Stage | 456 (277) | 0.98 | 1.92 | −0.94 | 1.58 | 2.91 | +0.04 | −4.4 / +0.8 | −1.43 |
| | | Event | 456 (277) | 1.31 | 1.92 | −0.61 | 1.57 | 2.70 | +0.30 | −4.1 / +1.2 | −0.84 |
| MD5–6 | GK | WA | 119 (68) | 1.03 | 1.25 | −0.22 | 1.41 | 2.19 | +0.10 | −4.3 / +1.5 | −0.45 |
| | | GB v4 | 237 (72) | 0.62 | 0.64 | −0.02 | 0.79 | 1.53 | +0.09 | −0.9 / +1.1 | — |
| | | Two-Stage | 237 (72) | 0.68 | 0.64 | +0.04 | 0.80 | 1.54 | +0.08 | −0.7 / +1.4 | +0.01 |
| | | Event | 237 (72) | 0.65 | 0.64 | +0.01 | 0.78 | 1.51 | +0.08 | −0.8 / +1.4 | −0.14 |
| | DEF | WA | 574 (375) | 1.12 | 1.41 | −0.29 | 1.50 | 2.31 | +0.29 | −4.1 / +1.7 | −0.42 |
| | | GB v4 | 705 (389) | 0.96 | 1.18 | −0.22 | 1.27 | 2.10 | +0.10 | −3.7 / +1.6 | — |
| | | Two-Stage | 705 (389) | 1.08 | 1.18 | −0.10 | 1.29 | 2.09 | +0.09 | −3.6 / +1.8 | −0.12 |
| | | Event | 705 (389) | 0.99 | 1.18 | −0.20 | 1.27 | 2.11 | +0.12 | −3.7 / +1.6 | −0.29 |
| | MID | WA | 744 (501) | 1.30 | 1.52 | −0.22 | 1.13 | 1.96 | +0.15 | −2.3 / +1.2 | −0.23 |
| | | GB v4 | 886 (509) | 1.08 | 1.29 | −0.21 | 0.99 | 1.78 | +0.09 | −1.6 / +1.2 | — |
| | | Two-Stage | 886 (509) | 1.11 | 1.29 | −0.18 | 0.97 | 1.77 | +0.08 | −1.5 / +1.2 | −0.22 |
| | | Event | 886 (509) | 1.14 | 1.29 | −0.15 | 0.97 | 1.78 | +0.10 | −1.5 / +1.2 | −0.18 |
| | FWD | WA | 179 (126) | 1.50 | 2.16 | −0.66 | 1.64 | 2.58 | +0.22 | −4.4 / +1.3 | −0.75 |
| | | GB v4 | 232 (130) | 1.17 | 1.69 | −0.51 | 1.32 | 2.28 | +0.09 | −4.1 / +1.3 | — |
| | | Two-Stage | 232 (130) | 1.27 | 1.69 | −0.41 | 1.29 | 2.17 | +0.08 | −3.7 / +1.4 | −0.54 |
| | | Event | 232 (130) | 1.12 | 1.69 | −0.56 | 1.27 | 2.28 | +0.06 | −4.2 / +1.1 | −0.87 |

Plain error among appearers is negative, and among non-appearers positive, for **every** position. That split is built in: an expectation
p·μ is below the realised points of a player who plays. The conditional bias is the meaningful appearer-side measure.

Forward bias per round (full population, MD1 → MD6):

| Model | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 |
|---|---:|---:|---:|---:|---:|---:|
| WA | −2.59 | −1.69 | −0.71 | −0.88 | −0.65 | −0.67 |
| GB v4 | −1.66 | −1.52 | −0.70 | −0.80 | −0.47 | −0.55 |
| Two-Stage | −1.26 | −1.34 | −0.49 | −0.65 | −0.45 | −0.38 |
| Event | −0.75 | −0.90 | −0.28 | −0.50 | −0.43 | −0.69 |

## 3. Is forward under-prediction systematic?

| Question | Finding |
|---|---|
| Every matchday? | Yes: negative in all 24 model × round cells. It is largest in MD1–MD2 and about halves by MD5–MD6, the signature of early-season shrinkage. |
| All four models? | Yes. Smallest for Event, the only model that represents position-specific scoring events. |
| Among appearers? | Yes. The conditional bias is −0.84 to −1.43 (MD1–4) and −0.54 to −0.87 (MD5–6). Midfielders show the same early pattern (−0.85 to −0.96 for WA and Two-Stage). |
| High predictions? | Among each model's top 10 forwards per round the mean bias is −1.4 to −3.0 (MD1–4) and −0.7 to −1.2 (MD5–6). **Median** error is positive for WA and GB in MD5–6 (+0.8 to +0.9), so the typical top forward is slightly over-predicted. |
| Realistic XI candidates (model's top 50 overall)? | Forward-minus-midfielder bias: −0.67 to −1.75, with 95% clustered intervals that **include 0** for every model and period (e.g. Event MD5–6 −1.75 [−4.19, +0.54]). |
| Driven by a few hauls? | Partly. The median error is about 0 in every model and period (−0.15 to +0.30). Dropping each round's top one or two forward scores removes 10–33% of the bias, and leave-one-round-out is stable. It is a right-skew effect: about 3–6 forwards per round score 10+. |
| Training-sample composition? | Mechanically, yes. No training row has a usable pre-cutoff position: seasons 2/5/8 are `unknown`, and season-12 training rows are retrospective. GB features therefore never see position. WA has no position input. Event models goals per position from appearance history. |
| Non-appearance handling? | Not the cause. Forward appearance probabilities are close to the realised rates (Two-Stage/Event 0.57 vs 0.61 and 0.52 vs 0.56; WA 0.68 vs 0.79 in MD1–4). |
| Scoring rules? | Goals score GK 7, DEF 6, MID 5, FWD 4. Season-12 targets use verified rules; older seasons are unverified and their position-dependent targets are excluded as provisional, so forwards' scoring regime is under-represented in history. |
| Uncertainty | Two-stage cluster bootstrap (rounds, then players within rounds). The absolute forward bias excludes 0 for every model and period (e.g. GB MD1–4 −1.17 [−1.67, −0.69]). The forward-minus-midfielder bias excludes 0 only for WA (both periods), GB MD5–6 and Event (both); its upper bounds are −0.01 to −0.07. |

## 4. Historical calibration data

| Check | Result |
|---|---|
| Position provenance | Seasons 2/5/8: no fantasy positions before the cutoff (features `unknown`). Assumed positions exist for about 60% of appearances (3,774 of 5,768 per season) and never for non-appearers. Season 12: only MD5 has true pre-cutoff positions. |
| Points validity | Seasons 2/5/8: `reconstructed_rules_unverified`. 1,181–1,956 targets per season are `provisional_assumed_position` and 748–1,489 are `unavailable`. These are exactly the position-dependent ones. |
| Rule changes | Not verifiable before season 12 (stored budgets 135M and 9 per club for older seasons, unverified). |
| Inclusion bias | Historical positions exist only for appearers, so positional labels are selected on appearance. |
| Out-of-sample residuals | Calibration needs predictions made before the outcome. These exist only for season-12 walk-forward rounds: about 450 forward predictions and 277 forward appearances per model in MD1–MD4, from only four rounds. |
| Suitability | **Older seasons are unsuitable.** Season 12 MD1–MD4 can fit at most one or two parameters per position, and only from 1–4 round clusters. |

## 5. Calibration methods (walk-forward experiment)

`position_calibration_v1` (`backend/app/prediction/position_calibration.py`) is **research-only**. Nothing in the pipeline, freezes or API
imports it, and a test enforces that. Methods were fixed before the run; no hyperparameter was chosen on outcomes.
- **A none.**
- **B additive:** a per-position offset to the conditional points μ among appearers. For GB v4, which has no μ, the offset applies to the prediction directly.
- **C multiplicative:** a per-position factor on μ (or on the prediction).
- **D shrinkage:** the additive offset shrunk toward 0 by empirical Bayes across positions, with round-clustered standard errors. It needs at least two training rounds.

Appearance probabilities, eligibility, positions, the optimizer and all seven formations are unchanged. For round k, parameters are fitted only on the same
model's out-of-sample predictions for rounds before k: MD1–MD4 replays, plus the MD5 freeze for MD6. The code refuses later residuals.
Baseline and calibrated squads use the identical common candidate population, and the baseline reproduces every published squad score.

Fitted forward parameters at MD2 → MD6:
- additive: WA +2.8 → +1.3, GB +1.7 → +1.0, Two-Stage +2.1 → +1.3, Event +1.1 → +0.8;
- multiplicative: GB ×5.2 → ×2.2, Event ×1.45 → ×1.35.

Midfield offsets are similar for WA, GB and Two-Stage (about +1.0 → +0.7). The corrections therefore largely lift every attacker,
not forwards relative to midfielders.

**Results, MD2–MD6** (common population). MD2–MD4 are retrospective; MD5–MD6 are exploratory applications to the freezes:

| Model | Method | Mean RMSE | Mean Spearman | Unconstrained top-11 pts | Squad pts MD2–4 | Squad pts MD5–6 | Squad pts MD2–6 |
|---|---|---:|---:|---:|---:|---:|---:|
| WA | none | 2.469 | .370 | 174 | 116 | 64 | **180** |
| | additive | 2.421 | .404 | 230 | 115 | 61 | 176 |
| | multiplicative | 2.454 | .395 | 221 | 115 | 64 | 179 |
| | shrinkage | 2.440 | .390 | 205 | 115 | 61 | 176 |
| GB v4 | none | 2.494 | .370 | 252 | 124 | 83 | 207 |
| | additive | 2.422 | .404 | 258 | 124 | 83 | 207 |
| | multiplicative | 2.710 | .411 | 253 | 126 | 85 | 211 |
| | shrinkage | 2.460 | .381 | 265 | 124 | 83 | 207 |
| Two-Stage | none | 2.452 | .371 | 227 | 110 | 77 | **187** |
| | additive | 2.404 | .425 | 253 | 106 | 77 | 183 |
| | multiplicative | 2.439 | .421 | 251 | 109 | 77 | 186 |
| | shrinkage | 2.429 | .398 | 251 | 106 | 77 | 183 |
| Event | none | 2.397 | .403 | 242 | 133 | 81 | 214 |
| | additive | 2.378 | .433 | 298 | 135 | 84 | 219 |
| | multiplicative | 2.381 | .435 | 298 | 139 | 82 | 221 |
| | shrinkage | 2.386 | .416 | 274 | 132 | 84 | 216 |

- **Individual accuracy improves consistently.** RMSE falls and Spearman rises by +0.01 to +0.05. Unconstrained top-11 points rise by up to 56, because the unconstrained top 11 can take any number of forwards.
- **Legal squads do not.**
  - Over 20 model-rounds, additive changed 8 of 220 starters, multiplicative 15 and shrinkage 7.
  - Squad deltas are mostly 0: additive 2 better, 4 worse, sum −3; multiplicative 4 better, 4 worse, +9; shrinkage 1 better, 4 worse, −6.
  - Formations moved toward 3-4-3, which 16 of 24 baseline squads already used, already the three-forward maximum.
  - The one large gain (Event multiplicative, MD2, +7) came from swapping a goalkeeper and two defenders, not forwards.
- Why, structurally:
  - An additive per-position offset never changes the order within a position.
  - With forwards capped at 3 and usually already at 3, a forward boost can only change formation or budget allocation.
  - Multiplicative factors reorder within a position only in proportion to existing differences.

## 6. Leakage and limitations

- Parameters are fitted only on residuals from earlier rounds (enforced in code). The target round is never used, and model outputs and freezes are untouched.
- The **hypothesis** came from all six rounds, so none of these rounds is an independent test. Any adoption would need prospective evaluation from MD7 onward.
- MD1–MD4 residuals come from replays without availability; MD5–MD6 freezes had availability. Training and application differ slightly.
- Five evaluation rounds of 11 starters each: squad differences of ±5 points are noise.

## 7. Decision against the criteria

| Criterion | Met? |
|---|---|
| Consistent bias | Mean yes; median and relative-to-midfield among XI candidates, no |
| Suitable training data | No for history; only four season-12 rounds |
| No future information | Yes (enforced) |
| Stable across rounds and outliers | The level decays by half over the season; 10–33% of it comes from top-one or top-two hauls |
| Credible squad improvement | **No**: net −6 to +9 over 20 model-rounds |

**Recommendation: do not implement position calibration in the pipeline.** The research layer stays isolated and unused.

## 8. Next steps

1. **Pre-registered shadow test, no deployment.** Freeze now: Event multiplicative, fitted on MD1–MD6. Log it beside each future freeze from MD7 onward, and judge it only on squad points after at least six new rounds.
2. **Within-position ranking.** This is what moves squads: the largest losses were premium starters who did not play, and one-off hauls. Candidates are
   the pre-deadline availability capture (worth −1 to +12 squad points on MD5/MD6, already in place for new rounds) and right-tail
   (upside) modelling of attackers' goal involvement, evaluated by squad points.
3. **Early-season shrinkage.** Bias halves by MD5. A walk-forward-safe in-season prior weight is a cleaner fix than position offsets, testable at the start of next season.
