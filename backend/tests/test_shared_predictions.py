"""The shared recommendation-prediction cache (SharedPredictions): a table built by one server instance is reused by
another only under the local validity rules, published whole, built once while others wait, failures shared for the
hold, and database errors never block a request. No real database: an in-memory collection with MongoDB's semantics
for the few operations used."""
import asyncio
import copy
import unittest
from datetime import UTC, datetime, timedelta

from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError

from app.services import recommendation_predictions as rp
from app.services.recommendation_predictions import (FAILURE_HOLD, MAX_AGE, MAX_WAIT, PredictionCache,
                                                     PredictionsUnavailable, SharedPredictions, SourceKey, shared_id,
                                                     table_from_payload)
from tests.test_recommendation_predictions import DEADLINE, KEY, NOW, payload


class SharedCollection:
    """find_one / find_one_and_update (equality on _id plus `expires_at: {"$lte": t}`, upsert raising DuplicateKeyError
    like MongoDB when the filter misses an existing _id) / replace_one / update_one / delete_one by _id (+ owner)."""

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.writes = 0
        self.fail = False

    def _check(self):
        if self.fail:
            raise ServerSelectionTimeoutError("down")

    async def create_indexes(self, models):
        self._check()

    async def find_one(self, query):
        self._check()
        doc = self.docs.get(query["_id"])
        return copy.deepcopy(doc) if doc is not None else None

    async def find_one_and_update(self, query, update, upsert=False):
        self._check()
        self.writes += 1
        doc = self.docs.get(query["_id"])
        if doc is not None and doc["expires_at"] <= query["expires_at"]["$lte"]:
            doc.update(copy.deepcopy(update["$set"]))
            return doc
        if doc is not None:
            raise DuplicateKeyError("E11000 duplicate key")
        self.docs[query["_id"]] = {"_id": query["_id"], **copy.deepcopy(update["$set"])}
        return None

    async def replace_one(self, query, doc, upsert=False):
        self._check()
        self.writes += 1
        self.docs[query["_id"]] = {"_id": query["_id"], **copy.deepcopy(doc)}

    def _owned(self, query):
        doc = self.docs.get(query["_id"])
        return doc if doc is not None and doc.get("owner") == query.get("owner") else None

    async def update_one(self, query, update):
        self._check()
        self.writes += 1
        doc = self._owned(query)
        if doc is not None:
            doc.update(copy.deepcopy(update["$set"]))

    async def delete_one(self, query):
        self._check()
        self.writes += 1
        if self._owned(query) is not None:
            del self.docs[query["_id"]]


class Database:
    def __init__(self, collection):
        self.collection = collection

    def __getitem__(self, name):
        assert name == rp.SHARED_COLLECTION
        return self.collection


class Instance:
    """One serverless instance: its own in-memory cache, the shared database, and a count of its builds."""

    def __init__(self, collection, clock, rows=None, fail=None, on_sleep=None):
        self.builds = 0
        self.collection, self.clock, self.on_sleep = collection, clock, on_sleep

        async def builder(repo, deadline, now):
            self.builds += 1
            if fail is not None:
                raise fail
            return payload(rows=rows)
        self.cache = PredictionCache(builder)

    async def sleep(self, seconds):
        self.clock.advance(timedelta(seconds=seconds))
        if self.on_sleep is not None:
            await self.on_sleep()

    def shared(self):
        return SharedPredictions(Database(self.collection), clock=self.clock, sleep=self.sleep)

    async def get(self, key=KEY, now=None):
        return await self.cache.get(None, key, DEADLINE, now or self.clock(), self.shared())


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at

    def advance(self, delta):
        self.at += delta


def run(coro):
    return asyncio.run(coro)


