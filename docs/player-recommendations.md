# Recommended players ("שחקנים מומלצים")

The Add Player panel shows up to five recommended players above the regular list for the clicked slot. It is a
selection assistant: the user still chooses, and a chosen card goes through the panel's own add action, the same one
the regular list and the player sheet use. Nothing is added automatically, and nothing about the model's values is
shown or sent to the browser.

## The model

| | |
|---|---|
| Registry name | `gb_v4_two_stage_historical_labels_v1` (`app/prediction/registry.py`) |
| Research identifier | `gb_v4_two_stage__historical_labels_v1` (`ResearchGB("gb_v4_two_stage", "historical_labels_v1")`) |
| Code | `app/prediction/historical_labels.py` (`TwoStageHistoricalLabels`) |
| Version | `4.0+3b6044c7e6+historical_labels_v1` (algorithm, Two-Stage configuration fingerprint, label policy) |
| Research sources | `research/shared-feature-audit` 0daf2a9 (`feature_audit.relabel`), `research/final-historical-features` b1d0e8a (`ResearchGB`), `research/player-recommendation` a406fb8 (benchmark) |

It is the registered `gb_v4_two_stage` configuration, unchanged (features, hyperparameters, `random_state=0`, the
appearance model), refitted on corrected regression labels (historical_labels_v1). Past-season fantasy points depend on
the player's fantasy position whenever he scored or kept a clean sheet, so the original models train only on the
position-independent subset; 256 of the 258 historical performances worth 10+ points were excluded. The correction
labels those past-season appearances with the player's provisional points under his current pool position (assumed
stable across seasons, as confirmed by the product owner) and drops the past-season regression rows of players without
one. Appearance labels and season-12 labels are unchanged.

Not included: `verified_points_features_v1`, position calibration, the availability gate, ensembles, Event v4
changes. The four original models (`wa_uefa_v1_1`, `gb_v4`, `gb_v4_two_stage`, `event_v3`) and the squad optimizer
are unchanged.

### Artifact provenance and reproducibility

Like every model in this project, the model has no stored binary: the fit is deterministic, and its outputs are what
gets stored or used. The ported class was checked against the research outputs before integration (read-only, run
from the `research/player-recommendation` worktree's replay code against the ignored research table
`freezes/recommendation_20261210/prediction_tables.json`, model `gb_v4_two_stage+L`):

| Matchday | Round | Players | Identical | Max abs. difference |
|---|---|---|---|---|
| MD1 | 285 | 1,023 | yes | 0.0 |
| MD2 | 286 | 1,023 | yes | 0.0 |
| MD3 | 287 | 1,023 | yes | 0.0 |
| MD4 | 288 | 1,023 | yes | 0.0 |
| MD5 | 289 | 1,030 | yes | 0.0 |
| MD6 | 290 | 1,034 | yes | 0.0 |

MD1–MD4 are reference walk-forward replays, MD5–MD6 capture-mode replays of the original freezes. The evaluation scope
stays MD1–MD6; no later matchday is used for research or validation.

## Predictions for the upcoming matchday

`app/services/recommendation_predictions.py` makes them exactly like a prospective freeze (`build_freeze`), for this
model only, in memory: the round's latest pool capture before its deadline, features built from data before the
round's cutoff, training on matchdays completed before the prediction time, and the approved Sport5 selection. Nothing
is written to MongoDB or `freezes/`. A build takes about 30 seconds in a worker thread with its own event loop and
database client, so the API keeps serving meanwhile. One build runs at a time: concurrent requests wait for it and
share its result. With `RECOMMENDATIONS_WARM_UP` (on by default) it starts in the background 15 seconds after
start-up, and only while squads can be edited for the upcoming matchday (the endpoint's own gate), so a locked
window or a quick `--reload` restart builds nothing. A table is reused while:

- it is for Sport5's current round and that round's deadline has not passed (no prediction is made or served after
  the deadline, so nothing after the lock can leak in);
- the round's latest pool capture and the approved selection snapshot are unchanged;
- it is at most 6 hours old;
- its model block is the selected model: name, `+historical_labels_v1` version, Two-Stage configuration fingerprint,
  label policy, no feature policy.

If inference fails or the check fails, the recommendations are unavailable; there is no fallback to another model or
to an older table. The failure is remembered for 5 minutes for the same inputs, so waiting and later requests answer
"unavailable" at once instead of each starting another build; new inputs (pool capture, selection, round) retry at
once. The regular player list never depends on any of this.

## Eligibility and ranking

`POST /api/recommendations` with the current draft (after any removal) and the clicked slot. It is public (guests
build drafts too) and read-only. Positions, prices, clubs and pool membership come from stored data, never from the
client. A candidate must:

- be in the season's pool and selectable in the approved Sport5 selection, with a position and a price;
- play the slot's position, and not already be in the squad;
- fit: a bench slot must be empty; a pitch slot needs room in the XI and in the line, with every line minimum still
  reachable;
- cost no more than the budget minus the current squad's cost;
- come from a club with fewer than `max_players_per_team` squad players (Sport5's per-stage value, through
  `SquadRules.from_season`);
- keep the squad completable: some legal formation (from the line limits: 3-4-3 … 5-4-1) and some set of pool players
  fill every remaining starter and bench slot within the remaining budget and the club limits (exact cheapest
  completion; a small integer program decides the rare cases the greedy bounds do not).

Legal candidates with a prediction are ranked by expected points, highest first, ties by player id; at most five. The
window must be open. Transfer limits are counted on save, as for the regular list.

Response (no model values):

```json
{"status": "ok", "round_id": 291, "players": [
  {"player_id": 1440, "name": "…", "team_id": 143, "club": "…", "position": "FWD", "price": 15000000.0}]}
{"status": "unavailable", "reason": "window_locked", "players": []}
```

## Frontend

`components/players/RecommendedPlayers.tsx` (cards and states) and `lib/recommendations.ts` (request, ordering and the
double-press guard), wired into `AddPlayersPanel`. One request per panel (per draft and slot). Each card is one button
with the portrait from the existing pipeline (`PlayerPortrait`, with its silhouette fallback), name, club, position and
price. States: loading, up to five, fewer, none, unavailable; the regular list below works in every state. A rejected
addition shows the panel's usual error.
