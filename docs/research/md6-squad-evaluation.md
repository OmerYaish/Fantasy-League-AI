# Matchday 6 legal-squad evaluation (season 12, round 290)

This is the second strictly prospective evaluation. Squads were built from predictions frozen before the Sport5 deadline, then scored after all fixtures were final. The freeze file and the JSON reports stay in the private `freezes/` folder and are not committed.

## Provenance

- **Freeze:** `freezes/freeze_s12_r6_20261208T111514+0200_8666a422fb64.json`
  - Frozen 2026-12-08 11:15:14 Israel time. The Sport5 deadline was 19:15, verified live; first kickoff 19:45.
  - payload SHA-256 `8666a422fb64eec01af8734ecb723f5dda88f7d07b53ba73d635fc050285b01e`
  - file SHA-256 `3aa55368c85a9ac9ff8c96163825484b5eeadf2e4b32c503fa5ada66c7e56d08`
  - Both hashes were re-verified before and after the evaluation.
- **Code:** commit `d585d4416600abfe606b823417ad40603a65d324`, clean.
  - Models: wa_uefa_v1_1 1.1+faf3261f52, gb_v4 4.0+4cd8979b56, gb_v4_two_stage 4.0+3b6044c7e6 and event_v3 (strict) 3.0+9346222839. These are identical to matchday 5.
  - The evaluation ran from the same commit.
  - The results sync ran from `main` at `0cc018a`. That version only adds per-round stat breakdowns; the points and reconstruction logic are unchanged.
- **Snapshot:** pool capture `d1bc96287668a3cfcfe01c47b8f2cd92`, taken 11:13:39 Israel time.
- **Eligibility:** approved Sport5 selection `s12_r290_20261204T192432Z_65f96c5e`, with 1,034 selectable players.
- **Training:** pd_v1 plus matchday 5, rebuilt in memory at its own cutoff, for 29,205 targets. No matchday 6 information was used.
- **Reports** (private, in `freezes/`): `md6_evaluate_freeze.json` (individual metrics), `md6_squads.json` (squads, formations, hindsight) and `md6_summary.json` (this comparison).

## Results completeness

All 18 fixtures are final; the last kickoff was 2026-12-09 22:00. Every one of the 1,034 frozen players has a verified result:

- 549 appeared with official points, 39 of them scoring exactly 0;
- 485 did not appear: 453 with no match record and 32 with an official row showing no appearance;
- no player appeared with unknown points, and no non-appearance carries points;
- one player appeared outside the frozen population and is not part of any evaluation.

The results sync left all protected data byte-identical: pd_v1 (29,594 features, 27,570 targets), both pre-deadline round-290 captures and round 289's captures.

## Individual prediction accuracy

This measures each player's frozen expected points against their actual points, where a non-appearance counts 0. Top-11 is an **unrestricted** ranking with no budget, club or position rules; it is not a legal squad. The Top-11 oracle is 134 points.

**Common population (819 players predicted by all four models; primary):**

| Model | MAE | RMSE | Spearman | Top-5 | Top-10 | Top-11 |
|---|---:|---:|---:|---:|---:|---:|
| gb_v4 | 1.370 | 2.225 | 0.417 | 27 | 52 | 58 |
| event_v3 | 1.366 | 2.295 | 0.386 | 25 | 38 | 44 |
| gb_v4_two_stage | 1.403 | 2.224 | 0.422 | 19 | 31 | 33 |
| wa_uefa_v1_1 | 1.362 | 2.250 | 0.436 | 15 | 31 | 36 |

**Own populations:**

| Model | Players | Coverage | Abstentions | MAE | RMSE | Spearman |
|---|---:|---:|---:|---:|---:|---:|
| gb_v4 | 1034 | 1.000 | 0 | 1.120 | 1.993 | 0.541 |
| event_v3 | 1034 | 1.000 | 0 | 1.106 | 2.054 | 0.520 |
| gb_v4_two_stage | 1034 | 1.000 | 0 | 1.135 | 1.991 | 0.544 |
| wa_uefa_v1_1 | 819 | 0.792 | 215 | 1.362 | 2.250 | 0.436 |

