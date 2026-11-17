# Algorithm 4: Gradient Boosting

## Implementation and fixed experiments

The main model is **`gb_v4`, version `4.0+4cd8979b56`**, with feature schema
**`gb_pd_v1_safe_v1`**. It predicts one player's total points for the next
matchday, not per appearance, per fixture, or for the remainder of the season.
Multiple fixtures are represented in the features; predictions are not multiplied
by fixture count afterward. It is an experimental candidate, not a new default.

The backend previously had no numerical/boosting implementation installed.
`requirements.txt` now declares scikit-learn and its lightweight thread-control
dependency. NumPy, SciPy, and other required numerical packages are transitive
dependencies, not a second ML framework. No XGBoost, LightGBM, pandas, or deep
learning framework is added.

The estimator is `HistGradientBoostingRegressor`, squared-error loss, with these
parameters fixed before examining evaluation metrics:

| Parameter | Value |
|---|---:|
| Iterations | 80 |
| Learning rate | 0.05 |
| Maximum leaves / depth | 15 / 3 |
| Minimum samples per leaf | 20 |
| L2 regularization | 10 |
| Maximum histogram bins | 63 |
| Minimum usable training examples | 20 |
| Random seed | 0 |
| Early stopping / random validation split | Disabled |
| Numerical threads during fitting/prediction | 1 |

Each split constructs a new estimator and fits all earlier completed training
matchdays. There is no warm-start across future cutoffs, random train/test split,
hyperparameter search, or selection using the four verified 2026/27 matchdays.
Config fingerprints include the feature-schema version and shared appearance
configuration. Exact installed numerical-library versions are in every fit summary.

| Model | Version | UEFA inputs | Appearance inputs | Regression target |
|---|---|---|---|---|
| `gb_v4` | `4.0+4cd8979b56` | Pre-cutoff only | Included | Unconditional matchday points |
| `gb_v4_no_uefa` | `4.0+54de12ec40` | Removed | Included | Unconditional matchday points |
| `gb_v4_no_appearance` | `4.0+4485611f16` | Pre-cutoff only | Removed | Unconditional matchday points |
| `gb_v4_two_stage` | `4.0+3b6044c7e6` | Pre-cutoff only | Included | Points conditional on observed appearance |

For the first three configurations:

```text
prediction = max(0, fitted_boosting_regression(pre_cutoff_features))
```

Nonappearances with reliable zero-point targets are part of direct regression
training. No appearance probability is applied to those predictions.

For the two-stage experiment:

```text
p = shared AppearanceEstimator(pre_cutoff_features)
conditional = boosting_regression_trained_on_appeared_players(pre_cutoff_features)
prediction = max(0, p * conditional)
```

The conditional response is already the whole matchday's points. Appearance
probability is multiplied exactly once. The existing shared estimator is not
modified. Its availability inputs are additionally required to have an actual
pre-cutoff snapshot timestamp. A database audit found two records with a false
appearance label and nonzero known points; these contradictory labels are
excluded from this experiment's appearance fitting, counted in fit summaries,
and never silently relabelled as having appeared.

The zero floor follows the other models' prediction convention, not a Sport5
scoring rule; negative observed targets remain valid training responses.

## Feature policy and missing data

Only an explicit numeric allowlist is used. Player/team IDs, target fields,
prices, provisional points, assumed positions, current-pool attributes,
capture/build timestamps, and arbitrary extra columns are not model inputs.
IDs are used only to join historical examples and as-of event evidence.

The feature groups are:

- Current and previous-season known points per appearance and recent three-game
  points form; known-points coverage/counts and totals when appearance inputs
  are enabled.
- Current/previous appearance counts, starts, minutes, current appearance/start
  rates, minutes per appearance, recent team-match minutes/starts, and
  position-independent 60-minute clean-sheet counts.
- Current/previous goal and assist known totals, per-90 rates, and evidence
  coverage, with position-independent event recovery described below.
- Team/opponent Champions League goals for/against, team clean-sheet rate,
  fixture count, home/neutral fractions, round index, knockout/final indicators.
- Fantasy-position one-hot features only with a real pool snapshot captured
  strictly before the feature row's own cutoff.
- Availability flags only under the same timestamp/source requirement.
- Team and opponent preseason UEFA strength, official coefficient,
  missing-ranking indicator, and association-floor indicator only where
  `*_uefa_point_in_time=True`.

