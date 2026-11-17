"""Event model math, allocations, scoring, read-only loading and chronological integration."""
import asyncio
import copy
import math
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock

from app.prediction.backtest import BacktestInputs, BacktestIntegrityError, load_backtest_inputs, run_backtest
from app.prediction.event_based import (
    EXPERIMENTS, EventBased, EventBasedConfig, fixture_appearance_probability,
    poisson_excess, poisson_probability, scoring_expectation,
)
from app.prediction.event_history import prepare_event_history
from app.prediction.interface import MatchdayRef, TrainingData, freeze, row_key
from app.prediction.registry import EVENT_COMPARISON, MODELS
from app.repositories.fantasy import FantasyRepository
from app.scoring import rules
from app.scoring.models import Position
from app.services.prediction_dataset import DatasetInputs, SeasonInfo, build_dataset
from tests.db.fake_mongo import FakeDatabase

D = datetime(2026, 9, 1, 20)
S = 12


def sources():
    fixtures, apps, raw, snapshots = [], [], [], []
    for rnd in range(1, 5):
        kickoff = D + timedelta(days=7 * (rnd - 1))
        fixtures.append({"season_id": S, "id": rnd, "round_id": rnd, "team_a_id": 101, "team_b_id": 102,
                         "kickoff": kickoff, "is_finished": True, "team_a_goals": 2, "team_b_goals": 1})
        events = [
            {"PlayerId": 4, "TeamId": 101, "EventType": 1},
            {"PlayerId": 4, "TeamId": 101, "EventType": 1},
            {"PlayerId": 8, "TeamId": 102, "EventType": 1},
            {"PlayerId": 3, "TeamId": 101, "EventType": 2},
            {"PlayerId": 7, "TeamId": 102, "EventType": 2},
            {"PlayerId": 2, "TeamId": 101, "EventType": 5},
        ]
        raw.append({"season_id": S, "fixture_id": rnd, "result_data": {
            "GameEvents": events,
            "GameCompositionModel": {"Team1": {"Play": list(range(11))}, "Team2": {"Play": list(range(11, 22))}},
        }})
        for pid in range(1, 10):
            position = (pid - 1) % 4 + 1
            team = 101 if pid < 5 or pid == 9 else 102
            snapshots.append({"season_id": S, "round_id": rnd, "player_id": pid, "team_id": team,
                              "position_code": position, "first_synced_at": kickoff - timedelta(days=1)})
            if pid == 9:
                continue  # never appeared, but known pre-cutoff candidate
            minutes = 90 if position in (1, 2) else (30 if rnd % 2 else 75)
            apps.append({"season_id": S, "fixture_id": rnd, "round_id": rnd, "player_id": pid,
                         "team_id": team, "minutes": minutes, "started": minutes >= 60,
                         "position_code": position, "points": 2, "goals_conceded": 1 if team == 101 else 2,
                         "source": "reconstructed", "appearance_status": "ok"})
    return fixtures, apps, raw, snapshots


def data():
    fixtures, apps, raw, snapshots = sources()
    season = SeasonInfo(S, 2026, True, [{"id": r, "index": r, "title": str(r)} for r in range(1, 5)], {101, 102})
    built = build_dataset(DatasetInputs([season], fixtures, apps,
                                       {(r["season_id"], r["fixture_id"]): r["result_data"] for r in raw},
                                       pool_snapshots=snapshots), D + timedelta(days=40))
    fxs, appearances = prepare_event_history(fixtures, apps, raw)
    return BacktestInputs(built.features, built.targets, {(S, f["round_id"]): f["kickoff"] for f in fixtures},
                          fixtures=fxs, appearances=appearances)


def training():
    d = data()
    return TrainingData(D + timedelta(days=21),
                        tuple(MatchdayRef(S, r, r, D + timedelta(days=7 * (r - 1)), D + timedelta(days=7 * (r - 1)))
                              for r in (1, 2, 3)),
                        freeze([r for r in d.features if r["round_id"] < 4]),
                        freeze([t for t in d.targets if t["round_id"] < 4]),
                        freeze([f for f in d.fixtures if f["round_id"] < 4]),
                        freeze([a for a in d.appearances if a["round_id"] < 4]))


