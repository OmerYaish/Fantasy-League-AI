"""Leakage-safe prediction dataset: hand-computed examples, leakage, and edge cases."""
import asyncio
import copy
import unittest
from datetime import datetime, timedelta
from unittest import mock

from app.repositories.fantasy import FantasyRepository
from app.services.prediction_dataset import (
    DatasetInputs,
    DatasetLeakageError,
    SeasonInfo,
    build_dataset,
    preview_rows,
    write_dataset,
)
from tests.db.fake_mongo import FakeDatabase

BUILT = datetime(2026, 11, 17, 12)
A, B, C, D = 1, 2, 3, 4
SLOVAN_OLD, SLOVAN_NEW = 215, 294  # declared as the same club in SPORT5_SAME_CLUB
D1, D2, D3 = datetime(2026, 9, 8, 19, 45), datetime(2026, 10, 13, 19, 45), datetime(2026, 10, 20, 19, 45)
PREV = datetime(2025, 12, 9, 19, 45)


def fx(season, fid, rnd, a, b, kickoff, ga=None, gb=None):
    done = ga is not None
    return {"season_id": season, "id": fid, "round_id": rnd, "team_a_id": a, "team_b_id": b, "kickoff": kickoff,
            "is_finished": done, "team_a_goals": ga, "team_b_goals": gb}


def app(season, pid, fid, rnd, team, minutes, started=True, points=2, conceded=0, position=3, components=None, **extra):
    return {"season_id": season, "player_id": pid, "fixture_id": fid, "round_id": rnd, "team_id": team, "source": "reconstructed",
            "started": started, "minutes": minutes, "goals_conceded": conceded, "points": points, "position_code": position,
            "components": components or {"Goals": 0, "Assists": 0, "OwnGoals": 0, "YellowCards": 0, "RedCards": 0,
                                         "PenaltiesMissed": 0, "PenaltiesStopped": 0},
            "appearance_status": "verified", **extra}


def strength(season, team, value, absent=False, retrieved=datetime(2026, 11, 17)):
    return {"sport5_season_id": season, "sport5_team_id": team, "weighted_strength": value,
            "ranking_presence": "absent_from_ranking" if absent else "ranked", "official_ten_year_coefficient": None if absent else value * 5,
            "association_floor_applied": False, "feature_version": "uefa_preseason_v1", "retrieved_at": retrieved,
            "snapshot_sha256": "sha"}


def base_inputs() -> DatasetInputs:
    seasons = [
        SeasonInfo(8, 2025, False, [{"id": 80, "index": 1, "title": None}], {A, B, SLOVAN_OLD, 5}),
        SeasonInfo(12, 2026, True, [{"id": 121, "index": 1, "title": None}, {"id": 122, "index": 2, "title": None},
                                    {"id": 123, "index": 3, "title": None}], {A, B, C, D, SLOVAN_NEW}),
    ]
    fixtures = [
        fx(8, 800, 80, SLOVAN_OLD, 5, PREV, 1, 0), fx(8, 801, 80, A, B, PREV, 1, 1),
        fx(12, 1, 121, A, B, D1, 2, 0), fx(12, 2, 121, C, D, D1 + timedelta(hours=2), 1, 1),
        fx(12, 10, 121, SLOVAN_NEW, 99, D1, 0, 0),
        fx(12, 3, 122, A, C, D2, 0, 1), fx(12, 4, 122, B, D, D2, 3, 0),
        fx(12, 5, 123, A, D, D3), fx(12, 6, 123, B, SLOVAN_NEW, D3), fx(12, 7, 123, C, 99, D3),  # round 3 not played yet
    ]
    goal_mid = {"Goals": 5, "Assists": 3, "OwnGoals": 0, "YellowCards": -1, "RedCards": 0, "PenaltiesMissed": 0, "PenaltiesStopped": 0}
    appearances = [
        # player 10 (A, MID): R1 90' goal + assist + yellow (2 + 5 + 3 - 1 = 9 points), R2 90' (2 points, team conceded 1)
        app(12, 10, 1, 121, A, 90, points=2 + 5 + 3 - 1, components=goal_mid),
        app(12, 10, 3, 122, A, 90, points=2, conceded=1),
        # player 11 (A): R1 sub for 20', not used in R2
        app(12, 11, 1, 121, A, 20, started=False, points=1),
        # player 20: B in R1, D in R2 (mid-season move)
        app(12, 20, 1, 121, B, 90, points=1, conceded=2),
        app(12, 20, 4, 122, D, 90, points=0, conceded=3),
        # previous season: 30 played for Slovan (old Sport5 id), 31 for a club absent in 2026/27, 32 for A with unknown points
        app(8, 30, 800, 80, SLOVAN_OLD, 90, points=6, position=None, scoring_rules="r", scoring_rules_verified=False),
        app(8, 31, 800, 80, 5, 90, points=1, position=None),
        app(8, 32, 801, 80, A, 90, points=None, provisional_points=7, position=None, position_code_assumed=4),
        # a duplicate official row for the same match must not be counted
        {**app(12, 10, 1, 121, A, 90, points=99), "source": "official"},
    ]
    return DatasetInputs(
        seasons=seasons, fixtures=fixtures, appearances=appearances,
        uefa_strength={(12, A): strength(12, A, 30.0), (12, B): strength(12, B, 10.0), (12, C): strength(12, C, 5.0),
                       (12, D): strength(12, D, 0.0, absent=True), (12, SLOVAN_NEW): strength(12, SLOVAN_NEW, 5.4)},
    )


