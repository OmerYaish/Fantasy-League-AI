# Event-Based Prediction v3.0

## Status and scope

`event_v3`, version **3.0+9346222839**, is an unvalidated release candidate, not a
replacement for Weighted Average or Recent Form. It predicts the next matchday,
not the remainder of the season. It uses Champions League data only.

The checkout was clean at `52e00fcb2c8cfe2944e4e157df55636c239d4f12`.
MongoDB was initially unavailable. After `backend\.env` was saved, environment
loading and a read-only MongoDB ping succeeded. Settings now resolve that file
relative to the backend source directory, regardless of the launch directory;
process environment overrides and explicit `_env_file` overrides still work.
The environment file is ignored by Git and its values were not printed.

The real-data walk-forward comparison completed on 2026-11-17 over **50 matchdays**.
However, **strict event_v3 prediction coverage is zero** because the completed
dataset has no pre-cutoff position snapshots. Its leakage-safe accuracy therefore
cannot be measured. A separately versioned, explicitly retrospective evaluation
is described below; it does not change or validate strict v3.0.

Event-Based phase validation: all **356 backend tests passed**, including **37 new event-model
tests**, one environment-loading regression test, and **14 position-evaluation
tests**. The subsequent Gradient Boosting phase brings the full suite to
**383 passing tests**; see the [Gradient Boosting report](gradient-boosting-prediction.md).
Python compilation and `git diff --check` also passed. The baseline run before
the new tests passed all 304 tests. Existing dependency deprecation and Pydantic
serialization warnings remain. Event-Based required no dependency additions;
the later Gradient Boosting dependencies are documented separately.

## Architecture and data

- `backend\app\prediction\event_based.py`: fitted team rates, player event rates,
  minutes distributions, allocations, scoring expectations, and explanations.
- `backend\app\prediction\event_history.py`: read-only in-memory normalization of
  existing fixtures, reconstructed appearances, and raw result events.
- `backend\app\prediction\interface.py`: optional completed-fixture and appearance
  tuples on `TrainingData`; existing models ignore them.
- `backend\app\prediction\backtest.py`: reads supplementary event history, includes
  it in input fingerprints, filters it by completed training matchdays, and adds
  event diagnostics after predictions have been made.
- `backend\app\prediction\registry.py`: factories and `EVENT_COMPARISON`.
- `backend\tests\test_event_based.py`: math, model, loader, and walk-forward tests.
- `backend\app\core\config.py` and `backend\tests\test_config.py`: launch-directory
  independent dotenv loading and its regression test.
- `backend\app\prediction\position_evaluation.py`, `backend\app\cli.py`, and
  `backend\tests\test_position_evaluation.py`: explicit retrospective position
  policy, separately versioned models, read-only comparison command, and tests.

The persisted `pd_v1` dataset is not rebuilt, synchronized, or overwritten.
Supplementary results are supplied to models only when their entire matchday has
completed, including the framework's three-hour result delay. The event model
also rejects unfinished, future, or out-of-split fixture history. Predictions
must use the cutoff on which the model was fitted.

Historical positions remain exactly as recorded. Neither current prices nor
`position_code_assumed` are used. Position-independent raw football events can
be learned even when historical fantasy points or positions are unknown.
Position-independent events recovered from points reuse the existing dataset
helper. Nonzero goal points are not inverted with an unproven recorded position;
only zero-goal components are position independent. Raw goal counts require a
stream whose total matches the fixture score; otherwise goals/own goals remain
unknown. Missing raw streams fall back to known position-independent component
counts, not fictitious zero-event appearances.

## Exact formulas

All fitted quantities below use earlier completed Champions League matchdays
only. Hyperparameters are fixed heuristics, not tuned on the evaluated rounds.

### Team goals

Let `h` and `a` be historical mean home and away fixture goals, respectively,
each floored at 0.05 for an all-zero training sample; `L = (h+a)/2`.
For each club, over all available earlier seasons:

```text
A_i = (sum(goals_for_i)     + 5*L) / (matches_i + 5) / L
D_i = (sum(goals_against_i) + 5*L) / (matches_i + 5) / L

delta = clip(beta * (strength_i-strength_j)/(strength_i+strength_j+10), -0.25, 0.25)
lambda_i = clip(venue_mean_i * A_i * D_j * (1+delta), 0.05, 6)
lambda_j = clip(venue_mean_j * A_j * D_i * (1-delta), 0.05, 6)
```