def candidates():
    return [r for r in data().features if r["round_id"] == 4]


def fitted(config=None):
    model = EventBased(config)
    model.fit(training())
    return model


class PoissonAndScoringTest(unittest.TestCase):
    def test_probabilities_and_mean(self):
        for mean in (0, 0.01, 0.5, 2, 6, 12):
            probs = [poisson_probability(mean, n) for n in range(100)]
            self.assertAlmostEqual(sum(probs), 1)
            self.assertAlmostEqual(sum(n * p for n, p in enumerate(probs)), mean)
            self.assertAlmostEqual(sum(max(0, n - 1) * p for n, p in enumerate(probs)), poisson_excess(mean))

    def test_invalid_poisson_arguments(self):
        for mean in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                poisson_probability(mean, 0)
            with self.assertRaises(ValueError):
                poisson_excess(mean)
        with self.assertRaises(ValueError):
            poisson_probability(2, 1.5)

    def test_scoring_matches_exact_sum_over_actual_rules(self):
        dist = {0: 0.1, 59: 0.2, 60: 0.3, 90: 0.4}
        for pos in Position:
            actual = scoring_expectation(pos, dist, 0.02, 0.01, 1.8, {"yellow_cards": 0.003})
            goal = conceded = cs = 0
            for m, w in dist.items():
                for n in range(60):
                    goal += w * poisson_probability(0.02 * m, n) * rules.goal_points(n, pos)
                    prob = poisson_probability(1.8 * m / 90, n)
                    conceded += w * prob * rules.goals_conceded_points(n, pos)
                    cs += w * prob * rules.clean_sheet_points(m, n, pos)
            self.assertAlmostEqual(actual["goals"], goal)
            self.assertAlmostEqual(actual["goals_conceded"], conceded)
            self.assertAlmostEqual(actual["clean_sheet"], cs)
            self.assertAlmostEqual(actual["minutes"], 1.7)
            self.assertAlmostEqual(actual["yellow_cards"], -sum(m * w for m, w in dist.items()) * 0.003)

    def test_threshold_uses_distribution_not_mean(self):
        pts = scoring_expectation(Position.DEF, {30: 0.5, 90: 0.5}, 0, 0, 0, {})
        self.assertEqual(pts["minutes"], 1.5)  # not 2 for the average of 60 minutes
        self.assertEqual(pts["clean_sheet"], 2)  # not 4
        sub = scoring_expectation(Position.DEF, {59: 1}, 0, 0, 3, {})
        self.assertEqual(sub["clean_sheet"], 0)
        self.assertLess(sub["goals_conceded"], 0)  # penalty applies below 60 minutes too

    def test_on_pitch_clean_sheet_not_whole_match(self):
        pts = scoring_expectation(Position.DEF, {60: 1}, 0, 0, 3, {})
        self.assertAlmostEqual(pts["clean_sheet"], 4 * math.exp(-2))
        self.assertNotEqual(pts["clean_sheet"], 4 * math.exp(-3))
        for pos in (Position.MID, Position.FWD):
            p = scoring_expectation(pos, {90: 1}, 0, 0, 0, {})
            self.assertEqual(p["clean_sheet"], 0)
            self.assertEqual(p["goals_conceded"], 0)


