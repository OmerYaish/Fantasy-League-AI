# Fantasy League AI

## Project Overview

Local, standalone UEFA Champions League fantasy football app built on public Sport5 fantasy data:
squad building, Sport5-equivalent scoring, match results and league screens, with a Hebrew (RTL) UI.
It runs locally, and can be hosted temporarily on Vercel for academic evaluation (see
`docs/deployment-vercel.md`).

The prediction research backend estimates each player's Sport5 fantasy points for the **next
Champions League matchday only**. Four approaches are implemented and evaluated; none is a proven
replacement for the current Weighted Average reference. The planned recommendation workflow is
pre-deadline player snapshots -> next-matchday predictions -> squad optimization under Sport5
budget/club/formation constraints -> recommendations in the UI. Optimization and this integration
are not implemented yet.

## Technology stack

- **Frontend:** Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4, Vitest
- **Backend:** Python, FastAPI, Pydantic / pydantic-settings, httpx, async PyMongo, scikit-learn
- **Database:** MongoDB Atlas (database `fantasy_league`)
- **Data sources:** Sport5 fantasy API (public, read-only endpoints) and UEFA ten-season club
  coefficients captured from UEFA's public ranking page

## Implemented

- **Data ingestion (manual CLI):** Sport5 season sync (teams, players, prices, fixtures, results), past
  seasons reconstructed from fixtures/lineups/events, UEFA club coefficients and pre-season club strength.
- **Scoring engine:** reconstructs Sport5's per-player, per-match points from lineups and events and
  checks them against Sport5's official totals.