wa_uefa_v1_1 abstains for 215 players it has no basis to predict, which is why the common population is 819.

## Legal-squad results (primary product metric)

The rules are the league phase's: budget 120.0M, at most 2 players per club across all 15, one of the seven legal formations, and one substitute per position. The objective maximizes the starting XI's frozen predicted ordinary points. Scoring applies automatic substitutions with no captain ×2 and no chips. Captain (C) and vice-captain (V) are labels only.

Each model's own population produced the identical squad.

| Rank | Model | Formation | Predicted XI | Actual XI | Activated subs | **Actual total** | Cost | Max per club | Regret vs 129 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | gb_v4 | 3-4-3 | 39.60 | 38 | 0 | **38** | 120.0M | 2 | 91 |
| 2 | event_v3 | 3-5-2 | 41.16 | 32 | 0 | **32** | 120.0M | 2 | 97 |
| 3 | gb_v4_two_stage | 3-4-3 | 41.20 | 30 | 0 | **30** | 119.0M | 2 | 99 |
| 4 | wa_uefa_v1_1 | 3-4-3 | 39.79 | 25 | 5 | **30** | 120.0M | 2 | 99 |

gb_v4_two_stage and wa_uefa_v1_1 tie at 30 points.
Every squad passed the independent legality check: 15 distinct players, 11 starters, one substitute per position, cost within 120M and at most 2 per club.

Squad overlap (squad / starting XI): event_v3–gb_v4 2/2; event_v3–gb_v4_two_stage 3/2; event_v3–wa_uefa_v1_1 2/1; gb_v4–gb_v4_two_stage 10/8; gb_v4–wa_uefa_v1_1 2/1; gb_v4_two_stage–wa_uefa_v1_1 3/1.

### gb_v4 — 38 points (3-4-3, 120.0M)

Predicted XI 39.60. Actual XI 38 plus activated substitutes 0. Automatic substitutions: none (every starter played).

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Uğurcan Çakır | Galatasaray | 6.0M | 3.17 | yes | 0 |
| XI | DEF | Davinson Sánchez | Galatasaray | 6.0M | 3.28 | yes | -1 |
| XI | DEF | Fredrik Sjøvold | Bodø/Glimt | 6.0M | 3.25 | yes | -1 |
| XI | DEF | Marcos Llorente | Atlético Madrid | 8.0M | 3.24 | yes | 2 |
| XI | MID | Vitinha (V) | Paris Saint-Germain | 8.0M | 3.78 | yes | 5 |
| XI | MID | Mason Greenwood | Fenerbahçe | 10.0M | 3.65 | yes | 7 |
| XI | MID | Sondre Fet | Bodø/Glimt | 6.0M | 3.62 | yes | 2 |
| XI | MID | Fede Valverde | Real Madrid | 8.0M | 3.55 | yes | 5 |
| XI | FWD | Kylian Mbappé (C) | Real Madrid | 15.0M | 4.84 | yes | 11 |
| XI | FWD | Julián Álvarez | Atlético Madrid | 12.0M | 3.70 | yes | 2 |
| XI | FWD | Nicolò Tresoldi | Club Brugge | 9.0M | 3.51 | yes | 6 |
| Sub | GK | Lukas Jungwirth | LASK | 4.0M | 2.22 | no | — |
| Sub | DEF | Archie Brown | Fenerbahçe | 6.0M | 2.91 | yes | 3 |
| Sub | MID | Alexis Mac Allister | Liverpool | 7.0M | 3.22 | yes | 2 |
| Sub | FWD | Rasmus Højlund | Napoli | 9.0M | 3.36 | yes | 5 |

### event_v3 — 32 points (3-5-2, 120.0M)

