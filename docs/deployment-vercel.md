# Deploying to Vercel Hobby (temporary evaluation site)

A temporary, unlisted site for a few academic evaluators, at no cost. Nothing here deploys anything by itself:
every step below is done by hand in the Vercel, Google Cloud and Atlas dashboards. Never put a real credential or
connection string in this file, in `vercel.json` or in the repository.

## How it is laid out

One Vercel project, one public HTTPS origin. The root `vercel.json` defines two Vercel Services (beta, available
on every plan including Hobby):

| Service    | Root        | Runtime | Reachable |
|------------|-------------|---------|-----------|
| `frontend` | `frontend/` | Next.js 16, Node 24 (`frontend/package.json` `engines`) | every path except `/api/*` |
| `backend`  | `backend/`  | FastAPI `app.main:app`, Python 3.14 (`backend/.python-version`), `backend/requirements.txt` | only through `/api/*` |

- `/api/*` reaches FastAPI with its full path, so `/api/auth/google/callback` stays
  `/api/auth/google/callback`. The browser, the session cookie and the Google callback all use one origin, so
  the existing same-origin checks and `SameSite=Lax` cookies work unchanged.
- The backend has no public URL of its own. On Vercel the Next.js `/api` proxy is switched off (Vercel sets
  `VERCEL=1` at build time), so the site never calls `localhost`.
- Sessions, squads, leagues and request counters live in MongoDB, so every function instance shares them.
- Only the **Production** deployment can open the database. On any other Vercel environment (`VERCEL_ENV` is
  `preview` or `development`) the backend creates no MongoDB client at all, even if a connection string reaches
  it, so a Preview built from an unreviewed branch can neither read nor change production data.
- There are no cron jobs, background workers or scheduled syncs. Sport5 synchronization and official scoring
  stay manual, run locally with `python -m app.cli`, as before.

### What differs on Vercel (automatic, from `VERCEL=1`)

- UEFA portraits are served as locally: the mapping file `backend/data/uefa/player_portraits/season_12.json`
  ships in the function bundle (only `backend/tests/**` and `backend/scripts/**` are left out). Players without a
  usable UEFA portrait show their Sport5 photo, then a silhouette. See "Data and licensing" below.
- No recommendation warm-up at startup. Without the shared cache, every new function instance builds the
  predictions on its first recommendations request (about 45 s and about 1.1 GB peak locally, more on one vCPU)
  and keeps them for up to 6 hours. `maxDuration` is 300 s, the Hobby maximum.
- Optional shared prediction cache (`RECOMMENDATIONS_SHARED_CACHE=true`, off by default): the first instance
  that builds the predictions publishes them to the `recommendation_prediction_cache` collection, and every other
  instance reads them in about 0.1 s instead of building. Only the squad-independent table (player id -> expected
  points of the selected model) is shared; every request still filters and ranks its own draft and slot. A table
  is reused only for the same round, deadline, pool capture, selection snapshot and model configuration, and
  never after the deadline. For 6 hours it is used as is. After that it stays valid until the deadline only if,
  when it was built, every earlier match had finished (so time alone cannot change the training data), and an
  input stamp still matches: the document count, newest `synced_at` and newest `_id` of every collection the
  build reads, re-checked at most every 5 minutes (about 0.6 s; up to about 4 s on a fresh connection). Any sync,
  dataset build or pool capture changes the stamp, and the next request rebuilds. Concurrent instances wait for
  one build (a lease document), a failed build is shared for 5 minutes, and documents expire through a TTL index.
  Turning it on lets the API write that one collection (one table per round and inputs, plus a short-lived lease).
- Prepare the table before an evaluation session, from a computer with the production `MONGODB_URI` in
  `backend/.env` (the cache must be on in Vercel for the site to read it):

  ```powershell
  cd backend
  .venv\Scripts\python -m app.cli precompute-recommendations
  .venv\Scripts\python -m app.cli precompute-recommendations --publish
  ```

  The first is a dry run: it builds the table in memory (about 30 s) and writes nothing. `--publish` runs the
  endpoint's own path (same gate, key, lease and builder) and writes only `recommendation_prediction_cache`; it
  reads the document back and fails unless it matches. It refuses outside an open transfer window or without an
  approved selection, and does not rebuild a table that is already published and valid. After that, the first
  request on a new instance takes about 3 s (measured locally against Atlas) instead of about 30–45 s.
- Rate limits are on, counted in the `rate_limits` collection, which a TTL index (created on first use) cleans
  up automatically. Callers are stored only as keyed hashes:

  | Action | Limit | Counted per |
  |---|---|---|
  | Sign-in start | 20 per 10 minutes | IP address |
  | Recommendations | 30 per minute | IP address |
  | League join | 10 per 10 minutes | signed-in user |
  | League creation | 10 per hour | signed-in user |

