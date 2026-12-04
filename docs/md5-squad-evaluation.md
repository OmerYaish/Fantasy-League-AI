# Matchday 5 legal-squad evaluation (season 12, round 289)

This is a permanent record of the read-only `evaluate-squads` run on the original pre-deadline freeze. It was reproduced on 2026-12-04 with the seven-formation validation. The freeze file itself is not committed.

- Freeze: `freezes/freeze_s12_r5_20261124T100643+0200_74c96a09548b.json`
  - payload SHA-256 `74c96a09548b1c5ea5693c4161d5f24504ac2d3d8dedac5129efff9f567392fc`
  - file SHA-256 `e402b370ec437f5e857bc0b35f704e3cd66778c04f24b94a2dc4ee36426fd45c`
  - ledger SHA-256 `17ee4de005ba04934015f9ea47aaea31ed54070d6c8ecb6c33a33717709fc625`
  - All three hashes were checked before and after the run and are unchanged.
- Command:

  ```powershell
  python -m app.cli evaluate-squads ..\freezes\freeze_s12_r5_20261124T100643+0200_74c96a09548b.json --expected-sha 74c96a09548b1c5ea5693c4161d5f24504ac2d3d8dedac5129efff9f567392fc --json <new file>
  ```

  Predictions are read from the freeze and no model is re-run. The results are built in memory from the database, read-only.
- Rules: stage `league_phase`, budget 120.0M (Sport5 season rules), at most 2 players per club across all 15. Starting lines: GK 1, DEF 3–5, MID 3–5, FWD 1–3, which allow the formations 3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2, 5-4-1. One substitute per position.
- Pool: 1030 frozen eligible players, of which 1026 have a valid position, price and club (dropped: 4 without a position). All 1026 have a verified outcome.
  - Common population (all four models predicted): 797.
  - Own populations: 1,026 for event_v3, gb_v4 and gb_v4_two_stage; 797 for wa_uefa_v1_1.
- Eligibility: the frozen pre-deadline pool is used as is. Registration evidence collected later is not applied retroactively, and availability flags (⚑ = Sport5 injured code) are not exclusions.

## Not the same as the unrestricted Top-11 evaluation

[prospective-evaluation-md5.md](prospective-evaluation-md5.md) ranked each model's 11 highest-predicted players with no squad rules: no budget, no club cap, no positions, no bench. Its Top-11 actual points were event_v3 60, gb_v4_two_stage 36, gb_v4 30 and wa_uefa_v1_1 27.

The legal-squad results below come from a different question: the best **legal** 15-player squad, scored with automatic substitutions. The two sets of numbers must not be compared or pooled.

## Objective and scoring

- **Optimization** maximizes the frozen predicted ordinary points of the starting XI. There is no captain ×2, Triple Captain, Double Captains, Bench Score or any other chip.
- **Ties on the XI** are broken by the substitutes' predicted points, which is the same policy for every model, and then by the lowest player ids.
- **Captain (C) and vice-captain (V)** are labels only, given to the two highest-predicted starters.
- **Scoring** gives each starter who played their points. For each position, the first starter who did not play is replaced by that position's substitute if the substitute played. Unused substitutes and absent players score 0, and a 0-point appearance stays 0. No multiplier is applied.

## Ranking (common population; own populations gave identical squads)

| Rank | Model | Actual bonus-free total | Actual XI | Activated subs | Predicted XI | Bench policy value | Expected subs (diagnostic) | Regret vs hindsight | Formation | Cost | Max per club |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| 1 | event_v3 | **49** | 46 | 3 | 47.08 | 7.85 | 2.73 | 70 | 3-4-3 | 120.0M | 2 |
| 2 | gb_v4_two_stage | **47** | 41 | 6 | 40.62 | 9.62 | 3.81 | 72 | 3-4-3 | 120.0M | 2 |
| 3 | gb_v4 | **45** | 43 | 2 | 41.21 | 8.33 | — | 74 | 3-4-3 | 120.0M | 2 |
| 4 | wa_uefa_v1_1 | **34** | 31 | 3 | 39.34 | 8.94 | 3.42 | 85 | 3-4-3 | 120.0M | 2 |