def rows(build, kind="features"):
    return {(r["season_id"], r["round_index"], r["player_id"]): r for r in getattr(build, kind)}


class HandComputedFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.build = build_dataset(base_inputs(), BUILT)
        self.f = rows(self.build)

    def test_player_history_before_round_three(self):
        r = self.f[(12, 3, 10)]
        # 2 starts, 180', points 9 and 2 -> avg 5.5; 1 goal, 1 assist, 1 yellow; clean sheet only in R1 (60'+, 0 conceded)
        expected = {"apps": 2, "starts": 2, "sub_apps": 0, "minutes": 180, "points_known_sum": 11, "points_avg_known": 5.5,
                    "points_coverage": 1.0, "goals": 1, "assists": 1, "yellow_cards": 1, "clean_sheets_60": 1,
                    "goals_per_90": 0.5, "team_matches_played_before": 2, "appearance_rate": 1.0,
                    "form_last3_points_avg": 5.5, "form_last3_team_minutes": 180, "points_history_quality": "complete"}
        self.assertEqual({k: r[k] for k in expected}, expected)
        # Team A: 2-0, 0-1 -> GF 1.0, GA 0.5, clean sheets 0.5. Opponent D: 1-1, 0-3 -> GA 2.0, GF 0.5
        self.assertEqual((r["team_goals_for_per_match"], r["team_goals_against_per_match"], r["team_clean_sheet_rate"]), (1.0, 0.5, 0.5))
        self.assertEqual((r["opp_goals_against_per_match_mean"], r["opp_goals_for_per_match_mean"]), (2.0, 0.5))
        self.assertEqual((r["position_code"], r["position_source"]), (3, "current_season_pool"))
        self.assertEqual(r["fixtures"][0]["opponent_team_id"], D)
        self.assertTrue(r["fixtures"][0]["is_home"])

    def test_sub_and_rates(self):
        r = self.f[(12, 3, 11)]
        self.assertEqual((r["apps"], r["starts"], r["sub_apps"], r["minutes"], r["appearance_rate"], r["start_rate"]), (1, 0, 1, 20, 0.5, 0.0))
        self.assertEqual(r["form_last3_team_minutes"], 20)

    def test_uefa_strength_and_missing_ranking_indicator(self):
        r = self.f[(12, 3, 10)]
        self.assertEqual((r["team_weighted_strength"], r["team_uefa_missing_ranking"]), (30.0, False))
        opp = r["fixtures"][0]
        self.assertEqual((opp["opp_weighted_strength"], opp["opp_uefa_missing_ranking"]), (0.0, True))  # 0 kept, flagged
        self.assertFalse(opp["opp_uefa_point_in_time"])  # captured after the cutoff: retrospective
        on_time = base_inputs()
        on_time.uefa_strength[(12, D)] = strength(12, D, 0.0, absent=True, retrieved=datetime(2026, 8, 1))
        opp = rows(build_dataset(on_time, BUILT))[(12, 3, 10)]["fixtures"][0]
        self.assertTrue(opp["opp_uefa_point_in_time"])

    def test_duplicate_official_row_is_not_counted(self):
        self.assertEqual(self.f[(12, 2, 10)]["points_known_sum"], 9)