- FastAPI's interactive docs and OpenAPI schema are not published.
- Every response carries `X-Robots-Tag: noindex, nofollow`, `/robots.txt` disallows everything, and `/privacy`
  describes what is stored.

## 1. Before the first deployment

1. **Back up Atlas.** Take a `mongodump` of the app database and keep it outside the repository.
2. **Create an Atlas database user for Vercel** (Atlas → Database Access): its own username and a long random
   password, role `readWrite` on the app database only (`fantasy_league`). Do not reuse your personal user.
3. **Allow Vercel to connect** (Atlas → Network Access): Vercel Hobby has no fixed outbound IP addresses (Static
   IPs are a paid Pro/Enterprise feature), so add `0.0.0.0/0`. The dedicated user and its strong password are
   what protect the database. Remove this entry when the evaluation ends.
4. **Create a production Google OAuth client** (Google Cloud → APIs & Services → Credentials → Create
   credentials → OAuth client ID → Web application). Its redirect URI is added in section 3, once the
   production domain is known. Keep the existing local client for development.
5. **Generate a new session secret** of 32+ random characters, used nowhere else, for example with
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

## 2. Deploy

1. Merge the reviewed branch into `main` (Vercel's production branch).
2. In Vercel: **Add New → Project → Import** the GitHub repository.
   - **Root Directory**: the repository root (leave it empty). Do not choose `frontend/` or `backend/`.
   - **Framework Preset**: **Services** (detected from `vercel.json`). Do not override the build commands: each
     service has its own.
3. Before deploying, open **Environment Variables** and add the variables below. For **each** one, tick
   **Production** only and untick **Preview** and **Development** (Vercel ticks all three by default):

   | Name | Value | Secret? |
   |------|-------|---------|
   | `MONGODB_URI` | the connection string of the Vercel Atlas user | **yes** |
   | `MONGODB_DATABASE` | `fantasy_league` | no |
   | `APP_BASE_URL` | `https://<VERCEL_DOMAIN>`, the production domain, no trailing slash | no |
   | `GOOGLE_CLIENT_ID` | the production OAuth client id | no |
   | `GOOGLE_CLIENT_SECRET` | the production OAuth client secret | **yes** |
   | `SESSION_SECRET` | the new random value from step 1.5 | **yes** |

   Mark the secret ones as **Sensitive**. Optional: `GOOGLE_REDIRECT_URI` (defaults to
   `{APP_BASE_URL}/api/auth/google/callback`), `MONGODB_TIMEOUT_MS`, `SESSION_TTL_DAYS`.
   Optional, after approving its database writes: `RECOMMENDATIONS_SHARED_CACHE` = `true` (see above).
   Do not set `API_PROXY_TARGET`, `COOKIE_SECURE` (automatic over https), `UEFA_PORTRAITS_ENABLED`,
   `RATE_LIMITS_ENABLED`, `RECOMMENDATIONS_WARM_UP` or `VERCEL` (Vercel sets it).
4. **Deploy.** The first deployment of a new project goes to Production.
5. If the production domain differs from the `APP_BASE_URL` you entered, correct the variable and
   **Redeploy** (Deployments → ⋯ → Redeploy): the backend reads it at startup.

### Keep Previews away from production data

Once the repository is connected, every push to a branch other than `main` creates a Preview deployment, and
every push to `main` deploys Production. Three layers keep Previews isolated:

1. **Production-only variables.** `MONGODB_URI`, `GOOGLE_CLIENT_SECRET` and `SESSION_SECRET` exist only in the
   Production environment, so a Preview never receives them. Check under Settings → Environment Variables
   that each row shows only "Production". Never add them to Preview, and never use "All Environments".
2. **Code guard.** Even if a secret were added to Preview by mistake, the backend refuses to open MongoDB
   outside Production (`Settings.database_allowed`). A Preview shows the site with "data unavailable" errors;
   it cannot write anything, and a failed Preview build never runs at all.
3. **No sign-in.** Preview host names are not registered with Google, and without `SESSION_SECRET` sign-in is
   refused anyway.

To stop Previews entirely, push nothing but `main` during the evaluation, or, once Production works,
disconnect Git (Settings → Git → Disconnect): the current Production deployment keeps running, and nothing
new deploys until you reconnect.

## 3. Connect Google sign-in

1. In the production OAuth client, add the **Authorized redirect URI**
   `https://<VERCEL_DOMAIN>/api/auth/google/callback`. No JavaScript origins are needed.
2. OAuth consent screen: scopes stay `openid`, `email`, `profile` (non-sensitive). Either keep it in
   **Testing** and add each evaluator's Google account under **Test users**, or publish it **In production**
   (no Google verification is needed for these scopes; an unverified-app notice may show). Set the privacy
   policy URL to `https://<VERCEL_DOMAIN>/privacy`.

## 4. Verify the deployment

On the production domain:

1. `/` loads, and `/privacy` shows the Hebrew privacy page.
2. `/robots.txt` shows `Disallow: /`.
3. `/api/health` returns `{"status":"ok"}`.
4. Response headers (browser dev tools → Network) include `X-Robots-Tag: noindex, nofollow`,
   `X-Frame-Options: DENY` and `X-Content-Type-Options: nosniff`, on pages and on `/api/health`.

Then test authentication and leagues with two Google accounts (the second can be in a private window):

5. Sign in with Google: you return to the site, signed in. The `fl_session` cookie is `HttpOnly`, `Secure` and
   `SameSite=Lax`.
6. Build a squad and save it: the first save asks for a team name, which is permanent.
7. Open recommendations for an empty position. Without a prepared table, the first request after a deployment
   (and, without the shared cache, the first on each new instance) can take about a minute; with the shared
   cache, run `precompute-recommendations --publish` (or open them once) before an evaluation session so the
   table is ready for everyone; later ones about a second.
8. Create a private league and copy its invitation link.
9. With the second account, open the link, sign in, save a named squad and join the league.
10. Both accounts see the league standings, and player and captain points match the official rules.
11. On a phone, the RTL layout fits without sideways scrolling.

Logs: Vercel → Project → **Logs** (filter by the `backend` service for API errors).

## 5. Roll back a failed deployment

- **Instant Rollback** (on Hobby, to the immediately previous production deployment): Project → Overview → the
  Production Deployment card → **Instant Rollback** → choose the deployment → **Continue** → **Confirm
  Rollback**. Later, promote a newer deployment to leave the rollback.
- A wrong environment variable: fix it under **Settings → Environment Variables**, then **Redeploy**.
- A bad code change: revert the commit on `main` and push; Vercel deploys the revert.
- If sign-in fails, check that `APP_BASE_URL` matches the production domain exactly and that the Google client
  has the matching redirect URI.

## 6. Optional: restrict who can open the site

Vercel Authentication can protect the production domain on Hobby: **Settings → Deployment Protection →
Vercel Authentication → All Deployments**. Every visitor then needs a Vercel account with access, which is
usually too much for outside evaluators, so the default is to leave it off and rely on Google sign-in.

## Speed: function region

Every recommendations request reads the season, fixtures and the 2.2 MB player list from Atlas (about 1.3 s
from Israel), and a prediction build reads much more. Put the functions in the Vercel region closest to the
Atlas cluster (Settings → Functions → Function Region; Atlas shows the cluster's region on its overview).

## 7. Limits and cost

Hobby is free and never bills: when a monthly allowance is used up, Vercel pauses the project instead. The
allowances that matter here are 1 million function invocations, 4 hours of Active CPU and 100 GB of data
transfer. A recommendations build costs roughly 15–30 s of CPU per new instance; a few evaluators stay far
below the limits. Function responses are capped at 4.5 MB; the largest API response (`/api/players`) is about
2.2 MB.

## 8. After the evaluation: disable and remove

1. **Disable quickly**: Settings → Deployment Protection → Vercel Authentication → **All Deployments**. The site
   then requires a Vercel login.
2. **Remove**: Project → **Settings → General → Delete Project**. This deletes its deployments, logs and
   environment variables.
3. **Google**: delete the production OAuth client.
4. **Atlas**: delete the Vercel database user, remove `0.0.0.0/0` from Network Access, and drop the
   `rate_limits` collection. If evaluators asked for their data to be deleted, remove their users, sessions,
   teams and league memberships.
5. **GitHub**: if Vercel's GitHub App was installed only for this, remove the repository from it (GitHub →
   Settings → Applications → Vercel → Configure).

## Data and licensing

- The hosted site shows UEFA portraits: browsers load them from `img.uefa.com` using the mapping (no images are
  stored). UEFA's General Terms (§6.2) allow its content for personal viewing on UEFA's own platforms only, so
  showing them on a public site needs UEFA's permission; this is the owner's decision. To turn them off, set
  `UEFA_PORTRAITS_ENABLED=false` and redeploy (Sport5 photos are shown instead).
- The site shows Sport5 data and loads Sport5 images (player photos, club logos and shirts) directly from
  `www.sport5.co.il`. Sport5's terms forbid copying or redistribution without prior written consent.
  `noindex` and a small audience do not change that: decide on it before deploying, and keep the site
  temporary and unlisted.

## Not verifiable before the first real deployment

- The Services build itself (Services is beta), and whether `excludeFiles` paths are read from the project root
  or the service root (both forms are listed).
- Whether `backend/.python-version` is read from the service root. If Vercel falls back to its default
  (Python 3.12), the code and every pinned dependency also work there.
- Cold-start and build times on Vercel's single vCPU.
