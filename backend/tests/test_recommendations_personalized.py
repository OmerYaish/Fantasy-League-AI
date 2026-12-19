"""POST /api/recommendations stays personal: every request filters and ranks its own draft and slot (budget, lines,
club limit, players already chosen, window), and the shared prediction cache changes nothing but who builds the
table. Synthetic season (tests/teams/data.py): base squad worth 95.0M of a 120M budget; predictions
{23: 3.0, 25: 5.0, 40: 9.0, 30: 1.0, 31: 2.0, 32: 8.0} (players 20-22, 24 have none)."""
import copy
from datetime import datetime

from app.api.rate_limit import limit_settings
from app.core.config import Settings
from app.main import app
from app.services import recommendation_predictions as rp
from app.services.recommendation_predictions import PredictionCache, shared_id
from tests.teams.data import squad, swap
from tests.test_recommendations_api import IL, ApiCase, without
from tests.test_shared_predictions import SharedCollection


def ids(res):
    assert res.status_code == 200, res.text
    return [p["player_id"] for p in res.json()["players"]]


class PersonalizedTest(ApiCase):
    def test_two_users_with_different_squads_get_different_players_for_the_same_slot(self):
        alice = without(squad(), "MID", 23)
        bob = without(swap(squad(), 22, 25), "MID", 23)  # Bob already has 25
        self.assertEqual(ids(self.post(alice)), [25, 23])
        self.assertEqual(ids(self.post(bob)), [23])

    def test_the_player_being_replaced_changes_the_candidates(self):
        self.assertEqual(ids(self.post(without(squad(), "MID", 23))), [25, 23])
        self.assertEqual(ids(self.post(without(squad(), "MID", 20))), [25])  # 20 itself has no prediction

    def test_the_budget_left_after_removing_the_player_decides_who_is_affordable(self):
        self.assertEqual(ids(self.post(without(squad(), "MID", 23))), [25, 23])
        self.db["seasons"].docs[0]["rules"]["starting_budget"] = 94_500_000.0  # 88.5M spent: 6.0M left
        self.assertEqual(ids(self.post(without(squad(), "MID", 23))), [25])  # 23 costs 6.5M, 25 costs 5.5M

    def test_the_club_limit_follows_the_draft(self):
        self.assertNotIn(40, ids(self.post(without(squad(), "MID", 23))))  # club 1 already has GK 1 and DEF 10
        freed = without(without(squad(), "MID", 23), "DEF", 10)
        self.assertEqual(ids(self.post(freed)), [40, 25, 23])

    def test_the_slot_position_and_lines_are_enforced(self):
        res = ids(self.post(without(squad(), "MID", 23), position="FWD"))
        self.assertEqual(res, [])  # every forward with a prediction (30, 31, 32) is already in the draft
        self.assertEqual(ids(self.post(without(squad(), "FWD", 31), position="FWD")), [31])  # 32 is on the bench

    def test_players_already_in_the_draft_are_never_recommended(self):
        sq = without(squad(), "MID", 23)
        chosen = {p for line in sq["starters"].values() for p in line} | {p for p in sq["bench"].values() if p}
        self.assertFalse(set(ids(self.post(sq))) & chosen)

    def test_unsaved_draft_changes_are_what_counts(self):
        saved = without(squad(), "MID", 23)
        edited = without(swap(squad(), 22, 25), "MID", 23)  # the user swapped 22 for 25 and has not saved
        self.assertNotEqual(ids(self.post(saved)), ids(self.post(edited)))
        self.assertEqual(self.builds, 1)  # one squad-independent table served both drafts

    def test_invalid_or_unavailable_replacements(self):
        self.assertEqual(ids(self.post(squad())), [])  # no empty MID slot: nothing to fill
        bad = without(squad(), "MID", 23)
        bad["starters"]["MID"].append(1)  # a goalkeeper in midfield
        self.assertEqual(self.post(bad).status_code, 422)
        self.assertEqual(self.post(without(squad(), "MID", 23), position="COACH").status_code, 422)

    def test_the_transfer_window_still_gates_recommendations(self):
        self.now = datetime(2026, 3, 10, 19, 30, tzinfo=IL)  # after the matchday-1 lock
        body = self.post(without(squad(), "MID", 23)).json()
        self.assertEqual((body["status"], body["reason"], body["players"]), ("unavailable", "window_locked", []))
        self.assertEqual(self.builds, 0)


SCENARIOS = [
    (without(squad(), "MID", 23), "starter", "MID"),
    (without(squad(), "MID", 20), "starter", "MID"),
    (without(swap(squad(), 22, 25), "MID", 23), "starter", "MID"),
    (without(without(squad(), "MID", 23), "DEF", 10), "starter", "MID"),
    (without(without(squad(), "MID", 23), "DEF", 10), "starter", "DEF"),
    (without(squad(), "FWD", 31), "starter", "FWD"),
    ({**squad(), "bench": {**squad()["bench"], "FWD": None}}, "bench", "FWD"),
    (squad(), "starter", "MID"),
]


class SharedCacheParityTest(ApiCase):
    """The same requests answered by an instance that built its own table, and by a fresh instance (a new serverless
    process) that read the table another instance published: byte-identical responses, same order, same ties."""

    def setUp(self):
        super().setUp()
        rp._shared_indexes_ready = False
        self.shared = SharedCollection()
        self.db._collections[rp.SHARED_COLLECTION] = self.shared
        on = Settings(_env_file=None, recommendations_shared_cache=True)
        app.dependency_overrides[limit_settings] = lambda: on

    def answers(self):
        return [self.post(copy.deepcopy(sq), kind, pos).text for sq, kind, pos in SCENARIOS]

    def test_optimized_and_uncached_paths_answer_identically(self):
        app.dependency_overrides.pop(limit_settings)  # shared cache off: the original path
        baseline = self.answers()
        app.dependency_overrides[limit_settings] = lambda: Settings(_env_file=None, recommendations_shared_cache=True)
        app.state.recommendation_predictions = PredictionCache(self.builder)  # instance A: builds and publishes
        built = self.answers()
        app.state.recommendation_predictions = PredictionCache(self.builder)  # instance B: reads A's table
        reused = self.answers()
        self.assertEqual(baseline, built)
        self.assertEqual(baseline, reused)
        self.assertEqual(self.builds, 2)  # the baseline's own build and instance A's; B built nothing

    def test_ties_keep_the_same_order_through_the_shared_table(self):
        self.values.update({23: 5.0, 25: 5.0})
        first = ids(self.post(without(squad(), "MID", 23)))
        app.state.recommendation_predictions = PredictionCache(self.builder)
        self.assertEqual(ids(self.post(without(squad(), "MID", 23))), first)
        self.assertEqual(self.builds, 1)

    def test_only_the_cache_collection_is_written(self):
        before = {n: repr(c.docs) for n, c in self.db._collections.items() if n != rp.SHARED_COLLECTION}
        self.post(without(squad(), "MID", 23))
        after = {n: repr(c.docs) for n, c in self.db._collections.items() if n != rp.SHARED_COLLECTION}
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertTrue(all(after[k] == "[]" for k in set(after) - set(before)))
        self.assertEqual(list(self.shared.docs), [shared_id(app.state.recommendation_predictions.table.key)])
