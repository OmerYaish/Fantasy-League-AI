"""Prepared recommendation predictions: the precompute command's path (dry run and publish), reuse by new instances
without training, validity past MAX_AGE only with unchanged inputs and a time-stable build, interrupted builds, and
identical recommendations from the direct and prepared paths. In-memory databases only."""
import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta

from app.api.rate_limit import limit_settings
from app.core.config import Settings
from app.main import app
from app.services import recommendation_predictions as rp
from app.services.recommendation_precompute import PrecomputeRefused, precompute
from app.services.recommendation_predictions import (MAX_AGE, STAMP_RECHECK, InputStamps, PredictionCache,
                                                     PredictionsUnavailable, SharedPredictions, shared_id)
from tests.teams.data import MD1, SEASON_ID, squad, swap
from tests.test_recommendation_predictions import DEADLINE, KEY, NOW, payload
from tests.test_recommendations_api import IL, OPEN, ApiCase, without
from tests.test_shared_predictions import Database, SharedCollection

import unittest

from pymongo.errors import ServerSelectionTimeoutError

ON = Settings(_env_file=None, recommendations_shared_cache=True)


def run(coro):
    return asyncio.run(coro)


class Stamps:
    """InputStamps stand-in: a settable stamp and time stability, with a count of stamp reads."""

    def __init__(self, stamp="s1", stable=True):
        self.value, self.stable, self.reads = stamp, stable, 0

    async def stamp(self):
        self.reads += 1
        return self.value

    async def time_stable(self, deadline, at):
        return self.stable


class Builds:
    def __init__(self):
        self.count = 0

    async def __call__(self, repo, deadline, now):
        self.count += 1
        return payload()


# --- validity past MAX_AGE ------------------------------------------------------------------------------------
class ExtendedValidityTest(unittest.TestCase):
    def test_a_time_stable_table_with_unchanged_inputs_stays_valid_until_the_deadline(self):
        stamps, builds = Stamps(), Builds()
        cache = PredictionCache(builds, stamps)
        run(cache.get(None, KEY, DEADLINE, NOW))
        later = NOW + MAX_AGE + timedelta(hours=10)
        run(cache.get(None, KEY, DEADLINE, later))
        self.assertEqual(builds.count, 1)
        reads = stamps.reads
        run(cache.get(None, KEY, DEADLINE, later + STAMP_RECHECK / 2))  # within the recheck interval: no read
        self.assertEqual(stamps.reads, reads)
        run(cache.get(None, KEY, DEADLINE, later + STAMP_RECHECK * 2))  # rechecked, still the same
        self.assertEqual((stamps.reads, builds.count), (reads + 1, 1))

    def test_a_changed_input_rebuilds(self):
        stamps, builds = Stamps(), Builds()
        cache = PredictionCache(builds, stamps)
        run(cache.get(None, KEY, DEADLINE, NOW))
        stamps.value = "s2"  # e.g. official points synced
        table = run(cache.get(None, KEY, DEADLINE, NOW + MAX_AGE + timedelta(minutes=1)))
        self.assertEqual((builds.count, table.stamp), (2, "s2"))

    def test_within_max_age_a_change_is_noticed_at_the_next_recheck(self):
        stamps, builds = Stamps(), Builds()
        cache = PredictionCache(builds, stamps)
        run(cache.get(None, KEY, DEADLINE, NOW))
        stamps.value = "s2"
        run(cache.get(None, KEY, DEADLINE, NOW + STAMP_RECHECK - timedelta(seconds=1)))
        self.assertEqual(builds.count, 1)  # at most STAMP_RECHECK of staleness
        table = run(cache.get(None, KEY, DEADLINE, NOW + STAMP_RECHECK))
        self.assertEqual((builds.count, table.stamp), (2, "s2"))

    def test_a_stamp_error_keeps_a_fresh_table_but_not_an_extended_one(self):
        class Failing(Stamps):
            fail = False

            async def stamp(self):
                if self.fail:
                    raise ServerSelectionTimeoutError("down")
                return await super().stamp()
        stamps, builds = Failing(), Builds()
        cache = PredictionCache(builds, stamps)
        run(cache.get(None, KEY, DEADLINE, NOW))
        stamps.fail = True
        run(cache.get(None, KEY, DEADLINE, NOW + STAMP_RECHECK))  # within MAX_AGE: served
        self.assertEqual(builds.count, 1)
        run(cache.get(None, KEY, DEADLINE, NOW + MAX_AGE + STAMP_RECHECK * 2))  # past it: unverifiable, rebuilt
        self.assertEqual(builds.count, 2)

    def test_a_table_whose_inputs_changed_during_its_build_is_served_once_and_not_kept(self):
        stamps = Stamps()
        builds = Builds()

        async def sync_during_build(repo, deadline, now):
            stamps.value = f"s{builds.count + 2}"  # e.g. a sync wrote while the model was fitting
            return await builds(repo, deadline, now)
        cache = PredictionCache(sync_during_build, stamps)
        table = run(cache.get(None, KEY, DEADLINE, NOW))
        self.assertEqual(table.values, {1: 2.5, 3: 4.0})
        self.assertIsNone(cache.table)
        run(cache.get(None, KEY, DEADLINE, NOW))
        self.assertEqual(builds.count, 2)

    def test_a_table_built_before_earlier_matches_finished_expires_after_max_age(self):
        stamps, builds = Stamps(stable=False), Builds()
        cache = PredictionCache(builds, stamps)
        run(cache.get(None, KEY, DEADLINE, NOW))
        run(cache.get(None, KEY, DEADLINE, NOW + MAX_AGE + timedelta(minutes=1)))
        self.assertEqual(builds.count, 2)

    def test_without_input_stamps_the_old_rule_applies(self):
        builds = Builds()
        cache = PredictionCache(builds)
        run(cache.get(None, KEY, DEADLINE, NOW))
        run(cache.get(None, KEY, DEADLINE, NOW + MAX_AGE + timedelta(minutes=1)))
        self.assertEqual(builds.count, 2)

    def test_never_after_the_deadline(self):
        cache = PredictionCache(Builds(), Stamps())
        run(cache.get(None, KEY, DEADLINE, NOW))
        with self.assertRaises(PredictionsUnavailable) as caught:
            run(cache.get(None, KEY, DEADLINE, DEADLINE.deadline))
        self.assertEqual(caught.exception.reason, "deadline_passed")