The no-appearance ablation removes direct counts, starts, minutes, appearance
rates, known-point counts/totals/coverage, clean-sheet counts, and availability
flags. It retains points averages and football-event evidence: these can still
correlate with playing time. This is a direct-feature ablation, not a claim that
all statistical proxies for appearance have been eliminated.

Missing numeric values stay `NaN`, accompanied by explicit missingness columns.
They are not filled from another season, future row, current position/price, or
global full-dataset median. A genuinely observed zero differs from missing data;
in particular an unranked UEFA zero has a separate ranking indicator.
Opponent UEFA features require usable evidence for every fixture rather than
silently averaging just the known opponents.

Only training-fold columns with at least two distinct finite values enter tree
fitting. Constant-value presence information survives through the explicit
missingness indicator. This also avoids the installed scikit-learn version's
constant/all-missing histogram-binning edge case. The selected columns are
frozen for prediction and recorded in fit summaries; unseen future values do
not reactivate an unlearned feature. If every feature is uninformative but enough
targets exist, the model explicitly records
`fit_kind=intercept_only_no_variable_features` and fits the training mean with
`DummyRegressor`. This is the no-split intercept, not an unexplained substitute
model or fabricated prediction. Too few targets cause a labelled abstention.

Sparse-history and unseen-player predictions use the same fitted feature model;
there is no player-ID category that can fail on a new player.

### Safe event features without rewriting pd_v1

Some pd_v1 goal aggregates can derive from position-dependent scoring components,
and pd_v1 does not retain per-aggregate raw-event provenance. Boosting therefore
does not blindly read its `goals`, `goals_per_90`, or assumed-position equivalents.
The feature encoder uses the framework's existing normalized event history to
build in-memory prefixes by player and season:

1. Use only finished fixtures of the outer split's completed training matchdays.
2. At every historical feature row, query prefixes at that row's **own cutoff**,
   after the framework's three-hour result delay, not at the later training cutoff.
3. Use goals from validated raw goal streams or position-independent zero-goal
   components, never inversion with a retrospective fantasy position.
4. Use position-independent assist evidence; incomplete/unvalidated goal streams
   are not treated as complete assist evidence.
5. Unknown counts stay missing, with known-event coverage exposed. Partial known
   sums are not described as complete totals; per-90 denominators include only
   minutes with a known event count. No-history known zero differs from unknown
   events in an existing history.

The dataset, source appearances, recorded positions, and collections are
unchanged. Training-point features still inherit pd_v1's known/provisional
distinction and scoring-quality limitations; no provisional average is included.

## Chronology, target quality, and evaluation

The existing walk-forward engine is reused unchanged. Earlier results are
training data only after the whole matchday's last kickoff plus three hours.
The new model independently rejects incomplete/out-of-split matchdays, duplicate
training rows, mismatched cutoffs, future source kickoffs, and inconsistent
dataset versions. Regression labels join features by the same
`(season, round, player)` key; pd_v1 already supplies pre-matchday features and
that matchday's response, so no additional target shifting is applied.

Only target groups `verified` and `historical_rules_unverified` train regression.
Provisional, unavailable, incomplete-lineup nonappearance, and missing targets
are excluded. The latter two quality groups are reported separately in accuracy,
but usable earlier historical-rules-unverified labels are allowed to train the
fixed models. Their count and exclusions are disclosed per fit; "verified"
evaluation does not imply all training labels came from verified seasons.

The new comparison command has **no write option**:

```powershell
# From backend; six-model common cohort, plus a separate strict event report.
python -m app.cli backtest-gradient

# Explicitly add a separate retrospective event/boosting common-cohort report.
python -m app.cli backtest-gradient --allow-retrospective-positions
```

`--seasons` restricts evaluated seasons while preserving all earlier training
history; `--top-k` and local `--json` output are supported. The primary comparison
contains Algorithms 1/2 and all four boosting configurations. Strict `event_v3`
is evaluated separately, because adding its zero-coverage output to the primary
intersection would erase every otherwise valid comparison. The optional
exploratory report contains the same six models plus `EXP_event_v3_1_pool`.
Boosting continues to reject retrospective position inputs even in that report.

All comparisons retain the existing eligible population, quality groups,
duplicate filtering, own/common prediction coverage, per-matchday metrics,
history segments, and position slices. Position accuracy is valid only for
pre-cutoff snapshots; retrospective position slices are not promoted to verified.

### Observed data-quality limitations