class LeakageTest(unittest.TestCase):
    def test_no_feature_uses_its_round_or_later(self):
        build = build_dataset(base_inputs(), BUILT)
        for r in build.features:
            self.assertTrue(r["max_source_kickoff"] is None or r["max_source_kickoff"] < r["cutoff_at"])
        self.assertEqual(rows(build)[(12, 1, 30)]["apps"], 0)  # round 1: nothing of season 12 yet
        self.assertNotIn((12, 1, 10), rows(build))  # no history yet and no previous season: not in the universe

    def test_future_results_do_not_change_earlier_rows(self):
        before = rows(build_dataset(base_inputs(), BUILT))
        future = base_inputs()
        for f in future.fixtures:
            if f["id"] == 5:
                f.update(is_finished=True, team_a_goals=4, team_b_goals=0)
        future.appearances.append(app(12, 10, 5, 123, A, 90, points=15))
        future.seasons[1].rounds.append({"id": 124, "index": 4, "title": None})
        future.fixtures.append(fx(12, 8, 124, A, B, D3 + timedelta(days=14)))
        after = rows(build_dataset(future, BUILT))
        for key, row in before.items():
            self.assertEqual(after[key], row, key)
        self.assertEqual(after[(12, 4, 10)]["apps"], 3)  # the new round sees the new result

    def test_same_round_results_are_not_used_even_on_a_later_day(self):
        # Round 2 played over two weeks: the later fixture must not see the earlier one's result.
        inputs = base_inputs()
        inputs.fixtures = [f for f in inputs.fixtures if f["id"] != 4] + [fx(12, 4, 122, B, D, D2 + timedelta(days=7), 3, 0)]
        build = build_dataset(inputs, BUILT)
        r = rows(build)[(12, 2, 20)]
        self.assertEqual((r["cutoff_at"], r["apps"], r["team_matches_played_before"]), (D2, 1, 1))

    def test_leakage_guard_raises_if_the_history_window_were_wrong(self):
        # Simulate a broken history filter (every appearance treated as "before the cutoff"):
        # the independent max_source_kickoff check must stop the build.
        with mock.patch("app.services.prediction_dataset.bisect_left", lambda seq, x: len(seq)):
            with self.assertRaises(DatasetLeakageError):
                build_dataset(base_inputs(), BUILT)