class SharedExtendedValidityTest(unittest.TestCase):
    def setUp(self):
        rp._shared_indexes_ready = False
        self.collection, self.at = SharedCollection(), NOW

    def shared(self, stamps):
        return SharedPredictions(Database(self.collection), clock=lambda: self.at, inputs=stamps)

    def test_a_new_instance_reuses_an_old_table_while_inputs_are_unchanged(self):
        stamps, first, second = Stamps(), Builds(), Builds()
        run(PredictionCache(first, stamps).get(None, KEY, DEADLINE, NOW, self.shared(stamps)))
        doc = self.collection.docs[shared_id(KEY)]
        self.assertEqual((doc["stamp"], doc["time_stable"], doc["expires_at"]), ("s1", True, DEADLINE.deadline))
        self.at = later = NOW + MAX_AGE + timedelta(days=2)
        table = run(PredictionCache(second, stamps).get(None, KEY, DEADLINE, later, self.shared(stamps)))
        self.assertEqual((first.count, second.count, table.values), (1, 0, {1: 2.5, 3: 4.0}))

    def test_changed_inputs_make_the_next_instance_rebuild_and_republish(self):
        stamps, first, second = Stamps(), Builds(), Builds()
        run(PredictionCache(first, stamps).get(None, KEY, DEADLINE, NOW, self.shared(stamps)))
        stamps.value = "s2"
        self.at = later = NOW + MAX_AGE + timedelta(hours=1)
        run(PredictionCache(second, stamps).get(None, KEY, DEADLINE, later, self.shared(stamps)))
        self.assertEqual(second.count, 1)
        self.assertEqual((self.collection.docs[shared_id(KEY)]["stamp"], self.collection.docs[shared_id(KEY)]["built_at"]),
                         ("s2", later))

    def test_a_build_that_overlapped_a_write_is_not_published_and_frees_the_lease(self):
        stamps = Stamps()

        async def sync_during_build(repo, deadline, now):
            stamps.value = "s2"
            return payload()
        run(PredictionCache(sync_during_build, stamps).get(None, KEY, DEADLINE, NOW, self.shared(stamps)))
        self.assertEqual(self.collection.docs, {})  # neither a table nor a lease is left
        second = Builds()
        run(PredictionCache(second, stamps).get(None, KEY, DEADLINE, NOW, self.shared(stamps)))
        self.assertEqual((second.count, self.collection.docs[shared_id(KEY)]["stamp"]), (1, "s2"))

    def test_a_table_that_is_not_time_stable_keeps_the_six_hour_expiry(self):
        stamps = Stamps(stable=False)
        run(PredictionCache(Builds(), stamps).get(None, KEY, DEADLINE, NOW, self.shared(stamps)))
        self.assertEqual(self.collection.docs[shared_id(KEY)]["expires_at"], NOW + MAX_AGE)