Predicted XI 41.16. Actual XI 32 plus activated substitutes 0. Automatic substitutions: none (every starter played).

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | David Raya | Arsenal | 9.0M | 2.90 | yes | -1 |
| XI | DEF | Dayot Upamecano | Bayern München | 9.0M | 3.55 | yes | -2 |
| XI | DEF | Gabriel | Arsenal | 9.0M | 3.23 | yes | -1 |
| XI | DEF | Álex Grimaldo | Atlético Madrid | 9.0M | 3.07 | yes | 8 |
| XI | MID | Raphinha (C) | Barcelona | 14.0M | 5.77 | yes | 7 |
| XI | MID | Anthony Gordon (V) | Barcelona | 9.0M | 4.56 | yes | 2 |
| XI | MID | Lennart Karl | Bayern München | 7.0M | 3.88 | yes | 7 |
| XI | MID | Jens Petter Hauge | Bodø/Glimt | 8.0M | 3.19 | yes | 2 |
| XI | MID | Sondre Fet | Bodø/Glimt | 6.0M | 3.01 | yes | 2 |
| XI | FWD | Julián Álvarez | Atlético Madrid | 12.0M | 4.13 | yes | 2 |
| XI | FWD | Erling Haaland | Manchester City | 15.0M | 3.88 | yes | 6 |
| Sub | GK | Alberto Brignoli | AEK Athens | 3.0M | 1.64 | no | — |
| Sub | DEF | Ivan Dibango | LASK | 3.0M | 2.66 | yes | 0 |
| Sub | MID | Saša Horvat | LASK | 3.0M | 1.58 | yes | 2 |
| Sub | FWD | Erik Botheim | Viking | 4.0M | 2.04 | yes | 2 |

### gb_v4_two_stage — 30 points (3-4-3, 119.0M)

Predicted XI 41.20. Actual XI 30 plus activated substitutes 0. Automatic substitutions: none (every starter played).

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Uğurcan Çakır | Galatasaray | 6.0M | 3.62 | yes | 0 |
| XI | DEF | Davinson Sánchez | Galatasaray | 6.0M | 3.62 | yes | -1 |
| XI | DEF | Fredrik Bjørkan | Bodø/Glimt | 6.0M | 3.52 | yes | -1 |
| XI | DEF | Fredrik Sjøvold | Bodø/Glimt | 6.0M | 3.47 | yes | -1 |
| XI | MID | Fede Valverde | Real Madrid | 8.0M | 3.89 | yes | 5 |
| XI | MID | Alexis Mac Allister | Liverpool | 7.0M | 3.63 | yes | 2 |
| XI | MID | Anthony Gordon | Barcelona | 9.0M | 3.59 | yes | 2 |
| XI | MID | Vitinha | Paris Saint-Germain | 8.0M | 3.51 | yes | 5 |
| XI | FWD | Kylian Mbappé (C) | Real Madrid | 15.0M | 4.95 | yes | 11 |
| XI | FWD | Julián Álvarez (V) | Atlético Madrid | 12.0M | 3.92 | yes | 2 |
| XI | FWD | Nicolò Tresoldi | Club Brugge | 9.0M | 3.48 | yes | 6 |
| Sub | GK | Jan Oblak | Atlético Madrid | 8.0M | 2.90 | yes | 2 |
| Sub | DEF | Archie Brown | Fenerbahçe | 6.0M | 3.32 | yes | 3 |
| Sub | MID | Scott McTominay | Napoli | 9.0M | 3.39 | yes | 3 |
| Sub | FWD | Erik Botheim | Viking | 4.0M | 2.91 | yes | 2 |

### wa_uefa_v1_1 — 30 points (3-4-3, 120.0M)