- The "Expected subs" column assumes independent appearances. It is a diagnostic only, and it is missing for gb_v4, which outputs no appearance probabilities. It is never used for ranking.
- Every squad passed the independent legality check: 15 distinct players, 11 starters, one substitute per position, cost within 120M and at most 2 per club.

Squad overlap (shared players, squad / starting XI): event_v3–gb_v4 5/4; event_v3–gb_v4_two_stage 6/5; event_v3–wa_uefa_v1_1 7/5; gb_v4–gb_v4_two_stage 6/5; gb_v4–wa_uefa_v1_1 1/1; gb_v4_two_stage–wa_uefa_v1_1 6/5.

### event_v3 — 49 points (3-4-3, 120.0M)

Predicted XI 47.08. Actual XI 46 plus activated substitutes 3. Automatic substitutions: DEF: Marc Bartra → Ivan Dibango, MID: Phil Foden → Saša Horvat.

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Álvaro Valles | Real Betis | 7.0M | 3.14 | yes | 6 |
| XI | DEF | Álex Grimaldo | Atlético Madrid | 9.0M | 3.76 | yes | 9 |
| XI | DEF | Jacobo Ramón | Como | 6.0M | 3.65 | yes | 6 |
| XI | DEF | Marc Bartra | Real Betis | 5.0M | 3.17 | no | — |
| XI | MID | Raphinha (C) | Barcelona | 14.0M | 5.56 | yes | 1 |
| XI | MID | Nico Paz | Como | 8.0M | 4.51 | yes | 1 |
| XI | MID | Phil Foden | Manchester City | 11.0M | 4.22 | no | — |
| XI | MID | Sondre Fet | Bodø/Glimt | 6.0M | 3.25 | yes | 2 |
| XI | FWD | Julián Álvarez (V) | Atlético Madrid | 12.0M | 5.48 | yes | 5 |
| XI | FWD | Erling Haaland | Manchester City | 15.0M | 5.23 | yes | 2 |
| XI | FWD | Kylian Mbappé | Real Madrid | 15.0M | 5.12 | yes | 14 |
| Sub | GK | Kaique Pereira | Sporting CP | 3.0M | 2.27 | yes | 1 |
| Sub | DEF | Ivan Dibango | LASK | 3.0M | 2.15 | yes | 2 |
| Sub | MID | Saša Horvat | LASK | 3.0M | 2.08 | yes | 1 |
| Sub | FWD | Orphé Mbina | Sabah | 3.0M | 1.34 | no | — |

### gb_v4_two_stage — 47 points (3-4-3, 120.0M)

Predicted XI 40.62. Actual XI 41 plus activated substitutes 6. Automatic substitutions: DEF: Marc Bartra → Kasper Jørgensen.

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Álvaro Valles | Real Betis | 7.0M | 2.55 | yes | 6 |
| XI | DEF | Marc Bartra | Real Betis | 5.0M | 3.27 | no | — |
| XI | DEF | Ronald Araújo | Liverpool | 7.0M | 3.20 | yes | 6 |
| XI | DEF | Joaquín Seys | Club Brugge | 7.0M | 3.11 | yes | 0 |
| XI | MID | Vitinha | Paris Saint-Germain | 8.0M | 3.87 | yes | -1 |
| XI | MID | Fede Valverde | Real Madrid | 8.0M | 3.82 | yes | 7 |
| XI | MID | Alexis Mac Allister | Liverpool | 7.0M | 3.81 | yes | 1 |
| XI | MID | Nico Paz | Como | 8.0M | 3.57 | yes | 1 |
| XI | FWD | Kylian Mbappé (C) | Real Madrid | 15.0M | 4.77 | yes | 14 |
| XI | FWD | Erling Haaland (V) | Manchester City | 15.0M | 4.52 | yes | 2 |
| XI | FWD | Ousmane Dembélé | Paris Saint-Germain | 15.0M | 4.13 | yes | 5 |
| Sub | GK | Erlend Østbø | Viking | 3.0M | 1.29 | no | — |
| Sub | DEF | Kasper Jørgensen | LASK | 5.0M | 2.35 | yes | 6 |
| Sub | MID | Sondre Fet | Bodø/Glimt | 6.0M | 3.22 | yes | 2 |
| Sub | FWD | Erik Botheim | Viking | 4.0M | 2.77 | yes | 2 |

### gb_v4 — 45 points (3-4-3, 120.0M)

