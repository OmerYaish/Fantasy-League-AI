# Within-position ranking and legal-squad selection: season 12, MD1–MD6

Branch `research/within-position-ranking` (from `research/position-calibration` @ ccd6e5f, which contains the
walk-forward work @ bb30bd3). Code: `backend/app/prediction/within_position_study.py` (research only, imported by
nothing in the application; a test enforces this). Machine-readable output (private, git-ignored):
`freezes/within_position_20261210/` (`study/within_position_study.json`, `pd_v1_features_s12.json`).

**Verdict.** Inside the set of players that realistically compete for a starting place, all four models order
players of the same position close to chance. The predictions for those players are so compressed (almost every pair
differs by less than 0.5 predicted points) that the optimizer's choice among them is effectively a coin flip, and
forcing each model's own next-best alternative into the squad does not raise actual points. The large regret comes
from big performances (10+ points) by players the models rank around 35th–40th in their position, with ordinary
history and prices, rarely blocked by budget or club limits. The only fully consistent, potentially fixable ranking
pattern belongs to WA alone (it under-rates expensive players from strong clubs). That is not a sound basis for a new
model, so **no experimental variant was implemented**.

## 1. Data, evidence types and integrity

| MD | Round | Evidence | Common population |
|---|---|---|---|
| 1–4 | 285–288 | historical walk-forward reconstruction (season-wide prices, positions and pool; availability not captured) | 365 / 671 / 737 / 769 |
| 5 | 289 | genuine prospective freeze, payload `74c96a09…92fc` (verified: stored and recomputed hash match) | 797 |
| 6 | 290 | genuine prospective freeze, payload `8666a422…b01e` (verified) | 819 |

- **Predictions are reused, never regenerated or changed.** MD1–MD4 come from the walk-forward reference replays and
  MD5/MD6 from the original freezes. Outcomes are verified results only.
- **Squads:** the unchanged exact optimizer runs on the common population of each round, under the following rules:
  - 120M budget and at most two players per club;
  - 15 players: 11 starters plus one substitute per position;
  - seven legal formations;
  - Sport5 automatic substitutions;
  - no captain or chips.
- **Pre-cutoff features (§6)** are a read-only export of pd_v1 rows. The export refuses any row whose
  `max_source_kickoff` is not before the round's cutoff; 5,391 rows passed.
- **Counterfactuals** wrap the optimizer without modifying it:
  - *exclusion* removes one player from the pool;
  - *inclusion* adds a constant 1000 to one player's value so the optimizer must start him;
  - every reported objective is recomputed with the original predictions;
  - every squad is re-checked with `check_squad` against the original candidates (all 1,727 squads passed: 24 baselines, 264 exclusions, 1,007 swaps, 432 forced high scorers).

  Actual results are used only to score squads after the fact.

### Baseline reproduction (exact)

| Model | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| WA | 16 | 33 | 36 | 47 | 34 | 30 | 196 |
| GB v4 | 36 | 49 | 35 | 40 | 45 | 38 | 243 |
| Two-Stage | 48 | 37 | 38 | 35 | 47 | 30 | 235 |
| Event | 47 | 33 | 32 | 68 | 49 | 32 | 261 |

The hindsight optimum is 784 over the six rounds, exact in every round.

## 2. Within-position ranking quality

**Definitions:**
- **Realistic candidates (fixed before looking at outcomes):** each model's own top K per position, with K equal to 4 × the position's squad slots (GK 8, DEF 20, MID 20, FWD 12).
- **Ties:**
  - Spearman uses average ranks and Kendall uses tau-b.
  - Pairwise accuracy skips pairs tied on actual points and scores a predicted tie as 0.5.
  - The hindsight top-k includes everyone tied with the k-th best score.
- **Uncertainty:** a bootstrap over rounds (six clusters), so the intervals are wide.

### Pooled over the six matchdays (mean of per-round values)

