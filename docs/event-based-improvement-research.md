# Event-Based Model Improvement Research (Event v4)

Research only. `event_v3` (`backend/app/prediction/event_based.py`) is unchanged and remains the registered
model. The experiment lives in `backend/app/prediction/event_v4_research.py`. It is not registered and nothing in
the application imports it. Private outputs go to the git-ignored `freezes/event_v4_20261210/`:
`event_v3_audit.json`, `preregistration.txt` and `event_v4_research.json`.

Scope: season 12 (2026/27) MD1–MD6 (rounds 285–290) only. Population B is the intersection of:

- players with GB v4, Two-Stage and Event v3 predictions;
- players with valid outcomes (official, reconstructed_validated_rules or no_appearance);
- players in the season reference.

Population B has 1,023 players for MD1–MD4, 1,026 for MD5 and 1,034 for MD6. MD1–MD4 are replayed in reference
mode. MD5–MD6 use capture mode: each original freeze's own pre-deadline snapshot, population and availability.
The freeze payloads are verified by SHA-256:

- MD5: `74c96a09…392fc`
- MD6: `8666a422…b01e`

Command (from `backend/`):

```
python -m app.prediction.event_v4_research [--audit-only] WALK_FORWARD_DIR FREEZES_DIR OUT_DIR
```

## 1. Baseline reproduction

Event v3 reproduces the stored predictions exactly in every round: MD1–MD4 against the reference replays, MD5–MD6
against the original freezes. Each round is checked for exact dictionary equality and raises an error otherwise.

Squad points on the same population with the unchanged exact optimizer:

| Round | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| Event v3 | 48 | 33 | 32 | 68 | 49 | 32 | **262** |

The optimizer settings are identical for every model: 120M budget, at most 2 players per club, 15 players
(11 starters plus one substitute per position), the 7 legal formations, starting-XI objective with bench as a
tie-break, normal autosubs, no captain and no chips.

## 2. The exact Event v3 algorithm (`ALGORITHM_VERSION = "3.0"`, default `EventBasedConfig`)

**Training data (`fit`)**

- Completed fixtures and reconstructed appearances, all strictly before the cutoff. Integrity errors are raised
  otherwise.
- Appearances are kept only if they have minutes in 0–120 and their status is not uncertain or rejected.
- Event counts per appearance come from `event_history.prepare_event_history`:
  - Raw Sport5 `GameEvents` when the fixture has a stream. Seasons 2, 5 and 8 have streams for every fixture.
  - Otherwise, counts are inverted from component points (`appearance_events`). Goals are inverted with the
    position withheld (see §5).

**Appearance**

- `AppearanceEstimator` gives `p`, a matchday appearance probability.
- For a matchday with n fixtures it is converted to a per-fixture probability `q = 1-(1-p)^(1/n)`. In the league
  phase n = 1, so `q = p`.
- Availability flags enter only through this estimator (the capture-mode inputs).

**Minutes**

- Model: "historical". The minutes distribution given an appearance mixes two parts:
  - the player's own minutes, with weights halving every 4 appearances (`minutes_half_life`);
  - a population prior made of a starter/sub mixture of empirical minute distributions, with strength
    `minutes_smoothing = 3`.

**Event rates (per minute)**

- For goals, assists and the linear events, the rate is shrunk to a prior:
  `(Σ own events + 450·prior) / (Σ own minutes + 450)`, where 450 is `rate_smoothing_minutes`.
- Linear events: yellow and red cards, own goals, penalties missed, caused, won and saved.
- The prior is the total events over the population's labelled minutes.
- Populations are per position only for appearances whose position comes from a pool snapshot captured before the
  cutoff. Otherwise one all-position population is used.
- No season-12 appearance had a point-in-time position until MD5's capture, so:
  - MD1–MD5 use a single pooled prior for all positions (goals 0.143→0.127 per 90);
  - MD6 uses per-position priors built from MD5 appearances alone (551 appearances).
- Unknown-position candidates use the pooled rates.

**Team strength**

- Attack and defence multipliers for each club are shrunk towards the league mean with `team_smoothing = 5`
  matches.
- Home and away base goals are the training means.
- UEFA `matchup_factor` has `uefa_beta = 0`, so it is neutral in the registered model.
- Expected team goals are `base × attack × opponent_defence`, clipped to the range [0.05, 6].

**Allocation**

- A player's goal rate is scaled by `team_goals × scorer_fraction / max(league, Σ squad mass, max single mass)`.
  - Squad mass is the sum over the club's candidates of `q × mean minutes × rate`.
  - `scorer_fraction` is the share of goals that are not own goals, taken from complete raw goal streams.