Predicted XI 39.79. Actual XI 25 plus activated substitutes 5. Automatic substitutions: DEF: Carlos Augusto → Stavros Pilios, MID: Fabián Ruiz → Fede Valverde.

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Nikita Haikin | Bodø/Glimt | 6.0M | 2.50 | yes | -1 |
| XI | DEF | Carlos Augusto | Inter | 7.0M | 3.59 | no | — |
| XI | DEF | Ronald Araújo | Liverpool | 7.0M | 3.35 | yes | 1 |
| XI | DEF | Kasper Jørgensen | LASK | 5.0M | 3.21 | yes | 1 |
| XI | MID | Fabián Ruiz (V) | Paris Saint-Germain | 8.0M | 3.98 | no | — |
| XI | MID | Nico Paz | Como | 8.0M | 3.95 | yes | 1 |
| XI | MID | Bruno Fernandes | Manchester United | 11.0M | 3.59 | yes | 2 |
| XI | MID | Raphinha | Barcelona | 14.0M | 3.47 | yes | 7 |
| XI | FWD | Kylian Mbappé (C) | Real Madrid | 15.0M | 4.28 | yes | 11 |
| XI | FWD | Anastasios Douvikas | Como | 8.0M | 3.95 | yes | 1 |
| XI | FWD | Luis Suárez | Sporting CP | 11.0M | 3.91 | yes | 2 |
| Sub | GK | Kaique Pereira | Sporting CP | 3.0M | 1.40 | no | — |
| Sub | DEF | Stavros Pilios | AEK Athens | 5.0M | 2.39 | yes | 0 |
| Sub | MID | Fede Valverde | Real Madrid | 8.0M | 3.47 | yes | 5 |
| Sub | FWD | Erik Botheim | Viking | 4.0M | 2.76 | yes | 2 |

## Formations: seven fixed-formation optima (selection from predictions only)

Each row is a fully re-optimized 15-player squad with the formation pinned. The actual points are an ex-post diagnostic and never influence selection.

| Model | Formation | Predicted XI | Difference from best | Actual points (ex post) | Cost | Status |
|---|---|---:|---:|---:|---:|---|
| gb_v4 | 3-4-3 **(selected)** | 39.597 | 0.000 | 38 | 120.0M | optimal |
| gb_v4 | 3-5-2 | 39.403 | -0.194 | 47 | 120.0M | optimal |
| gb_v4 | 4-3-3 | 39.176 | -0.420 | 35 | 120.0M | optimal |
| gb_v4 | 4-4-2 | 39.091 | -0.505 | 44 | 120.0M | optimal |
| gb_v4 | 4-5-1 | 38.872 | -0.724 | 43 | 120.0M | optimal |
| gb_v4 | 5-3-2 | 38.671 | -0.925 | 41 | 120.0M | optimal |
| gb_v4 | 5-4-1 | 38.536 | -1.060 | 43 | 120.0M | optimal |
| event_v3 | 3-4-3 | 40.963 | -0.197 | 35 | 120.0M | optimal |
| event_v3 | 3-5-2 **(selected)** | 41.160 | 0.000 | 32 | 120.0M | optimal |
| event_v3 | 4-3-3 | 40.772 | -0.388 | 35 | 120.0M | optimal |
| event_v3 | 4-4-2 | 40.984 | -0.176 | 29 | 120.0M | optimal |
| event_v3 | 4-5-1 | 40.112 | -1.049 | 25 | 120.0M | optimal |
| event_v3 | 5-3-2 | 40.591 | -0.569 | 29 | 120.0M | optimal |
| event_v3 | 5-4-1 | 39.898 | -1.262 | 25 | 120.0M | optimal |
| gb_v4_two_stage | 3-4-3 **(selected)** | 41.198 | 0.000 | 30 | 119.0M | optimal |
| gb_v4_two_stage | 3-5-2 | 41.110 | -0.088 | 27 | 119.0M | optimal |
| gb_v4_two_stage | 4-3-3 | 41.009 | -0.189 | 28 | 119.0M | optimal |
| gb_v4_two_stage | 4-4-2 | 41.032 | -0.166 | 27 | 119.0M | optimal |
| gb_v4_two_stage | 4-5-1 | 40.507 | -0.691 | 28 | 119.0M | optimal |
| gb_v4_two_stage | 5-3-2 | 40.838 | -0.360 | 30 | 119.0M | optimal |
| gb_v4_two_stage | 5-4-1 | 40.424 | -0.774 | 33 | 119.0M | optimal |
| wa_uefa_v1_1 | 3-4-3 **(selected)** | 39.793 | 0.000 | 30 | 120.0M | optimal |
| wa_uefa_v1_1 | 3-5-2 | 39.347 | -0.446 | 27 | 120.0M | optimal |
| wa_uefa_v1_1 | 4-3-3 | 39.379 | -0.414 | 22 | 120.0M | optimal |
| wa_uefa_v1_1 | 4-4-2 | 38.937 | -0.856 | 27 | 120.0M | optimal |
| wa_uefa_v1_1 | 4-5-1 | 38.455 | -1.337 | 24 | 120.0M | optimal |
| wa_uefa_v1_1 | 5-3-2 | 38.417 | -1.375 | 19 | 120.0M | optimal |
| wa_uefa_v1_1 | 5-4-1 | 37.940 | -1.853 | 26 | 120.0M | optimal |