Predicted XI 41.21. Actual XI 43 plus activated substitutes 2. Automatic substitutions: MID: Lamine Yamal → Robert Ljubičić.

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Álvaro Valles | Real Betis | 7.0M | 2.55 | yes | 6 |
| XI | DEF | Joaquín Seys | Club Brugge | 7.0M | 3.74 | yes | 0 |
| XI | DEF | Kasper Jørgensen | LASK | 5.0M | 3.04 | yes | 6 |
| XI | DEF | Jacobo Ramón | Como | 6.0M | 2.96 | yes | 6 |
| XI | MID | Lamine Yamal (C) ⚑ | Barcelona | 15.0M | 4.45 | no | — |
| XI | MID | Carlos Forbs | Club Brugge | 8.0M | 4.36 | yes | 2 |
| XI | MID | Vitinha | Paris Saint-Germain | 8.0M | 4.21 | yes | -1 |
| XI | MID | Nico Paz | Como | 8.0M | 3.55 | yes | 1 |
| XI | FWD | Kylian Mbappé (V) | Real Madrid | 15.0M | 4.43 | yes | 14 |
| XI | FWD | Harry Kane ⚑ | Bayern München | 15.0M | 4.41 | no | — |
| XI | FWD | Luis Suárez | Sporting CP | 11.0M | 3.52 | yes | 9 |
| Sub | GK | Alberto Brignoli | AEK Athens | 3.0M | 1.16 | no | — |
| Sub | DEF | Stavros Pilios | AEK Athens | 5.0M | 2.63 | yes | 1 |
| Sub | MID | Robert Ljubičić | LASK | 4.0M | 3.18 | yes | 2 |
| Sub | FWD | Orphé Mbina | Sabah | 3.0M | 1.35 | no | — |

### wa_uefa_v1_1 — 34 points (3-4-3, 120.0M)

Predicted XI 39.34. Actual XI 31 plus activated substitutes 3. Automatic substitutions: DEF: Marc Bartra → Ivan Dibango, MID: Phil Foden → Soriba Diaoune.

| Role | Pos | Player | Club | Price | Predicted | Played | Actual |
|---|---|---|---|---:|---:|---|---:|
| XI | GK | Jan Oblak | Atlético Madrid | 8.0M | 2.05 | yes | 6 |
| XI | DEF | Carlos Augusto | Inter | 7.0M | 3.48 | yes | 6 |
| XI | DEF | Marc Bartra | Real Betis | 5.0M | 3.23 | no | — |
| XI | DEF | Ronald Araújo | Liverpool | 7.0M | 3.13 | yes | 6 |
| XI | MID | Nico Paz (C) | Como | 8.0M | 4.28 | yes | 1 |
| XI | MID | Fabián Ruiz | Paris Saint-Germain | 8.0M | 4.05 | yes | 2 |
| XI | MID | Raphinha | Barcelona | 14.0M | 3.98 | yes | 1 |
| XI | MID | Phil Foden | Manchester City | 11.0M | 3.58 | no | — |
| XI | FWD | Anastasios Douvikas (V) | Como | 8.0M | 4.19 | yes | 2 |
| XI | FWD | Erling Haaland | Manchester City | 15.0M | 3.76 | yes | 2 |
| XI | FWD | Ousmane Dembélé | Paris Saint-Germain | 15.0M | 3.61 | yes | 5 |
| Sub | GK | Kaique Pereira | Sporting CP | 3.0M | 1.50 | yes | 1 |
| Sub | DEF | Ivan Dibango | LASK | 3.0M | 2.14 | yes | 2 |
| Sub | MID | Soriba Diaoune | Lille | 4.0M | 2.50 | yes | 1 |
| Sub | FWD | Erik Botheim | Viking | 4.0M | 2.80 | yes | 2 |

## Seven-formation validation (predicted points only)

For each model, the full legal 15-player squad, including the bench, was re-optimized separately with the starting formation fixed to each of the seven formations. Each run used the same candidates, budget, club cap and bonus-free objective, so the players were not just rearranged from the 3-4-3 squad.
- A formation counts as tied when its predicted XI is within 1e-5 × |best| of the best, about 0.0004 points here.
- Actual points are attached only afterwards, as an ex-post diagnostic, and influenced nothing.

