# Shared feature quality and data-pipeline audit (season 12, MD1–MD6)

Research branch `research/shared-feature-audit`. This branch changes no production code, model definitions, the squad optimizer, MongoDB, or the freezes.

- Code: `backend/app/prediction/feature_audit.py`. It is research-only and imported by nothing in the application.
- Tests: `backend/tests/test_feature_audit.py`.
- Private machine-readable results (git-ignored) are in `freezes/feature_audit_20261210/`:
  - `feature_audit.json`: inventory, missingness, data quality, chronology and shared errors;
  - `historical_labels_experiment.json`: label-policy experiment, fitted schemas, training-label distributions, permutation importance and squads.

All database access was read-only.

## 1. Summary

| # | Finding | Class |
|---|---|---|
| 1 | **Past-season regression labels are censored on the outcome.** GB v4 and Two-Stage train on past-season labels with **no goals and no clean sheets** (0 % of 6,040 appearing labels), a mean of 1.46 points when appearing, and **2** labels ≥ 10 points. The true past-season distribution has about 20 % goal appearances, 33–39 % clean sheets and 256 appearances worth 10+ points. | **A. Confirmed defect** (selection by outcome) |
| 2 | The same censoring affects the *features* `points_avg_known` and `prev_points_avg_known`. These are WA's anchor and GB base features. On season-12 appearances, `prev_points_avg_known` has Spearman 0.13 with the actual score, against 0.24 for the uncensored provisional average. For forwards it is −0.03 against 0.49 (n = 36, small). | A. Confirmed defect (feature), not yet corrected |
| 3 | GB v4's position, UEFA and availability columns are **all-missing in training and dropped for MD1–MD5**, so `gb_v4` ≡ `gb_v4_no_uefa` there. They become active only at MD6, learned from one round (MD5) of pre-cutoff pool data. | D. Consequence of the strict point-in-time policy (by design, not a bug) |
| 4 | A pre-registered label correction (`historical_labels_v1`) removes GB's systematic under-prediction. It lowers RMSE in 11 of 12 model-rounds and raises legal-squad points over MD1–MD4: GB 162 → 183, Two-Stage 158 → 197. The squad gain is **not statistically established** (4 rounds; MD1 is negative for both), and the label depends on an unverifiable position assumption. | B. Evidence-supported modelling improvement; needs prospective confirmation |
| 5 | The correction does **not** improve detection of high scorers (10+ points among each model's realistic top-K: GB 15 → 17, Two-Stage 18 → 16 of 56 over MD1–MD4). The label defect explains the level/under-prediction, not the missed hauls. | D. Mostly unavoidable outcome uncertainty |
| 6 | No feature source after its cutoff (0 rows, all rounds). No duplicate feature or target keys. Season-12 official and reconstructed points agree for 1,007 of 1,007 appearances where both exist. | No defect |

## 2. Model pipelines

| Model | Training labels | Player inputs | Team/opponent inputs | Position | Availability | Abstains when |
|---|---|---|---|---|---|---|
| `wa_uefa_v1_1` | exact appearance targets (population priors) | `points_avg_known`, `prev_points_avg_known` (known points only), shrinkage k=5/k_prev=5 | `weighted_strength` via `matchup_factor`, no point-in-time check | row position (for priors) | none | no player history |
| `gb_v4` | `target_group ∈ {verified, historical_rules_unverified}`: exact labels only; provisional, unavailable and lineup-doubt excluded | BASE, APPEARANCE and EVENT fields (+ `__missing` indicators); constant/all-NaN columns dropped at fit | team/opp goal rates; UEFA only if `*_uefa_point_in_time` | one-hot only if `position_source = pool_snapshot_before_cutoff` | only if pre-cutoff pool | < 20 labels |
| `gb_v4_two_stage` | regression: the same labels, appeared rows only; appearance model: all `appeared` labels | same | same | same | appearance estimator: pre-cutoff only | < 20 conditional labels |
| `event_v3` | **no fantasy-point labels**: per-90 event rates from raw appearances (goal streams only where complete), team goal rates from fixtures | minutes distribution, event rates | team attack/defence + `matchup_factor` (UEFA, no point-in-time check) | position priors only for pre-cutoff pool positions | shared appearance estimator | no fixture/rates |

All three advanced models share `pd_v1` (`app/services/prediction_dataset.py`). Its cutoff is the round's earliest kickoff; history is appearances strictly before the cutoff (`max_source_kickoff` is checked), and training rounds must finish 3 h before the cutoff.

## 3. Feature inventory and coverage

`feature_audit.json → missingness` gives the missing rate for every audited field, for past seasons and for each season-12 round. Highlights:

| Group | Features (GB names) | Source / timing | Missing, past seasons | Missing, s12 MD2–MD6 | In original MD5/MD6 freezes | Leakage risk |
|---|---|---|---|---|---|---|
| Historical performance | `points_avg_known`, `prev_points_avg_known`, `*_known_sum`, `points_coverage` | reconstructed appearances < cutoff | 33 % / 57 % | 15–27 % / 45–52 % (MD5: 54 % / 74 %) | yes | none, but **censored** (finding 2) |
| Form | `form_last3_points_avg`, `form_last3_team_minutes/starts/matches` | last 3 team matches < cutoff | 39 % | 15–27 % | yes | none |
| Minutes / appearance | `apps`, `starts`, `minutes`, `appearance_rate`, `start_rate`, `prev_*` | same | 4–17 % | 15–27 % | yes | none |
| Events | `goals/assists_known_sum/per_90/coverage`, `prev_*`, `clean_sheets_60` | raw event streams, complete-stream only | 18 % / 54 % | 15–27 % / 41–49 % | yes | none |
| Availability | `injured/expelled/missing_status_code` | pool snapshot **only if captured before cutoff** | 100 % | 100 % except MD5 (0 %) | MD5 and MD6 captures | none (strict) |
| Team strength | `team_goals_for/against_per_match`, `team_clean_sheet_rate`; UEFA `team_weighted_strength`, `*_uefa_*` | fixtures < cutoff; UEFA preseason (as_of 2026-07-03, retrieved 2026-11-17) | 4 % / UEFA 100 % in training | 0 % / UEFA usable only MD5–MD6 | yes | none (GB); retrospective capture for WA/Event (§5) |
| Opponent strength | `opp_goals_*_mean`, `opp_*uefa*` | same | 4 % | 0 % | yes | same |
| Home/away | `home_fraction`, `neutral_fraction` | fixture list | 0 % | 0 % | yes | none |
| Position | `position_1..4` | pre-cutoff pool snapshot only | 100 % | 100 % in training until MD6 | MD5 and MD6 | none (strict) |
| Schedule | `n_fixtures`, `round_index`, `is_knockout`, `is_final` | fixture list | 0 % | 0 % (`n_fixtures` constant → dropped) | yes | none |

The fitted schema (`historical_labels_experiment.json → fit`) shows:
- **MD1–MD5:** 72 active columns. The dropped raw features are `n_fixtures`, `position_1..4`, the three availability codes, and all eight team/opponent UEFA fields.
- **MD6:** 102 active columns, with only `n_fixtures` dropped.

**Collected but unused:**
- `prev_provisional_points_avg` and `provisional_points_avg` are uncensored, assumed-position averages; no model uses them.
- `position_code_assumed` is used by no model.
- Sport5 `price` is used by the optimizer only, not as a feature.
- `team_changed` and `started` (per appearance) are used only indirectly.

**Permutation importance** (GB v4, MAE increase on the evaluated round; diagnostic, not causal):
- In both label policies, `appearance_rate` and `form_last3_team_minutes` dominate from MD2 on.
- At MD1 the original GB v4 is almost constant: prediction SD is 0.10, against 0.55 for Event. No feature exceeds 0.005.
- Under the corrected labels, scoring features gain weight in every round:
  - `prev_goals_known_sum` at MD1: 0.002 → 0.031;
  - `goals_per_90` becomes a top-5 feature from MD3.
- This is direct evidence that the censored labels suppressed learning from scoring history.

## 4. Data-quality audit

From `feature_audit.json → quality`:

| Check | Result | Classification |
|---|---|---|
| Duplicate feature / target keys | 0 / 0 | ok |
| Duplicate Sport5 identities | handled by `_eligible` (club + name); older duplicates may remain | limitation (documented in backtest) |
| Players with more than one team in a season | 101 | expected (transfers, `SPORT5_SAME_CLUB`) |
| `team_changed` between feature row and match | 97 targets | limitation; team features use the pre-cutoff team |
| Season-12 appeared with 0 points | 165 | genuine zero scores, valid labels |
| Not appeared but non-zero points | 2 | data contradiction; Two-Stage excludes it, single-stage GB trains on it (negligible) |
| Appeared without a pd_v1 feature row | s12: 455; past: 717 / 557 / 540 | limitation: debutants and new signings cannot be predicted; counted, not scored |
| s12 official vs reconstructed points | 1,007 match, 0 mismatch (1,226 have only reconstructed, validated rules) | ok |
| s12 inconsistent positions per player | 0 | ok |
| `no_appearance_lineup_incomplete` | s2: 13, s5: 148, s8: 14, s12: 0 | excluded from labels (correct) |
| Zero-filling / defaults | GB keeps NaN plus `__missing` indicators; no zero-fill. WA and Event shrink to population priors | ok |
| **Past-season label censoring** | see §6 | **defect** |

**Training/prediction mismatches:**
- Prediction rows in reference replays carry a season-fixed reference position, price and team (`player_reference.json`, captured 2026-11-04 to 2026-12-10). Training has no position for MD1–MD4, so GB ignores position. Event and WA use it only for priors.
- In the original freezes, MD5 and MD6 used real pre-deadline captures.

## 5. Chronological integrity

| Input | Source and timestamp | Pre-cutoff? | In real freezes? | Classification |
|---|---|---|---|---|
| Appearance and event history | `player_match_stats`, `fixture_results`, kickoff + 3 h < cutoff; `max_source_kickoff` checked (0 violations, all rounds) | yes | yes | **strict pre-deadline** (rows were rebuilt after the fact, `built_at` ≥ cutoff for MD1–MD4, from pre-cutoff sources only) |
| Training targets | finished rounds only; `strip_after` and `check_training`; the target round is never in training (replays assert it) | yes | yes | strict |
| UEFA strength | `uefa_club_strength_preseason`: as_of 2026-07-03, seasons 2016/17–2025/26, **retrieved 2026-11-17** for all seasons | values knowable pre-season; capture is retrospective | MD5/MD6 point-in-time | GB: strict (unused before MD6). **WA/Event: reconstructed under a justified assumption** (preseason values contain no 2026/27 results) |
| Player position, season 12 | pool snapshots: first capture 2026-11-04, after the MD4 cutoff (2026-11-03); the first pre-cutoff snapshot is for MD5 | MD5 and MD6 only | yes | MD1–MD4 replays: **reconstructed** (season-fixed reference); GB unaffected (dropped) |
| Player position, past seasons | none exists; `position_code_assumed` = current pool position | no | n/a | **unavailable**; the variant uses it as an explicit assumption |
| Availability / injury | pool snapshot before cutoff only; blanked in reference replays | MD5 and MD6 only | yes | strict |
| Sport5 selection / prices | reference snapshot `s12_r290_20261204…` | no for MD1–MD4 | MD5/MD6 freezes have their own | reconstructed (optimizer input only) |
| Pool reconstruction | `SeasonReference.population(cutoff)`: players join only after their first capture | partially | — | reconstructed (11 late joiners handled) |
| Records updated after a matchday | targets re-synced; feature rows read only pre-cutoff sources | — | — | no leakage found |

No silent replacement of unavailable historical inputs with future information was found in GB. WA and Event use retrospectively *captured* but pre-season-*valued* UEFA data, and this is documented.

## 6. The label-selection mechanism

1. Sport5 points for a goal and a clean sheet depend on the player's position (GK/DEF/MID/FWD).
2. Historical (seasons 2, 5, 8) positions are unknown.
3. So an appearance's points can be computed exactly **only if the player neither scored nor kept a clean sheet**. Its quality is then `reconstructed_rules_unverified`.
4. Every appearance with a goal or clean sheet becomes:
   - `provisional_assumed_position`, scored with the current pool position; or
   - `unavailable`, when the player has no current position.
5. `target_group` excludes both, so **the exclusion is a deterministic function of the outcome**.

Appearing past-season targets by quality (`feature_audit.json → label_censoring`):

| Season | Exact: n / mean pts / goal % / CS % / mean min | Provisional: n / mean pts / goal % / CS % | Unavailable: n / goal % / CS % | 10+ appearances (exact) |
|---|---|---|---|---|
| 2 | 1,845 / 1.47 / 0 / 0 / 51 | 1,181 / 3.41 / 20 / 38 | 748 / 13 / 24 | 49 (0) |
| 5 | 2,645 / 1.44 / 0 / 0 / 48 | 1,956 / 3.48 / 19 / 39 | 1,167 / 12 / 30 | 106 (2) |
| 8 | 2,514 / 1.40 / 0 / 0 / 45 | 1,803 / 3.43 / 20 / 33 | 1,489 / 13 / 30 | 103 (0) |

**Effect on the fitted training sets** (MD1 fit, `training_labels`; season-12 truth for reference: appearing mean 2.31, goal 10.8 %, CS 14.1 %):

| Policy (GB v4) | Past rows | Appearing | Mean label (appearing) | Goal % | CS % | Labels ≥ 10 |
|---|---:|---:|---:|---:|---:|---:|
| A original | 14,760 | 6,040 | 1.46 | 0 | 0 | 2 |
| B `verified_labels_only_v1` | 0 | 0 | — | — | — | 0 |
| C `historical_labels_v1` | 13,987 | 8,431 | 2.56 | 11 | 20 | 239 |
| C_keep `historical_labels_v1_keep` | 19,282 | 10,562 | 2.32 | 8 | 16 | 239 |

Season-12 labels are identical in all policies. In MD6, season-12 rows are 4,505 of GB's 19,265, so the censored past-season labels still make up 77 % of training in the last round.

## 7. Shared error patterns (three-model population B)

Source: `feature_audit.json → shared_errors`. MD1–MD4 are reference replays; MD5 and MD6 are the original freezes.
- **Raw error correlation** between models is 0.93–1.00. Each model's error correlates −0.90 to −1.00 with the actual score, so the common error is dominated by outcome variance, not a shared model defect. Correlation alone is not evidence of a defect here.
- **Bias:**
  - GB v4: −0.80, −0.72, −0.52, −0.50 in MD1–MD4, shrinking to −0.27 and −0.18 as season-12 labels accumulate.
  - Two-Stage: −0.40 to −0.09.
  - Event: about 0, ranging −0.26 to +0.10.
  - The under-prediction is largest for FWD and MID (GB MD1: FWD −1.66, MID −1.02, GK −0.07). This is the pattern the censoring predicts, because goals matter most for attackers.
- **By history segment:**
  - Bias is largest for `previous_only` players (GB −0.84) and players with `prev_points_coverage < 0.5` (GB −0.79). These are the players whose history is most censored.
  - Event's bias in the same groups is −0.32.
- **High scorers:**
  - 72 appearances of 10+ points across six rounds.
  - Only 34 fall in any model's realistic top-K. Missed hauls are shared by all three models.
- **Clubs:**
  - No club is persistently mis-predicted beyond noise. The largest mean residual is +0.76 for one club, with 5 of 6 rounds the same sign; the smallest is −0.28.
  - No fixture-level defect was found.

## 8. Label-policy experiment

**Design (pre-registered in the module docstring before any run):**
- Same walk-forward replays and training cutoffs as the season-12 backtest.
- Same GB configurations: verified equal to `EXPERIMENTS[...]`.
- Same features and appearance labels.
- Same three-model population B: GB v4 ∩ Two-Stage ∩ Event (stored).
- Unchanged optimizer: `select_squad` → `optimize_squad`, league-phase rules, budget 120M, no captain or chips.
- Only past-season regression labels change.
- C is the primary variant; B and C_keep are sensitivity variants. Nothing was tuned, and there are no free parameters.
- Baseline GB v4 and Two-Stage were **reproduced bit-for-bit** (prediction SHA-256) in all six rounds.
- MD5/MD6 results are **retrospective diagnostics** in reference mode. The original MD5/MD6 freezes are untouched.

Variants:
- **B (conservative):** no past-season regression labels at all. It cannot fit at MD1 (0 labels; abstains).
- **C:**
  - Provisional (current-position) points are used as labels for players with an assumed position.
  - Players without one have their past-season rows dropped. This is selection on a player-level covariate, not on the outcome.
  - C **does not treat provisional points as exact**. It assumes the historical position equals the 2026/27 pool position, which cannot be verified: past-season official points do not exist in `player_season_stats`.
- **C_keep:** like C, but players without an assumed position keep their (censored) exact labels.

### Accuracy, population B

| MD | Model | MAE | RMSE | Bias | Spearman | Spearman (appeared) | Spearman (realistic, appeared) | 10+ in own top-K |
|---|---|---|---|---|---|---|---|---|
| 1 | GB A / C / C_keep | 1.315 / 1.445 / 1.366 | 2.397 / **2.202** / 2.203 | −0.80 / +0.13 / −0.11 | .226 / .193 / .225 | .206 / .199 / .203 | .086 / **.264** / .196 | 5 / 5 / 5 of 13 |
| 1 | TS A / C / C_keep | 1.332 / 1.518 / 1.465 | 2.288 / 2.204 / **2.191** | −0.40 / +0.27 / +0.17 | .228 / .231 / .224 | .215 / .239 / .231 | .221 / **.436** / .411 | 4 / 5 / 6 |
| 2 | GB A / B / C / C_keep | 1.333 / 1.472 / 1.455 / 1.376 | 2.454 / 2.485 / **2.300** / 2.309 | −0.72 / −0.65 / −0.04 / −0.25 | .380 / .124 / .386 / .380 | .109 / .038 / .146 / .133 | .269 / .191 / .267 / .244 | 4 / 5 / 5 / 4 of 17 |
| 2 | TS A / B / C / C_keep | 1.382 / 1.433 / 1.495 / 1.438 | 2.406 / 2.335 / 2.318 / **2.310** | −0.51 / −0.26 / −0.00 / −0.12 | .317 / .343 / .367 / .369 | .073 / .102 / .121 / .127 | .115 / .280 / .234 / .239 | 7 / 4 / 5 / 4 |
| 3 | GB A / B / C / C_keep | 1.167 / 1.439 / 1.288 / 1.214 | 2.273 / 2.216 / **2.159** / 2.167 | −0.53 / +0.24 / +0.06 / −0.13 | .489 / .460 / .501 / .494 | .171 / .225 / .257 / .237 | .108 / .221 / .273 / .264 | 4 / 4 / 6 / 4 of 15 |
| 3 | TS A / B / C / C_keep | 1.205 / 1.340 / 1.307 / 1.264 | 2.223 / 2.156 / **2.153** / 2.164 | −0.32 / +0.13 / +0.07 / −0.05 | .479 / .510 / .510 / .497 | .188 / .306 / .273 / .243 | .244 / .296 / .328 / .283 | 5 / 3 / 4 / 5 |
| 4 | GB A / B / C / C_keep | 1.222 / 1.438 / 1.353 / 1.287 | 2.317 / 2.258 / 2.251 / **2.247** | −0.50 / +0.12 / −0.00 / −0.16 | .549 / .552 / .543 / .549 | .279 / .340 / .255 / .284 | .026 / .093 / −.004 / .036 | 2 / 2 / 1 / 2 of 11 |
| 4 | TS A / B / C / C_keep | 1.292 / 1.402 / 1.406 / 1.354 | 2.290 / 2.257 / 2.253 / **2.244** | −0.29 / +0.02 / +0.07 / −0.03 | .529 / .533 / .535 / .538 | .263 / .275 / .284 / .296 | .044 / .076 / .017 / .073 | 2 / 2 / 2 / 2 |
| 5* | GB A / C | 1.075 / 1.164 | 1.872 / 1.845 | −0.28 / +0.05 | .531 / .526 | .274 / .251 | −.046 / .112 | 3 / 2 of 6 |
| 5* | TS A / C | 1.102 / 1.162 | 1.855 / 1.858 | −0.16 / +0.06 | .529 / .517 | .272 / .236 | −.051 / .071 | 2 / 2 |
| 6* | GB A / C | 1.135 / 1.202 | 2.016 / 2.013 | −0.21 / −0.01 | .516 / .503 | .195 / .193 | .354 / .384 | 1 / 1 of 10 |
| 6* | TS A / C | 1.183 / 1.214 | 2.025 / 2.024 | −0.04 / +0.05 | .497 / .496 | .188 / .189 | .206 / .359 | 1 / 1 |
| ref | Event v3 MD1–MD4 | 1.440 / 1.430 / 1.270 / 1.343 | 2.168 / 2.298 / 2.146 / 2.213 | +0.10 / −0.14 / −0.04 / −0.06 | | .348 / .200 / .343 / .383 | .421 / .305 / .381 / .100 | 7 / 3 / 7 / 3 |

\* Retrospective diagnostic. MD5/MD6 helped motivate the experiment. Full B and C_keep rows for MD5/MD6 are in the JSON.

**Reading:**
- C (and C_keep) **remove the systematic negative bias** and **lower RMSE** in 11 of 12 model-rounds. The exception is Two-Stage MD5, which is +0.003.
- MAE rises in every round. With ~50 % non-appearing zeros, MAE rewards predictions near zero, so it is the wrong criterion for an expected-points model used to rank players; RMSE and bias are the relevant ones.
- Ranking among appearing realistic candidates improves in most rounds (TS: MD1 .22 → .44, MD2 .12 → .23, MD3 .24 → .33), but not at MD4.
- High-scorer detection does not improve.

### Legal-squad points (unchanged optimizer; bonus-free, autosubs)

| MD | GB A | GB B | GB C | GB C_keep | TS A | TS B | TS C | TS C_keep | Event v3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 38 | n/a | 29 | 36 | 48 | n/a | 36 | 32 | 48 |
| 2 | 49 | 41 | 59 | 62 | 37 | 39 | 50 | 63 | 33 |
| 3 | 35 | 42 | 42 | 23 | 38 | 31 | 58 | 42 | 32 |
| 4 | 40 | 30 | 53 | 47 | 35 | 47 | 53 | 43 | 68 |
| **MD1–MD4** | **162** | (MD2–4: 113 vs 124) | **183** | 168 | **158** | (MD2–4: 117 vs 110) | **197** | 180 | 181 |
| 5* | 45 | 40 | 62 | 47 | 39 | 59 | 53 | 55 | 46 |
| 6* | 38 | 28 | 36 | 36 | 26 | 36 | 33 | 32 | 33 |
| MD1–MD6* | 245 | — | 281 | 251 | 223 | — | 283 | 267 | 260 |

About 8–13 of 15 squad players change per round under C (`changed_vs_base`). The MD5/MD6 baselines here are reference-mode replays. The original freezes scored GB 45/38 and TS 47/30 and are not changed.

### Sensitivity and causality

- **Per round, C vs A:**
  - GB: −9, +10, +7, +13 (MD1–MD4), then +17, −2.
  - TS: −12, +13, +20, +18, then +14, +7.
  - Paired t over MD1–MD4: GB t ≈ 1.1, TS t ≈ 1.3 (n = 4). **Not significant.** Squad totals over 4–6 rounds are dominated by a few hauls; earlier studies on this branch family showed optimizer near-ties change squads.
- **Dose-response:**
  - C_keep restores scoring labels but keeps the censored labels of non-pool players. It removes less of the bias (MD1 GB −0.11) and gains less (GB +6, TS +22 over MD1–MD4).
  - B removes all past labels. It loses MD1 entirely, and its MD2 fit on 432 rows is poor (GB Spearman .12).
  - The ordering A < C_keep ≤ C in bias correction is consistent with the censoring mechanism.
- **Mechanism evidence:**
  - Under C, scoring features gain permutation importance.
  - Position-specific bias moves most for FWD/MID (GB MD1 FWD −1.66 → −0.61), which is what correcting goal-censored labels should do. A uniform level shift would not change squads; a position-specific one does.
- **What it does not show:**
  - The label defect does **not** explain the missed high scorers. Recall of 10+ scorers is unchanged.
  - C over-predicts GK/DEF early on (GB MD1 GK +0.79). This suggests the assumed-position points are not exactly right.
  - Event v3 (no point labels) remains best on appeared-player ranking in most rounds.

## 9. Missing inputs

| Input | Relevance | Pre-deadline availability | Historical availability | Effort | Leakage risk | Validatable |
|---|---|---|---|---|---|---|
| Confirmed lineups | very high (30/264 picked starters did not play) | no (after deadline) | n/a | — | — | — |
| Pre-deadline availability / injury | high | yes (pool capture before deadline) | **only MD5+** (captures exist from 2026-11-24) | low (capture job exists) | none if timestamped | yes, from MD7 |
| Minutes / rotation trend | high | yes (own data) | yes | low (features exist, could weight recent minutes) | none | yes |
| Opponent strength | medium | yes | yes (fixtures, UEFA preseason) | done | low | yes |
| Fixture difficulty / home advantage | low–medium | yes | yes | done (`home_fraction`, team rates) | none | yes |
| Team form | low–medium | yes | yes | low | none | yes |
| Historical positions | high for labels | n/a | **no** (no source) | unknown | — | no |
| Domestic-league data | excluded by scope | — | — | — | — | — |

## 10. Ranked recommendations

**A. Confirmed defects**
1. Outcome-censored past-season labels in GB v4 and Two-Stage (§6).
2. The same censoring in the `points_avg_known` and `prev_points_avg_known` features (WA's anchor; GB base features). Not corrected here.

**B. Evidence-supported improvements (need prospective confirmation)**
1. `historical_labels_v1` for Two-Stage, then GB. Run it as a **shadow model in the MD7 (round 291) pre-deadline freeze**, next to the unchanged production models, and pre-register the comparison.
2. Replace or supplement the censored averages with uncensored, position-free event features (`prev_goals_per_90` already exists) or with assumed-position provisional averages, labelled as such.
3. Keep capturing pre-deadline pools so that position and availability become learnable. Today they are dropped until MD6.

**C. Speculative / needs new data**
- Historical positions, which would make past labels exact.
- Lineup or rotation signals before the deadline.

**D. Unavoidable uncertainty**
- Haul-driven squad variance: 10+ appearances are rare (6–17 per round) and mostly unpredicted by every model.
- Only six season-12 rounds are evaluable.

## 11. Limitations

- Six rounds, four of them prospective-style replays with reference (retrospective) positions and prices.
- MD5/MD6 are retrospective for the variants.
- Squad points have a high variance per round.
- `historical_labels_v1` relies on the 2026/27 position for 2–8-year-old seasons. That cannot be validated, because no past-season official points or positions exist.
- Only labels were changed. The censored features (A2) remain in all variants, so the full effect of fixing the data is not measured.
- WA was not refitted. Its known-points anchor has the same censoring.

## 12. Reproduction

From `backend/`:

```
python -m app.prediction.feature_audit audit  <freezes>/walk_forward_s12_20261210b <freezes> <freezes>/feature_audit_20261210
python -m app.prediction.feature_audit labels <freezes>/walk_forward_s12_20261210b <freezes>/feature_audit_20261210
```

Both commands only read MongoDB and never overwrite output files: they use exclusive creation. Tests: `python -m unittest tests.test_feature_audit`.