| Model | Selected (best predicted) | Margin over runner-up | Actual of selected | Best actual in hindsight | Consistent |
|---|---|---:|---:|---|---|
| gb_v4 | 3-4-3 (strict optimum) | 0.194 | 38 | 3-5-2 (47) | True |
| event_v3 | 3-5-2 (strict optimum) | 0.176 | 32 | 3-4-3 (35) | True |
| gb_v4_two_stage | 3-4-3 (strict optimum) | 0.088 | 30 | 5-4-1 (33) | True |
| wa_uefa_v1_1 | 3-4-3 (strict optimum) | 0.414 | 30 | 3-4-3 (30) | True |

## Hindsight-optimal legal squad — 129 points

The hindsight squad uses the same 819 candidates, prices and rules, with actual points (a non-appearance counts 0): 3-5-2, 107.0M, at most 2 per club.
- **Exact:** True. The best legal XI with actual points is an upper bound on any squad's autosub score; this squad reaches it, and all 11 starters played.
- **Formation cross-check:** 3-4-3 129, 3-5-2 129, 4-3-3 127, 4-4-2 127, 4-5-1 126, 5-3-2 125, 5-4-1 124.
  - 3-4-3 and 3-5-2 tie at 129; the tie was broken by the bench rule and then by player ids.
  - The bound is also 129 on every model's own population, so every regret above is exact.

| Role | Pos | Player | Club | Price | Played | Actual |
|---|---|---|---|---:|---|---:|
| XI | GK | Rui Silva | Sporting CP | 7.0M | yes | 6 |
| XI | DEF | David Jurásek (C) | Slavia Prague | 5.0M | yes | 19 |
| XI | DEF | Andrija Bulatović | Lens | 5.0M | yes | 12 |
| XI | DEF | Federico Dimarco | Inter | 8.0M | yes | 8 |
| XI | MID | Florian Thauvin (V) | Lens | 8.0M | yes | 19 |
| XI | MID | Oskar Kubiak | Slavia Prague | 4.0M | yes | 13 |
| XI | MID | Barış Alper Yılmaz | Galatasaray | 8.0M | yes | 10 |
| XI | MID | Marlon Gomes | Shakhtar Donetsk | 5.0M | yes | 10 |
| XI | MID | Yan Diomande | Real Madrid | 11.0M | yes | 10 |
| XI | FWD | Kylian Mbappé | Real Madrid | 15.0M | yes | 11 |
| XI | FWD | Ayoze Pérez | Villarreal | 7.0M | yes | 11 |
| Sub | GK | Dmytro Riznyk | Shakhtar Donetsk | 6.0M | yes | 6 |
| Sub | DEF | Álex Grimaldo | Atlético Madrid | 9.0M | yes | 8 |
| Sub | MID | Aleksandar Pavlović | Bayern München | 5.0M | yes | 8 |
| Sub | FWD | Zini | AEK Athens | 4.0M | yes | 10 |

## Matchdays 5 and 6

| Model | MD5 squad | MD6 squad | Total | Average | Rank |
|---|---:|---:|---:|---:|---:|
| gb_v4 | 45 | 38 | **83** | 41.5 | 1 |
| event_v3 | 49 | 32 | **81** | 40.5 | 2 |
| gb_v4_two_stage | 47 | 30 | **77** | 38.5 | 3 |
| wa_uefa_v1_1 | 34 | 30 | **64** | 32.0 | 4 |

Individual accuracy (common population, unrestricted Top-11):