`venue_mean` is `h` at home, `a` away, or `L` at a possibly neutral venue or
when home/away is unknown. Unseen clubs have `A=D=1`. Curated Sport5 same-club
aliases are combined. UEFA delta is zero unless both teams have known ranked
strengths; the existing shared matchup-factor helper implements the formula.
The release candidate uses `beta=0`; the UEFA ablations use `beta=0.1`.
The 0.05/6 intensity bounds are explicit regularization, not Sport5 scoring rules.

### Appearance and minutes

`P` is the unchanged shared `AppearanceEstimator` probability of appearing at
least once in the matchday, including its pre-cutoff availability handling.
For `n` fixtures, assume equal independent fixture appearance marginals:

```text
q = 1 - (1-P)^(1/n)                # P(any appearance) = P
mu = sum_m d(m)*m                  # per-fixture minutes conditional on appearing
E[matchday minutes] = n*q*mu
E[matchday minutes | any appearance] = n*q*mu/P
```

For one fixture, `q=P`. Availability is not applied a second time.
The independence assumption is explicit; multi-fixture rotation correlations
cannot be learned reliably from this first version.

**Simple minutes:** a point mass at the rounded mean
`(sum(player minutes)+3*population mean)/(player appearances+3)`.

**Historical minutes:** for player appearances newest first, `w_i=2^(-i/4)`,
`W=sum(w_i)`. Let `pi0` be the population fraction of appearances that were
starts, and let `H_start`, `H_sub` be empirical minutes distributions for starts
and substitute appearances:

```text
pi = (sum_i w_i*started_i + 3*pi0)/(W+3)
d(m) = (sum_i w_i*I(minutes_i=m)
        + 3*(pi*H_start(m)+(1-pi)*H_sub(m))) / (W+3)
```

Population distributions use positions corroborated by a pre-cutoff pool snapshot
for that historical player-round; otherwise they use all observed appearances,
explicitly labelled. Recorded appearance positions are not overwritten. An empty role cohort
falls back to the full population. Never-appeared players use these observed
priors. Zero-minute appearances remain appearances and earn the scoring
engine's appearance point. Missing/out-of-range minutes and uncertain/rejected
appearances are excluded and counted. Recorded minutes up to 120 are supported.

### Player goals and assists

For event `e`, compute population rate `r0_e` using only appearances with a known
count and their associated minutes. Position-specific populations fall back to
all positions when no position cohort exists. For each player:

```text
r_i,e = (sum(known player events_e) + 450*r0_e) /
        (sum(minutes with known player events_e) + 450)
b_i,e = mu_i * r_i,e
Z_e = max(L, sum_candidates(q_i*b_i,e), max_candidates(b_i,e))
```

The final term prevents even an extreme historical scorer with tiny appearance
probability from absorbing the entire team's projection. No-appearance
probabilities are not squared. The denominator is shared across the supplied
candidate squad for each fixture; absent roster mass remains unallocated.
Call `predict` on the entire eligible matchday population, not player by player.

From historical raw streams whose total goal count matches the fixture score,
learn `gamma = non-own goals / all goals` and
`rho = assisted goals / all goals`. If that evidence is absent, `gamma=1` is an
explicit fallback and assists are omitted because `rho` is unknown.

Conditional on appearing and playing `m` minutes:

```text
g_i(m) = m * r_i,goals   * lambda_team * gamma / Z_goals
a_i(m) = m * r_i,assists * lambda_team * rho   / Z_assists
E[player goals]   = q_i * sum_m d_i(m)*g_i(m)
E[player assists] = q_i * sum_m d_i(m)*a_i(m)
```

Goals follow a conditional Poisson distribution. Assist scoring is linear.
Allocated expected goals sum to at most `lambda_team*gamma`, assists to at most
`lambda_team*rho`. Each player's expectation is also at most its fixture
appearance probability times that team total.

### Actual Sport5 scoring expectations

Define `F(x)=x+exp(-x)-1`, evaluated stably with `expm1`.
For `N~Poisson(x)`, `P(N=0)=exp(-x)` and
`E[max(N-1,0)]=F(x)`.

