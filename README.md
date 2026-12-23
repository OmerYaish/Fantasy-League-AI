# Fantasy League AI

**Predicting Champions League fantasy points, and turning the predictions into a working fantasy football game**

**Team members:** Omer Yaish, Guy Horn, Omer Setty

**Live application:** <https://fantasy-league-ai.vercel.app> (Hebrew interface)

## Abstract

Fantasy football managers must choose players before each matchday without knowing who will play or score. This project
studies how well a player's fantasy points can be predicted from information available before the deadline, and which
model gives the most useful recommendations. We built a dataset of four UEFA Champions League seasons and compared
weighted averages, recent form, gradient boosting, two-stage boosting and an event-based model under a strictly
chronological protocol. The analysis revealed a hidden defect: exact historical labels existed only for appearances
without a goal or clean sheet, so the boosting models had never been trained on a past goalscorer. Correcting the labels
raised the two-stage model's total from 235 to 285 points in simulated legal squads over six matchdays. In 2,225
recommendation scenarios, its first suggestion averaged 4.86 points, compared with 3.40 before the correction. These
results are retrospective, cover one season, and do not establish statistical significance. The corrected model powers a
deployed web application with squad building, official scoring, private leagues, and recommendations tailored to each
user's budget, squad and open position.

## Contents