| Model | Pos | Spearman, realistic | Kendall, realistic | Pairwise acc., realistic | Spearman, appeared | Spearman, all | Top-5 precision | Top-5 capture | Top-10 capture |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| WA | GK | 0.14 | 0.10 | 0.56 | 0.04 | 0.33 | 0.27 | 0.32 | 0.32 |
| WA | DEF | 0.12 | 0.08 | 0.54 | 0.06 | 0.18 | 0.00 | 0.20 | 0.25 |
| WA | MID | 0.00 | 0.00 | 0.50 | 0.29 | 0.42 | 0.07 | 0.23 | 0.31 |
| WA | FWD | −0.01 | 0.01 | 0.50 | 0.25 | 0.41 | 0.13 | 0.34 | 0.46 |
| GB | GK | −0.08 | −0.07 | 0.46 | 0.13 | 0.42 | 0.33 | 0.42 | 0.49 |
| GB | DEF | −0.09 | −0.06 | 0.47 | 0.07 | 0.20 | 0.03 | 0.20 | 0.26 |
| GB | MID | 0.00 | 0.00 | 0.50 | 0.31 | 0.42 | 0.03 | 0.26 | 0.33 |
| GB | FWD | 0.19 | 0.14 | 0.58 | 0.32 | 0.42 | 0.30 | 0.53 | 0.57 |
| TS | GK | 0.30 | 0.26 | 0.64 | 0.17 | 0.41 | 0.40 | 0.49 | 0.50 |
| TS | DEF | 0.03 | 0.03 | 0.52 | 0.09 | 0.23 | 0.07 | 0.24 | 0.30 |
| TS | MID | −0.09 | −0.07 | 0.46 | 0.30 | 0.42 | 0.03 | 0.27 | 0.30 |
| TS | FWD | 0.41 | 0.34 | 0.69 | 0.35 | 0.46 | 0.33 | 0.56 | 0.56 |
| Event | GK | 0.02 | 0.02 | 0.51 | 0.31 | 0.40 | 0.37 | 0.40 | 0.45 |
| Event | DEF | 0.19 | 0.15 | 0.58 | 0.26 | 0.29 | 0.07 | 0.26 | 0.33 |
| Event | MID | −0.08 | −0.07 | 0.46 | 0.33 | 0.45 | 0.13 | 0.35 | 0.38 |
| Event | FWD | 0.24 | 0.19 | 0.60 | 0.37 | 0.46 | 0.33 | 0.56 | 0.63 |

### Realistic-candidate pairwise accuracy by matchday (mean over positions)

The last column is the 95% bootstrap interval across rounds.

| Model | MD1 | MD2 | MD3 | MD4 | MD5 | MD6 | Mean | 95% interval |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| WA | 0.44 | 0.57 | 0.58 | 0.58 | 0.53 | 0.45 | 0.53 | 0.48–0.57 |
| GB | 0.52 | 0.56 | 0.48 | 0.43 | 0.52 | 0.49 | 0.50 | 0.47–0.53 |
| TS | 0.62 | 0.64 | 0.57 | 0.60 | 0.51 | 0.52 | 0.58 | 0.54–0.62 |
| Event | 0.56 | 0.55 | 0.44 | 0.57 | 0.59 | 0.52 | 0.54 | 0.50–0.57 |

### What this shows

- **"All players" correlation is mostly about who plays.** Over the whole pool the correlation is 0.2–0.46, but it
  drops to 0.0–0.4 among players who appeared and to about 0 among realistic candidates.
- **Midfield is chance for every model** (realistic Spearman −0.09 to 0.00). Midfield supplies 4–5 of the 11
  starters.
- **Forwards are the best-ranked position.** Two-Stage reaches 0.41 Spearman and 0.69 pairwise accuracy, and Event
  and Two-Stage capture 56% of the top-5 forward points.
- **Only Two-Stage beats chance**, and only slightly: its realistic-candidate pairwise accuracy interval excludes
  0.5. Its edge fades in the genuine freezes (0.51 and 0.52).
