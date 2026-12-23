# Experimental selection policy `availability_gate_v1`

**Status: experimental extension, not prospectively validated.** The authentic prospective benchmark remains the
original four-model results:
- matchday 5: 49 / 47 / 45 / 34;
- matchday 6: 38 / 32 / 30 / 30.

These are recorded in [md5-squad-evaluation.md](../md5-squad-evaluation.md) and
[md6-squad-evaluation.md](md6-squad-evaluation.md). The results below come from the same two matchdays that
motivated the policy. They are retrospective development diagnostics, not evidence of generalization. The next
real matchday falls after the project submission, so no independent evidence exists yet.

## Why

The matchday 5 and 6 error analysis is in
[historical-backtesting-feasibility.md](https://github.com/OmerYaish/Fantasy-League-AI/blob/f24f8723281a3cba0940685d6a597e28bfb31ba9/docs/historical-backtesting-feasibility.md), section 3.
- Sport5 flags some players **Injured** before the deadline. Of 179 such eligible player-matchdays, 6 appeared,
  and only 1 of those started.
- The shared appearance estimator still gives these players about 0.42.
- `gb_v4` has no appearance model at all. On matchday 5 it started two flagged players, Lamine Yamal and Harry
  Kane, and neither appeared.

## Rule

Code: `backend/app/prediction/availability_gate.py`. The rule was fixed from Sport5's field definitions, not
tuned on outcomes; it has no thresholds or fitted values.

1. **Only pre-deadline data.**
   - Flags are read only from the freeze's own pool snapshot (`availability_source =
     pool_snapshot_before_cutoff`).
   - The snapshot must predate the deadline; otherwise evaluation stops with `AvailabilityLeak`.
   - Nothing is read from later captures or the live `players` collection.
2. **Barred from the starting XI.** Sport5's `injuredStatus` 1 (Injured), `expelledStatus` 1 (Expelled, meaning
   suspended) and `missingStatus` 1 (Missing). These are exactly the players Sport5's own random-team helper
   refuses.
3. **Not gated.**
   - Healthy / Playing players.
   - A missing snapshot row or a missing value (unknown).
   - Any code outside Sport5's enums (unrecognized). This covers a future "doubtful" value; Sport5 has no
     doubtful status today.
   - Unknown is never treated as unavailable.
4. **No double filtering.** `missingStatus` 2 (NotInRoster) and 10 (club without a game) are already removed by
   Sport5 selectability (`app.services.sport5_selection`). They are reported, not filtered again.
5. **Starting XI only.** Barred players stay candidates and may be chosen as substitutes. They are not removed
   from the population.
6. **Everything else is unchanged**, implemented as an upper bound of 0 on each barred player's starter variable:
   - the 15-player structure, one substitute per position, the 120M league-phase budget and the stage club
     limits;
   - all seven formations, still validated;
   - the starting-XI predicted-points objective, then the bench policy, then the lowest-id tie-break;
   - no captain multiplier or chips;
   - bonus-free scoring with automatic substitutions.
7. **Infeasibility is explicit.** If no legal squad exists, for example if every goalkeeper is barred, the model
   is reported `infeasible` with the reason. The constraints are never weakened.

The model predictions are untouched. The policy name is recorded on every squad: `xi_then_bench_v1+availability_gate_v1`.

**Usage** (read-only). This reports the baseline and the experimental selection side by side on identical
inputs:

```powershell
python -m app.cli evaluate-squads ..\freezes\<freeze file> --expected-sha <payload_sha256> --policy availability_gate_v1
```

Without `--policy`, the command is the unchanged baseline.

## Retrospective results on matchdays 5 and 6 (development diagnostic only)

Inputs were identical for both policies:
- the same frozen predictions (payload hashes `74c96a09…92fc` and `8666a422…b01e`);
- the same common populations (797 and 819 players);
- the same rules and scoring.

The baseline reproduced the published numbers exactly.

| Players barred by the gate | Matchday 5 | Matchday 6 |
|---|---:|---:|
| Injured | 91 | 88 |
| Expelled | 4 | 3 |
| Missing | 0 | 0 |
| **Total** | **95** | **91** |
| Unknown (no snapshot row; not gated, and not in the squad pool) | 4 | 0 |

| Matchday | Model | Baseline: predicted XI / actual XI / subs / **total** | Gate: predicted XI / actual XI / subs / **total** | Change |
|---|---|---|---|---:|
| 5 | event_v3 | 47.08 / 46 / 3 / **49** | identical | 0 |
| 5 | gb_v4_two_stage | 40.62 / 41 / 6 / **47** | identical | 0 |
| 5 | gb_v4 | 41.21 / 43 / 2 / **45** | 39.22 / 46 / 0 / **46** | **+1** |
| 5 | wa_uefa_v1_1 | 39.34 / 31 / 3 / **34** | identical | 0 |
| 6 | all four | 39.60–41.20 / unchanged | identical | 0 |

Only one squad of eight changed: `gb_v4` on matchday 5, identically in the common and own populations.

- **Avoided:** two injured starters.
  - Lamine Yamal: predicted 4.45, did not play. In the baseline, substitute Ljubičić replaced him for 2 points.
  - Harry Kane: predicted 4.41, did not play. The forward substitute did not play either, so no substitution.
- **New starters:**
  - Fabián Ruiz (MID): predicted 3.36, scored 2.
  - Serhou Guirassy (FWD): predicted 3.50, scored 1.
- **Prediction cost:** the predicted XI fell by 1.99, which is the price of the rule according to the model's own
  forecasts.
- **Actual result:** the XI rose from 43 to 46 and the total from 45 to 46.
- **Other changes:** the freed budget also changed the bench and the other starters were unchanged.
  - **Limitation:** the unchanged bench policy picked an injured defender, Alphonso Davies, as a substitute.
  - The new 3-4-3 is still a strict optimum among the seven formations, by 0.22 points.
- **Elsewhere:** no other model started a flagged player on either matchday, so the gate changed nothing else.
  On matchday 6 no squad changed.

**Matchday 5 + 6 totals** (retrospective):

| Model | Baseline | Gate |
|---|---:|---:|
| gb_v4 | 83 | 84 |
| Others | unchanged | unchanged |

Hindsight optima are unchanged at 119 and 129, and both are exact.

## Assessment

- **Evidence for the rule** comes from field semantics rather than tuning: Sport5's Injured / Expelled / Missing
  flags, which its own helper also refuses. Across two matchdays (120 distinct flagged players) flagged players
  almost never played.
- **The effect is small and rare.** One squad of eight changed, gaining 1 point. Most of the avoided loss had
  already been recovered by the automatic substitution. That single +1 is not statistically meaningful.
- **Where it matters.** The rule matters mainly for models without an appearance probability (`gb_v4`). The
  three models that use the shared appearance estimator already avoided flagged starters on both matchdays.
- **Risks.**
  - A rare flagged player who does play, as 1 of 179 did as a starter, is lost.
  - The rule is only as current as the pre-deadline snapshot.
  - The bench may still hold a flagged player.
- **Recommendation.** Keep the policy as an optional, clearly labelled extension. Freeze it prospectively next
  to the baseline from the next matchday onwards. Do not present it as a validated improvement. A bench-side
  rule is a separate decision; it is not part of v1.

## Tests

- `backend/tests/test_availability_gate.py` covers:
  - classification of every Sport5 code;
  - unknown and unrecognized values not being gated;
  - only pre-deadline data counting, and the leak refusal;
  - legality, all seven formations and determinism;
  - no captain or chip multipliers;
  - an unchanged baseline and immutable inputs;
  - explicit infeasibility and the side-by-side output.
- `backend/tests/test_error_decomposition.py` covers the corrected error identity.