1. [Introduction](#1-introduction)
2. [System Specification](#2-system-specification)
3. [System Architecture and Implementation](#3-system-architecture-and-implementation)
4. [Research Methods and Algorithms](#4-research-methods-and-algorithms)
5. [Experimental Design](#5-experimental-design)
6. [Results and Analysis](#6-results-and-analysis)
7. [Application Demonstration](#7-application-demonstration)
8. [Testing and Performance](#8-testing-and-performance)
9. [Conclusions](#9-conclusions)

---

## 1. Introduction

In fantasy football, a manager picks real players under a budget and earns points from what those players do on the
pitch. The Champions League makes this a hard prediction problem. The league phase has only eight matchdays, so there is
little data per player. About half of the selectable players score nothing in a given matchday, while a few score ten
points or more and decide most squads. The best player is also often not a legal choice, because budget, position,
formation and club limits all apply.

The project therefore has two connected parts:

- **Research question.** How well can a player's fantasy points in the next matchday be predicted from information
  available before the deadline, and which model gives the best recommendation for an open squad position?
- **System goal.** Build and deploy a complete fantasy game that serves the selected model to real users.

The main contributions are:

1. a dataset and evaluation framework that prevent the use of information from after the deadline;
2. a comparison of five model families, including negative results;
3. the discovery and correction of a label-censoring defect in the training data;
4. a benchmark that evaluates the decision made in the application, not only the prediction error;
5. a deployed full-stack application that uses the selected model.

---

## 2. System Specification

**Users.** The application is intended for Hebrew-speaking football fans, mainly on mobile phones. A guest can build a
draft squad, receive recommendations, and view fixtures and rules. A signed-in manager can also save a squad, make
transfers before each deadline, receive official scores, and compete in private leagues.

**Functional requirements**

| Area | Requirement |
|---|---|
| Squad | Build a legal squad with starters, substitutes, a captain and a vice-captain; save one squad per season |
| Recommendations | Suggest up to five legal players for the position being filled |
| Deadlines | Lock squads before each matchday and limit transfers afterwards |
| Scoring | Calculate team results from official player points |
| Leagues | Create or join a private league, view standings, and view other members' locked squads |
| Information | Show fixtures, results, and player points by matchday and category |

**Main fantasy rules (2026/27 league phase)**

| Rule | Value |
|---|---|
| Squad | 11 starters and 4 substitutes, one substitute per position; seven formations from 3-4-3 to 5-4-1 |
| Budget and club limit | 120M in total; at most 2 players from one club |
| Transfers and deadline | 3 per matchday; squads lock 30 minutes before the first kickoff |
| Captain | Points are doubled; the vice-captain replaces a captain who did not play |
| Points | Mainly appearance, goals, assists, clean sheets, goals conceded, penalties and cards; the value of a goal depends on position ([full table](backend/app/scoring/rules.py)) |

**Non-functional requirements.** The server must validate every squad independently of the browser. If the match schedule
cannot be verified, editing must be refused. Recommendations should not depend on training a model during a request. The
interface must work in Hebrew, right to left, from a width of 320 pixels.

---

## 3. System Architecture and Implementation

### 3.1 Overview

The frontend uses Next.js 16, React 19 and TypeScript. The backend uses Python, FastAPI and scikit-learn, with data in
MongoDB Atlas. Both are deployed on Vercel under one address ([`vercel.json`](vercel.json)). Data collection, scoring and
prediction preparation are run by an operator from the command line ([`cli.py`](backend/app/cli.py)).

```mermaid
flowchart LR
    UI["Browser<br/>Hebrew interface"]
    subgraph Vercel["Vercel: one public address"]
        FE["Frontend<br/>Next.js"]
        BE["Backend<br/>FastAPI at /api"]
    end
    DB[("MongoDB Atlas")]
    G["Google sign-in"]
    subgraph Offline["Operator's command line"]
        SYNC["Data collection<br/>and scoring"]
        PRE["Prediction<br/>preparation"]
        EVAL["Experiments and<br/>squad optimizer"]
    end
    SRC["Sport5 fantasy data<br/>UEFA club rankings"]

    UI --> FE
    UI --> BE
    BE <--> G
    BE <--> DB
    SRC --> SYNC --> DB
    PRE <--> DB
    DB --> EVAL
```

### 3.2 Data pipeline

Current players, prices, fixtures and official points come from Sport5's public fantasy service. For past seasons Sport5
provides only fixtures, line-ups and match events, so player points are reconstructed by the project's own
[scoring engine](backend/app/scoring). For 2026/27, all 1,007 player rows with both an official and a reconstructed value
agreed ([audit](docs/step-12a1-audit-findings.md)). Features and targets are then built for every season, matchday and
player ([`prediction_dataset.py`](backend/app/services/prediction_dataset.py)).

### 3.3 Squads, scoring and leagues

Users sign in with Google through OpenID Connect; the application stores no passwords and keeps sessions on the server
([`backend/app/auth`](backend/app/auth)). Saving a squad and recording it for the next matchday happen in one atomic
database operation. If a manager skips a matchday, the previous squad is carried forward
([`round_entries.py`](backend/app/services/round_entries.py)).

After a matchday, team scoring uses only official player points. It replaces starters who did not play with the
substitute of the same position, and applies the captain rule. If the official data needed for a team are missing, the
result is stored as *incomplete* with no total; a missing value is never treated as a zero
([`team_scoring.py`](backend/app/services/team_scoring.py)). The pitch and player screens do display `0` when no points
have been reported, but this is only a display choice and does not affect the stored result.

League standings are calculated from these stored results. Equal totals share a rank, and a member with incomplete
results is shown with a partial total and no rank. Other members' squads become visible only after the deadline
([`league_standings.py`](backend/app/services/league_standings.py)).

### 3.4 Recommendation flow

```mermaid
flowchart LR
    A["User selects an<br/>open position"] --> B["Keep only legal<br/>candidates"]
    T["Prepared table:<br/>expected points of<br/>every player"] --> C["Rank by<br/>expected points"]
    B --> C --> D["Show up to<br/>five players"]
```

The model predicts the same expected points for every user. The recommendations are **personalized through the user's
squad**: a candidate must play the required position, fit the remaining budget and club limit, and leave a squad that can
still be completed legally ([`player_recommendations.py`](backend/app/services/player_recommendations.py)). The system
does not learn from user behavior.

Because the predictions are shared, one table can serve all users. An operator prepares it in advance and stores it in
MongoDB. A table is valid only for one matchday, player selection and model version, and never after the deadline. Each
server instance checks at least every five minutes that the underlying data have not changed. If no valid table exists,
the backend trains the model and builds one; if that fails, the panel reports that recommendations are unavailable
([`recommendation_predictions.py`](backend/app/services/recommendation_predictions.py)).

---

## 4. Research Methods and Algorithms

### 4.1 Problem formulation

For player $i$ and matchday $r$, let $y_{i,r}$ be the player's fantasy points, with $y_{i,r}=0$ for a player who does not
appear. Each model estimates the expected points, given only what is known before the cutoff $t_r$, which is no later than
the first kickoff:

```math
\hat y_{i,r} = \mathbb{E}\left[\,y_{i,r} \mid \text{information available before } t_r\,\right]
```

### 4.2 Data and features

The dataset covers the UEFA Champions League seasons 2023/24 to 2026/27: 647 fixtures, 17,581 player appearances and
29,594 feature rows. Between 1,023 and 1,034 selectable players are evaluated per matchday.

| Feature group | Examples |
|---|---|
| Playing time | Appearances, starts, minutes, recent minutes |
| Points and events | Points per appearance, recent points, goals and assists per 90 minutes, clean sheets |
| Match context | Goals scored and conceded by both teams, venue, matchday |
| Position, availability, club strength | Fantasy position, injury flag, UEFA coefficients |

The last group is used only when it was demonstrably captured before the cutoff. Missing values have their own indicator
and are not filled in. Prices and player identities are not model inputs
([`gradient_features.py`](backend/app/prediction/gradient_features.py)).

### 4.3 Models

| Family | Model name | Method |
|---|---|---|
| Weighted average (**WA**) | `wa_uefa_v1_1` | Appearance probability × points per appearance, pulled towards last season and the overall mean when data are scarce |
| Recent form (**RF**) | `rf_uefa_v2_0` | As WA, with more weight on recent appearances |
| Gradient boosting (**GB**) | `gb_v4` | One boosted-tree regressor that predicts matchday points directly |
| Two-stage boosting (**TS**) | `gb_v4_two_stage` | Appearance probability × a regressor trained only on players who appeared |
| Event-based (**EV**) | `event_v3` | Predicts minutes, goals, assists, clean sheets and other events, then applies the scoring rules |

Four families share one estimate of the **appearance probability**. It is based on how often players with a similar
appearance rate, recent minutes and previous-season experience actually appeared, and is reduced for players flagged as
injured or suspended before the deadline ([`appearance.py`](backend/app/prediction/appearance.py)).

The boosting models use histogram gradient boosting with 80 small trees (depth 3, learning rate 0.05) and strong
regularization ([all settings](backend/app/prediction/gradient_boosting.py)). The settings were fixed in advance, and no
hyperparameter search was performed. The event-based model treats goals as a Poisson process, which allows the expected
points to be calculated directly ([description](docs/event-based-prediction.md)).

### 4.4 The label-censoring defect and its correction

Sport5 does not publish players' fantasy positions in past seasons, yet the value of a goal or a clean sheet depends on
position. Originally, only labels that did *not* depend on position were used for training. This looked cautious, but it
**selected the training examples by their outcome**: every past appearance with a goal or clean sheet was removed.

| Past-season training labels (players who appeared) | Original | Corrected |
|---|---:|---:|
| Number of labels | 6,040 | 8,431 |
| Mean points | 1.46 | 2.56 |
| Share with a goal | 0% | 10.6% |

Of 258 past performances worth at least ten points, 256 had been excluded
([audit](docs/research/shared-feature-quality-audit.md)). The boosting models therefore learned from past seasons in
which nobody scored, and they systematically predicted too few points.

The correction, called `historical_labels_v1` (**L**), assumes that a player had the same position in past seasons as in
the current one. Points calculated with that position become the label. Past rows of players without a current position
are removed from the regression, because keeping only their "safe" rows would preserve the bias. Labels for 2026/27 are
unchanged ([`historical_labels.py`](backend/app/prediction/historical_labels.py)).

The deployed model, **`gb_v4_two_stage_historical_labels_v1` (TS + L)**, is the two-stage model with this one change:

```math
\hat y_{i,r} = \max\left(0,\; \hat p_{i,r}\cdot f(x_{i,r})\right)
```

where $\hat p_{i,r}$ is the appearance probability and $f$ is the regressor trained on corrected labels of players who
appeared. The deployed code reproduces the research predictions exactly for all six matchdays
([record](docs/player-recommendations.md#artifact-provenance-and-reproducibility)).

A second correction, `verified_points_features_v1` (**F**), hides past-season points *features* that are censored in the
same way. It was evaluated as TS + F and TS + L + F but not deployed.

### 4.5 Squad optimizer

To compare models by the squads they would choose, an integer program selects the legal squad with the highest predicted
points for the eleven starters ([description](docs/squad-optimization.md)):

```math
\max \sum_i \hat y_i\, s_i \quad\text{subject to}\quad
\sum_i s_i = 11,\quad
\sum_i c_i (s_i+b_i)\le 120,\quad
\sum_{i\in \text{club } k}(s_i+b_i)\le 2
```

Here $s_i$ and $b_i$ mark starters and substitutes and $c_i$ is the price in millions; position limits also apply. With
actual points instead of predictions, the same program gives the best squad possible in hindsight. The optimizer is a
research tool and is not offered in the application.

---

## 5. Experimental Design

### 5.1 Evaluation protocol

All experiments follow the order of time. For each matchday, a model is trained only on matchdays that had already
finished and then predicts the next one.

- **Matchdays 1–4** are walk-forward reconstructions, carried out after the matches.
- **Matchdays 5–6** use inputs captured before the deadline. Predictions of the four original models WA, GB, TS and EV
  were also **frozen before the matches** and protected with a cryptographic hash.

Training stops with an error if any source match is later than the cutoff. Features whose capture time is unknown are
hidden, and features and outcomes are stored separately.

### 5.2 Experiments

| | Purpose | Evaluation data (2026/27) |
|---|---|---|
| **E1** | First comparison of the model families | Matchdays 1–4; 2,872 predictions per model |
| **E2** | Predictions frozen before the matches | Matchdays 5–6; 797 and 819 players |
| **E3** | Original models over all six matchdays | Matchdays 1–6; 4,158 predictions per model |
| **E4** | Effect of the label and feature corrections | Matchdays 1–6; 1,023–1,034 players each |
| **E5** | Recommendations for one open position | Matchdays 1–6; 2,225 scenarios |

The player populations differ, so results should be compared **within** an experiment and not between experiments.

**E5** imitates the application. In each matchday, 14 or 15 generated squads produce scenarios in which one position is
open. All methods rank the same legal candidates, typically more than 300. Results are averaged within each matchday and
then across matchdays. E5 also includes five simple baselines, such as ranking players by price or playing time. Four of
them need results from the current season and are therefore available only from matchday 2.

### 5.3 Metrics

| Metric | Meaning |
|---|---|
| MAE, RMSE | Average prediction error; RMSE gives more weight to large errors |
| Spearman | Agreement between the predicted and actual ranking |
| Squad points | Actual points of the optimized legal squad, without a captain |
| Top-1 | Actual points of the first recommended player |
| Top-5 mean | Average actual points of the five recommended players |
| Hit@5 | How often the five include a player with ten or more points, when one is available |
| Regret | Points lost compared with the best legal candidate |

### 5.4 Validity of the evidence

Four conditions determine how the results can be interpreted.

- **Small sample.** Six matchdays of one season are too few to establish statistical significance.
- **Retrospective selection.** The corrected models were developed after all six matchdays had been played. Their
  results use only pre-deadline inputs, but they are not genuine advance predictions.
- **Unverifiable assumptions.** The correction assumes stable positions across seasons, and past points are calculated
  with the 2026/27 rules. Neither can be confirmed from the available data.
- **Reconstructed conditions.** For matchdays 1–4, prices and positions come from a later snapshot and injury
  information is missing. The squads in E5 are generated, not taken from real users.

---

## 6. Results and Analysis

Bold marks the best value in each column. The complete reports are in [`docs/research`](docs/research/README.md).

### 6.1 Original models

In the first comparison (E1), average error hardly separated the models:

| E1 model | MAE | RMSE | Spearman |
|---|---:|---:|---:|
| WA | 1.452 | **2.508** | .383 |
| RF | 1.450 | 2.514 | .383 |
| GB | **1.436** | 2.567 | **.402** |
| GB without appearance features | 1.470 | 2.605 | .361 |
| TS | 1.443 | 2.510 | .389 |

Removing the playing-time features made GB worse on every metric. Weighting recent matches more strongly (RF) added
little to WA, so RF was not studied further. EV could not be tested under the strict rules, because positions had not been
captured before these matchdays ([source](docs/gradient-boosting-prediction.md)).

Over all six matchdays (E3), the four remaining models again had almost the same MAE, but built squads of very different
quality. The last column shows the part of the total that comes from the frozen predictions (E2):

| E3 model | MAE | RMSE | Spearman | Squad points | Of which frozen (E2) |
|---|---:|---:|---:|---:|---:|
| WA | **1.505** | 2.490 | .353 | 196 | 64 |
| GB | 1.508 | 2.528 | .334 | 243 | **83** |
| TS | **1.505** | 2.476 | .357 | 235 | 77 |
| EV | 1.508 | **2.397** | **.396** | **261** | 81 |
| *Best possible in hindsight* | | | | *784* | *248* |

WA shares the lowest MAE but has the weakest squads. EV is the strongest original model, although its lead depends on a
single matchday with 68 points. In the frozen predictions, GB and EV differ by only two points, so no winner can be
declared. All models remain far from the hindsight optimum. More than half of that gap comes from exceptional individual
scores, which the models rarely anticipated
([walk-forward report](docs/research/season12-walk-forward-backtest.md),
[error analysis](docs/research/within-position-ranking-analysis.md)).

### 6.2 Effect of correcting the training data

E4 changes only the training labels (**L**) or features (**F**) and leaves the algorithms untouched.

![Bar chart of total squad points: two-stage 235 before and 285 after the correction; GB v4 245 before and 282 after](docs/images/chart-label-correction.svg)

*Figure 1. Squad points before and after the label correction (E4, matchdays 1–6). Source:
[correction report, section 7](docs/research/final-historical-feature-evaluation.md).*

| E4 model | Original | + F | + L | + L + F |
|---|---:|---:|---:|---:|
| GB | 245 | 216 | 282 | 271 |
| TS | 235 | **262** | **285** (deployed) | **287** |
| EV (for reference) | **262** | – | – | – |

The label correction improved both boosting models. For TS it also lowered RMSE in all six matchdays and removed most of
the bias; in matchday 2, for example, the average prediction changed from 0.51 points too low to almost exactly right.
The feature correction was inconsistent: without L it reduced the GB total by 29 points and raised the TS total by 27.

![Grouped bar chart by matchday. Original: 48, 37, 38, 35, 47, 30. Corrected: 36, 50, 58, 53, 58, 30](docs/images/chart-matchdays.svg)

*Figure 2. Squad points by matchday for the two-stage model (E4; same source as Figure 1).*

The gain is not uniform. The corrected model was better in four matchdays, equal in one, and **worse in matchday 1**. The
total gain remains positive if any single matchday is removed (30 to 62 points), but MAE increases, and the corrected
model did not identify more players with ten or more points than the original. The evidence supports the correction
without proving a general improvement.

### 6.3 Quality of the recommendations

E5 measures the decision that users actually face in the application.

![Bar chart of Top-1 points: TS + L + F 5.01, TS + L (deployed) 4.86, GB + L 3.79, event-based v3 3.59, playing time 3.41, two-stage original 3.40, price 3.16, GB v4 original 3.04](docs/images/chart-top1.svg)

*Figure 3. Actual points of the first recommended player (E5). The deployed model is highlighted; it is not the highest
value. Source: [benchmark report, section 6.1](docs/research/player-recommendation-benchmark.md).*

| E5 method | Top-1 | Top-1, matchdays 2–6 | Top-5 mean | Hit@5 | Regret |
|---|---:|---:|---:|---:|---:|
| TS + L + F | **5.01** | **5.35** | 3.06 | .34 | **8.58** |
| **TS + L (deployed)** | 4.86 | 5.14 | 3.24 | **.41** | 8.74 |
| GB + L | 3.79 | 3.71 | 3.02 | .31 | 9.80 |
| EV | 3.59 | 3.22 | 3.50 | .38 | 10.00 |
| TS | 3.40 | 3.46 | 3.27 | .27 | 10.20 |
| Event v4 (research) | 3.26 | 2.82 | **3.57** | .33 | 10.34 |
| GB | 3.04 | 3.18 | 3.06 | .19 | 10.56 |
| *Baseline: price* | 3.16 | 2.65 | 2.85 | .31 | 10.43 |
| *Baseline: playing time*† | – | 3.41 | 2.93 | .26 | 10.25 |
| *Baseline: form × appearance rate*† | – | 3.10 | 2.67 | .25 | 10.57 |

† Not available for matchday 1, so every value in the row covers matchdays 2–6. The *matchdays 2–6* column gives a fair
comparison with these baselines.

The two corrected two-stage models give the best first recommendation. The event-based models give a better average
over the five players. WA covers fewer players and was compared separately, where its Top-1 was 2.73 against 4.87 for
TS + L.

The simple baselines are strong. On the same matchdays, ranking by playing time gives a better first recommendation than
GB and EV and almost equals the original TS. It also ranks the complete list of candidates almost as well as the models
(Spearman .469, against .481 for TS + L). The value of the corrected models is therefore concentrated at the top of the
list.

The number of scenarios overstates the amount of evidence. Within a matchday and position, a method usually puts the same
player first, so E5 rests on **about 24 distinct outcomes per method**, not 2,225 independent ones.

### 6.4 Model selection

**Objective.** The first recommendation is the most prominent suggestion and the closest to the user's decision, so Top-1
and regret are the primary criteria. The panel, however, shows five players, and a user may reject the first because of
personal preference. The rest of the list must also be useful, which is measured by Top-5 mean and Hit@5.

**What the benchmark shows.** These criteria favor different versions of the corrected model:

| | TS + L (deployed) | TS + L + F |
|---|---:|---:|
| Top-1 | 4.86 | **5.01** |
| Regret | 8.74 | **8.58** |
| Top-5 mean | **3.24** | 3.06 |
| Hit@5 | **.41** | .34 |

TS + L + F has a small advantage in the first recommendation, but the two versions are nearly indistinguishable there. In
a direct comparison of their most frequent first choice in each of the 24 matchday-position combinations, TS + L + F
scored higher once and the two were equal 23 times. TS + L is better over the
full list. Its five suggestions average 0.18 points more, and they include a high scorer more often. Compared with the
original TS, its first recommendation gained 1.46 points. Compared with the playing-time baseline on the same matchdays,
it gained 1.73 points. EV has the better list average, but its first recommendation scored 1.27 points less.

**Design choice.** We deployed TS + L. This is a judgment and not a consequence of a single metric. Once the labels are
corrected, the additional feature correction changes RMSE by at most 0.006 and the squad total by only 2 points, and its
effect on squads varied between models. With so few matchdays, we preferred the version with one correction fewer, since a
more complex pipeline would need clearer evidence of a benefit.

**Strength of the evidence.** The choice is reasonable but not statistically established. The comparison rests on about 24
distinct outcomes per method from six matchdays, and the first choices of the two versions differed in score in only one
of them. The benchmark therefore does not show that either version is statistically superior. An earlier project report recommended
keeping the original models, with EV as the most defensible choice, because the correction relies on an unverifiable
assumption and was developed after the matches. We accepted that risk because E5, which came later, measures the
application's task directly.

### 6.5 Approaches that were not adopted

| Approach | Finding |
|---|---|
| [Averaging GB, TS and EV](docs/research/ensemble-experiment.md) | Best MAE and ranking, but 250 squad points against 261 for EV |
| [Combining the models' ranks](docs/research/ensemble-experiment.md) | 267 squad points, but the lead disappears if any one of four matchdays is removed |
| [Calibration by position](docs/research/position-calibration-research.md) | Lower RMSE, but no credible improvement in squads |
| [Excluding injured or suspended starters](docs/research/availability-gate-v1.md) | Changed one of eight squads, by one point |
| [Restoring censored goals in EV (Event v4)](docs/research/event-based-improvement-research.md) | Slightly lower error, but 245 squad points against 262 |

In most of these cases, a better average metric did not lead to better squads.

---

## 7. Application Demonstration

The application is available at **<https://fantasy-league-ai.vercel.app>**. Squads, recommendations, fixtures and rules
can be used without an account.

*The screenshots were taken from a local build of the deployed version. The squad, player and fixture screens show real
competition data; the league screens use synthetic test data. Player portraits and club logos belong to their respective
owners.*

### 7.1 Building a squad

<p align="center"><img src="docs/images/squad.jpg" width="640" alt="My Team screen: a complete 3-4-3 squad on a football pitch, four substitutes, remaining budget and a countdown to the deadline"></p>

*Figure 4. The main squad screen. The header shows the remaining budget, transfers, points and time to the deadline. The
letters ק and ס mark the captain and vice-captain. This squad was built by accepting the first recommendation for every
position; it is legal and costs exactly 120M.*

### 7.2 Recommendations

<p align="center"><img src="docs/images/recommendations.jpg" width="640" alt="Add Player panel open beside the pitch, with recommended midfielders above the search field, filters and full player list"></p>

*Figure 5. Selecting an empty position opens the Add Player panel. The cards at the top are the deployed model's
recommendations for this squad and position. The full list, with search and filters, remains available below.*

### 7.3 Player details

<p align="center"><img src="docs/images/player-details.jpg" width="400" alt="Player details with season points, next match, points by matchday, scoring breakdown and captain buttons"></p>

*Figure 6. Points in every matchday and how they were earned. The same screen is used to choose the captain and
vice-captain, move a player to the bench, or remove the player.*

### 7.4 Private leagues

<p align="center"><img src="docs/images/league-standings.jpg" width="640" alt="Private league with an invitation code and a standings table of four synthetic teams"></p>

*Figure 7. A private league as seen by its administrator, with the invitation code and standings. Equal totals share first
place, and a team with incomplete results has a partial total and no rank (synthetic data).*

<p align="center"><img src="docs/images/league-member-squad.jpg" width="400" alt="Read-only view of another league member's locked squad, with starters, substitutes, captain and total points"></p>

*Figure 8. Another member's squad for a completed matchday. It is read-only and becomes visible only after the deadline
(synthetic data).*

### 7.5 Fixtures and mobile layout

<p align="center"><img src="docs/images/matches.jpg" width="640" alt="Fixtures of matchday 7 with kickoff times and club logos"></p>

*Figure 9. Fixtures and results by matchday.*

<p align="center">
  <img src="docs/images/mobile-squad.jpg" width="270" alt="Mobile view of the squad on the pitch">
  &nbsp;&nbsp;
  <img src="docs/images/mobile-recommendations.jpg" width="270" alt="Mobile view of the recommendations and player list">
</p>

*Figure 10. The squad and recommendation screens on a mobile phone.*

---

## 8. Testing and Performance

| Test suite | Result |
|---|---|
| Backend unit and integration tests | 973 run, no failures, 3 skipped |
| Frontend unit tests | 282 passed |
| Browser tests of leagues and team names | 27 of 27 checks passed |

All results are for the deployed commit `f8f130b`. The tests cover the squad rules, deadlines, scoring, leagues, access
control, data leakage and the determinism of the models. They use substitutes for the database, Google and Sport5, and never contact production. The three skipped tests
require a replicated database that was not available locally. Backend and frontend check their squad rules against the
same [shared cases](shared/squad-validation-cases.json).

**Recommendation response time.** Building the prediction table takes about 30 seconds, which is too long for a user
request. Preparing it in advance removes this step.

| Measurement | Environment | Time |
|---|---|---:|
| Building the table | Local | 30–33 s |
| First request with a prepared table | Local | 2.7–2.8 s |
| Following requests | Local | 0.9–1.5 s |
| Ten consecutive requests | Production | 1.9–3.1 s |
| Two slow requests | Production | 9.3 s and 9.9 s |

The production times come from a small manual test over the internet and are not directly comparable with the local ones.
The two slow requests were probably caused by new server instances starting, although this was not confirmed.
All 15 production responses in the test matched the recommendations calculated locally.

---

## 9. Conclusions

**Reliable training data mattered more than a more complex algorithm.** The largest improvement in this project came from
discovering that the apparently safe historical labels had been selected by their outcome. Training only on labels known
with certainty had introduced a systematic bias, because certainty itself depended on whether a player had scored.

**Correcting the labels improved decisions, though not uniformly.** With the same algorithm, squad points of the two-stage
model rose from 235 to 285 over six matchdays, and its first recommendation rose from 3.40 to 4.86 points. The gain did
not appear in every matchday, and it remains a retrospective result from a small sample.

**Prediction error and decision quality are different properties.** Models with almost identical MAE differed by up to 65
squad points, and several changes that reduced error did not improve squads. A model intended to support decisions should
be evaluated on those decisions.

**Recommendation models are most useful at the top of the list.** The corrected model gave better first suggestions than
the original models and simple baselines. Over the full list of candidates, ranking by playing time was almost as
effective, and exceptional performances remained largely unpredictable.

**The selected model works as part of a complete system.** The deployed application combines the predictions with each
user's budget, squad and open position, and embeds them in a working fantasy game with verified rules, official scoring
and private leagues. The project thus connects a research finding to a tool that people can use.