For each minute outcome, integrate the following conditional points over `d(m)`
and multiply by `q` **once**:

```text
Minutes:          1 + I(m >= 60)
Goals:            goal_value(position)*g_i(m) + F(g_i(m))
Assists:          3*a_i(m)
Clean sheet:      4*I(position in {GK,DEF})*I(m>=60)*exp(-c(m))
Goals conceded:  -I(position in {GK,DEF})*F(c(m))
c(m) = lambda_opponent*m/90
```

The engine counts goals conceded while on pitch, not the final team score.
Consequently, a defender substituted after 60 minutes can receive a clean-sheet
award even if the team concedes later. Team clean-sheet probability is separately
`exp(-lambda_opponent)`. Conceded penalties apply below 60 minutes too.

Other supported events use the same smoothed per-minute rates and the existing
`app.scoring.rules` values: yellow -1, red -3, own goal -3, missed penalty -2,
penalty caused -3, penalty won +2, saved penalty +4 (GK only). An unknown rate
omits that component and is disclosed; it is not trained as a zero count.
The cards ablation removes only yellow/red scoring, not penalty or own-goal
components. Multi-card event encoding remains unverified, as in the scoring
engine; no alternative disciplinary scoring rule is invented.

Sum all fixture expectations, then floor the matchday total at zero to match
the existing prediction-output convention. Negative components are retained,
and `nonnegative_floor_adjustment` reconciles the component sum to the output.
This floor is a prediction convention, not a Sport5 rule.

## Explanations, diagnostics, and quality

After `predict(rows)`, `model.explanations` is keyed by `(season, round, player)`.
It includes abstention reasons or component points, conditional/unconditional
minutes, fixture marginals, minutes distributions, goal/assist/conceded expectations,
on-pitch and team clean-sheet probabilities, unallocated attacking mass,
omitted components, population basis, and source/quality labels.
`predict_events()` exposes successful explanations to the backtest reporter.

Missing or retrospectively sourced prediction positions cause abstention, never
assumed-position scoring. A pool snapshot timestamp strictly before the prediction
cutoff is required, including for direct model use outside the backtest runner.
Transfers retain the player's event history but use the destination club's
fixture strength; pre-cutoff team-source/conflict labels remain visible.
No training fixtures, minutes population, shared appearance prior, or recoverable
goal population causes abstention. Cold-start rounds therefore lower coverage.
Unavailable own-goal fractions, assist fractions, and event labels are disclosed
in fit summaries and explanations.

The existing framework reports verified and rules-unverified targets separately,
coverage, MAE, RMSE, Spearman, top-11 precision/capture, valid position slices,
history segments, and common-population comparisons. Event diagnostics add
unconditional minutes, goals and assists MAE/means, on-pitch 60-minute clean-sheet
Brier scores, deduplicated team-goal MAE, and team clean-sheet calibration.
The player clean-sheet diagnostic matches the dataset's position-independent
`clean_sheet_60` label; fantasy clean-sheet points remain restricted to GK/DEF.

Further limitations:

- Historical current-season pool positions can be retrospective. They are not
  used to score event predictions or classify historical event/minutes priors.
  The model abstains unless the prediction position has a pre-cutoff snapshot.
  This may severely limit or eliminate historical prediction coverage even when
  the points-only baselines can still predict; it must not be hidden by comparing
  different populations.
- UEFA final preseason rankings can be retrospectively captured. Existing
  `uefa_point_in_time` labels are retained; missing coefficients are neutral.
- Team rates pool earlier seasons equally and do not adjust for opponent
  selection, tactical changes, score state, or extra-time frequency.
- The on-pitch process assumes homogeneous scoring per 90 minutes and independent
  Poisson goals. Recorded extra-time minutes are retained, but future extra time
  is not separately predicted. Goal/assist involvement and minutes correlations
  beyond the minutes mixture are approximations.
- Historical rules may differ; reconstructed event counts recovered from points
  inherit that uncertainty. Raw events are preferable. Unverified reconstruction
  labels remain visible, while uncertain appearances are excluded from minutes
  and event-rate fitting.
