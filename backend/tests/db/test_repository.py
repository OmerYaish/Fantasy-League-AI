import asyncio
import unittest
from datetime import UTC, datetime

from pymongo.errors import DuplicateKeyError

from app.models.fantasy import Fixture, Player, PlayerRoundPoints, Round, Season, SeasonRules, StatComponent
from app.repositories.fantasy import INDEXES, OFFICIAL, FantasyRepository, season_document, to_document
from tests.db.fake_mongo import FakeDatabase

T1 = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)
T2 = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


def run(coro):
    return asyncio.run(coro)


def make_player(player_id: int = 10, season_points: int | None = 7, **changes) -> Player:
    fields = dict(
        id=player_id,
        team_id=100,
        name="Player",
        position="FWD",
        position_code=4,
        price=7000000.0,
        shirt_number=None,
        image_url=None,
        injured_status_code=0,
        expelled_status_code=0,
        missing_status_code=2,
        official_points=season_points,
        official_stats=None if season_points is None else {"Goals": StatComponent(count=0, points=0)},
        last_round=None if season_points is None else PlayerRoundPoints(round_id=2, official_points=season_points),
    )
    return Player(**{**fields, **changes})


def make_season(season_id: int = 12) -> Season:
    return Season(
        id=season_id,
        league_id=5,
        name="Season",
        is_current=True,
        total_rounds=8,
        current_round_id=3,
        transfer_window_start=datetime(2026, 10, 22, 11, 0),
        transfer_window_end=None,
        next_transfer_window_start=None,
        next_transfer_window_end=None,
        rules=SeasonRules(
            starting_budget=120000000.0,
            starters=11,
            reserves=4,
            max_players_per_team=2,
            substitutions_per_round=3,
            positions=[],
            bonus_types={1: "TripleCaptain"},
        ),
        rounds=[],
    )


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.repo = FantasyRepository(self.db)
        run(self.repo.ensure_indexes())

    def upsert_players(self, players, season_id=12, synced_at=T1):
        docs = [to_document(p, season_id=season_id, in_pool=True) for p in players]
        return run(self.repo.upsert("players", docs, ("season_id", "id"), synced_at))

    def test_indexes_created(self):
        for name, indexes in INDEXES.items():
            self.assertEqual(set(self.db[name].indexes), {i.document["name"] for i in indexes})

    def test_player_round_trip(self):
        player = make_player()
        self.upsert_players([player])
        self.assertEqual(run(self.repo.player(12, 10)), player)
        stored = self.db.players.docs[0]
        self.assertEqual((stored["season_id"], stored["id"], stored["in_pool"]), (12, 10, True))
        self.assertEqual(stored["synced_at"], T1.replace(tzinfo=None))  # BSON dates come back naive UTC

    def test_missing_values_stay_missing(self):
        self.upsert_players([make_player(season_points=None), make_player(11, season_points=0)])
        missing, zero = run(self.repo.player(12, 10)), run(self.repo.player(12, 11))
        self.assertIsNone(missing.official_points)
        self.assertIsNone(missing.official_stats)
        self.assertEqual(zero.official_points, 0)

    def test_season_round_trip_with_rounds(self):
        season = make_season()
        rounds = [
            Round(id=3, index=2, stage_id=1, round_type_code=0, title=None, start=None, end=None, is_current=True),
            Round(id=2, index=1, stage_id=1, round_type_code=0, title=None, start=datetime(2026, 10, 1, 19, 45), end=None, is_current=False),
        ]
        run(self.repo.upsert("rounds", [to_document(r, season_id=12) for r in rounds], ("season_id", "id"), T1))
        run(self.repo.upsert("seasons", [season_document(season)], ("id",), T1))
        stored = run(self.repo.latest_season())
        self.assertEqual(stored.model_copy(update={"rounds": []}), season)
        self.assertEqual(stored.rules.bonus_types, {1: "TripleCaptain"})
        self.assertEqual([r.id for r in stored.rounds], [2, 3])
        self.assertEqual(stored.rounds[0].start, datetime(2026, 10, 1, 19, 45))

    def test_latest_season_is_most_recently_synced(self):
        run(self.repo.upsert("seasons", [season_document(make_season(12))], ("id",), T2))
        run(self.repo.upsert("seasons", [season_document(make_season(8))], ("id",), T1))
        self.assertEqual(run(self.repo.latest_season()).id, 12)

    def test_empty_database(self):
        self.assertIsNone(run(self.repo.latest_season()))
        self.assertEqual(run(self.repo.players(12)), [])
        self.assertIsNone(run(self.repo.player(12, 10)))

    def test_upsert_is_idempotent(self):
        first = self.upsert_players([make_player(10), make_player(11)])
        second = self.upsert_players([make_player(10), make_player(11)], synced_at=T2)
        self.assertEqual((first.inserted, first.updated), (2, 0))
        self.assertEqual((second.inserted, second.updated), (0, 2))
        self.assertEqual(len(self.db.players.docs), 2)
        self.assertEqual(self.db.players.docs[0]["synced_at"], T2.replace(tzinfo=None))

    def test_upsert_updates_changed_values(self):
        self.upsert_players([make_player(price=7000000.0)])
        self.upsert_players([make_player(price=7500000.0)], synced_at=T2)
        self.assertEqual(run(self.repo.player(12, 10)).price, 7500000.0)

    def test_same_sport5_id_is_scoped_by_season(self):
        self.upsert_players([make_player(10)], season_id=8)
        self.upsert_players([make_player(10, season_points=3)], season_id=12)
        self.assertEqual(len(self.db.players.docs), 2)
        self.assertEqual(run(self.repo.player(8, 10)).official_points, 7)
        self.assertEqual(run(self.repo.player(12, 10)).official_points, 3)

    def test_unique_index_rejects_duplicates(self):
        self.upsert_players([make_player(10)])
        with self.assertRaises(DuplicateKeyError):
            run(self.db.players.insert_one({"season_id": 12, "id": 10}))

    def test_round_stats_are_unique_per_source(self):
        row = {"season_id": 12, "player_id": 10, "round_id": 2, "points": 6}
        key = ("season_id", "player_id", "round_id", "source")
        run(self.repo.upsert("player_round_stats", [{**row, "source": OFFICIAL}], key, T1))
        reconstructed = {**row, "source": "reconstructed", "points": 5, "matches_played": 1, "minutes": 90, "status": "ok"}
        run(self.repo.upsert("player_round_stats", [reconstructed], key, T1))
        self.assertEqual(len(self.db.player_round_stats.docs), 2)
        self.assertEqual(
            run(self.repo.player_rounds(12, 10)),
            [PlayerRoundPoints(round_id=2, official_points=6, reconstructed_points=5, matches_played=1, minutes=90,
                               reconstruction_status="ok")],
        )
        with self.assertRaises(DuplicateKeyError):
            run(self.db.player_round_stats.insert_one({**row, "source": OFFICIAL}))

    def test_round_category_data_is_loaded_only_from_the_official_source(self):
        self.db.player_round_stats.docs.extend([
            {"season_id": 12, "player_id": 10, "round_id": 2, "source": OFFICIAL, "points": 0,
             "stats": {"Goals": {"count": 0, "points": 0}, "NewCategory": {"count": None, "points": None}}},
            {"season_id": 12, "player_id": 10, "round_id": 2, "source": "reconstructed", "points": 99,
             "matches_played": 1, "minutes": 90, "status": "ok", "stats": {"Goals": {"count": 5, "points": 99}}},
        ])
        [row] = run(self.repo.player_rounds(12, 10))
        self.assertEqual(row.official_stats["Goals"].count, 0)
        self.assertIsNone(row.official_stats["NewCategory"].points)

    def test_set_on_insert_keeps_first_value(self):
        key = ("season_id", "round_id", "player_id")
        doc = {"season_id": 12, "round_id": 3, "player_id": 10, "price": 7.0}
        run(self.repo.upsert("player_snapshots", [doc], key, T1, on_insert={"first_synced_at": T1}))
        run(self.repo.upsert("player_snapshots", [{**doc, "price": 8.0}], key, T2, on_insert={"first_synced_at": T2}))
        stored = self.db.player_snapshots.docs[0]
        self.assertEqual((stored["price"], stored["first_synced_at"], stored["synced_at"]), (8.0, T1.replace(tzinfo=None), T2.replace(tzinfo=None)))

    def test_players_missing_from_pool_are_flagged_not_deleted(self):
        self.upsert_players([make_player(10), make_player(11)])
        self.upsert_players([make_player(10)], synced_at=T2)
        self.assertEqual(run(self.repo.mark_players_left_pool(12, T2)), 1)
        self.assertEqual([p.id for p in run(self.repo.players(12))], [10])
        self.assertIsNotNone(run(self.repo.player(12, 11)))

    def test_player_filters(self):
        self.upsert_players([make_player(10), make_player(11, position="GK", team_id=200)])
        self.assertEqual([p.id for p in run(self.repo.players(12, position="GK"))], [11])
        self.assertEqual([p.id for p in run(self.repo.players(12, team_id=100))], [10])

    def test_fixtures_sorted_by_kickoff(self):
        fixtures = [
            Fixture(id=i, round_id=2, team_a_id=1, team_b_id=2, kickoff=datetime(2026, 10, d, 22), ended_at=None,
                    status_code=1, is_finished=False, team_a_goals=None, team_b_goals=None,
                    team_a_shootout_goals=None, team_b_shootout_goals=None, skip_points_calculation=None)
            for i, d in ((1, 20), (2, 10))
        ]
        run(self.repo.upsert("fixtures", [to_document(f, season_id=12) for f in fixtures], ("season_id", "id"), T1))
        self.assertEqual(run(self.repo.fixtures(12)), [fixtures[1], fixtures[0]])


if __name__ == "__main__":
    unittest.main()