class UniverseAndEdgeCasesTest(unittest.TestCase):
    def setUp(self):
        self.build = build_dataset(base_inputs(), BUILT)
        self.f = rows(self.build)
        self.t = rows(self.build, "targets")

    def test_previous_season_players_and_duplicate_team_ids(self):
        r = self.f[(12, 1, 30)]  # played for Slovan under its old Sport5 id
        self.assertEqual((r["team_id"], r["team_source"], r["apps"], r["prev_apps"], r["prev_points_avg_known"]),
                         (SLOVAN_NEW, "previous_season_team", 0, 1, 6.0))
        self.assertNotIn((12, 1, 31), self.f)  # their club does not play this season

    def test_zero_appearance_player_has_a_target_of_zero(self):
        t = self.t[(12, 1, 30)]
        self.assertEqual((t["appeared"], t["target_points"], t["target_quality"]), (False, 0, "no_appearance"))

    def test_unknown_historical_position_is_not_filled(self):
        r = self.f[(12, 1, 32)]
        self.assertEqual((r["position_code"], r["position_source"], r["position_code_assumed"]), (None, "unknown", 4))
        self.assertEqual((r["prev_points_avg_known"], r["prev_points_coverage"]), (None, 0.0))

    def test_transfer_mid_season(self):
        r = self.f[(12, 3, 20)]
        self.assertEqual((r["team_id"], r["apps"]), (D, 2))  # latest team before the cutoff
        t = self.t[(12, 2, 20)]  # round 2 features knew team B; he played for D
        self.assertEqual((t["team_id_feature"], t["team_id_played"], t["team_changed"]), (B, D, True))

    def test_targets_are_separate_and_labelled(self):
        self.assertNotIn("target_points", self.f[(12, 2, 10)])
        t = self.t[(12, 1, 10)]
        self.assertEqual((t["target_points"], t["target_quality"], t["goals"], t["assists"], t["clean_sheet_60"]),
                         (9, "reconstructed_validated_rules", 1, 1, True))
        self.assertNotIn((12, 3, 10), self.t)  # round 3 not played: no targets
        debut = self.t[(12, 1, 11)]
        self.assertEqual((debut["in_feature_universe"], debut["appeared"]), (False, True))

    def test_official_points_take_precedence_and_provisional_is_not_ground_truth(self):
        inputs = base_inputs()
        inputs.official_round_points[(12, 10, 121)] = 8
        self.assertEqual(rows(build_dataset(inputs, BUILT), "targets")[(12, 1, 10)]["target_quality"], "official")
        inputs = base_inputs()
        inputs.seasons[0].rounds.append({"id": 81, "index": 2, "title": None})
        inputs.fixtures.append(fx(8, 802, 81, A, SLOVAN_OLD, PREV + timedelta(days=7), 0, 0))
        inputs.appearances.append(app(8, 32, 802, 81, A, 90, points=None, provisional_points=5, position=None))
        t = rows(build_dataset(inputs, BUILT), "targets")[(8, 2, 32)]
        self.assertEqual((t["target_points"], t["target_quality"], t["provisional_points"], t["scoring_rules_verified"]),
                         (None, "provisional_assumed_position", 5, False))

    def test_two_fixtures_in_one_round(self):
        inputs = base_inputs()
        inputs.fixtures.append(fx(12, 9, 122, D, A, D2 + timedelta(days=2), 1, 1))
        inputs.appearances.append(app(12, 10, 9, 122, A, 45, points=1, conceded=1))
        build = build_dataset(inputs, BUILT)
        r = rows(build)[(12, 2, 10)]
        self.assertEqual((r["n_fixtures"], [f["opponent_team_id"] for f in r["fixtures"]], [f["is_home"] for f in r["fixtures"]]),
                         (2, [C, D], [True, False]))
        self.assertEqual(r["opp_weighted_strength_mean"], 2.5)  # (5.0 + 0.0) / 2
        t = rows(build, "targets")[(12, 2, 10)]
        self.assertEqual((t["matches_played"], t["minutes"], t["target_points"]), (2, 135, 3))

    def test_pool_snapshot_only_when_taken_before_the_cutoff(self):
        inputs = base_inputs()
        snap = {"season_id": 12, "round_id": 123, "player_id": 40, "team_id": C, "position_code": 2, "price": 5000000.0,
                "injured_status_code": 1, "expelled_status_code": 0, "missing_status_code": 0}
        inputs.pool_snapshots = [{**snap, "first_synced_at": D3 + timedelta(hours=1)}]
        self.assertNotIn((12, 3, 40), rows(build_dataset(inputs, BUILT)))
        inputs.pool_snapshots = [{**snap, "first_synced_at": D3 - timedelta(days=2)}]
        r = rows(build_dataset(inputs, BUILT))[(12, 3, 40)]
        self.assertEqual((r["team_source"], r["position_code"], r["position_source"], r["price"], r["injured_status_code"], r["apps"]),
                         ("pool_snapshot", 2, "pool_snapshot_before_cutoff", 5000000.0, 1, 0))
        self.assertIsNone(self.f[(12, 3, 10)]["price"])  # no snapshot -> no price, never the current one

    def test_raw_events_are_counted_without_shootout_kicks(self):
        inputs = base_inputs()
        inputs.raw_results[(8, 800)] = {"GameEvents": [
            {"EventType": 1, "PlayerId": 30, "IsOwnGoal": False}, {"EventType": 1, "PlayerId": 30, "IsOwnGoal": True},
            {"EventType": 2, "PlayerId": 30}, {"EventType": 11, "PlayerId": 30}, {"EventType": 1, "PlayerId": 31}],
            "GameCompositionModel": {"Team1": {"Play": list(range(11))}, "Team2": {"Play": list(range(10))}}}
        r = rows(build_dataset(inputs, BUILT))[(12, 1, 30)]
        self.assertEqual((r["prev_goals"], r["prev_assists"]), (1, 1))

    def test_unrecoverable_goal_count_is_none(self):
        inputs = base_inputs()
        inputs.appearances[0] = {**inputs.appearances[0], "position_code": None}
        self.assertIsNone(rows(build_dataset(inputs, BUILT))[(12, 2, 10)]["goals"])

    def test_preview_is_read_only(self):
        before = copy.deepcopy(self.build.features)
        preview = preview_rows(self.build, 12, 3, 2)
        self.assertEqual(len(preview), 2)
        self.assertEqual(self.build.features, before)


class StorageTest(unittest.TestCase):
    def test_write_is_versioned_idempotent_and_scoped(self):
        db = FakeDatabase()
        db["player_match_stats"].docs.append({"_id": 1, "season_id": 12})
        repo = FantasyRepository(db)
        build = build_dataset(base_inputs(), BUILT)
        asyncio.run(write_dataset(repo, build, datetime(2026, 11, 17)))
        n = (len(db["prediction_features"].docs), len(db["prediction_targets"].docs))
        result = asyncio.run(write_dataset(repo, build, datetime(2026, 11, 18)))
        self.assertEqual((len(db["prediction_features"].docs), len(db["prediction_targets"].docs)), n)
        self.assertTrue(all(w.inserted == 0 for w in result["written"].values()))
        self.assertEqual(db["player_match_stats"].docs, [{"_id": 1, "season_id": 12}])


if __name__ == "__main__":
    unittest.main()