- A partial candidate roster intentionally leaves goals unallocated. Debutants
  absent from the feature universe cannot be predicted. Unknown historical
  positions reduce position-specific prior quality and evaluation coverage.

## Controlled comparison and recommendation

The registered fixed grid changes only UEFA and minutes settings:

| Model | Minutes | UEFA beta | Other change |
|---|---|---:|---|
| `event_v3` | Historical distribution | 0 | Release candidate |
| `event_v3_uefa` | Historical distribution | 0.1 | None |
| `event_v3_simple` | Simple point estimate | 0 | None |
| `event_v3_simple_uefa` | Simple point estimate | 0.1 | None |
| `event_v3_no_discipline` | Historical distribution | 0 | No yellow/red components |

`EVENT_COMPARISON` includes all five, both framework dummy predictors,
`wa_uefa_v1_1` and `rf_uefa_v2_0`. From `backend`, run read-only:

```powershell
python -m app.cli backtest --models "dummy_constant_mean,dummy_player_mean,wa_uefa_v1_1,rf_uefa_v2_0,event_v3,event_v3_uefa,event_v3_simple,event_v3_simple_uefa,event_v3_no_discipline"
```

Do not pass `--write`. Existing MongoDB collections must already be populated.
No sync command is needed or authorized by this implementation.

### Real-data comparison, 2026-11-17

The three-model run used existing MongoDB records without creating indexes,
synchronizing data, or storing a report in MongoDB. Loaded inputs: 29,594 features,
27,570 targets, 647 fixtures, and 17,581 normalized non-rejected appearances.
The runner evaluated 50 matchdays, from season 2 round 2 through season 12 round 4;
season 2 round 1 had no feature rows, and season 12 rounds 5-8 had no targets yet.
Completed rounds only were used for training and accuracy evaluation.

**Verified targets: four season-12 matchdays, 2,872 eligible player-matchdays.**
Spearman and top-11 metrics below are matchday means, as in the existing framework.

| Model | Predicted | Coverage | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 2,872 | 100% | 1.452183 | 2.508022 | 0.383017 | 0.090909 | 0.247775 |
| `rf_uefa_v2_0` | 2,872 | 100% | 1.450092 | 2.513703 | 0.382800 | 0.090909 | 0.278254 |
| `event_v3` | 0 | 0% | N/A | N/A | N/A | N/A | N/A |

These reproduce the previously supplied baseline results. They are baseline
accuracy on their own predicted populations, **not an Event-Based head-to-head
comparison**: the three-model common predicted population is empty.

**Historical rules-unverified targets, kept separate:**

| Model | Predicted / eligible | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 14,515 / 14,758 | 0.661085 | 0.952781 | 0.457138 | 0.353535 | 0.393608 |
| `rf_uefa_v2_0` | 14,515 / 14,758 | 0.659948 | 0.950443 | 0.461045 | 0.349495 | 0.387104 |
| `event_v3` | 0 / 14,758 | N/A | N/A | N/A | N/A | N/A |

Historical target selection under-represents defenders, goalkeepers, and scorers;
these smaller errors must not be interpreted as verified predictive performance.

**Coverage diagnosis:** among 25,301 feature rows with targets, position source
was `unknown` for 23,357 and retrospective `current_season_pool` for 1,944.
There were **zero** `pool_snapshot_before_cutoff` position rows. Using current
positions to fill this gap would violate the model's leakage policy. Neither
the database nor prediction eligibility was changed to manufacture coverage.
All registered event variants share this position gate; additional UEFA/minutes
accuracy comparisons are not measurable on this dataset and were not claimed.

The shared appearance model remains measurable despite point abstentions:
verified appearance Brier score **0.164293**, predicted appearance rate
**0.613327**, observed rate **0.619081**, on 2,872 rows, identical for all three
models. The last event fit used 557 earlier completed fixtures and 16,710
non-uncertain appearance rows; learned home/away goal means were 1.931777/1.421903.
No player event-points, minutes, goals/assists, or clean-sheet accuracy is reported
for Event-Based because no point predictions passed its position gate.

The structured report is saved outside the repository in the current Copilot
session's `files\event-backtest-2026-11-17.json`.
Report fingerprint:
`fadfdcd70201a78deef3ec34cbc14c7e471df370989003738f64b0c16f59e591`.