- Assists are scaled the same way, using `assist_fraction`.

**Conversion to points (`scoring_expectation`)**

- Closed form under a homogeneous Poisson process over the player's on-pitch interval, integrated over the minutes
  distribution:
  - appearance: 1 point, or 2 for 60+ minutes;
  - goals: GOAL_POINTS by position (7/6/5/4) × λ, plus the brace/hat-trick bonus E[max(0, N−1)];
  - assists: 3 × λ;
  - clean sheet (GK/DEF, 60+ minutes): 4 × exp(−conceded on pitch);
  - goals conceded: −E[max(0, N−1)];
  - linear events: points per event × rate × minutes.
- Each component is multiplied by `q`, summed and floored at 0.

**Outputs and parameters**

- Outputs:
  - expected points;
  - per-row explanations: matchday appearance probability, minutes, goal and assist expectations, a clean-sheet-60
    probability, goals conceded, and points by component.
- Fixed hyper-parameters: 450, 3, 4, 5, β = 0, plus the scoring rules.
- Learned from training on each walk-forward fit: the appearance model, rates, priors, minutes distributions, team
  strengths, home/away means, scorer and assist fractions.

## 3. Event-level accuracy and calibration (Event v3, MD1–MD6 pooled)

The "all" group has 6,152 player-rounds. The "realistic" group has 654: players in any model's per-position
relevant top-k (GK 8, DEF 20, MID 20, FWD 12).

| Component | All: pred / obs | All: metric | Realistic: pred / obs | Realistic: metric |
|---|---|---|---|---|
| Appearance | 0.545 / 0.541 | Brier 0.164 | 0.802 / 0.862 | Brier 0.115 |
| Minutes, all | 35.7 / 34.7 | MAE 25.5 | 60.7 / 65.7 | MAE 27.7 |
| Minutes, participants (n = 3,331 / 564) | 65.7 / 64.1 | MAE 21.7 | 76.0 / 76.2 | MAE 15.6 |
| Goals | 0.046 / 0.045 | Poisson deviance 0.238 | 0.141 / 0.153 | Poisson deviance 0.557 |
| Assists | 0.031 / 0.034 | Poisson deviance 0.222 | 0.080 / 0.076 | Poisson deviance 0.384 |
| Scorer probability | – | Brier 0.035 | – | Brier 0.093 |
| Clean sheet (60 minutes) | 0.083 / 0.051 | Brier 0.048 | 0.183 / 0.176 | Brier 0.146 |
| Goals conceded on pitch | 0.698 / 0.711 | Poisson deviance 1.333 | 0.999 / 1.095 | Poisson deviance 1.576 |

**Calibration**

- Scorer probability is well calibrated in every bin (for example 0.137 predicted vs 0.144 observed, n = 389).
- Clean-sheet-60 probability is over-predicted in every bin of the full population (0.141 vs 0.086 at 0.1–0.2).
- Appearance probability is non-monotone around 0.1–0.3:
  - 0.1–0.2 bin: 0.17 predicted vs 0.41 observed (n = 135);
  - 0.2–0.3 bin: 0.23 predicted vs 0.17 observed (n = 1,043).
- Realistic players appear more often than predicted (0.80 vs 0.86).

**By position (goals per player-round, predicted / observed)**

| Position | All | Realistic |
|---|---|---|
| GK | 0.024 / 0.000 | – |
| DEF | 0.034 / 0.023 | 0.071 / 0.036 |
| MID | 0.052 / 0.054 | 0.190 / 0.236 |
| FWD | 0.082 / 0.126 | 0.307 / 0.414 |

- The pooled bias is near zero only because over-prediction for GK and DEF cancels under-prediction for MID and
  FWD.
- GK goal points: 0.17 predicted vs 0 observed.

**Conversion is not an error source**

- The real Sport5 component points sum to the label in all but 4 of 6,152 rows (mean absolute gap 0.0015).
- The model's scoring formulas are the official rules, so the errors are forecast plus randomness.

## 4. Error decomposition (Event v3)

The mean squared error of the summed components is decomposed exactly into own terms and cross terms:

`MSE = Σ_c Σ_d E[e_c e_d]`

| Term | All | Realistic |
|---|---:|---:|
| Total MSE | 4.49 | 12.61 |
| Goals | 1.84 (41%) | 6.11 (48%) |
| Clean sheet | 0.52 | 1.70 |
| Minutes | 0.52 | 0.48 |
| Assists | 0.46 | 1.01 |
| Goals conceded | 0.33 | 0.47 |
| Cross terms | 0.65 | 2.49 |