The read-only provenance audit confirms that completed evaluated rows have no
verified pre-cutoff positions, availability snapshots, or UEFA snapshots.
True pre-cutoff snapshots belong to upcoming, unscored rounds. Consequently
boosting can operate without positions, but the strict UEFA experiment cannot
learn the effect of valid UEFA values from these completed historical rows.
Removing UEFA should be observationally redundant here, not evidence that UEFA
has no general predictive value.

The original WA/RF implementations are unchanged and retain their existing use
of retrospectively captured final preseason UEFA rankings; this known framework
limitation remains in reports. Boosting's stricter UEFA gate is not silently
weakened to match those inputs. Current-pool selection and reconstructed
historical positions are additional limitations of exploratory Event-Based.
The four verified-scoring rounds are too few for a strong generalization claim.

Past-season scoring rules remain unverified. Their usable target population
under-represents defenders, goalkeepers, and scorers, while missing point histories
can also be selective. Training on those observed responses can transfer bias
into the current season. Existing pd_v1 minutes/history reconstruction and raw
event completeness remain imperfect. None of these limitations are repaired
by treating unobserved values as zero or by tuning against the four test rounds.

## Validation and files

All **383 backend tests pass**: the existing 356 plus 27 new boosting tests.
Coverage includes supervised learning, chronological split membership, future
target/source rejection, earlier-cutoff event prefixes, result delay, missing
features, retrospective-feature masking, UEFA zero/missing distinction, unseen
players, direct-feature ablations, cold-start and intercept-only behavior,
two-stage multiplication and contradictory labels, finite/nonnegative outputs,
training-order reproducibility, and a trusted in-memory pickle round trip.
Python compilation and whitespace checks pass. Existing FastAPI/Pydantic
warnings are unrelated and unchanged. `pip check` reports no broken requirements.

Serialization is tested for trusted local objects in the same numerical-library
environment. No model-loading endpoint or arbitrary/untrusted pickle support
is introduced; no trained model is written to MongoDB.

Files added: `gradient_features.py`, `gradient_boosting.py`,
`gradient_evaluation.py` under `backend\app\prediction`, and
`backend\tests\test_gradient_boosting.py`.
Files extended: `backend\requirements.txt`, prediction `registry.py`, and
`backend\app\cli.py`, plus this document. Default model selections are unchanged.
Algorithms 1/2/3 and frontend code are unchanged. No external synchronization,
database writes/index creation, commits, or pushes were part of the model
implementation/evaluation task; repository publication is handled separately.

## Real-data walk-forward results, 2026-11-17

The read-only MongoDB comparison completed successfully for all three reports:
primary, strict Event-Based, and explicitly opted-in retrospective Event-Based.
Each evaluated **50 matchdays**, season 2 round 2 through season 12 round 4.
Season 2 round 1 has no feature rows; season 12 rounds 5-8 have no targets yet.
Feature availability for those future rounds was never used to fill old rows.

The unchanged WA/RF own-population aggregates exactly reproduce the earlier
comparison. Their aggregates and all four boosting aggregates are also identical
between primary and exploratory policies. Only the common-cohort selection
changes in the latter report; retrospective positions do not affect boosting.

### Verified-scoring primary cohort

All six primary configurations predicted the **same 2,872/2,872 eligible rows
(100% coverage)** across four 2026/27 matchdays, with no abstentions.
Thus own-population and common-population metrics coincide here.
MAE/RMSE pool player-matchday errors; Spearman, top-11 precision, and capture
are the existing framework's unweighted matchday means.

| Model | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 1.452183 | 2.508022 | 0.383017 | 0.090909 | 0.247775 |
| `rf_uefa_v2_0` | 1.450092 | 2.513703 | 0.382800 | 0.090909 | 0.278254 |
| `gb_v4` | 1.435984 | 2.567365 | 0.402357 | 0.204545 | 0.367682 |
| `gb_v4_no_uefa` | 1.435984 | 2.567365 | 0.402357 | 0.204545 | 0.367682 |
| `gb_v4_no_appearance` | 1.470326 | 2.604594 | 0.360629 | 0.159091 | 0.335665 |
| `gb_v4_two_stage` | 1.442996 | 2.509803 | 0.389315 | 0.159091 | 0.376205 |

Relative to WA, the predetermined main model has **1.12% lower MAE but 2.37%
higher RMSE**, Spearman +0.019340, and capture +0.119907. Relative to RF, MAE is
0.97% lower but RMSE 2.13% higher, with Spearman +0.019557 and capture +0.089428.
This is a mixed tradeoff, not dominance over the references.