class TeamGoalsTest(unittest.TestCase):
    def test_shrinkage_and_unseen_teams(self):
        m = fitted()
        r = candidates()[0]
        f = dict(r["fixtures"][0], neutral_venue_possible=False)
        own, opp = m.team_goals(r, f)
        a = (6 + 5 * 1.5) / 8 / 1.5
        d = (6 + 5 * 1.5) / 8 / 1.5
        self.assertAlmostEqual(own, 2 * a * d)
        self.assertGreater(own, opp)
        new = dict(r, team_id=800)
        f = dict(f, opponent_team_id=801)
        self.assertEqual(m.team_goals(new, f), (2, 1))

    def test_defense_and_home_away_and_neutral(self):
        m = fitted()
        r = dict(candidates()[0], team_id=800)
        f = dict(r["fixtures"][0], opponent_team_id=801, neutral_venue_possible=False)
        self.assertEqual(m.team_goals(r, dict(f, is_home=False)), (1, 2))
        self.assertEqual(m.team_goals(r, dict(f, neutral_venue_possible=True)), (1.5, 1.5))
        m.teams[801] = [(1, 4)] * 8
        self.assertGreater(m.team_goals(r, f)[0], 2)

    def test_uefa_missing_neutral_and_fixture_symmetry(self):
        m = fitted(EventBasedConfig(uefa_beta=0.1))
        r = dict(candidates()[0], team_weighted_strength=30, team_uefa_missing_ranking=False)
        f = dict(r["fixtures"][0], opp_weighted_strength=10, opp_uefa_missing_ranking=False)
        own, opp = m.team_goals(r, f)
        reverse = dict(r, team_id=f["opponent_team_id"], team_weighted_strength=10)
        rf = dict(f, opponent_team_id=r["team_id"], opp_weighted_strength=30, is_home=False)
        self.assertEqual(m.team_goals(reverse, rf), (opp, own))
        neutral = fitted().team_goals(r, f)
        self.assertGreater(own, neutral[0])
        self.assertLess(opp, neutral[1])
        for missing in (dict(r, team_uefa_missing_ranking=True), dict(r, team_weighted_strength=None)):
            self.assertEqual(m.team_goals(missing, f), neutral)

    def test_prior_is_learned_not_future_score(self):
        t = training()
        m = EventBased()
        earlier = tuple(dict(f, team_a_goals=0, team_b_goals=0) for f in t.fixtures)
        m.fit(replace(t, fixtures=earlier))
        self.assertEqual(m.league, 0.05)
        self.assertLess(m.team_goals(candidates()[0], candidates()[0]["fixtures"][0])[0], 0.1)