Recommendation: **retain Weighted Average as the reference baseline**.
Environment loading and database connectivity are verified, and the historical
run completed, but missing point-in-time positions prevent a valid Event-Based
accuracy comparison. Whether events, UEFA, or detailed minutes add predictive
value remains unproven. Pre-cutoff position snapshots are required for a usable
evaluation under this first version's policy; retrospective labels must not be
silently promoted to point-in-time features.

## Position provenance investigation and explicit exploration

The following investigation was completed and reported before the exploratory
code was changed. All database operations were reads.

| Stored source | Actual evidence | Valid before a completed prediction cutoff? |
|---|---|---|
| `players` | 1,630 records, all season 12; current-pool fantasy codes, captured November 4-16 | No independently dated historical classification |
| Past-season `player_match_stats` | 15,348 rows with `position_code=None`; some have `position_code_assumed` from the current pool | No; cross-season assumptions are not recovered positions |
| Season-12 reconstructed appearances | Positions copied from the same-season pool at reconstruction, November 16 | Retrospective, not pre-cutoff evidence |
| `player_snapshots`, round 4 | 1,628 rows first captured November 4 at 15:09; cutoff November 3 at 19:45 | No |
| `player_snapshots`, round 5 | 1,628 rows captured November 16; cutoff November 24 | Pre-cutoff for this upcoming round, but no completed targets |
| `fixture_results` | 503 results; composition has `Team1`, `Team2`, `Subs`; sides have integer player-ID lists `Play`/`Bench` | No fantasy-position field to recover |
| Official match scorecards | 13 rows, positions absent, captured November 16; one nonzero goal-points component could suggest a classification | Not verified as available before the historical cutoff; not promoted to position truth |
| Official round / season statistics | Round points have no position components; season records contain only assumed-position metadata where applicable | No independent dated fantasy positions |

No formation location or tactical role was interpreted as a Sport5 fantasy
position. No positions were inferred from reconstructed fantasy points: those
points can already depend on the retrospective pool position, making such an
inference circular. Official scorecard counts/points do not establish when the
position classification was published or which classification was used at the
historical prediction cutoff.

### Opt-in evaluation policy

`ExploratoryEventBased` is versioned **`3.1-exploratory+<config fingerprint>`**.
Its names start with `EXP_event_v3_1_pool`. Strict `event_v3` and its v3.0
implementation file are byte-for-byte unchanged. No scoring formula, shrinkage
parameter, UEFA weight, or minutes hyperparameter was tuned for this evaluation.

The exploratory policy:

- Reads only records marked `in_pool=True` in the season explicitly marked
  current by Sport5. It copies only fantasy position and capture provenance,
  never current team, price, availability, or fantasy predictions.
- Matches positions by both season and player ID. It never uses the current
  season's position for a different season or reads `position_code_assumed`.
- Builds new in-memory feature views; historical features, targets, fixtures,
  and source records are not overwritten. Genuine pre-cutoff snapshot positions
  are preserved rather than replaced with current values.
- Labels added positions `exploratory_current_season_pool` with
  `quality=retrospective_unverified`, original source/code, actual capture time,
  source collection, and season. No fake pre-cutoff timestamp is created.
- Allows those labelled positions for event scoring and same-season historical
  position-cohort priors in this subclass only. Fit summaries separately count
  verified and retrospective classifications; older unknown positions stay unknown.
- Keeps chronological event/result training cutoffs, target quality exclusions,
  duplicate filtering, and the original eligible player universe unchanged.
  Players without a usable pool position still abstain. Full candidate rosters
  remain in the allocation calculation; only the accuracy comparison is
  restricted to the common predicted population.
- Carries an exploratory warning in machine-readable reports, console output,
  model descriptions, fit summaries, and prediction explanations. A target group
  named `verified` verifies scoring rules only, **not** retrospective inputs.

The command has no `--write` flag and cannot store reports or datasets in MongoDB:

```powershell
# Default: strict v3.0 plus its fixed ablations and Algorithms 1/2.
python -m app.cli backtest-positions

# Explicit opt-in: separate strict and exploratory reports, not a mixed comparison.
python -m app.cli backtest-positions --allow-retrospective-positions
```