- **Prediction research:** shared historical dataset, chronological backtesting, appearance
  probabilities, four prediction approaches, and controlled ablations (see
  [Prediction Infrastructure](#prediction-infrastructure)). Models currently run through the
  prediction/backtesting interface, not a production recommendation endpoint.
- **REST API:** read-only data endpoints served from MongoDB (see [Data endpoints](#data-endpoints)).
- **My Team** (`/`): pitch and bench view, player search and filters, squad validation (budget, club
  limit, formation) and the transfer-window countdown. Signed-in users save their squad to their account
  (one per season, server-validated, lock-enforced); guests can build a draft in the browser tab only.
  Every save also records the squad as that matchday's entry in the same atomic write (no snapshot job),
  and transfers (Sport5's allowance, three per matchday) are counted and capped on the server against the
  squad of the last locked matchday.
  See [Saved squads](#saved-squads) and [Matchday locks and transfers](#matchday-locks-and-transfers).
- **Matches** (`/matches`): fixtures and results by matchday, with per-match lineups, minutes and points.
- **Leagues** (`/leagues`): create/join forms (format validation and local preview only) and standings
  layout. No league data exists yet, so the page shows an unavailable state.
- **Rules** (`/rules`): squad, transfer, scoring and chip rules, with scoring values tested against the
  backend engine.
- **Accounts** (`/login`): Google-only sign-in (OpenID Connect, PKCE) with server-side sessions; the account
  is created on the first sign-in. See [Google sign-in](#google-sign-in).
- **Sport5 selectability**: exactly the players Sport5's own team builder lets users pick can be selected or
  predicted; everyone else stays stored with full history. UEFA List A/B registration is shown as
  supplementary information only. See [Player selection](#player-selection-sport5-team-builder).

## Planned (not implemented)

- Matchday scoring of locked squads and user rankings
- League persistence (creating/joining real leagues, standings, invitations)
- Squad optimization and integration of the selected prediction model into recommendations (candidates must
  come from `Sport5Selection.selectable_ids` / `is_selectable` (`app/services/sport5_selection.py`), the same
  rule as the player API and squad saves, and must refuse new picks while the selection is unavailable)
- Rules still to be decided: captain/vice-captain multiplier, chip effects, extra-transfer penalties,
  tie-breakers
- Deployment: a temporary Vercel Hobby setup is prepared in `docs/deployment-vercel.md`

## Repository layout

```
backend/    FastAPI + Pydantic (Python)
  app/scoring/   Sport5 scoring reconstruction (pure computation, no network)
  app/ingestion/ Sport5 API client, raw payload schemas, normalization
  app/services/  Sport5 fetch service, sync, and database queries for the API
  app/repositories/ MongoDB access (collections, indexes, upserts)
  app/prediction/ Model interfaces, registry, appearance estimation, walk-forward evaluation
  app/cli.py     Manual ingestion, dataset and read-only prediction/backtesting commands
  app/models/    Normalized models returned by the API
  scripts/       Manual checks against the live Sport5 API (validate_current_season.py, verify_reconstruction.py)
  tests/
frontend/   Next.js (App Router, TypeScript, Tailwind CSS)
docs/
```

## Prediction Infrastructure

- **History:** the existing local database contains Champions League data from 2023/24 through
  2026/27 (Sport5 season IDs 2, 5, 8, 12). MongoDB records and local UEFA snapshots are **not included
  in this repository**; a fresh checkout may have no real-data backtesting inputs.
- **Shared dataset `pd_v1`:** one pre-matchday feature row per season/round/player, with targets kept
  separately. It includes player history/form, minutes and appearances, football events,
  team/opponent context, and labelled preseason UEFA strengths. See the
  [dataset builder and provenance rules](backend/app/services/prediction_dataset.py).
- **Chronological walk-forward:** each model is refitted on earlier completed matchdays only.
  A matchday enters training after its last kickoff plus three hours, before the next prediction
  cutoff. No random train/test split or tuning on the four verified test matchdays is used.
  See the [interface](backend/app/prediction/interface.py) and
  [backtesting framework](backend/app/prediction/backtest.py).
- **Appearance probability:** the [shared estimator](backend/app/prediction/appearance.py) combines
  smoothed history, recent minutes/starts, previous-season experience, and pre-cutoff availability.
  WA/RF/Event-Based and two-stage boosting account for nonparticipation; direct boosting learns
  unconditional points without multiplying appearance probability again.
- **Target quality:** `official`, `reconstructed_validated_rules`, and reliable `no_appearance`
  zeros form the verified-scoring group only when that season's rules are verified.
  `reconstructed_rules_unverified` and older-season zeros are evaluated separately.
  `provisional_assumed_position`, `unavailable`, missing targets, and doubtful
  `no_appearance_lineup_incomplete` labels do not enter accuracy metrics.
- **UEFA history:** preseason ten-season coefficients and 50/30/20 weighted recent-season club
  strength are supported by the [strength service](backend/app/services/uefa_strength.py).
  Retrospective capture and missing-ranking labels are preserved; an absent ranking is not
  silently treated as a genuinely observed zero.
- **Leakage protections:** source events must precede each feature cutoff; training cannot contain
  current/future matchday targets. Historical positions, availability and prices are not backfilled
  from current records as verified facts. Strict events require a pre-cutoff position snapshot.
  Boosting masks retrospective positions, availability and UEFA values and constructs event
  prefixes at each historical feature row's own cutoff. No historical prices are used in evaluation.

The original WA/RF implementations retain their documented use of retrospectively captured final
preseason UEFA rankings. That known limitation is not erased by calling their targets "verified":
the label verifies scoring rules, not every input's capture provenance.

## Prediction Algorithms

Registered factories and fixed experiment names are in the
[model registry](backend/app/prediction/registry.py); default selections are unchanged.

| Algorithm | Reference model | Version | Current assessment |
|---|---|---|---|
| 1 - Weighted Average + UEFA | `wa_uefa_v1_1` | `1.1+faf3261f52` | Current reference baseline; shrunk current/prior-season points plus appearance probability |
| 2 - Recent Form + UEFA | `rf_uefa_v2_0` | `2.0+482be49d99` | EWMA-based form with the shared appearance estimator; no meaningful improvement over Algorithm 1 |
| 3 - Event-Based | `event_v3` | `3.0+9346222839` | Predicts minutes, goals, assists, clean sheets, conceded goals and supported scoring events; strict historical coverage currently 0% |
| 4 - Gradient Boosting | `gb_v4` | `4.0+4cd8979b56` | Experimental scikit-learn histogram boosting; fixed UEFA/appearance ablations and a two-stage appearance model |

Algorithm 3 has a separately versioned **`EXP_event_v3_1_pool`**
(`3.1-exploratory+9346222839`) evaluation variant. It accepts current-season pool positions only
with explicit opt-in, labels them retrospective/unverified, and never overwrites historical rows.
**Its results must never be presented as leakage-free historical performance.**

Implementation formulas, assumptions, ablations and diagnostics are preserved in
[Event-Based Prediction](docs/event-based-prediction.md) and
[Gradient Boosting Prediction](docs/gradient-boosting-prediction.md). The earlier approaches are
documented in their source modules:
[Weighted Average v1.1](backend/app/prediction/weighted_average_v11.py) and
[Recent Form v2.0](backend/app/prediction/recent_form.py).

## Backtesting Results

The 2026-11-17 read-only walk-forward run completed 50 matchdays. The primary verified-scoring
comparison below covers the **same 2,872 eligible player-matchdays across four 2026/27 matchdays**,
with **100% coverage for every listed model**. MAE/RMSE pool errors; Spearman and top-11 capture
are matchday means. Historical-rules-unverified targets are kept separate in the detailed reports.

| Model | MAE | RMSE | Spearman | Top-11 Capture |
|---|---:|---:|---:|---:|
| Weighted Average v1.1 | 1.4522 | 2.5080 | 0.3830 | 0.2478 |
| Recent Form v2.0 | 1.4501 | 2.5137 | 0.3828 | 0.2783 |
| Gradient Boosting v4.0 | 1.4360 | 2.5674 | 0.4024 | 0.3677 |
| Two-stage Gradient Boosting (`gb_v4_two_stage`) | 1.4430 | 2.5098 | 0.3893 | 0.3762 |

Strict `event_v3` cannot be included in this head-to-head comparison: **0% coverage**, because
verified pre-cutoff fantasy positions are unavailable for completed evaluated matchdays.
Missing predictions have no accuracy score; they are not zero-point predictions.

**Separate exploratory Event-Based result:** MAE **1.4453**, RMSE **2.3979**, Spearman **0.4579**,
top-11 capture **0.3834**, on a **2,859-row common cohort** (99.55% event coverage of the 2,872
eligible rows). It uses retrospective/unverified pool positions and pool membership and is
**not a leakage-free historical evaluation**. The cohort differs from the primary table; use
the common-cohort reference metrics in the detailed reports rather than mixing the two tables.

**Preliminary assessment:** only four verified-scoring matchdays are available. Boosting improves
aggregate MAE/ranking/capture but worsens direct-model RMSE; two-stage results are mixed.
Removing direct appearance features hurts boosting. The strict UEFA ablation is uninformative
because valid historical UEFA inputs are missing. Keep Weighted Average as the reference;
neither retrospective Event-Based gains nor biased older-season scores justify declaring a
production winner. See the [full Event-Based report](docs/event-based-prediction.md) and
[full Gradient Boosting report](docs/gradient-boosting-prediction.md) for all metrics, ablations,
coverage, abstentions, history segments and confidence limitations.

## Data Limitations

- Historical Sport5 scoring rules are not fully verified; older targets are labelled and reported
  separately, and usable historical labels under-represent some positions and scorers.
- Historical fantasy positions are mostly unavailable. Tactical lineup locations are not Sport5
  fantasy positions; assumed/current-pool classifications cannot repair point-in-time provenance.
- Historical UEFA coefficient snapshots were captured retrospectively. Original reference models
  preserve those labels; strict boosting excludes values without pre-cutoff evidence.
- Reliable historical prices and availability snapshots are limited. Current prices are never
  used to simulate historical budgets or optimization.
- Some historical player identities are incomplete or duplicated. Current-pool identity matching
  cannot resolve every old record.
- Some debutants, transfers and other players are absent from pre-matchday feature populations;
  their later appearances are counted but cannot be predicted retrospectively.
- Strict Event-Based backtesting lacks verified historical positions; prospective snapshots do not
  validate earlier matchdays. Event reconstruction and component calibration also remain imperfect.
- Domestic-league data is intentionally excluded.

## Prospective Prediction Freezes

Predictions for an upcoming matchday are frozen before Sport5's **transfer deadline** and scored only
after the matchday. Sport5 times are interpreted as `Asia/Jerusalem` (never UTC); a deadline that
cannot be verified blocks the protected operation.

- `sync` stores pool data (team, position, price, availability) append-only: each sync before the
  current round's deadline adds an immutable `pool_captures` document (capture time, processing time,
  SHA-256 of its rows). Existing `player_snapshots` rows, including `first_synced_at`, are never
  modified; nothing is written for a round once its deadline has passed or cannot be verified.
- `freeze-predictions` verifies the deadline live, uses the latest capture made before it, builds the
  round's features in memory (pd_v1 is not modified), reuses the backtest's split and eligibility
  logic, runs the fixed registered models (`wa_uefa_v1_1`, `gb_v4`, `gb_v4_two_stage`, strict
  `event_v3`; exploratory models are refused) and writes a new canonical JSON file plus a ledger line.
  Record its **`payload_sha256`** externally before the deadline.
- Training freshness: rounds completed before the freeze but missing from stored pd_v1 are rebuilt in
  memory as of their own cutoffs (features from their own pre-deadline captures, targets with their
  quality labels) and added to training; pd_v1 itself is never rewritten. The payload records the
  base and extended training fingerprints and every added round.
- `evaluate-freeze` verifies the hashes and versions, waits for the completed matchday, and scores
  the frozen predictions (no model is re-run) on the frozen population.

```powershell
python -m app.cli freeze-predictions --season-id 12 --round-index 5 --out ..\freezes
python -m app.cli evaluate-freeze ..\freezes\<freeze file> --expected-sha <payload_sha256>
python -m app.cli evaluate-squads ..\freezes\<freeze file> --expected-sha <payload_sha256> [--json PATH]
```

`evaluate-squads` (read-only) builds each frozen model's best **legal** squad with an exact MILP and
scores it bonus-free with automatic substitutions, validating the free formation against all seven fixed
formations; see [docs/squad-optimization.md](docs/squad-optimization.md) and the matchday 5 results in
[docs/md5-squad-evaluation.md](docs/md5-squad-evaluation.md).

The Add Player panel shows up to five **recommended players** ("שחקנים מומלצים") for the clicked slot:
legal additions that keep the squad completable, ranked server-side by the
`gb_v4_two_stage_historical_labels_v1` model (Two-Stage Gradient Boosting with the historical label
correction). No predicted value is shown or sent to the browser, and a card uses the same add action as
the list. See [docs/player-recommendations.md](docs/player-recommendations.md).

## Prospective Results

These results come from predictions frozen before the Sport5 transfer deadline and scored after the
matchday. They are a **separate evaluation group** from the historical backtests above, which use
reconstructed/retrospective inputs and a different candidate population; the two must never be pooled.

**Matchday 5 (round 289), strictly prospective** — freeze `payload_sha256`
`74c96a09548b1c5ea5693c4161d5f24504ac2d3d8dedac5129efff9f567392fc`, 1,030 eligible players, all targets
verified-rules. Common population of 797 players predicted by all four models; top-11 oracle = 120 points.

| Model | MAE | RMSE | Spearman | Top-11 actual points (capture) |
|---|---:|---:|---:|---:|
| Weighted Average v1.1 | 1.303 | 2.107 | 0.453 | 27 (0.225) |
| Gradient Boosting v4.0 | 1.324 | 2.098 | 0.417 | 30 (0.250) |
| Two-stage Gradient Boosting | **1.291** | 2.037 | 0.489 | 36 (0.300) |
| Event-Based v3.0 (strict) | 1.293 | **2.020** | **0.501** | **60 (0.500)** |

- Strict Event-Based produced its first leakage-safe result (99.6% coverage from genuine pre-deadline
  positions) and led on RMSE, ranking and every Top-K measure; Two-Stage Gradient Boosting is its
  principal competitor (lowest MAE, second on ranking).
- Plain Gradient Boosting ranked two players flagged injured before the deadline (Lamine Yamal, Harry
  Kane) #1 and #3; neither played. Its training data contains no genuine pre-deadline availability flags.
- Every model badly under-predicts unusually high scorers (6+ points: about −4.5 to −10).
- One matchday is a single, correlated sample whose Top-K totals hinge on a few hauls: it cannot
  establish model superiority. Comparison continues prospectively on matchdays 6–8.

Full report: [Matchday 5 prospective evaluation](docs/prospective-evaluation-md5.md).

## Next Steps

1. Freeze the same four fixed models before the matchday 6, 7 and 8 transfer deadlines and evaluate
   each round prospectively; do not retune models between rounds.
2. Compare Event-Based and Two-Stage Gradient Boosting on accumulated Top-K capture, regret and
   ranking across the prospective rounds, reported per round and in aggregate.
3. Evaluate squad optimization when reliable budget and price snapshots are available.
4. Select the final prediction model using the accumulated prospective evidence.
5. Integrate the selected model into the recommendation workflow.

## Developer Setup

### Requirements

- Python 3.12+ (latest backend validation used Python 3.12)
- Node.js 20.9+ (developed on 24)

### Backend (PowerShell)

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit backend\.env locally and set MONGODB_URI; never paste credentials into source or reports.
python -m uvicorn app.main:app --reload --port 8000
```

Dependencies include scikit-learn and threadpoolctl; NumPy/SciPy are installed transitively.
The backend uses `requirements.txt` (no Python lock file is maintained). Settings resolve
`backend\.env` relative to the backend source directory regardless of the launch directory;
process environment variables can override it. Do not overwrite an existing local `.env`.

Health check: <http://localhost:8000/api/health> returns `{"status":"ok"}` (works without a database).

#### MongoDB Atlas

1. Configure access to the existing database; a read-only database account is sufficient for
   backtesting. Read/write access is needed only for explicitly authorized ingestion commands.
2. Under Network Access, allow your current IP address.
3. Set `MONGODB_URI` privately in `backend\.env` using `backend\.env.example` as the template.
   Never commit the connection string or print it in diagnostics.

MongoDB records and local UEFA snapshot files are not distributed through Git. Unit tests use
synthetic fixtures/fake repositories and do not require historical MongoDB data. Real backtesting
requires already populated `pd_v1` and source collections. If unavailable, report the data blocker;
do not automatically synchronize or rebuild data to make a backtest run.

#### Backtesting (read-only)

From `backend`, with the virtual environment active:

```powershell
python -m unittest discover -s tests -t . -q
python -m app.cli backtest-gradient
python -m app.cli backtest-positions
python -m app.cli backtest --models "wa_uefa_v1_1,rf_uefa_v2_0,gb_v4,gb_v4_two_stage"

# Optional local structured report, outside the repository:
python -m app.cli backtest-gradient --json "$env:TEMP\fantasy-gradient-report.json"

# Explicitly retrospective, separately labelled Event-Based comparisons:
python -m app.cli backtest-gradient --allow-retrospective-positions
python -m app.cli backtest-positions --allow-retrospective-positions
```

`backtest-gradient` runs all four boosting configurations against WA/RF and evaluates strict
Event-Based separately. `backtest-positions` compares strict events and their fixed ablations;
neither command has a `--write` flag. `--seasons 12` limits evaluation, not earlier training
history; `--top-k` changes ranking diagnostics. Generic `backtest` is read-only unless explicitly
passed `--write`; do not use that option for read-only evaluation. No synchronization or index
creation is needed. The latest complete backend suite passed **383 tests**.

#### Synchronize Sport5 data (manual writes; not needed for evaluation)

Manual, from `backend/`; Sport5 access is read-only, but the normal command writes MongoDB:

```powershell
python -m app.cli sync --dry-run   # fetch and validate only, no database needed
python -m app.cli sync             # upsert the current season into MongoDB
```

Everything is fetched and validated before writing; a fetch/validation failure leaves stored data
unchanged. Database writes use upserts and are safe to re-run after an interruption. Each sync also
reconstructs every completed match of the season with
`app/scoring` (appearances, minutes, per-match and per-round points, stored as `source="reconstructed"`
next to Sport5's official records) and aborts before writing if fewer than 95% of reconstructed season
totals match Sport5's official totals. Appearances and averages use Sport5's official season counts;
each reconstructed appearance is marked `official`, `verified`, `rejected`, `uncertain` or
`unverified`, and Sport5's per-player endpoint is called only for players whose reconstruction
conflicts with official data (at most 20 requests, 1 s apart). After a successful write, reconstructed
rows the sync no longer produces (e.g. after an upstream lineup correction) are removed; official
rows, snapshots and other seasons are never deleted. Run it at least once per round to keep price
and availability snapshots per round.

Previous seasons (only fixtures, lineups and events are available from Sport5) can be reconstructed
into MongoDB under their own season id; the current season is refused and never modified:

```powershell
python -m app.cli sync-history --season-id 8 --dry-run   # 2025/26: report only
python -m app.cli sync-history --season-id 8
```

Historical points are stored as `reconstructed` and are not verified against official Sport5 totals.
Points that depend on a player's position are kept separately as `provisional_points`, computed with
the player's current-season position (positions may have changed); players outside the current pool
keep only their id and historical team. `components` hold only position-independent values (`None`
otherwise); assumed-position values are in `provisional_components`. Sport5 publishes no past-season
scoring rules, so rows carry `scoring_rules` (the 2026-10-19 rule set) with `scoring_rules_verified: false`.
Each completed match's raw Sport5 result (lineups, substitutions, all events) is kept verbatim in
`fixture_results`. Synced so far (all with this layout): 2023/24 (2), 2024/25 (5), 2025/26 (8).

UEFA ten-season club coefficients (the only team-strength metric used; five-season coefficients are
not used). UEFA's data API only serves its own website, so the ranking is captured from the official
page (https://www.uefa.com/nationalassociations/uefarankings/tenyears/?year=2027) into a dated snapshot
under `backend/data/uefa/` (git-ignored), then matched to the Sport5 teams and stored in
`uefa_club_coefficients`:

```powershell
python -m app.cli sync-uefa --dry-run
python -m app.cli sync-uefa
```

Historical UEFA club strength (pre-season, for backtests). Final ten-season rankings for ranking years
2023–2027, with every season column, are captured from the same public page (`?year=2023` … `?year=2027`)
into `backend/data/uefa/ten_year_rankings/*_seasons.json` (git-ignored; the legacy 2027 snapshot is left
as is). A season starting in year Y uses only ranking Y (seasons completed before it); a ranking that
was not final when UEFA last updated it (the 2027 one, captured during 2026/27) is never used. Stored:
raw rankings in `uefa_ranking_snapshots` / `uefa_club_rankings`, and per Sport5 season and team in
`uefa_club_strength_preseason` the official ten-season coefficient (with association floor and, for
2023, UEFA's historical-title points) next to our 50/30/20 three-season weighted strength:

```powershell
python -m app.cli sync-uefa-history --dry-run
python -m app.cli sync-uefa-history
```

Prediction dataset (shared by all four prediction algorithms). One feature row per season,
round and player, built only from fixtures that kicked off before the round's first kickoff (checked on
every row), and target rows kept in a separate collection with quality labels
(`official`, `reconstructed_validated_rules`, `reconstructed_rules_unverified`, `provisional_assumed_position`,
`no_appearance`, `unavailable`). Missing prices/availability stay empty without a pre-cutoff pool
snapshot; same-season current-pool positions can exist but are explicitly retrospective, not
verified historical positions:

```powershell
python -m app.cli dataset --season-id 8 --round-index 10 --limit 5   # read-only report + preview
python -m app.cli dataset --write                                    # store version pd_v1 in prediction_features / prediction_targets
```

The [registry](backend/app/prediction/registry.py) also retains legacy Algorithm 1 v1.0 models
(`wa_uefa`, `wa_no_uefa`, `wa_uefa_calibrated`), fixed grids, the `wa11_*` and `rf_v2_*` ablations,
framework dummies and isolated experiments. Use the reference names above for current comparisons;
retrospective Event-Based requires the dedicated commands' explicit opt-in.

Player portraits from UEFA Fantasy (**local, personal use only**). UEFA's General Terms & Conditions
(§6.2) allow its content only for personal viewing on UEFA's own platforms and forbid compiling it into a
database, scraping it or framing it, so this is a local prototype: it stores no images, only a mapping
from Sport5 player ids to UEFA's own portrait URLs, and the browser loads the photos from UEFA's CDN. The
current mapping, `backend/data/uefa/player_portraits/season_12.json`, is kept in this private repository
so portraits work right after cloning, with no sync (the backend reads it on first use). Repository
privacy is not permission to redistribute UEFA content: the portraits are also served by the temporary Vercel
deployment (on by default; `UEFA_PORTRAITS_ENABLED=false` turns them off), which needs UEFA's permission, and the
repository and the file must not be published. Missing or outdated URLs fall back to the Sport5 photo, then the silhouette.
Players are matched club by club (the curated club mapping above) on a Hebrew/Latin phonetic name match,
corroborated by season minutes, goals and assists and by position; uncertain players get no portrait and
keep the Sport5 photo, then the silhouette. `--check-images` checks each matched URL (one small request
every 0.5 s) so missing and low-resolution portraits are left out. The sync is optional: run it only
to refresh the mapping (it overwrites the committed file):

```powershell
python -m app.cli sync-portraits --dry-run          # match and report only
python -m app.cli sync-portraits --check-images     # write the local mapping
```

Check reconstruction against Sport5 (read-only; 3 list requests plus a small per-player sample):

```powershell
python scripts\verify_reconstruction.py 8
```

#### Player selection (Sport5 team builder)

Sport5 Fantasy decides who can be picked. `app/services/sport5_selection.py` applies the rule of Sport5's own
team builder (its frontend `filter()`, checked 2026-12-04) to Sport5's data: a player is **selectable** when
Sport5's pool lists them with `missingStatus` other than 2 (NotInRoster) and their club has a counted game in the
current round (a game of that round with `skipPointsCalculation` false). Injured and expelled players keep
Sport5's badges but stay selectable, as on Sport5. Statuses: `selectable`, `not_in_roster`, `club_not_in_round`,
`not_in_sport5_pool`, `no_sport5_snapshot`.

Each season has one **approved** `sport5_selection` snapshot (selectable ids, hidden ids by reason, round,
capture time, rule version, counts, checksum). It stays valid indefinitely: its capture time and round are kept
for auditing only, and squad building never stops because it is old. It changes only through the manual
selection refresh below; replaced snapshots move to `sport5_selection_history`. The routine
`python -m app.cli sync` updates player data, statistics and points but never changes the approved selection: its
summary only reports how Sport5 now differs (players Sport5 offers or hides that the approved selection does
not reflect yet, and selectable players still kept out by `player_exclusions`); it never restores excluded
players. Fallback: when the snapshot is missing, or its structure or checksum is invalid, nobody is selectable
(fail closed): `GET /api/players` answers `503 selection_unavailable` with the reason, squad saves that add a
player answer `503 selection_unavailable` (lineup, captain and removals still work), and freezes are refused.

Where it applies: `GET /api/players` lists selectable players only (`include_unavailable=true` is the explicit
admin/history view, each player marked `selectable` / `selection_status`); `GET /api/selection` gives the
snapshot id, round, capture time, counts and `available` / `error`; `PUT /api/me/team` refuses newly added players Sport5 does
not offer (`422 player_unavailable`) but keeps players already in a saved squad (`GET /api/me/team` lists them in
`unselectable_player_ids`; saved squads and round entries are never changed); new prediction freezes predict
only players selectable in the approved snapshot, whatever its age (others are listed as
`not_selectable_in_sport5`; NotInRoster rows of the frozen capture as `stale_pool_entry`) and record the snapshot
id and checksum they used. Player details, match lineups, historical points, training data and
earlier freezes are not filtered. Any future optimizer or recommender must use the same policy.

**UEFA registration evidence** (`player_eligibility`, `app/services/player_eligibility.py`, refreshed with
`python -m app.player_eligibility` from local UEFA and 365Scores snapshots, personal use only: UEFA T&C §6.2,
365Scores terms) is supplementary information. The API shows it as `uefa_registration_status`; it never
filters, blocks or ranks players, and no sync or migration writes it. Its stored `selectable` field is the legacy
name of "registered".

**Manual selection refresh** (also the initial migration to this policy; plan, review, apply, revert):

```powershell
python -m app.player_selection                                   # dry run: 2 public Sport5 requests, reads MongoDB only
python -m app.player_selection --plan <plan.json>                # re-check the plan against the database
python -m app.player_selection --plan <plan.json> --apply        # write exactly that plan in one transaction (within 48 h of its fetch)
python -m app.player_selection revert --revert-file <revert.json> [--apply]
```

The dry run fetches Sport5's current pool and round, writes nothing to MongoDB, and saves the Sport5 source
snapshot, the plan, a revert file and collection fingerprints in `backend/data/backups` (git-ignored). Its report
lists the changes against the approved selection (newly selectable, no longer selectable, approved ids Sport5 no
longer lists) and club changes; nothing changes until the plan is applied. The plan writes the selection snapshot, restores players that the earlier
registration cleanup deleted and Sport5 now offers (from the cleanup backup, by exact Sport5 id, original
documents and season stats), inserts Sport5 players never stored, and marks those players' exclusions
`lifted_at` (exclusion records are kept). Nothing is merged on similar names, and players Sport5 no longer offers
stay stored. The apply refuses a plan whose Sport5 fetch is more than 48 hours old (re-run the dry run: the
reviewed decisions must be current when written; the applied snapshot itself never expires), a plan for another
round than the stored season's, and any drift since the dry run; applying the same plan twice is a no-op. Revert removes exactly the inserted documents (only
while unchanged), re-instates the exclusions and restores the previous snapshot. The retired
`python -m app.player_cleanup` keeps only its `restore` command.

#### Data endpoints

Served from MongoDB only (no live Sport5 fallback):

| Endpoint | Returns |
| --- | --- |
| `GET /api/seasons/current` | Most recently synced season, squad rules, rounds, transfer window |
| `GET /api/teams` | Teams |
| `GET /api/players?team_id=&position=GK\|DEF\|MID\|FWD` | Players selectable in Sport5's team builder (see [Player selection](#player-selection-sport5-team-builder)) with prices, positions, official season points, `selectable` / `selection_status` / `uefa_registration_status` (plus `portrait_url` when the local UEFA portrait mapping exists) |
| `GET /api/players?include_unavailable=true` | Explicit admin/history/saved-squad view: every stored pool player, unselectable ones marked `selectable: false` with their `selection_status` |
| `GET /api/players/{player_id}` | Any stored player (selectable or not) with synced per-round official points, upcoming fixtures and selection status |
| `GET /api/selection` | The approved Sport5 selection behind the player list: snapshot id, round and capture time (informational), counts, `available` / `error` |
| `GET /api/fixtures?round_id=&team_id=&upcoming=` | Fixtures and results |
| `GET /api/fixtures/{fixture_id}` | One fixture with per-player lineups, minutes and points (`404` if unknown) |

`503` when `MONGODB_URI` is unset, the database is unreachable, or no sync has run yet; `500` for other
database errors. Interactive docs: <http://localhost:8000/docs>.

### Frontend (PowerShell)

```powershell
cd frontend
npm install
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local } # optional
npm run dev
```

Open <http://localhost:3000> (My Team; also `/matches`, `/leagues`, `/rules`). The backend must be
running and synced for data to appear.

Checks:

```powershell
npm test
npm run lint
npm run typecheck
npm run build
```

## Configuration

| Variable | File | Default |
| --- | --- | --- |
| `CORS_ORIGINS` | `backend/.env` | `["http://localhost:3000","http://127.0.0.1:3000"]` |
| `SPORT5_API_BASE_URL`, `SPORT5_TIMEOUT_SECONDS` | `backend/.env` | `https://dreamteam.sport5.co.il/api`, `30` |
| `SPORT5_LEAGUE_ID`, `SPORT5_SEASON_ID` | `backend/.env` | `5` (Champions League); season follows the league's current season unless set |
| `MONGODB_URI` | `backend/.env` | unset (required for data endpoints and sync) |
| `MONGODB_DATABASE`, `MONGODB_TIMEOUT_MS` | `backend/.env` | `fantasy_league`, `5000` |
| `UEFA_PORTRAITS_ENABLED`, `UEFA_PORTRAITS_DIR` | `backend/.env` | `true`, `backend/data/uefa/player_portraits` (portraits appear only after `sync-portraits`) |
| `APP_BASE_URL` | `backend/.env` | `http://localhost:3000` (the origin users browse) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | `backend/.env` | unset (sign-in disabled until set) |
| `GOOGLE_REDIRECT_URI` | `backend/.env` | `{APP_BASE_URL}/api/auth/google/callback` |
| `SESSION_SECRET` | `backend/.env` | unset (32+ random characters; required for sign-in) |
| `SESSION_TTL_DAYS`, `COOKIE_SECURE` | `backend/.env` | `30`; Secure cookies automatically when `APP_BASE_URL` is https |
| `API_PROXY_TARGET` | `frontend/.env.local` | `http://localhost:8000` (FastAPI, server-side proxy target) |

`API_PROXY_TARGET` is read by `next.config.ts` on the server only. The browser calls `/api/*` on the
application origin and Next.js proxies it to FastAPI, which keeps the session cookie first-party.
Restart `next dev` after changing it.

Start from `backend/.env.example` and `frontend/.env.example`. `.env` files, `backend/data/` (captured
UEFA snapshots) and local tooling folders are git-ignored; never commit connection strings or credentials.

## Google sign-in

Sign-in is Google-only: there are no application passwords and no registration form. The backend runs
the OpenID Connect authorization-code flow with PKCE (`openid email profile` scopes only), verifies the ID
token with Google's published keys (issuer, audience, expiry, nonce), finds or creates the user by
Google's stable `sub`, and issues its own session cookie. Google access or refresh tokens are not kept.

**Routes** (all under the application origin through the Next.js proxy):

| Route | Purpose |
| --- | --- |
| `GET /api/auth/google/start?next=/matches` | Starts sign-in and redirects to Google. `next` is limited to `/`, `/matches`, `/leagues`, `/rules`. |
| `GET /api/auth/google/callback` | Google's redirect target: redeems the single-use attempt, verifies the identity, sets the session cookie. |
| `GET /api/auth/session` | `{ "user": … }` or `{ "user": null }`, for page chrome. |
| `GET /api/auth/me` | The signed-in user's public profile, or `401`. |
| `POST /api/auth/logout` | Revokes the session (same-origin requests only). |

Future protected endpoints take the user from the `CurrentUser` dependency (`app/api/auth.py`) and
protect state-changing requests with `SameOrigin`. They never take a user id from the client.

### Google Cloud Console setup (once)

1. Create (or pick) a Google Cloud project, then open **Google Auth Platform**.
2. **Branding**: set the app name, a support email and the developer contact email.
3. **Audience**: choose *External*. While testing, keep the app in *Testing* mode and add your own
   Google accounts under **Test users**.
4. **Data access**: add only the `openid`, `.../auth/userinfo.email` and `.../auth/userinfo.profile`
   scopes. These are non-sensitive scopes, so no verification review is needed.
5. **Clients → Create client → Web application**:
   - Authorized JavaScript origins: `http://localhost:3000`
   - Authorized redirect URIs: `http://localhost:3000/api/auth/google/callback` (exact match:
     scheme, host, port and path; not port 8000)
6. Copy the client ID and secret into `backend/.env` yourself (never into chat, code or Git):

```powershell
GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client secret>
SESSION_SECRET=<output of the command below>
```

```powershell
backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Restart the backend. Without all three values the sign-in button reports that sign-in is unavailable;
the rest of the app keeps working.

### Local development vs. production

| | Local development | Production |
| --- | --- | --- |
| `APP_BASE_URL` | `http://localhost:3000` | your real https origin (not chosen yet) |
| Redirect URI in Google Cloud | `http://localhost:3000/api/auth/google/callback` | `https://<your domain>/api/auth/google/callback` |
| Session cookie | `HttpOnly; SameSite=Lax; Path=/` (no `Secure` on http) | also `Secure` (automatic for https; enforced) |
| Google app status | *Testing* with listed test users | *In production* after branding review |

FastAPI must sit behind the same origin as the frontend (the Next.js proxy here, or a reverse proxy in
production); the redirect URI always uses `APP_BASE_URL`, never the backend's own host.

### Personal data stored

MongoDB collections `users`, `sessions` and `auth_transactions`, separate from all football and
prediction data:
- `users`: Google `sub` (unique), email and its verified flag, display name (initially from Google),
  profile-picture URL, `created_at`, `last_login_at`. No passwords and no Google tokens.
- `sessions`: an HMAC of the session token (keyed by `SESSION_SECRET`), the user id, creation, last-seen
  and expiry times. Expired sessions are removed by a TTL index; logout deletes the session.
- `auth_transactions`: one short-lived record per sign-in attempt (hashed state, nonce, PKCE verifier,
  return page), deleted when used and removed by a TTL index after ten minutes.

Deleting a user later means deleting the `users` document and its `sessions` (indexed by `user_id`).

## Saved squads

Each signed-in user has one saved squad per season in the `fantasy_teams` collection (unique index on
`user_id, season_id`). The owner is the stable user id from Google sign-in, never an email or anything the
client sends. Only player ids are stored (starters by line, one substitute per position, captain and
vice-captain); prices, clubs and positions stay in the player records. Unsaved drafts are never stored.

| Route | Purpose |
| --- | --- |
| `GET /api/transfer-window` | Public: whether squads can be changed now, with the server's lock and reopening times. |
| `GET /api/me/team` | The user's saved squad and its `version`, or `team: null`. A saved squad is returned as saved, even if prices or player data changed since. |
| `PUT /api/me/team` | Create (`expected_version: null`) or update (`expected_version: n`). Same-origin only. |
| `GET /api/me/locks` | Read-only: the squad that applied to each of the user's locked matchdays this season, with `carried_from_round_id` when a missed matchday used an earlier entry (no user id is accepted). |
| `GET /api/players/{id}/rounds` | Public, read-only: the player's official Sport5 points, participation and finality per captured matchday. |
| `GET /api/players/{id}/rounds/{round_id}` | Public, read-only: one matchday's official points and every Sport5 statistic (count and Sport5's own category points; `available: false` when Sport5 did not send it), per-match participation, `completeness`, finality and revision. `points` is null unless Sport5 sent it (`points_reported`); `participation_basis` says whether non-participation was reported by Sport5 or inferred from complete match sheets. |
| `GET /api/me/results` | Read-only: the signed-in user's own matchday results (squad source round, player contributions, substitutions, effective captain, total, status). |

`PUT` answers `422` with Hebrew issues when the squad breaks a rule (validated against the stored player
data: 15 distinct pool players, 11 starters in 1 GK / 3–5 DEF / 3–5 MID / 1–3 FWD, one substitute per
position, two different starting captains, the 120M budget and two players per club; a newly added player
Sport5 does not offer gives `player_unavailable`), `503 selection_unavailable` when a player is added while the
approved Sport5 selection is missing or invalid, `409` with the
current squad when another tab or device saved first (compare-and-set on `version`), and `423` when the
squad is locked. The rules are shared with the frontend through `shared/squad-validation-cases.json`.

**Lock and reopening** (server-enforced, Asia/Jerusalem, `app/services/squad_window.py`):
- a matchday locks at Sport5's transfer deadline, 30 minutes before its earliest kickoff, and stays locked
  throughout. Where Sport5 states the deadline of its current round (`exchangeEndDate`, stored as the
  season's `transfer_window_end`), it must equal that time, or the schedule is unverifiable;
- editing reopens at 08:00 on the calendar day after the last match actually finished (Sport5's
  confirmed end time), only once every match of every locked matchday is final, and never past the next
  matchday's lock. **This is the only deliberate difference from Sport5**, which reopens at 11:00;
- missing or inconsistent fixture data, or a Sport5 deadline that contradicts the fixtures, fails closed
  (`423`, Hebrew message).

## Matchday locks and transfers

**Rule source.** Transfer, substitution, deadline and stage rules follow Sport5's Fantasy Champions League
(season feed and FAQ), never UEFA Fantasy. The one approved exception is the 08:00 reopening (Sport5: 11:00).

**Deadlines** (Asia/Jerusalem, enforced by the server): a matchday locks 30 minutes before its earliest
kickoff (Sport5's deadline, checked against Sport5's stated `exchangeEndDate`) and stays locked throughout;
editing reopens at 08:00 on the day after its last match actually finished, once every result is final, and
never past the next matchday's lock. Missing, postponed or inconsistent fixture data keeps editing closed.
The frontend shows the server's times only; it derives the lead time from the server's kickoff and lock.

**Per-round entries** (`fantasy_teams.rounds`, Step 17D.5). Every save writes the current squad and
`rounds.<round_id>` of the matchday its window belongs to in ONE atomic MongoDB write: the full squad
(players, lines, bench slots, captain, vice-captain), the team `version`, `committed_at` (database clock),
the `deadline` the save was admitted for, and `source`. Repeated saves in a window replace that window's
entry; saves in later windows write later entries, so a locked entry is never touched again. There is no
snapshot job and no scheduler. The squad of a matchday is its entry, or the latest earlier entry committed
before its lock (carry-forward for missed matchdays); before a user's first entry there is none, so nobody
takes part in matchdays from before they joined. Entries are the record for future scoring, audits and
recalculation.

**Transfers** (`app/services/transfers.py`). The baseline is the squad of the most recent locked matchday
(`app/services/round_entries.py`). A transfer is
a player in the saved squad who is absent from it, so restoring a player costs nothing and starter/bench
moves and captaincy changes are free; repeated saves never move the baseline. The allowance per matchday
is Sport5's season value (`availableSubstitutions`, stored as `rules.substitutions_per_round`; 3 in season
12); exceeding it is refused (`422 transfer_limit_exceeded`, Hebrew message; no point deductions, no
rollover). If the season has no valid value, saves with transfers are refused (`423
transfer_rules_unavailable`) rather than guessed. Without a locked matchday squad a user is in initial
creation (unlimited changes until their first lock). A user who misses a matchday keeps their last saved
squad, carried forward, as the baseline. `GET /api/me/team` returns the server's `transfers` (mode, used, remaining, limit,
baseline); clients never send transfer counts.

**Stage transitions.** Sport5 allows unlimited transfers at the end of each stage, but its data has no
machine-readable stage boundaries (all rounds of a season share one stage id; knockout rounds differ only
by free-text titles). A window is unlimited (`mode: stage_transition`) only before a round listed in
`VERIFIED_STAGE_START_ROUNDS` (`app/services/transfers.py`), which is empty until boundaries are confirmed
with Sport5. `VERIFIED_LEAGUE_PHASE_ROUNDS` lists the confirmed league-phase matchdays (season 12: rounds
285–292). Before any other round (e.g. a knockout round added later) the per-matchday allowance still
applies, so nothing is blocked, but `transfers.stage_verified` is `false` and `rounds-check` prints a
non-blocking readiness warning until the stage rules are confirmed. Chips (including Sport5's "11 transfers" chip) are not implemented.

**Race safety.**
- Every save is one conditional MongoDB write with two guards evaluated by the database: the database
  clock (`$$NOW`) is before the deadline the save was admitted for, and the round's existing entry (if any)
  is still before its OWN recorded deadline. A save reaching the database after the lock is refused (`423
  deadline_passed`); an entry can never be rewritten after its deadline, whatever the schedule says later.
- A first save reserves a hidden placeholder (`version: 0`, no squad, no entries) and then activates it,
  with its first entry, in one such conditional write. Placeholders are never returned to users or counted
  as teams; a refused first save leaves only the placeholder, which a later first save activates.
- Moved schedules: the API records each matchday lock it observes while that matchday is in progress
  (`observed_round_locks`, written on first sight, no job; completed matchdays need none, since moving a
  finished match's kickoff already fails closed). If the schedule later places an observed lock in the
  future (e.g. a first match postponed after the deadline), saving fails closed. Markers are best effort for
  page loads (a failed marker write is logged; a failed read shows editing as unavailable) and strict for
  saves (any marker failure refuses the save). A Sport5 deadline that contradicts the fixtures
  also fails closed.
- Saving needs a verified deadline and round; without them it fails closed (`423 window_unavailable`).

### Operations

From `backend/`:

```bash
python -m app.cli rounds-check                     # read-only: schedule verified against Sport5? stage-rule readiness
python -m app.cli migrate-round-entries --dry-run  # one-off, read-only: which entries would be created
python -m app.cli migrate-round-entries            # one-off: create them (guarded, idempotent)
```

The migration gives teams saved before Step 17D.5 the entry of the matchday their current squad was saved
for: the first matchday that locks after its last save, only if that matchday has not locked yet (no
historical participation is created). Each write requires the same team version, no existing entry and
the database clock before that matchday's deadline; the current squad, version and timestamps are never
changed. Output shows a hashed team reference only. No scheduler is needed: locks need no job, and the
migration runs once. The old `squad_locks` and `matchday_locks` collections are no longer used (dropping
them is a separate, approved action).

### Official points and matchday scoring (Step 17E.2)

Sport5 is the only source of player fantasy points: nothing is reconstructed from match events for users.
`official_round_points` keeps, per season, round and player, Sport5's points, participation with its
evidence, whether Sport5 sent a stats row for that round (`stats_row`: present / absent / unknown), the
round's `statsData` exactly as sent (counts and Sport5's per-category points), per-match `hasPlayed`, the
source endpoint, capture time, `completeness`, finality and a revision; superseded versions go to
`official_round_point_revisions`. It is separate from the prediction data.

Participation is `played`, `did_not_play` or `no_data`, only from explicit Sport5 evidence: statsData
(`OpenLineup`/`SubstituteIn`), per-match `hasPlayed`, and the match sheets in `Leagues/Get`
(`GameCompositionModel`: starters, bench, substitutions). A player on no match sheet counts as
`did_not_play` only when every match of the round is finished and every club's sheet is present; a missing
stats row alone never does. Disagreeing sources give `no_data` (`conflict`). `completeness` is `complete`,
`partial` (participation known, points or statistics missing: fetched with a detail request) or `no_data`.

Sport5 has no finality flag. A record is `final` only when it is complete, every match of the round is
finished, and it was captured at or after 16:00 Israel time the day after the last match (Sport5's stated
update time); elapsed time never upgrades a stored record, and corrections after that are new revisions.

`matchday_results` (one per user, season and round, revisions in `matchday_result_revisions`) applies only
Sport5's team rules to the squad entry of that matchday (carry-forward included, nothing before a user's
first entry): starters' points, same-position bench substitutes for starters who did not play, captain x2
(negative points too), vice-captain x2 when the captain did not play. Missing points or unknown
participation give `incomplete` with no total. Scoring is a separate command and never affects the
transfer window.

```bash
python -m app.cli sync-round-points --round 290 --dry-run   # latest round: 2 Sport5 requests, no detail, writes nothing
python -m app.cli sync-round-points --round 290             # write (needs approval); detail capped at 100, 1 s apart
python -m app.cli score-round --round 290 --dry-run         # read-only results preview
python -m app.cli score-round --round 290                   # write matchday_results (needs approval)
```

For historical coverage, legacy official data handling and the opt-in `--include-match-details`
dry-run procedure, see the [historical player-data handoff](docs/historical-player-data-review.md).
Opening player details never fetches Sport5 or writes MongoDB.

## Documentation Map

- [Architecture and repository layout](#repository-layout), [REST API](#data-endpoints), and
  [configuration](#configuration) in this README describe the current application boundary.
- [Shared dataset/provenance](backend/app/services/prediction_dataset.py),
  [model contract](backend/app/prediction/interface.py), and
  [walk-forward evaluation](backend/app/prediction/backtest.py) contain the canonical dataset and
  prediction-infrastructure documentation.
- [Historical UEFA strength](backend/app/services/uefa_strength.py) documents preseason construction.
- [Event-Based report](docs/event-based-prediction.md): scoring expectations, position audit,
  strict/exploratory separation, diagnostics and measured ablations.
- [Gradient Boosting report](docs/gradient-boosting-prediction.md): feature policy, model versions,
  fixed experiments, all quality groups, history/matchday breakdowns and recommendation.
- [Matchday 5 prospective evaluation](docs/prospective-evaluation-md5.md): first strictly prospective,
  frozen-prediction comparison of all four models, with provenance, recommendations and errors.
- [Earlier roster/portrait audit](docs/step-12a1-audit-findings.md): historical investigation context,
  not a replacement for the current prediction status above.