The fixed ablations show:

- **UEFA:** metrics are exactly identical, including historical groups.
  Valid UEFA columns are inactive because every completed historical row lacks
  pre-cutoff UEFA evidence. This experiment cannot measure the predictive value
  of genuinely available UEFA inputs; it is not a general finding of no value.
- **Appearance inputs:** removing the direct feature group worsens all five
  verified metrics relative to main boosting. Goals/form/evidence can remain
  usage proxies, so this is not causal isolation of appearance information.
- **Two stage:** improves RMSE and capture relative to direct boosting, but
  worsens MAE, Spearman, and top-11 precision. Its RMSE is 0.07% higher than WA's
  and 0.16% lower than RF's: essentially reference-level on this small sample.
  No post-evaluation promotion or retuning of this ablation was performed.

### Per-matchday primary results

| Season-12 round | Rows | WA MAE | RF MAE | GB MAE | Two-stage MAE | WA RMSE | GB RMSE | Two-stage RMSE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 432 | 1.382059 | 1.382059 | 1.402955 | 1.372091 | 2.498498 | 2.608268 | 2.486214 |
| 2 | 755 | 1.605095 | 1.605095 | 1.590510 | 1.607451 | 2.665197 | 2.730415 | 2.677172 |
| 3 | 826 | 1.385551 | 1.384250 | 1.365290 | 1.370562 | 2.444650 | 2.484455 | 2.428835 |
| 4 | 859 | 1.417124 | 1.411383 | 1.384755 | 1.403762 | 2.429258 | 2.475568 | 2.445373 |

Main boosting improves MAE on three rounds but worsens RMSE on all four
relative to both references. Its Spearman improves on three rounds, not round 2.
Its capture beats both references on the first three rounds but falls below
both on round 4 (GB 0.282759, WA 0.337931, RF 0.379310). The aggregate top-11
gain therefore does not imply consistently better squad selection.

### History availability and valid positions

These are the same verified rows for each model; all three observed history
segments have full coverage:

| History segment | Rows | WA MAE / RMSE | RF MAE / RMSE | GB MAE / RMSE | Two-stage MAE / RMSE |
|---|---:|---:|---:|---:|---:|
| Current and previous | 862 | 1.904356 / 3.012969 | 1.902670 / 3.023966 | 1.875719 / 3.055416 | 1.892977 / 2.994059 |
| Current only | 1,083 | 1.575841 / 2.508888 | 1.571637 / 2.513429 | 1.562988 / 2.577988 | 1.570185 / 2.535252 |
| Previous only | 927 | 0.887250 / 1.921657 | 0.887250 / 1.921657 | 0.878705 / 1.993922 | 0.875974 / 1.915911 |

There are no scored no-prior-history rows in this verified cohort. Unseen and
no-history behavior is tested synthetically, not claimed as measured performance.
There are **zero verified-position accuracy rows**: available current-pool
position slices are retrospective, not valid historical position comparisons.
The full report retains those labelled slices without promoting them.

### Historical rules-unverified cohort, never pooled with verified results

All six configurations share **14,515 predicted rows out of 14,758 eligible
(98.3534% coverage)** over the other 46 evaluated matchdays. Boosting abstains
on the first 243 because there are insufficient matched training examples;
the conditional variant reports insufficient conditional targets. WA/RF also
return no prediction for those rows.

| Model | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 0.661085 | 0.952781 | 0.457138 | 0.353535 | 0.393608 |
| `rf_uefa_v2_0` | 0.659948 | 0.950443 | 0.461045 | 0.349495 | 0.387104 |
| `gb_v4` | 0.603671 | 0.912633 | 0.473946 | 0.395960 | 0.435094 |
| `gb_v4_no_uefa` | 0.603671 | 0.912633 | 0.473946 | 0.395960 | 0.435094 |
| `gb_v4_no_appearance` | 0.656138 | 0.949236 | 0.367693 | 0.351515 | 0.397425 |
| `gb_v4_two_stage` | 0.660102 | 0.954564 | 0.471614 | 0.387879 | 0.421353 |

Main boosting also has lower MAE/RMSE in all three historical history segments:

| Segment | Rows | WA MAE / RMSE | RF MAE / RMSE | GB MAE / RMSE |
|---|---:|---:|---:|---:|
| Current and previous | 3,798 | 0.842625 / 1.145557 | 0.839161 / 1.140979 | 0.776216 / 1.102261 |
| Current only | 7,201 | 0.735419 / 0.995958 | 0.734953 / 0.994225 | 0.690098 / 0.967121 |
| Previous only | 3,516 | 0.312744 / 0.546362 | 0.312744 / 0.546362 | 0.240280 / 0.458699 |

These older labels and their selected player mix do not establish current-season
generalization; their smaller errors must not be presented as verified Sport5
forecast accuracy.

### Strict versus exploratory Event-Based comparison

Strict `event_v3` remains unchanged and has **0/2,872 verified predictions**.
Reasons are 1,944 positions not point-in-time and 928 unknown positions.
Historical strict coverage is also zero: 243 rows lack completed training data,
and 14,515 lack positions. Its MAE/RMSE/ranking metrics are unavailable, not zero.
There is no strict Event-Based head-to-head claim.

The optional retrospective report has a **2,859-row common verified-scoring
cohort**, because exploratory events abstain on 13 unknown positions. Its
99.5474% event coverage must not be confused with the 100% primary coverage.
All rows below are the same 2,859 rows:

| Model | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 1.457142 | 2.513525 | 0.380963 | 0.090909 | 0.247775 |
| `rf_uefa_v2_0` | 1.455042 | 2.519219 | 0.380739 | 0.090909 | 0.278254 |
| `gb_v4` | 1.441605 | 2.573144 | 0.400178 | 0.204545 | 0.367682 |
| `gb_v4_two_stage` | 1.447953 | 2.515306 | 0.388023 | 0.159091 | 0.376205 |
| `EXP_event_v3_1_pool` | 1.445260 | 2.397884 | 0.457874 | 0.204545 | 0.383362 |

This report includes both remaining boosting ablations too; full values are in
the JSON artifact. Exploratory Event-Based has stronger RMSE/ranking/capture
than main boosting, while main boosting has slightly lower MAE. However, the
event variant uses retrospectively known fantasy positions and pool membership,
while boosting rejects them. This is **not a leakage-free historical comparison
and cannot establish Event-Based superiority over strict-feature boosting**.
There is no common exploratory Event-Based population in past seasons, because
pool positions are never copied across seasons.

### Training and diagnostic evidence

The last main-boosting fit, before season-12 round 4, used 16,773 matched point
labels: 14,760 historical-rules-unverified and 2,013 verified. It excluded 4,522
provisional, 2,972 unavailable, and 175 incomplete-lineup rows. Training uses
the framework's matching historical rows, not just rows that had been predictable
during an earlier evaluation, so these training counts differ from scored
coverage counts.

The last two-stage fit used 7,289 appearing-player point labels (6,040 historical,
1,249 verified), and 24,266 appearance labels. One contradictory nonappearance
label had become available in that training prefix and was excluded; the global
audit's second contradictory record was not taken from a future matchday.
The two-stage verified appearance diagnostic is Brier **0.164292**, predicted
mean **0.613336**, observed **0.619081**, on 2,872 rows. This is essentially the
existing shared estimator, not a newly optimized appearance classifier.

All numerical fits used scikit-learn 1.9.1, NumPy 2.5.5, SciPy 1.18.1, and
threadpoolctl 3.8.0. No parameters or feature groups were changed after inspecting
these backtest metrics.

## Recommendation

**Keep `gb_v4` as a useful experimental candidate, not a replacement default.**
It improves verified MAE modestly and top-player capture substantially in
aggregate, but worsens RMSE consistently. The two-stage ablation moderates that
RMSE penalty without delivering a clear all-metric win. Direct appearance
features help; the available strict UEFA experiment is uninformative.

Confidence in generalization is **low**: only four verified-scoring rounds,
repeated/correlated players, selected historical training labels, inherited
reconstruction uncertainty, and no valid historical position evaluation.
Retain WA as the reference and compare these fixed configurations on additional
prospective verified rounds before promotion. Stronger historical-rules-unverified
scores and retrospective Event-Based results are supporting diagnostics, not
proof of a new best production model.

The full persistent report is outside the repository in the session artifact
`files\gradient-comparison-2026-11-17.json`.
Input fingerprint:
`3bdbb7b39009f6e447188df22c98fd56f9bbdb8abc457e967326f704c11325c9`.
Comparison fingerprint:
`0ec50deed3963861ec496359419e1968c90a12378d24b2cf2152be344c67c3cf`.
No MongoDB records or source collections were changed, and no commit or push
was performed during model implementation/evaluation.