class SharedPredictionsTest(unittest.TestCase):
    def setUp(self):
        rp._shared_indexes_ready = False
        self.collection, self.clock = SharedCollection(), Clock()

    def instance(self, **kw):
        return Instance(self.collection, self.clock, **kw)

    def test_a_new_instance_reuses_the_published_table_without_building(self):
        a, b = self.instance(), self.instance()
        built = run(a.get())
        reused = run(b.get())
        self.assertEqual((a.builds, b.builds), (1, 0))
        self.assertEqual(reused.values, built.values)  # identical values: identical rankings
        self.assertEqual((reused.key, reused.built_at, reused.model_version, reused.config_fingerprint),
                         (built.key, built.built_at, built.model_version, built.config_fingerprint))
        self.assertEqual(set(self.collection.docs), {shared_id(KEY)})  # the table only; the lease is gone

    def test_the_published_document_is_complete_and_expires(self):
        run(self.instance().get())
        doc = self.collection.docs[shared_id(KEY)]
        self.assertEqual(doc["values"], [[1, 2.5], [3, 4.0]])  # abstentions are not predictions
        self.assertEqual(doc["expires_at"], NOW + MAX_AGE)
        self.assertEqual((doc["capture_id"], doc["selection_id"], doc["deadline"]), ("capture-a", "selection-a", DEADLINE.deadline))

    def test_other_inputs_never_reuse_a_table(self):
        run(self.instance().get())
        for key in (SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-a"),
                    SourceKey(12, 291, DEADLINE.deadline, "capture-a", "selection-b")):
            b = self.instance()
            run(b.get(key))
            self.assertEqual(b.builds, 1, key)

    def test_a_stale_table_is_rebuilt_and_republished(self):
        run(self.instance().get())
        self.clock.advance(MAX_AGE + timedelta(minutes=1))
        b = self.instance()
        table = run(b.get())
        self.assertEqual(b.builds, 1)
        self.assertEqual(table.built_at, self.clock())
        self.assertEqual(self.collection.docs[shared_id(KEY)]["built_at"], self.clock())

    def test_a_table_of_another_model_configuration_is_ignored(self):
        run(self.instance().get())
        self.collection.docs[shared_id(KEY)]["config_fingerprint"] = "other"
        b = self.instance()
        run(b.get())
        self.assertEqual(b.builds, 1)

    def test_nothing_is_served_after_the_deadline(self):
        run(self.instance().get())
        with self.assertRaises(PredictionsUnavailable) as caught:
            run(self.instance().get(now=DEADLINE.deadline))
        self.assertEqual(caught.exception.reason, "deadline_passed")

    def test_concurrent_instances_wait_for_one_build(self):
        holder = SharedPredictions(Database(self.collection), clock=self.clock)  # another instance, mid-build
        claimed, _ = run(holder._claim(KEY))
        self.assertTrue(claimed)

        async def holder_publishes():  # its build finishes while this instance polls
            await holder.publish(table_from_payload(payload(), KEY, NOW))
        waiter = self.instance(on_sleep=holder_publishes)
        table = run(waiter.get())
        self.assertEqual(waiter.builds, 0)
        self.assertEqual(table.values, {1: 2.5, 3: 4.0})
        self.assertEqual(set(self.collection.docs), {shared_id(KEY)})  # the holder ended its own lease

    def test_only_the_lease_owner_ends_or_fails_it(self):
        holder = SharedPredictions(Database(self.collection), clock=self.clock)
        run(holder._claim(KEY))
        other = SharedPredictions(Database(self.collection), clock=self.clock)
        run(other.fail(KEY, "inference_failed"))
        run(other.publish(table_from_payload(payload(), KEY, NOW)))
        self.assertEqual(self.collection.docs[shared_id(KEY) + ":lease"]["status"], "building")

    def test_a_live_lease_makes_others_wait_and_give_up_after_max_wait(self):
        run(SharedPredictions(Database(self.collection), clock=self.clock)._claim(KEY))
        self.collection.docs[shared_id(KEY) + ":lease"]["expires_at"] = NOW + timedelta(hours=1)  # a stuck builder
        b = self.instance()
        with self.assertRaises(PredictionsUnavailable) as caught:
            run(b.get())
        self.assertEqual((caught.exception.reason, b.builds), ("predictions_pending", 0))
        self.assertGreaterEqual(self.clock() - NOW, MAX_WAIT)

    def test_a_failed_build_is_shared_for_the_hold_then_retried(self):
        a = self.instance(fail=RuntimeError("boom"))
        with self.assertRaises(PredictionsUnavailable):
            run(a.get())
        self.assertEqual(self.collection.docs[shared_id(KEY) + ":lease"]["status"], "failed")
        b = self.instance()
        with self.assertRaises(PredictionsUnavailable) as caught:
            run(b.get())
        self.assertEqual((caught.exception.reason, b.builds), ("inference_failed", 0))
        self.clock.advance(FAILURE_HOLD + timedelta(seconds=1))
        c = self.instance()
        run(c.get())
        self.assertEqual(c.builds, 1)

    def test_a_wrong_model_payload_is_never_published(self):
        rows = [{"player_id": 1, "expected_points": None, "abstained": True}]  # no predictions at all
        with self.assertRaises(PredictionsUnavailable):
            run(self.instance(rows=rows).get())
        self.assertNotIn(shared_id(KEY), self.collection.docs)

    def test_database_errors_fall_back_to_a_local_build(self):
        self.collection.fail = True
        a = self.instance()
        table = run(a.get())
        self.assertEqual((a.builds, table.values), (1, {1: 2.5, 3: 4.0}))

    def test_an_instance_keeps_its_own_table_without_reading_the_database_again(self):
        a = self.instance()
        run(a.get())
        writes = self.collection.writes
        self.collection.fail = True  # any database access would now raise inside the shared store
        run(a.get())
        self.assertEqual((a.builds, self.collection.writes), (1, writes))


if __name__ == "__main__":
    unittest.main()