# --- what the stamp and time stability see ------------------------------------------------------------------------
class InputStampsTest(ApiCase):
    def test_any_write_to_an_input_collection_changes_the_stamp(self):
        stamps = InputStamps(self.db)
        before = run(stamps.stamp())
        self.assertEqual(run(stamps.stamp()), before)  # stable when nothing changes
        self.db["users"].docs.append({"_id": 1, "synced_at": datetime(2030, 1, 1)})  # not an input
        self.assertEqual(run(stamps.stamp()), before)
        for change in (lambda: self.db["players"].docs[0].update(synced_at=datetime(2026, 2, 1)),  # an upsert
                       lambda: self.db["pool_captures"].docs.append({"_id": "c2"}),  # an insert
                       lambda: self.db["fixtures"].docs.pop()):  # a delete
            change()
            after = run(stamps.stamp())
            self.assertNotEqual(after, before)
            before = after

    def test_time_stable_only_when_every_earlier_match_is_over(self):
        stamps = InputStamps(self.db)
        deadline = type("D", (), {"season_id": SEASON_ID, "round_id": MD1})()
        at = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
        self.assertTrue(run(stamps.time_stable(deadline, at)))  # no earlier round; MD2 kicks off later
        earlier = {"_id": 9001, "season_id": SEASON_ID, "round_id": 700, "kickoff": datetime(2026, 2, 28, 22, 0),
                   "is_finished": True}
        self.db["fixtures"].docs.append(earlier)
        self.assertTrue(run(stamps.time_stable(deadline, at)))
        self.assertFalse(run(stamps.time_stable(deadline, datetime(2026, 2, 28, 21, 30, tzinfo=UTC))))  # result delay
        earlier["is_finished"] = False
        self.assertFalse(run(stamps.time_stable(deadline, at)))
        earlier.update(is_finished=True, kickoff=None)  # postponed, no date yet
        self.assertFalse(run(stamps.time_stable(deadline, at)))