class MinutesAndAllocationTest(unittest.TestCase):
    def test_conditional_and_unconditional_minutes(self):
        m = fitted()
        rows = candidates()
        m.predict(rows)
        for r in rows:
            e = m.explanations[row_key(r)]
            self.assertAlmostEqual(sum(e["minutes_distribution"].values()), 1)
            self.assertAlmostEqual(e["minutes"], e["appearance_probability"] * e["minutes_given_appearance"])
            self.assertGreaterEqual(e["minutes"], 0)
            self.assertLessEqual(e["minutes"], 120 * e["appearance_probability"])
            self.assertAlmostEqual(e["goals_conceded"], e["minutes"] * e["fixtures"][0]["opponent_goals"] / 90)

    def test_simple_and_historical_minutes_differ(self):
        r = next(r for r in candidates() if r["player_id"] == 4)
        simple, detailed = fitted(EventBasedConfig(minutes_model="simple")), fitted()
        self.assertEqual(len(simple.minutes_distribution(r)), 1)
        self.assertGreater(len(detailed.minutes_distribution(r)), 1)
        self.assertNotEqual(simple.predict([r]), detailed.predict([r]))

    def test_recent_starts_and_substitutions_change_distribution(self):
        m = fitted()
        r = candidates()[0]
        baseline = m.minutes_distribution(r)
        last = dict(m.players[r["player_id"]][-1], minutes=10, started=False)
        m.players[r["player_id"]] = m.players[r["player_id"]] + [last] * 4
        changed = m.minutes_distribution(r)
        self.assertLess(sum(k * v for k, v in changed.items()), sum(k * v for k, v in baseline.items()))
        self.assertLess(sum(v for k, v in changed.items() if k >= 60), sum(v for k, v in baseline.items() if k >= 60))

    def test_team_allocation_caps_and_unallocated_mass(self):
        m = fitted()
        rows = candidates()
        m.predict(rows)
        details = m.predict_events()
        for team in (101, 102):
            selected = [e for e in details.values() if e["team_id"] == team]
            team_goals = selected[0]["fixtures"][0]["team_goals"]
            self.assertLessEqual(sum(e["goals"] for e in selected), team_goals * m.scorer_fraction + 1e-12)
            self.assertLessEqual(sum(e["assists"] for e in selected), team_goals * m.assist_fraction + 1e-12)
        lone = next(r for r in rows if r["player_id"] == 4)
        m.appearance.predict = Mock(return_value=0.001)
        m.predict([lone])
        e = m.explanations[row_key(lone)]
        self.assertLess(e["goals"], e["fixtures"][0]["team_goals"] * 0.01)
        self.assertGreater(e["fixtures"][0]["unallocated_goal_fraction"], 0.99)

    def test_appearance_is_not_squared(self):
        r = next(r for r in candidates() if r["player_id"] == 4)
        m = fitted()
        m.appearance.predict = Mock(return_value=0.2)
        low = m.predict([r])[row_key(r)]
        m.appearance.predict = Mock(return_value=0.4)
        high = m.predict([r])[row_key(r)]
        self.assertAlmostEqual(high, 2 * low)  # roster mass stays below the denominator floor

    def test_extreme_scorer_cannot_absorb_team_goals_when_unlikely(self):
        m = fitted()
        r = candidates()[3]
        m.rate = Mock(return_value=100.0)
        m.appearance.predict = Mock(return_value=0.01)
        m.predict([r])
        e = m.explanations[row_key(r)]
        self.assertLessEqual(e["goals"], 0.01 * e["fixtures"][0]["team_goals"])
        self.assertLessEqual(e["assists"], 0.01 * e["fixtures"][0]["team_goals"])

    def test_multiple_fixtures_preserve_matchday_probability(self):
        m = fitted()
        r = next(r for r in candidates() if r["player_id"] == 4)
        m.teams[1001] = [(3, 4)] * 5
        f = dict(r["fixtures"][0], fixture_id=100, opponent_team_id=1001)
        r = dict(r, fixtures=[r["fixtures"][0], f], n_fixtures=2)
        m.predict([r])
        e = m.explanations[row_key(r)]
        p, q = e["appearance_probability"], e["fixture_appearance_probability"]
        self.assertAlmostEqual(1 - (1 - q) ** 2, p)
        self.assertAlmostEqual(e["minutes"], 2 * q * e["minutes_given_appearance"])
        self.assertAlmostEqual(e["goals"], sum(f["goals"] for f in e["fixtures"]))
        self.assertNotEqual(e["fixtures"][0]["team_goals"], e["fixtures"][1]["team_goals"])
        self.assertLessEqual(e["clean_sheet_60_probability"], p)
        for prob in (0, 0.01, 0.5, 0.99, 1):
            for n in (1, 2, 3):
                q = fixture_appearance_probability(prob, n)
                self.assertAlmostEqual(1 - (1 - q) ** n, prob)

    def test_sparse_and_never_appeared_use_observed_priors(self):
        m = fitted()
        r = next(r for r in candidates() if r["player_id"] == 9)
        self.assertNotIn(9, m.players)
        self.assertIsNotNone(m.predict([r])[row_key(r)])
        self.assertEqual(m.rate(r, "goals"), m.rate_priors[(Position.GK, "goals")])

    def test_missing_position_abstains_not_current_assumed(self):
        r = dict(candidates()[0], position_code=None, position_code_assumed=4)
        m = fitted()
        self.assertIsNone(m.predict([r])[row_key(r)])
        self.assertEqual(m.explanations[row_key(r)]["reason"], "abstain_unknown_position")

    def test_unknown_historical_positions_use_labelled_global_prior(self):
        t = training()
        m = EventBased()
        m.fit(replace(t, appearances=tuple(dict(a, position_code=None) for a in t.appearances)))
        r = candidates()[3]
        self.assertIsNotNone(m.predict([r])[row_key(r)])
        self.assertEqual(m.explanations[row_key(r)]["population_basis"], "all_positions")
        self.assertTrue(all(a["position_code"] is None for a in m.apps))

    def test_retrospective_prediction_position_is_not_used(self):
        m = fitted()
        r = dict(candidates()[0], position_source="current_season_pool")
        self.assertIsNone(m.predict([r])[row_key(r)])
        self.assertEqual(m.explanations[row_key(r)]["reason"], "abstain_position_not_point_in_time")
        r["position_source"] = "pool_snapshot_before_cutoff"
        r["provenance"] = {"pool_snapshot_synced_at": r["cutoff_at"]}
        self.assertIsNone(m.predict([r])[row_key(r)])
        rows = candidates()
        r = dict(rows[0], position_source="current_season_pool")
        base = m.predict([r, *rows[1:]])
        r["position_code"] = 4
        self.assertEqual(base, m.predict([r, *rows[1:]]))  # unknown candidates cannot leak via allocations

    def test_retrospective_training_positions_do_not_classify_event_priors(self):
        t = training()
        features = tuple(dict(r, position_source="current_season_pool") for r in t.features)
        a, b = EventBased(), EventBased()
        a.fit(replace(t, features=features))
        appearances = tuple(dict(r, position_code=5-r["position_code"]) for r in t.appearances)
        b.fit(replace(t, features=features, appearances=appearances))
        self.assertEqual(a.predict(candidates()), b.predict(candidates()))
        self.assertEqual(a.fit_summary["point_in_time_position_appearances"], 0)
        self.assertTrue(all(e["population_basis"] == "all_positions" for e in a.predict_events().values()))

    def test_missing_points_do_not_remove_event_history(self):
        t = training()
        changed = replace(t, targets=tuple(dict(x, target_points=None, target_quality="provisional_assumed_position") for x in t.targets))
        a, b = fitted(), EventBased()
        b.fit(changed)
        self.assertEqual(a.predict(candidates()), b.predict(candidates()))

    def test_transfer_keeps_player_events_and_destination_strength(self):
        m = fitted()
        r = dict(candidates()[3], team_id=999, team_source="pool_snapshot", team_conflict=True)
        self.assertEqual(m.rate(r, "goals"), m.rate(candidates()[3], "goals"))
        m.predict([r])
        self.assertTrue(m.explanations[row_key(r)]["team_conflict"])
        self.assertEqual(m.explanations[row_key(r)]["team_id"], 999)