The largest cross terms:

- goals × minutes (+0.36 / +0.77);
- clean sheet × goals conceded (+0.62 realistic);
- assists × goals (+0.51 realistic).

**Attribution**

- **Availability:** rows where the player did not appear contribute 0.46 of 4.49.
- **Randomness:** the Poisson noise floor of goals and assists alone, `Σ value²·λ`, is 1.53 of 4.49. For players
  predicted at 3.5 points or more it is 9.9 of 17.2.
- **Conversion:** zero (see §3).
- **Forecast:** the remainder.
- Most of the goal error is irreducible at matchday level. The systematic part is the positional bias in §3.

## 5. Feature quality and chronology; confirmed defects

**Defect 1 (outcome-censored season-12 goal labels)**

- No season-12 fixture has a raw event stream: 144 of 144 fixtures lack one.
- Season-12 goals are inverted from goal points with the position deliberately withheld. Zero points invert to 0,
  but any positive value is not invertible without a position.
- Result: all 334 season-12 appearances with goals have `goals=None` and are dropped from goal-rate estimation,
  while every non-scoring appearance counts as 0 goals.
- In the history Event v3 trains on, season 12 has 3,336 appearances, 0 labelled with a goal and 334 unknown.
- Consequences:
  - Every in-season goal rate is biased towards zero. The more a player scores, the more of his scoring minutes
    are removed while his blank games stay.
  - Season-12 scoring contributes nothing to the pooled prior.
  - At MD6, the first round with point-in-time positions, every position's goal prior is **0.0 per 90**: the
    per-position populations contain only MD5 appearances, all with censored goals.

  This is the same censoring pattern as the GB-label defect in `docs/shared-feature-quality-audit.md`, here in the
  event history.

**Defect 2 (structural, not corrected)**

- Position priors are pooled before MD6. Before then no appearance has a point-in-time pool position, so GK, DEF,
  MID and FWD share one goal, assist and minutes prior.
- This is the source of the positional bias in §3.

**Defect 3 (structural, not corrected)**

- Once positions exist, the per-position population is built from the point-in-time rows only. At MD6 that is a
  single round of 551 appearances, with no fallback or blending with the pooled history.

**Project assumption (stated by the user): fantasy positions are stable across seasons.**

- Historical reference sources:
  - the `position_code` recorded on season-12 `player_match_stats` (Sport5 pool position at sync time; season-12
    reconstructed points validate against official points with it);
  - pool snapshots (`pool_captures`), point-in-time only from MD5's capture.
- Limits:
  - Seasons 2, 5 and 8 have no recorded positions at all.
  - Season-12 positions are recorded retrospectively. They are exact for season 12 but are an assumption for any
    other season.

**Other factors**

- UEFA strength is preseason (as of 2026-07-03) and unused at β = 0.
- Home/away and team strength are computed from completed fixtures only.
- Every training fixture and appearance is checked to be before the cutoff.
- No domestic-league data is used.

## 6. Hypotheses, ranked, and the pre-registered correction

1. **Censored season-12 goal labels (defect 1).** The data processing is demonstrably wrong and the fix is exact,
   so it needs no fitted parameter. **Chosen.**
2. **Per-position priors before MD6** using the stable-position assumption (defect 2). Large expected effect on
   GK and DEF versus FWD bias. It depends on defect 1 being fixed first: with censored labels, position priors
   would put FWD goals at zero.
3. **A blended fallback for thin position populations** (defect 3).
4. **Clean-sheet over-prediction** in the full population. In the realistic set it is nearly calibrated, so it
   has little squad relevance.
5. **Appearance non-monotonicity at 0.1–0.3.** This belongs to the shared AppearanceEstimator, not to Event.

The pre-registration was written after the Event v3-only audit and before any v4 fit or score. It is stored in
`preregistration.txt`.

**Correction**

- For a season with verified scoring (season 12 only), invert goal points with the appearance's own recorded
  position, using exact `goals_from_points` inversion (brace and hat-trick bonus included).
- Only appearances whose goals are unknown *for lack of a stream* are filled. Raw-stream labels are never
  overridden.
- Only training appearances, all completed before the cutoff, are looked up.
- Nothing else changes, and no parameter is fitted on outcomes.
- The recovery is complete:
  - the table has 3,335 entries, 334 of them positive;
  - every censored label is recovered at each fit (54 at MD2 … 280 at MD6), and none remains unknown;
  - MD1 is unchanged (no prior season-12 data).

## 7. Event v4 results (post hoc; not prospective evidence)

**Events (all / realistic)**