# --- the precompute command's path ----------------------------------------------------------------------------------
class PrecomputeTest(ApiCase):
    def setUp(self):
        super().setUp()
        rp._shared_indexes_ready = False
        self.shared = SharedCollection()
        self.db._collections[rp.SHARED_COLLECTION] = self.shared
        self.addCleanup(setattr, rp, "MAX_WAIT", rp.MAX_WAIT)

    def snapshot(self):
        return {n: json.dumps(c.docs, default=str, sort_keys=True) for n, c in self.db._collections.items()
                if n != rp.SHARED_COLLECTION}

    def test_a_dry_run_builds_and_writes_nothing(self):
        before = self.snapshot()
        report = run(precompute(self.db, OPEN, publish=False, builder=self.builder))
        self.assertEqual((report["round_id"], report["players"], report["built"], report["published"]), (MD1, 6, True, False))
        self.assertTrue(report["time_stable"])
        self.assertEqual(self.shared.docs, {})
        after = self.snapshot()
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertTrue(all(after[k] == "[]" for k in set(after) - set(before)))

    def test_publish_writes_only_the_cache_and_new_instances_do_not_train(self):
        before = self.snapshot()
        report = run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual((report["published"], self.builds), (True, 1))
        self.assertEqual(list(self.shared.docs), [report["document_id"]])  # the table; the lease is gone
        after = self.snapshot()
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        # Several new serverless instances, each with an empty process: none trains.
        app.dependency_overrides[limit_settings] = lambda: ON
        answers = set()
        for _ in range(3):
            app.state.recommendation_predictions = PredictionCache(self.builder)
            answers.add(self.post(without(squad(), "MID", 23)).text)
        self.assertEqual(self.builds, 1)
        self.assertEqual(len(answers), 1)

    def test_publishing_again_does_not_rebuild(self):
        run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        report = run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual((report["built"], report["already_published"], self.builds), (False, True, 1))

    def test_publishing_after_a_sync_rebuilds_even_within_six_hours(self):
        first = run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.db["player_round_stats"].docs.append({"_id": "new-official-points"})  # a sync after the publish
        report = run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual((report["built"], report["already_published"], self.builds), (True, False, 2))
        self.assertNotEqual(report["stamp"], first["stamp"])
        self.assertEqual(self.shared.docs[report["document_id"]]["stamp"][:12], report["stamp"])

    def test_refused_outside_the_window_or_without_a_selection(self):
        with self.assertRaises(PrecomputeRefused) as caught:
            run(precompute(self.db, datetime(2026, 3, 10, 20, 0, tzinfo=IL), publish=True, builder=self.builder))
        self.assertEqual(caught.exception.reason, "window_locked")
        self.db["sport5_selection"].docs.clear()
        with self.assertRaises(PrecomputeRefused) as caught:
            run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual(caught.exception.reason, "selection_unavailable")
        self.assertEqual((self.builds, self.shared.docs), (0, {}))

    def test_an_interrupted_precompute_is_taken_over_once_its_lease_expires(self):
        report = run(precompute(self.db, OPEN, publish=False, builder=self.builder))
        lease = report["document_id"] + ":lease"
        real_now = datetime.now(UTC)
        # A precompute that died mid-build left a live lease: others wait (here: give up at once) and build nothing.
        self.shared.docs[lease] = {"_id": lease, "kind": "lease", "status": "building", "owner": "gone",
                                   "expires_at": real_now + timedelta(hours=1)}
        rp.MAX_WAIT = timedelta(0)
        with self.assertRaises(PredictionsUnavailable) as caught:
            run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual((caught.exception.reason, self.builds), ("predictions_pending", 1))
        # Once the lease has expired, the next run takes it over and publishes.
        self.shared.docs[lease]["expires_at"] = real_now - timedelta(seconds=1)
        report = run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        self.assertEqual((report["published"], self.builds), (True, 2))
        self.assertEqual(list(self.shared.docs), [report["document_id"]])

    def test_prepared_and_direct_paths_give_identical_recommendations(self):
        drafts = [(without(squad(), "MID", 23), "starter", "MID"), (without(squad(), "MID", 20), "starter", "MID"),
                  (without(swap(squad(), 22, 25), "MID", 23), "starter", "MID"),
                  (without(without(squad(), "MID", 23), "DEF", 10), "starter", "MID"),
                  ({**squad(), "bench": {**squad()["bench"], "FWD": None}}, "bench", "FWD")]
        direct = [self.post(copy.deepcopy(d), k, p).text for d, k, p in drafts]  # shared cache off, own build
        run(precompute(self.db, OPEN, publish=True, builder=self.builder))
        app.dependency_overrides[limit_settings] = lambda: ON
        app.state.recommendation_predictions = PredictionCache(self.builder)
        prepared = [self.post(copy.deepcopy(d), k, p).text for d, k, p in drafts]
        self.assertEqual(direct, prepared)
        self.assertEqual(self.builds, 2)  # the direct path's build and the precompute; the prepared path trained nothing
        self.assertEqual(len(set(prepared)), len(prepared))  # every draft and slot got its own answer


if __name__ == "__main__":
    unittest.main()
