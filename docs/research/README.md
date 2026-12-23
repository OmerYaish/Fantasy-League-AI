# Research reports

These reports support the results in the [project report](../../README.md). They are copies of the originals on the
research branches, collected here so that the evidence can be read from one place. Their text and results are
**unchanged**; only the targets of five links were updated to match the new location. The research code stays on those
branches and is not part of the deployed application.

| Report | Used for | Original branch | Commit |
|---|---|---|---|
| [Walk-forward backtest](season12-walk-forward-backtest.md) | E3 | `feature/season12-walk-forward` | `bb30bd3` |
| [Matchday 6 squad evaluation](md6-squad-evaluation.md) | E2 | `docs/md6-squad-evaluation` | `7ee18be` |
| [Feature and label audit](shared-feature-quality-audit.md) | Discovery of the label censoring | `research/shared-feature-audit` | `0daf2a9` |
| [Label and feature corrections](final-historical-feature-evaluation.md) | E4 | `research/final-historical-features` | `b1d0e8a` |
| [Recommendation benchmark](player-recommendation-benchmark.md) | E5, model selection | `research/player-recommendation` | `a406fb8` |
| [Within-position analysis](within-position-ranking-analysis.md) | Error analysis | `research/within-position-ranking` | `7bf2803` |
| [Ensembles](ensemble-experiment.md) | Not adopted | `research/ensemble-experiment` | `0313b9a` |
| [Position calibration](position-calibration-research.md) | Not adopted | `research/position-calibration` | `ccd6e5f` |
| [Event-based v4](event-based-improvement-research.md) | Not adopted | `research/event-v4` | `6c0c89f` |
| [Availability rule](availability-gate-v1.md) | Not adopted | `feature/availability-gate-v1` | `f24f872` |

E1 is documented in [gradient-boosting-prediction.md](../gradient-boosting-prediction.md). The matchday 5 part of E2 is in
[md5-squad-evaluation.md](../md5-squad-evaluation.md) and
[prospective-evaluation-md5.md](../prospective-evaluation-md5.md).

## Reading notes

- **Compare only within one report.** The player populations differ. For example, the event-based model scores 261
  squad points in E3 and 262 in E4, because E4 includes players that the weighted-average model cannot predict.
- **Names.** "MD" means matchday and "season 12" is 2026/27. `L1` or `+L` is the label correction and `F1` or `+F` the
  feature correction.
- **Status statements are historical.** Each report describes the project when it was written. The label-corrected
  two-stage model was deployed afterwards.
- **Known inconsistencies.** Section 9 of the recommendation benchmark says that every advanced model beats every simple
  baseline on Top-1 and regret. Its own table shows otherwise. Four baselines are also averaged over matchdays 2–6 only,
  while the models are averaged over matchdays 1–6. On the same matchdays, playing time ranks the full list slightly
  worse than almost every model (Spearman .469 against .468–.492), not equally well or better as the report states. The
  project report adds comparisons on the same matchdays, calculated from the benchmark's stored per-matchday results.