`--seasons` restricts evaluated seasons only, not the earlier training history.
`--json` optionally saves a local report. This comparison deliberately includes
all five fixed Event-Based configurations: no UEFA / UEFA beta 0.1, historical /
simple minutes, and the yellow/red-card ablation. The reference algorithms are
unchanged. Accuracy is reported on the **same common predicted rows across all
seven models within each policy**, alongside each model's full-population
coverage and explicit abstention reasons.

Current-pool membership itself is retrospective, so the resulting common cohort
can have survivorship/selection bias. Even strong exploratory metrics would not
establish leakage-free generalization, particularly with only four verified
matchdays. The prospective round-5 snapshot is relevant to future validation,
not evidence that earlier positions were known.

### Measured strict and exploratory comparison, 2026-11-17

Both policies completed the same 50-matchday walk-forward schedule. All seven
configurations within each policy used the existing eligibility and chronological
training rules. The two reference algorithms' full-population aggregate reports
were identical between policies, including every quality group and metric.

The current-season pool supplied 1,628 valid positions; no invalid pool positions
needed exclusion. Across all feature rows, the in-memory overlay labelled 5,508
positions retrospective, preserved 1,628 genuine pre-cutoff positions belonging
to the upcoming round, and left 22,458 rows without a same-season pool position.
These counts include future, unscored feature rows; they are not prediction
coverage counts.

**Strict results remain unchanged:** every v3.0 event configuration predicted
0/2,872 verified targets and 0/14,758 historical rules-unverified targets.
The common population is empty, so strict Event-Based accuracy and ablation
improvements remain unmeasurable. Verified abstentions comprise 1,944
`abstain_position_not_point_in_time` and 928 `abstain_unknown_position`.
Historical abstentions comprise 14,515 unknown positions and 243
`abstain_no_completed_training_data`. Reference metrics remain as reported above;
these are not strict head-to-head Event-Based results.

**Exploratory results below use retrospective/unverified position inputs.**
The target scoring rules are verified, but the predictions are **not fully
leakage-free historical performance**. All five exploratory event variants
predicted the same 2,859/2,872 eligible rows (**99.5474% coverage**); each abstained
on 13 unknown positions. Both reference models covered all 2,872 rows, but their
accuracy below is recomputed on the **same 2,859 common rows**, not compared
against their larger own-population metrics. Spearman, precision, and capture
are the framework's means across four matchdays.

| Model / fixed configuration | MAE | RMSE | Spearman | Top-11 precision | Top-11 capture |
|---|---:|---:|---:|---:|---:|
| `wa_uefa_v1_1` | 1.457142 | 2.513525 | 0.380963 | 0.090909 | 0.247775 |
| `rf_uefa_v2_0` | 1.455042 | 2.519219 | 0.380739 | 0.090909 | 0.278254 |
| `EXP_event_v3_1_pool` (historical minutes, no UEFA) | 1.445260 | 2.397884 | 0.457874 | 0.204545 | 0.383362 |
| `EXP_event_v3_1_pool_uefa` (historical minutes, UEFA) | 1.444956 | 2.394683 | 0.461290 | 0.204545 | 0.383362 |
| `EXP_event_v3_1_pool_simple` (simple minutes, no UEFA) | 1.494183 | 2.425770 | 0.402375 | 0.181818 | 0.333265 |
| `EXP_event_v3_1_pool_simple_uefa` (simple minutes, UEFA) | 1.493911 | 2.422789 | 0.407060 | 0.181818 | 0.341945 |
| `EXP_event_v3_1_pool_no_discipline` | 1.460222 | 2.390983 | 0.456971 | 0.227273 | 0.386835 |

The predetermined main exploratory variant is
**`EXP_event_v3_1_pool`, version `3.1-exploratory+9346222839`**.
Compared with Weighted Average on these common rows, MAE is 0.82% lower,
RMSE 4.60% lower, Spearman 0.076912 higher, and capture 0.135588 higher.
Compared with Recent Form, the corresponding differences are 0.67%, 4.82%,
0.077135, and 0.105108. These are exploratory observed differences, not estimates
of leakage-free deployment gains.