class DataAndIntegrationTest(unittest.TestCase):
    def test_event_history_preserves_unknowns_and_does_not_mutate_sources(self):
        fixtures, apps, results, _ = sources()
        original = copy.deepcopy((fixtures, apps, results))
        _, prepared = prepare_event_history(fixtures, apps, results)
        self.assertEqual(prepared[3]["events"]["goals"], 2)
        self.assertEqual(prepared[1]["events"]["yellow_cards"], 1)
        apps[0]["position_code"] = None
        _, missing = prepare_event_history(fixtures, apps[:1], [])
        self.assertIsNone(missing[0]["position_code"])
        self.assertIsNone(missing[0]["events"]["goals"])
        apps[0]["position_code"] = 1
        self.assertEqual((fixtures, apps, results), original)

    def test_missing_event_stream_is_not_zero_and_partial_labels_are_not_denominators(self):
        fixtures, apps, _, _ = sources()
        _, prepared = prepare_event_history(fixtures, apps[:1], [{"season_id": S, "fixture_id": 1, "result_data": {}}])
        self.assertIsNone(prepared[0]["events"]["goals"])
        self.assertIsNone(prepared[0]["events"]["assists"])
        apps[0]["components"] = {"Goals": 7}
        _, prepared = prepare_event_history(fixtures, apps[:1], [])
        self.assertIsNone(prepared[0]["events"]["goals"])  # recorded current GK position is not proof
        t = training()
        missing = dict(t.appearances[0], minutes=120, events={})
        a, b = fitted(), EventBased()
        b.fit(replace(t, appearances=t.appearances + (missing,)))
        r = candidates()[0]
        self.assertEqual(a.rate(r, "goals"), b.rate(r, "goals"))

    def test_uncertain_minutes_excluded_and_quality_preserved(self):
        t = training()
        uncertain = dict(t.appearances[0], minutes=120, appearance_status="uncertain")
        m = EventBased()
        m.fit(replace(t, appearances=t.appearances + (uncertain,)))
        self.assertEqual(m.apps, fitted().apps)
        self.assertEqual(m.fit_summary["excluded_appearance_rows"], 1)

    def test_own_goal_and_assisted_fractions_use_only_complete_streams(self):
        fixtures, apps, raw, _ = sources()
        raw[0]["result_data"]["GameEvents"][0]["IsOwnGoal"] = True
        prepared, _ = prepare_event_history(fixtures, apps, raw)
        self.assertEqual(prepared[0]["event_goals"], 3)
        self.assertEqual(prepared[0]["scorer_goals"], 2)
        self.assertEqual(prepared[0]["assisted_goals"], 2)
        raw[0]["result_data"]["GameEvents"].pop(0)
        prepared, _ = prepare_event_history(fixtures, apps, raw)
        self.assertNotIn("event_goals", prepared[0])
        _, prepared_apps = prepare_event_history(fixtures, apps, raw)
        self.assertIsNone(prepared_apps[0]["events"]["goals"])

    def test_nonnegative_floor_is_explicit_and_cards_ablation_is_isolated(self):
        t = training()
        bad_cards = tuple(dict(a, events=dict(a["events"], yellow_cards=100)) for a in t.appearances)
        m = EventBased()
        m.fit(replace(t, appearances=bad_cards))
        r = candidates()[1]
        self.assertEqual(m.predict([r])[row_key(r)], 0)
        self.assertGreater(m.explanations[row_key(r)]["nonnegative_floor_adjustment"], 0)
        without = EventBased(EventBasedConfig(discipline=False))
        without.fit(replace(t, appearances=bad_cards))
        self.assertGreater(without.predict([r])[row_key(r)], 0)
        self.assertNotIn("yellow_cards", without.explanations[row_key(r)]["components"])
        self.assertIn("penalties_won", without.explanations[row_key(r)]["components"])

    def test_optional_penalty_events_and_shootouts(self):
        fixtures, apps, results, _ = sources()
        results[0]["result_data"]["GameEvents"] += [
            {"PlayerId": 1, "EventType": 9}, {"PlayerId": 1, "EventType": 7},
            {"PlayerId": 1, "EventType": 8}, {"PlayerId": 1, "EventType": 10},
            {"PlayerId": 1, "EventType": 11},
        ]
        _, prepared = prepare_event_history(fixtures, apps, results)
        e = prepared[0]["events"]
        self.assertEqual((e["penalties_saved"], e["penalties_caused"], e["penalties_won"]), (1, 1, 1))
        self.assertEqual(e["goals"], 0)

    def test_missing_events_omitted_and_disclosed(self):
        t = training()
        appearances = tuple(dict(a, events={"goals": a["events"]["goals"]}) for a in t.appearances)
        fixtures = tuple({k: v for k, v in f.items() if k not in ("event_goals", "scorer_goals", "assisted_goals")}
                         for f in t.fixtures)
        m = EventBased()
        m.fit(replace(t, appearances=appearances, fixtures=fixtures))
        r = candidates()[3]
        self.assertIsNotNone(m.predict([r])[row_key(r)])
        self.assertIn("yellow_cards", m.explanations[row_key(r)]["omitted_components"])
        self.assertIn("team_assist_fraction", m.explanations[row_key(r)]["omitted_components"])
        self.assertEqual(m.explanations[row_key(r)]["assists"], 0)

    def test_cold_start_and_refit_reset(self):
        m = fitted()
        m.fit(TrainingData(training().cutoff_at, (), (), ()))
        self.assertTrue(all(v is None for v in m.predict(candidates()).values()))
        self.assertEqual(m.fit_summary["completed_fixtures"], 0)
        self.assertIsNone(m.assist_fraction)

    def test_future_and_unfinished_history_rejected(self):
        t = training()
        for f in (dict(t.fixtures[0], kickoff=t.cutoff_at), dict(t.fixtures[0], is_finished=False),
                  dict(t.fixtures[0], round_id=99)):
            with self.assertRaises(BacktestIntegrityError):
                EventBased().fit(replace(t, fixtures=(f,)))
        with self.assertRaises(BacktestIntegrityError):
            EventBased().fit(replace(t, appearances=(dict(t.appearances[0], fixture_id=900),)))
        m = fitted()
        with self.assertRaises(BacktestIntegrityError):
            m.predict([dict(candidates()[0], max_source_kickoff=t.cutoff_at)])

    def test_framework_filters_raw_future_data_and_reproducibility(self):
        models = {n: MODELS[n] for n in EVENT_COMPARISON}
        d = data()
        original = copy.deepcopy(d)
        base = run_backtest(d, models)
        self.assertEqual(d, original)
        self.assertEqual(base, run_backtest(d, models))
        changed = copy.deepcopy(d)
        changed.fixtures[-1]["team_a_goals"] = 30
        changed.appearances[-1]["events"]["goals"] = 30
        changed.targets = [dict(t, target_points=99) if t["round_id"] == 4 else t for t in changed.targets]
        future = run_backtest(changed, models)
        self.assertEqual(base["matchdays"][:3], future["matchdays"][:3])
        self.assertEqual(base["models"], future["models"])  # even last fit cannot see round 4
        for name in EXPERIMENTS:
            summary = next(m for m in base["models"] if m["name"] == name)
            self.assertEqual([s["completed_fixtures"] for s in summary["fit_summaries"]], [0, 1, 2, 3])
            self.assertGreater(base["aggregate"][name]["verified"]["coverage"]["predicted"], 0)
            events = base["matchdays"][-1]["models"][name]["events"]
            self.assertEqual(events["team_goals"]["n"], 2)  # not one repeated target per player
            self.assertGreater(events["minutes"]["n"], 0)
            self.assertIsNotNone(events["clean_sheet_60_probability"]["brier"])
        self.assertNotEqual(base["input_fingerprint"], future["input_fingerprint"])

    def test_framework_holds_back_whole_matchday_until_completed(self):
        d = data()
        d.last_kickoff[(S, 2)] = D + timedelta(days=14, hours=-1)
        r = run_backtest(d, {"event_v3": MODELS["event_v3"]})
        summaries = r["models"][0]["fit_summaries"]
        self.assertEqual([s["completed_fixtures"] for s in summaries], [0, 1, 1, 3])

    def test_loader_is_read_only(self):
        d = data()
        fixtures, appearances, raw, _ = sources()
        db = FakeDatabase()
        for collection, docs in (("prediction_features", d.features), ("prediction_targets", d.targets),
                                 ("fixtures", fixtures), ("player_match_stats", appearances), ("fixture_results", raw)):
            for doc in docs:
                asyncio.run(db[collection].insert_one(copy.deepcopy(doc)))
        db["players"]
        before = {name: copy.deepcopy(collection.docs) for name, collection in db._collections.items()}
        for collection in before:
            for operation in ("bulk_write", "update_many", "delete_many", "insert_one", "create_indexes"):
                db.fail_on[f"{collection}.{operation}"] = RuntimeError("backtesting must not write")
        loaded = asyncio.run(load_backtest_inputs(FantasyRepository(db)))
        self.assertEqual(loaded.fixtures, d.fixtures)
        self.assertEqual(loaded.appearances, d.appearances)
        self.assertEqual({name: collection.docs for name, collection in db._collections.items()}, before)

    def test_versioned_ablation_grid_and_unchanged_baselines(self):
        self.assertEqual(MODELS["wa_uefa_v1_1"]().version, "1.1+faf3261f52")
        self.assertEqual(MODELS["rf_uefa_v2_0"]().version, "2.0+482be49d99")
        versions = [MODELS[n]().version for n in EXPERIMENTS]
        self.assertEqual(len(set(versions)), len(versions))
        self.assertEqual(versions, [MODELS[n]().version for n in EXPERIMENTS])
        for cfg in (dict(team_smoothing=0), dict(uefa_beta=-1), dict(minutes_model="other"),
                    dict(minutes_half_life=float("nan"))):
            with self.assertRaises(ValueError):
                EventBasedConfig(**cfg)

    def test_components_finite_nonnegative_output_and_no_mutation(self):
        for cfg in EXPERIMENTS.values():
            m = fitted(cfg)
            rows = candidates()
            before = copy.deepcopy(rows)
            values = m.predict(rows)
            self.assertEqual(rows, before)
            self.assertEqual(values, m.predict(list(reversed(rows))))
            for k, value in values.items():
                self.assertTrue(math.isfinite(value) and value >= 0)
                e = m.explanations[k]
                self.assertAlmostEqual(value, sum(e["components"].values()) + e["nonnegative_floor_adjustment"])
                self.assertTrue(all(math.isfinite(v) for v in e["components"].values()))