- Goal bias moves towards zero for FWD (−0.045 → −0.016; realistic −0.107 → −0.054) and MID (realistic
  −0.046 → −0.024).
- It gets worse for DEF (realistic +0.035 → +0.050), because the pooled prior rises.
- Goal Poisson deviance worsens slightly (0.238 → 0.247; realistic 0.557 → 0.581).
- Points MSE improves slightly (4.486 → 4.453; realistic 12.61 → 12.58).
- Point RMSE improves in MD3, MD4 and MD6, is slightly worse in MD5 (1.803 → 1.807) and is equal in MD1–MD2.
- Spearman correlation improves in every round from MD2 to MD6.

**Squads (same population, optimizer and cutoffs)**

| Model | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 | MD1–4 | MD5–6 | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Event v3 | 48 | 33 | 32 | 68 | 49 | 32 | 181 | 81 | **262** |
| **Event v4 (research)** | 48 | 42 | 36 | 67 | 32 | 20 | 193 | 52 | **245** |
| v4 − v3 | 0 | +9 | +4 | −1 | −17 | −12 | +12 | −29 | −17 |
| GB v4 | 38 | 49 | 35 | 40 | 45 | 38 | 162 | 83 | 245 |
| Two-Stage | 48 | 37 | 38 | 35 | 47 | 30 | 158 | 77 | 235 |
| GB+L | 29 | 59 | 42 | 53 | 62 | 37 | 183 | 99 | 282 |
| TS+L | 36 | 50 | 58 | 53 | 58 | 30 | 197 | 88 | 285 |
| TS+L+F | 31 | 57 | 57 | 40 | 67 | 35 | 185 | 102 | 287 |

**Per round, Event v4 vs Event v3**

| Round | Formation | Predicted XI | Actual XI + subs | Players changed | Notes |
|---|---|---:|---:|---:|---|
| MD1 | identical | – | – | 0 | Same squad |
| MD2 | 4-3-3 | 43.9 | 35 + 7 | 4 | |
| MD3 | 3-4-3 → 4-3-3 | – | 35 + 1 | 3 | |
| MD4 | 4-3-3 → 3-4-3 | – | 67 | 3 | 3 high scorers selected, vs 2 for v3 |
| MD5 | 3-4-3 | 51.4 | 28 + 4 | 6 | 0 high scorers, 2 non-appearing starters (as v3) |
| MD6 | 3-5-2 → 3-4-3 | 45.2 | 20 | 7 | |

**Robustness**

- v4 beats v3 in 2 rounds and loses in 3.
- Leave-one-round-out v4 − v3 is ≤ 0 for every omitted round (−26 … 0).
- The loss is concentrated in the capture block (MD5–MD6 −29); MD1–MD4 gain +12.
- Event v4 ties GB v4 at 245 and is below every labels-corrected GB benchmark (−37 to −42).
- At MD6 the corrected labels expose defect 3: the FWD prior becomes 0.57 per 90, estimated from MD5's 63 FWD
  appearances alone. That noisy single-round prior drives the MD6 changes.

  By the pre-registration, no further revision was made after seeing these scores.

## 8. Conclusion and recommendation

- The label defect is real. Its correction makes goal expectations less biased and point predictions marginally
  more accurate.
- It **does not** improve legal-squad results: 245 vs 262. That holds on both blocks taken together and in every
  leave-one-round-out total.
- The evidence is six post-hoc rounds and does not support replacing Event v3.
- Recommendation: **keep Event v3 registered and unchanged**, and do not promote `event_v4_research`.
- The labelling defect should be recorded as a known issue of the event history. Any future fix should be
  evaluated together with defect 3 (thin per-position priors), because, as MD6 shows, fixing labels alone feeds
  noisier position priors.
- Among the models evaluated on MD1–MD6, the strongest remain the labels-corrected GB variants (TS+L+F 287,
  TS+L 285, GB+L 282) from `docs/final-historical-feature-evaluation.md`.

## 9. Tests and integrity

- `backend/tests/test_event_v4_research.py` (deterministic, synthetic) covers:
  - exact inversion and its exclusions;
  - fill-only-unknown semantics;
  - identity with Event v3 when no label is censored;
  - scorer restoration and determinism;
  - the metric formulas, including the squared-error decomposition summing exactly;
  - robustness;
  - isolation: not registered, `event_v3` config unchanged, not imported by the application.
- The research allow-lists in `test_ensemble_experiment.py` and `test_feature_audit.py` now include the new module.
- No MongoDB writes, no Sport5 sync, no changes to the optimizer, the registered models, the production pipeline,
  historical predictions or freezes.