Historical minutes outperform simple minutes on all five reported metrics at
both fixed UEFA settings. UEFA's effect is small: with historical minutes,
MAE changes by -0.000304, RMSE by -0.003201, Spearman by +0.003415, and capture
does not change. Removing yellow/red components slightly improves RMSE and
top-11 metrics but worsens MAE and Spearman. This mixed ablation is not a reason
to select a new configuration after looking at these rounds. All defaults and
hyperparameters remain unchanged.

Round-level common-population checks show that the main event variant improves
RMSE and Spearman over both references on all four rounds, but improves MAE on
only three:

| Season-12 round | Common rows | WA MAE | RF MAE | Event MAE | WA RMSE | RF RMSE | Event RMSE |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 429 | 1.386731 | 1.386731 | 1.420185 | 2.506458 | 2.506458 | 2.244025 |
| 2 | 752 | 1.610499 | 1.610499 | 1.582854 | 2.670460 | 2.670460 | 2.555079 |
| 3 | 823 | 1.389562 | 1.388257 | 1.382515 | 2.449040 | 2.457879 | 2.344507 |
| 4 | 855 | 1.422639 | 1.416872 | 1.397221 | 2.434768 | 2.445848 | 2.380562 |

**Historical rules-unverified targets remain separate.** Current-season pool
positions are never copied into past seasons, so exploratory event coverage
there is still 0/14,758, with the same abstention breakdown as strict mode.
WA and RF retain 14,515/14,758 coverage (98.3534%) and the historical own-population
metrics above. There is no common historical Event-Based comparison; historical
metrics are not pooled with the four verified-scoring rounds.

### Exploratory component diagnostics and confidence

For the main exploratory variant, player diagnostics cover 2,859 common rows.
The values below combine per-matchday diagnostics by their observation counts,
not by equally averaging matchday means:

| Diagnostic | Measured result |
|---|---|
| Unconditional minutes | MAE 26.2794; predicted mean 40.1435, observed 40.4757 |
| Player goals | MAE 0.101790; predicted mean 0.034432, observed 0.083945 |
| Player assists | MAE 0.090916; predicted mean 0.039851, observed 0.058762 |
| On-pitch 60-minute clean-sheet event | Brier 0.082048; predicted mean 0.097869, observed 0.097587 |
| Team goals, 126 deduplicated team-fixture observations | MAE 1.122118 |
| Team clean sheet, same 126 observations | Brier 0.151393; predicted mean 0.207175, observed 0.198413 |

The unchanged shared appearance diagnostic on all 2,872 verified targets remains
Brier 0.164293, mean predicted 0.613327 versus observed 0.619081. The player
clean-sheet event above is position independent; actual fantasy awards still
apply Sport5 position and minutes eligibility.

Goal and assist means are materially underpredicted despite the ranking
improvement. Conservative allocation can intentionally leave attacking mass
unassigned, and historical event/position evidence is incomplete. These
diagnostics identify calibration concerns, not a basis for retuning on the
evaluated matchdays.

**Assessment:** Event-Based shows promising incremental ranking and RMSE value
on the explicitly retrospective cohort, with only a small MAE improvement.
Confidence in generalizing that advantage is **low**: there are only four
verified-scoring matchdays, repeated players/fixtures are not independent trials,
position classifications and pool membership are retrospective, older positions
remain unknown, and component calibration is imperfect. Strict historical
predictive value remains unproven. Retain Weighted Average as the reference;
keep the exploratory model out of production/default selection and validate the
fixed configurations prospectively using genuine pre-cutoff snapshots.
No Gradient Boosting work is included.

The full comparison, per-matchday diagnostics, history segments, quality groups,
versions, and abstention counts are stored outside the repository in the session
artifact `files\position-policy-comparison-2026-11-17.json`.
Comparison fingerprint:
`f04d717a421a3fb73a6c0e2bca84085a330fb236d1d9daf7bda7d14250b817a2`.
Pool fingerprint:
`dcdb6690e14ea726fde0c799846e3d9e4c3ceb4d7203e31b96c8184ab2681242`.
This follow-up added `position_evaluation.py` and its tests and extended the CLI,
backtest reporting, and this document. Strict v3.0, Algorithms 1/2, and frontend
code were not changed. No MongoDB records, source datasets, indexes, or historical
feature rows were written. Model development/evaluation did not commit or push;
repository publication is a separate end-of-session action.