- **Among appeared players, Event ranks best** (Spearman 0.32, against 0.16–0.23 for the others).
- **The predictions are compressed.** Among realistic candidates almost no pair is 2 or more predicted points apart:
  3, 28, 19 and 94 pairs for WA/GB/TS/Event, against 1,278–1,802 pairs closer than 0.5. On those close pairs,
  pairwise accuracy is 0.50–0.55.
- **Same-price pairs are ordered slightly worse than chance** (0.44–0.48 accuracy).
- **Ranking is not worse among expensive players.** For WA, GB and Two-Stage, Spearman among appeared players rises
  with price tier (cheap 0.02–0.07, expensive 0.11–0.19). Event is flat at 0.20–0.25. Ownership ("highly selected")
  data is not available pre-deadline, so it was not tested.

## 3. Selection mistakes and legal counterfactuals

For each of the 264 starters (4 models × 6 MDs × 11), the study does two things.

1. **Forced exclusion:** it re-optimises the full squad without that starter.
2. **Forced swaps:** it forces in each of the model's three best non-starting players in the same position (the
   "next best"), plus the best hindsight scorer in that position (diagnostic only), with the starter excluded, and
   re-optimises the entire legal squad.

All 1,007 swaps were legal: each alternative could start in some legal squad, and budget and club limits were
respected by construction and re-checked.

Each alternative is classed by the drop in predicted starting-XI points, using thresholds fixed in advance:
- near-tie: 0.5 points or less;
- plausible disagreement: up to 2 points;
- clearly inferior before the matchday: more than 2 points.

| Alternative | Class | Swaps | Mean actual Δ (squad points) | Share better | Share worse |
|---|---|---:|---:|---:|---:|
| Model next-best | near-tie | 462 | −0.14 | 44% | 43% |
| Model next-best | plausible | 322 | −0.75 | 44% | 46% |
| Model next-best | clearly inferior | 8 | +5.1 | 50% | 38% |
| Hindsight best | near-tie | 36 | +10.7 | 92% | 6% |
| Hindsight best | plausible | 127 | +9.0 | 89% | 8% |
| Hindsight best | clearly inferior | 52 | +12.4 | 88% | 6% |

**Near-tie swaps to the model's next-best player, per model:**

| Model | Swaps | Mean actual Δ | Better | Worse |
|---|---:|---:|---:|---:|
| WA | 110 | −0.25 | 42 | 49 |
| GB | 140 | +0.06 | 71 | 57 |
| TS | 130 | +0.26 | 58 | 49 |
| Event | 82 | −0.98 | 30 | 45 |

### Interpretation

- **Swapping to the model's own runner-up is a coin flip.** Its decisions are not systematically wrong among its own
  top options, and no re-ordering of those options would have helped.
- **The winning alternatives were cheap to pick in model terms but invisible in ranking terms.** 163 of the 215
  hindsight-best alternatives cost at most 2 predicted points, yet they sat at position ranks such as 13, 21, 57, 72
  and 108.

### Most important individual mistakes

Rank means the player's rank within his position by that model's prediction.

