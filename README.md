# Fantasy League AI

Local, standalone UEFA Champions League fantasy football app built on public Sport5 fantasy data:
squad building, Sport5-equivalent scoring, match results and league screens, with a Hebrew (RTL) UI.
It runs locally only; there are no user accounts and nothing is deployed.

## Technology stack

- **Frontend:** Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4, Vitest
- **Backend:** Python, FastAPI, Pydantic / pydantic-settings, httpx, async PyMongo
- **Database:** MongoDB Atlas (database `fantasy_league`)
- **Data sources:** Sport5 fantasy API (public, read-only endpoints) and UEFA ten-season club
  coefficients captured from UEFA's public ranking page

## Implemented

- **Data ingestion (manual CLI):** Sport5 season sync (teams, players, prices, fixtures, results), past
  seasons reconstructed from fixtures/lineups/events, UEFA club coefficients and pre-season club strength.
- **Scoring engine:** reconstructs Sport5's per-player, per-match points from lineups and events and
  checks them against Sport5's official totals.
- **REST API:** read-only data endpoints served from MongoDB (see [Data endpoints](#data-endpoints)).
- **My Team** (`/`): pitch and bench view, player search and filters, squad validation (budget, club
  limit, formation), transfer counting and the transfer-window countdown. Drafts live in page memory
  only and are not saved to the server.
- **Matches** (`/matches`): fixtures and results by matchday, with per-match lineups, minutes and points.
- **Leagues** (`/leagues`): create/join forms (format validation and local preview only) and standings
  layout. No league data exists yet, so the page shows an unavailable state.
- **Rules** (`/rules`): squad, transfer, scoring and chip rules, with scoring values tested against the
  backend engine.

## Planned (not implemented)

- User accounts, authentication and saved squads
- League persistence (creating/joining real leagues, standings, invitations)
- Player point predictions and squad optimization
- Rules still to be decided: captain/vice-captain multiplier, chip effects, extra-transfer penalties,
  tie-breakers
- Deployment

## Repository layout

```
backend/    FastAPI + Pydantic (Python)
  app/scoring/   Sport5 scoring reconstruction (pure computation, no network)
  app/ingestion/ Sport5 API client, raw payload schemas, normalization
  app/services/  Sport5 fetch service, sync, and database queries for the API
  app/repositories/ MongoDB access (collections, indexes, upserts)
  app/cli.py     Manual commands (python -m app.cli sync)
  app/models/    Normalized models returned by the API
  scripts/       Manual checks against the live Sport5 API (validate_current_season.py, verify_reconstruction.py)
  tests/
frontend/   Next.js (App Router, TypeScript, Tailwind CSS)
docs/
```

## Requirements

- Python 3.12+ (developed on 3.14)
- Node.js 20.9+ (developed on 24)

## Backend (PowerShell)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env    # then set MONGODB_URI in .env
uvicorn app.main:app --reload --port 8000
```

Health check: <http://localhost:8000/api/health> returns `{"status":"ok"}` (works without a database).

### MongoDB Atlas

1. Create a cluster and a database user with read/write access to the `fantasy_league` database.
2. Under Network Access, allow your current IP address.
3. Copy the `mongodb+srv://...` connection string into `backend/.env` as `MONGODB_URI` (never commit it).

### Synchronize Sport5 data

Manual, from `backend/` (4 read-only Sport5 requests; per-player detail is not fetched):

```powershell
python -m app.cli sync --dry-run   # fetch and validate only, no database needed
python -m app.cli sync             # upsert the current season into MongoDB
```

Everything is fetched and validated before writing; a failed run leaves stored data unchanged and is
safe to re-run. Each sync also reconstructs every completed match of the season with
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

Prediction dataset (shared by all prediction algorithms; no models yet). One feature row per season,
round and player, built only from fixtures that kicked off before the round's first kickoff (checked on
every row), and target rows kept in a separate collection with quality labels
(`official`, `reconstructed_validated_rules`, `reconstructed_rules_unverified`, `provisional_assumed_position`,
`no_appearance`, `unavailable`). Unknown positions, prices and availability stay empty unless a
pre-cutoff Sport5 pool snapshot exists:

```powershell
python -m app.cli dataset --season-id 8 --round-index 10 --limit 5   # read-only report + preview
python -m app.cli dataset --write                                    # store version pd_v1 in prediction_features / prediction_targets
```

Walk-forward backtesting (`backend/app/prediction/`): every completed matchday is predicted by models
fitted only on matchdays whose results were known before its first kickoff, then scored against
its targets (verified and historical rules-unverified targets reported separately; provisional,
unavailable and doubtful no-appearance targets excluded). Registered models live in
`backend/app/prediction/registry.py`: two framework test dummies, Algorithm 1 Weighted Average + UEFA
(version 1.0: `wa_uefa`, `wa_no_uefa`, `wa_uefa_calibrated`, a k/beta grid; version 1.1: `wa_uefa_v1_1` with
appearance probability and previous-season shrinkage, plus its `wa11_*` ablations), Algorithm 2 Recent Form + UEFA
(`rf_uefa_v2_0` and its `rf_v2_*` experiments: EWMA of reliable current-season points, same appearance model) and
isolated `EXP_*` experiments:

```powershell
python -m app.cli backtest --json report.json   # read-only; add --write to store the report in backtest_runs
```

Check reconstruction against Sport5 (read-only; 3 list requests plus a small per-player sample):

```powershell
python scripts/verify_reconstruction.py 8
```

### Data endpoints

Served from MongoDB only (no live Sport5 fallback):

| Endpoint | Returns |
| --- | --- |
| `GET /api/seasons/current` | Most recently synced season, squad rules, rounds, transfer window |
| `GET /api/teams` | Teams |
| `GET /api/players?team_id=&position=GK\|DEF\|MID\|FWD` | Players in the current pool with prices, positions and official season points |
| `GET /api/players/{player_id}` | Player with synced per-round official points and upcoming fixtures |
| `GET /api/fixtures?round_id=&team_id=&upcoming=` | Fixtures and results |
| `GET /api/fixtures/{fixture_id}` | One fixture with per-player lineups, minutes and points (`404` if unknown) |

`503` when `MONGODB_URI` is unset, the database is unreachable, or no sync has run yet; `500` for other
database errors. Interactive docs: <http://localhost:8000/docs>.

Run the tests (from `backend/`, with the virtual environment active):

```powershell
python -m unittest discover -s tests -t .
```

## Frontend (PowerShell)

```powershell
cd frontend
npm install
copy .env.example .env.local    # optional; defaults to http://localhost:8000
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
| `NEXT_PUBLIC_API_BASE_URL` | `frontend/.env.local` | `http://localhost:8000` |

`NEXT_PUBLIC_*` values are inlined at build time; rebuild the frontend after changing them.

Start from `backend/.env.example` and `frontend/.env.example`. `.env` files, `backend/data/` (captured
UEFA snapshots) and local tooling folders are git-ignored; never commit connection strings or credentials.