| Model | MD5 MAE | MD6 MAE | MD5 RMSE | MD6 RMSE | MD5 Spearman | MD6 Spearman | MD5 Top-11 | MD6 Top-11 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| gb_v4 | 1.324 | 1.370 | 2.098 | 2.225 | 0.417 | 0.417 | 30 | 58 |
| event_v3 | 1.293 | 1.366 | 2.020 | 2.295 | 0.501 | 0.386 | 60 | 44 |
| gb_v4_two_stage | 1.291 | 1.403 | 2.037 | 2.224 | 0.489 | 0.422 | 36 | 33 |
| wa_uefa_v1_1 | 1.303 | 1.362 | 2.107 | 2.250 | 0.453 | 0.436 | 27 | 36 |

The matchday 5 figures are unchanged from [md5-squad-evaluation.md](../md5-squad-evaluation.md) and [prospective-evaluation-md5.md](../prospective-evaluation-md5.md).
- **Eligibility differs between rounds.** Matchday 5 used the frozen pool without a selection filter: 797 common, 120M budget. Matchday 6 used the approved Sport5 selection: 819 common. Absolute numbers across rounds are therefore not like for like; within-round rankings are.
- **No winner is established.** Two matchdays are far too few. The cumulative gap between first and second place is 2 points, less than one player's ordinary score.

## Analysis

### Evidence

**Matchday 6 winner: gb_v4 (38).**
- gb_v4 and gb_v4_two_stage share 10 of 15 players and 8 starters. The 8-point gap between them is exactly what their differing starters scored:
  - gb_v4's Greenwood 7, Llorente 2 and Fet 2, a total of 11;
  - gb_v4_two_stage's Bjørkan −1, Mac Allister 2 and Gordon 2, a total of 3.
- event_v3 (32) was the only squad without Mbappé (11). Its back line of Raya, Upamecano and Gabriel scored −4.

**Defence hurt every squad.**
- Selected goalkeepers and defenders who played mostly scored −2 to +2. The exceptions were Grimaldo (8), Llorente (2) and Augusto's substitute.
- The hindsight squad's defenders scored 19, 12 and 8.

**High predictions did not reliably deliver.**
- Players predicted at 3.5 or more averaged these actual points (predicted average in brackets):
  - gb_v4: 5.22 (3.75)
  - event_v3: 4.00 (4.17)
  - gb_v4_two_stage: 2.78 (3.81)
  - wa_uefa_v1_1: 2.67 (3.82)
- Across the whole common population, every model under-predicts slightly. Mean predicted minus actual ranged from −0.11 (gb_v4_two_stage) to −0.33 (event_v3); the mean actual was 1.53.
- Yet every selected XI scored below its prediction (predicted 39.6–41.2, actual 25–38). Choosing the top predictions favours players whose forecasts were too high, so a squad's predicted total is an optimistic estimate.

**Non-appearances and automatic substitutions.**
- Only wa_uefa_v1_1 had absent starters: Carlos Augusto and Fabián Ruiz, its vice-captain.
- Its substitutes added 5 points (Valverde 5, Pilios 0). That lifted it from 25, which would have been last, to a tie for third.
- No other squad needed a substitution. Unused goalkeeper substitutes did not appear, but that cost nothing.

**Formations.**
- event_v3 chose 3-5-2 and the other three chose 3-4-3. Each choice was a strict predicted optimum, with margins of 0.09–0.41 points.
- In hindsight, 3-5-2 would have given gb_v4 47 and 3-4-3 would have given event_v3 35. Both are diagnostics only.

**Concentration.** Mbappé's 11 points, present in three of the four squads, are the largest single item. The difference between models comes down to two or three players per squad.

### Interpretation (not established)

- gb_v4's top-ranked players did best on both the unrestricted Top-11 (58) and the legal squad. Over two rounds, though, its accuracy metrics are mid-pack, so this may be variance.
- event_v3 led matchday 5 and was second in matchday 6. Its strengths (Spearman, Top-K) did not carry over consistently.

## Limitations

- **Sample size.** Two matchdays and one squad per model per round.
- **Bench policy.** The bench maximizes predicted substitute points, not expected autosub contribution.
- **Eligibility.** The populations differ between rounds, as described above.
- **Names.** Player and club names are English renderings of Sport5's stored names.
- **Stages.** Only the league-phase club limit has been exercised.