| Model | MD | Pos | Starter out (predicted → actual) | In (predicted → actual, rank) | Predicted cost | Actual Δ |
|---|---:|---|---|---|---:|---:|
| Event | 2 | MID | 2974 (3.00 → 2) | 1123 (1.85 → 19, rank 108) | −1.61 | +30 |
| WA | 4 | DEF | 1070 (3.15 → did not play) | 7047 (1.45 → 19, rank 72) | −1.48 | +27 |
| TS | 2 | MID | 4200 (2.11 → 2) | 1123 (1.73 → 19, rank 13) | −0.40 | +24 |
| Event | 3 | MID | 934 (4.34 → 2) | 1060 (2.72 → 22, rank 17) | −1.44 | +24 |
| Event | 2 | MID | 3128 (3.55 → 1) | 1063 (3.62 → 8, rank 2; model's own next-best) | −0.62 | +20 |
| GB | 2 | FWD | 1440 (2.05 → 6) | 1288 (2.06 → 11; model's own next-best) | −0.08 | +17 |

The best individual swaps to a model's own next-best player gained up to +16 to +20. They are offset by losses of the
same size elsewhere, so the mean stays about 0.

### Starters who did not play

There were 30 such starters out of 264: 13 WA, 6 GB, 4 TS and 7 Event.
- 12 of them are in MD1, where availability was not captured and the appearance prior was flat (p = 0.65).
- The same players recur across models: 6864 (WA MD4; WA, TS and Event MD5), 1070 (MD4 ×3) and 1039 (MD3 ×3).
- With perfect availability knowledge, re-optimising without them would have gained: WA +29, TS +21, GB +1,
  Event 0 squad points over six rounds.

This is an upper bound for the value of pre-deadline availability.

## 4. High-upside players

There were 115 performances of 8+ points and 67 of 10+ points; all were in the common population.

| ≥10 pts | Started | Median position rank | In top 5 | In top 10 | Affordable in a legal squad | Mainly blocked by budget/clubs |
|---|---:|---:|---:|---:|---:|---:|
| WA | 2 | 37 | 4 | 9 | 65/65 | 1 |
| GB | 3 | 37 | 6 | 12 | 64/64 | 1 |
| TS | 5 | 35 | 10 | 13 | 62/62 | 2 |
| Event | 6 | 37 | 11 | 19 | 61/61 | 8 |

"Mainly blocked by budget/clubs" means the forced-inclusion cost exceeds the unconstrained position-swap cost by more
than 0.5.

### Who these players were

- **Not driven by missing data.** Only 7 of the 67 ten-point performers had thin history (at most 1 season-12
  appearance and at most 3 in the previous season).
- **Not premium players.** Their median price is 8.0M, 24 cost 7M or less, and most are midfielders (29) or
  forwards (22).
- **Low predictions.** The models predicted 1.4–2.3 points for them, against about 3–4 for their own starters.
- **Rarely blocked by constraints:**
  - for 8+ scorers, 2, 3, 3 and 14 cases for WA/GB/TS/Event;
  - Event's higher count reflects its more spread-out predictions, not a constraint problem.

### Regret attribution

| Model | Regret (784 − model) | Regret with every score capped at 7 | Share from scores above 7 |
|---|---:|---:|---:|
| WA | 588 | 274 | 53% |
| GB | 541 | 237 | 56% |
| TS | 549 | 256 | 53% |
| Event | 523 | 241 | 54% |

Capping is applied to both the hindsight optimum and the model's squad. More than half of every model's regret comes
from the part of individual scores above 7 points.

## 5. Failure-pattern classification

| Class | Evidence | Verdict |
|---|---|---|
| A. Systematic, fixable ranking error | See §6 | Model-specific (WA); weak elsewhere |
| B. Missing or unreliable data | 30 starters who didn't play, 12 of them in MD1 with no availability; the same players recur; upper bound +29 (WA), +21 (TS) | Real but modest; it is the availability problem |
| C. Unpredictable exceptional performances | Median rank about 37 for 10+ scorers; 60 of 67 had normal history; more than half of regret is above 7 points | Dominant |
| D. Optimizer constraints | 1–8 of 61–65 ten-point scorers per model; all affordable | Minor |

## 6. Pre-cutoff features and residual ranking error

Within each (model, round, position) realistic-candidate set, I computed the Spearman correlation of each
pre-cutoff feature with the residual (actual − predicted). Features tested:
- recent and long-run points form, appearances, start rate and minutes;
- price and appearance probability;
- club UEFA strength and coefficient, and team goals for and against;
- opponent strength and opponent goals for and against.

Overall:
- 67 model–feature tests were run; 15 have a round-bootstrap interval excluding 0, against about 3.4 expected by
  chance at 5%.
- Only 7 also hold the same sign in at least 5 rounds.
- Several of these features are strongly correlated with each other.

| Model | Consistent associations (mean ρ, rounds with the same sign) |
|---|---|
| WA | price +0.22 (6/6), team UEFA coefficient +0.17 (5/6), team strength +0.15 (5/6), previous-season apps +0.12 (6/6) |
| Event | previous-season apps −0.12 (5/6); appearance probability +0.18 (4/5, not ≥5) |
| TS | opponent goals for per match −0.13 (5/5), team strength +0.08 (5/6) |
| GB | none |

The WA cluster is one pattern: WA under-rates expensive players from strong clubs. GB, Two-Stage and Event already
weigh club strength and price, and they already produce better squads. Correcting WA in this direction would make it
more like the existing models rather than add a new signal. No pattern is shared across models. The opponent-strength
signs are negative for three models but not consistent enough. Recent form (`form_last3`) is negative for WA (4/5)
and mixed elsewhere.

## 7. Improvement assessment and decision

| Candidate | Evidence here | Assessment |
|---|---|---|
| Better within-position ranking (generic) | Near chance among realistic candidates; next-best swaps average 0 | Needed, but no specific fix is supported by six rounds |
| Expected minutes / appearance | 30 starters didn't play; upper bound +21 to +29 for two models | Most concrete, and it needs pre-deadline data, not a refit |
| Recent-form features | Mixed signs | Not supported |
| Fixture difficulty | Negative for 3 models, inconsistent | Not supported yet |
| Reliability-aware predictions | 10+ scorers had normal history | Not supported |
| High-upside identification | More than half of regret is above 7 points; 10+ scorers ranked about 37th | It is the core problem, but no pre-cutoff feature here predicts it |
| Small ensembles | Two-Stage is best on forwards and goalkeepers, Event on defenders and appeared players | Plausible, but choosing weights on these six rounds would be tuning on the evaluation set |
| WA price/club-strength correction | 6/6 rounds, one model | Model-specific, and it converges on existing models |

**Decision: no experimental variant.**
- Every candidate either lacks consistent evidence across models and rounds, or would be fitted on the same six
  rounds used to find it (only four rounds before MD5).
- The squad-level test that matters (forcing each model's own next-best players) shows no systematic mis-ordering to
  correct.
- Per the brief, the work stops after the research report.

## 8. Limitations

- **Six rounds; MD1–MD4 are reconstructions.** They use season-wide prices, positions and pool and have no captured
  availability, which inflates MD1 non-appearances. Only MD5 and MD6 are genuinely prospective.
- **Wide intervals.** Bootstrap intervals over six round clusters are wide. Players recur across rounds and models,
  so the four models' results are not independent.
- **"Realistic candidates" is a fixed rule** (4 × squad slots). A different K changes the numbers, though not the
  near-chance conclusion, which also holds for players who appeared.
- **Counterfactual actual deltas use hindsight.** They diagnose mistakes; they are not achievable gains. The
  perfect-availability figure is an upper bound.
- **Missing data:** no ownership data, and no pre-deadline line-up data for MD1–MD4.
- **Exploratory:** all findings here are retrospective. None changes the original MD5/MD6 scores.

## 9. Recommendation before submission

The single most promising step is to **capture availability and expected line-ups before each deadline and use them
in the prospective freezes** (the `availability-gate-v1` shadow, f24f872). It is the only error class that:
- recurs across models and rounds (the same players didn't play while starting for several models);
- is fixed by trustworthy pre-deadline data rather than by refitting on six known rounds;
- leaves historical predictions untouched;
- has a measured squad-level effect, with a perfect-knowledge upper bound of +21 to +29 points for two of four
  models.

Keep the four models unchanged. Treat within-position ranking among near-equal candidates as noise rather than
something to tune. Any ensemble or WA correction should be pre-registered now and judged only on matchdays after MD6.