| Model | Formation | Optimal predicted XI | Difference from best | Predicted bench | Cost | Actual points (ex post) | Solver status |
|---|---|---:|---:|---:|---:|---:|---|
| event_v3 | 3-4-3 **(best)** | 47.077 | 0.000 | 7.85 | 120.0M | 49 | optimal (HiGHS) |
| event_v3 | 3-5-2 | 46.594 | -0.483 | 7.85 | 120.0M | 36 | optimal (HiGHS) |
| event_v3 | 4-3-3 | 46.833 | -0.244 | 6.31 | 120.0M | 45 | optimal (HiGHS) |
| event_v3 | 4-4-2 | 46.532 | -0.545 | 7.85 | 120.0M | 39 | optimal (HiGHS) |
| event_v3 | 4-5-1 | 45.868 | -1.209 | 7.85 | 120.0M | 54 | optimal (HiGHS) |
| event_v3 | 5-3-2 | 46.358 | -0.719 | 7.85 | 120.0M | 44 | optimal (HiGHS) |
| event_v3 | 5-4-1 | 45.592 | -1.485 | 7.85 | 120.0M | 43 | optimal (HiGHS) |
| gb_v4_two_stage | 3-4-3 **(best)** | 40.617 | 0.000 | 9.62 | 120.0M | 47 | optimal (HiGHS) |
| gb_v4_two_stage | 3-5-2 | 39.987 | -0.630 | 11.17 | 120.0M | 44 | optimal (HiGHS) |
| gb_v4_two_stage | 4-3-3 | 40.005 | -0.612 | 9.31 | 120.0M | 51 | optimal (HiGHS) |
| gb_v4_two_stage | 4-4-2 | 39.441 | -1.176 | 11.17 | 120.0M | 51 | optimal (HiGHS) |
| gb_v4_two_stage | 4-5-1 | 38.422 | -2.194 | 12.15 | 120.0M | 51 | optimal (HiGHS) |
| gb_v4_two_stage | 5-3-2 | 38.709 | -1.907 | 11.32 | 120.0M | 56 | optimal (HiGHS) |
| gb_v4_two_stage | 5-4-1 | 37.756 | -2.860 | 12.25 | 120.0M | 55 | optimal (HiGHS) |
| gb_v4 | 3-4-3 **(best)** | 41.214 | 0.000 | 8.33 | 120.0M | 45 | optimal (HiGHS) |
| gb_v4 | 3-5-2 | 41.059 | -0.155 | 10.17 | 120.0M | 39 | optimal (HiGHS) |
| gb_v4 | 4-3-3 | 40.513 | -0.701 | 7.84 | 120.0M | 47 | optimal (HiGHS) |
| gb_v4 | 4-4-2 | 40.540 | -0.675 | 9.53 | 120.0M | 39 | optimal (HiGHS) |
| gb_v4 | 4-5-1 | 39.497 | -1.717 | 11.64 | 120.0M | 44 | optimal (HiGHS) |
| gb_v4 | 5-3-2 | 39.719 | -1.495 | 10.52 | 120.0M | 43 | optimal (HiGHS) |
| gb_v4 | 5-4-1 | 38.973 | -2.241 | 11.55 | 119.0M | 43 | optimal (HiGHS) |
| wa_uefa_v1_1 | 3-4-3 **(best)** | 39.343 | 0.000 | 8.94 | 120.0M | 34 | optimal (HiGHS) |
| wa_uefa_v1_1 | 3-5-2 | 39.063 | -0.281 | 11.05 | 119.0M | 33 | optimal (HiGHS) |
| wa_uefa_v1_1 | 4-3-3 | 38.823 | -0.521 | 9.96 | 120.0M | 34 | optimal (HiGHS) |
| wa_uefa_v1_1 | 4-4-2 | 38.791 | -0.552 | 11.05 | 120.0M | 33 | optimal (HiGHS) |
| wa_uefa_v1_1 | 4-5-1 | 38.361 | -0.982 | 11.68 | 120.0M | 32 | optimal (HiGHS) |
| wa_uefa_v1_1 | 5-3-2 | 38.191 | -1.153 | 11.36 | 119.0M | 33 | optimal (HiGHS) |
| wa_uefa_v1_1 | 5-4-1 | 38.010 | -1.334 | 11.70 | 120.0M | 32 | optimal (HiGHS) |

| Model | Free formation | Free predicted XI | Best fixed | Tied formations | Gap to runner-up | Consistent | Verdict |
|---|---|---:|---:|---|---:|---|---|
| event_v3 | 3-4-3 | 47.0769 | 47.0769 | 3-4-3 | 0.244 | True | strict optimum |
| gb_v4_two_stage | 3-4-3 | 40.6165 | 40.6165 | 3-4-3 | 0.612 | True | strict optimum |
| gb_v4 | 3-4-3 | 41.2145 | 41.2145 | 3-4-3 | 0.155 | True | strict optimum |
| wa_uefa_v1_1 | 3-4-3 | 39.3435 | 39.3435 | 3-4-3 | 0.281 | True | strict optimum |

The own-population validation gave the same 28 values.

For every model, 3-4-3 was **strictly** the best predicted formation, so no tie-break was involved:
- The free optimum equals the best fixed-formation optimum.
- The runner-up formation trails by 0.155 (gb_v4, 3-5-2) to 0.612 (gb_v4_two_stage, 4-3-3) predicted points.
- Within the budget and the 2-per-club cap, the best squad with a third forward projected higher, for every model, than the best squad trading it for a fourth defender (4-4-2) or a fifth midfielder (3-5-2). Each fixed-formation squad was optimized in full, so the budget freed or spent by the swap is already accounted for.

In hindsight some other formations scored more. For example, event_v3's 4-5-1 squad would have scored 54 and gb_v4_two_stage's 5-3-2 squad 56. Those outcomes were not knowable before the deadline and play no part in selection.

## Hindsight-optimal legal squad — 119 points

The hindsight squad is selected with actual points, where a non-appearance counts 0, on the common population, under the same rules: 3-4-3, 120.0M, maximum 2 per club.
- **Exact:** True. The best legal XI with actual points (119) is an upper bound on any squad's autosub score, and this squad's real autosub score reaches it. All 11 starters played, so no substitution was needed.
- **Formation cross-check** (best legal XI with actual points for each fixed formation): 3-4-3 119, 3-5-2 115, 4-3-3 118, 4-4-2 116, 4-5-1 112, 5-3-2 115, 5-4-1 113. The free optimum is 3-4-3 at 119, which is consistent.
- **Own populations:** the bound is the same 119 for every model, so each regret in the ranking is exact.

| Role | Pos | Player | Club | Price | Played | Actual |
|---|---|---|---|---:|---|---:|
| XI | GK | Alisson | Liverpool | 8.0M | yes | 9 |
| XI | DEF | Álex Grimaldo | Atlético Madrid | 9.0M | yes | 9 |
| XI | DEF | Ángel Ortiz | Real Betis | 6.0M | yes | 9 |
| XI | DEF | Alex Valle | Como | 6.0M | yes | 8 |
| XI | MID | Bruno Fernandes (V) | Manchester United | 11.0M | yes | 13 |
| XI | MID | Anthony Gordon | Barcelona | 9.0M | yes | 13 |
| XI | MID | Antonio Nusa | RB Leipzig | 7.0M | yes | 13 |
| XI | MID | Jude Bellingham | Real Madrid | 12.0M | yes | 9 |
| XI | FWD | Kylian Mbappé (C) | Real Madrid | 15.0M | yes | 14 |
| XI | FWD | Alexander Isak | Liverpool | 12.0M | yes | 11 |
| XI | FWD | Cucho Hernández | Real Betis | 8.0M | yes | 11 |
| Sub | GK | Kaique Pereira | Sporting CP | 3.0M | yes | 1 |
| Sub | DEF | Eren Elmalı | Galatasaray | 5.0M | yes | 6 |
| Sub | MID | Luis Maye | Como | 4.0M | yes | 7 |
| Sub | FWD | Denis Gül | Galatasaray | 5.0M | yes | 5 |

## Limitations

- **One matchday.** The gaps between models, 2–15 points, are about one or two players' worth of luck, so this does not decide a winning model.
- **Bench policy.** The bench is chosen by a fixed rule (maximize the substitutes' predicted points), not by expected substitute contribution, because appearance probabilities are not available for every model.
- **Names.** Player and club names are English renderings of Sport5's stored Hebrew names. Clubs are as Sport5 listed them at the freeze.
- **Stages.** Club limits other than the league phase's are not exercised by this matchday.
