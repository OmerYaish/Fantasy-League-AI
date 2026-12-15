"""Opt-in real transactions. Only a disposable database on an explicitly configured loopback server."""
import asyncio
import os
import unittest
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from bson import ObjectId
from pymongo import AsyncMongoClient

from app.repositories.leagues import LeagueError, LeagueStore
from tests.teams.data import squad


class ReplicaSetTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        uri = os.environ.get("LEAGUES_TEST_MONGO_URI")
        if not uri:
            self.skipTest("LEAGUES_TEST_MONGO_URI unset; disposable loopback replica set required")
        parsed = urlsplit(uri)
        if parsed.scheme != "mongodb" or parsed.hostname not in ("localhost", "127.0.0.1", "::1") or "," in parsed.netloc:
            self.fail("League integration tests require a single loopback mongodb:// address; remote/Atlas refused")
        self.client = AsyncMongoClient(uri, serverSelectionTimeoutMS=3000)
        self.addAsyncCleanup(self.client.close)
        hello = await self.client.admin.command("hello")
        if not hello.get("setName") or hello.get("logicalSessionTimeoutMinutes") is None:
            self.skipTest("Configured loopback MongoDB is not a replica set")
        self.name = f"test_private_leagues_{uuid4().hex}"
        self.db = self.client[self.name]
        self.addAsyncCleanup(self.client.drop_database, self.name)
        self.store = LeagueStore(self.db)
        self.now = datetime.now(UTC)
        self.owner, self.bob = ObjectId(), ObjectId()
        await self.db.seasons.insert_one({"id": 77, "is_current": True})
        await self.db.fantasy_teams.insert_many([
            {"user_id": uid, "season_id": 77, "version": 1, "squad": squad()} for uid in (self.owner, self.bob)])

    async def create(self, key=None):
        return (await self.store.create(self.owner, 77, "Replica test", None, key or str(uuid4()), self.now))[0]

    async def consistent(self):
        for league in await self.db.private_leagues.find({}).to_list():
            members = await self.db.league_memberships.find({"league_id": league["_id"], "state": "active"}).to_list()
            self.assertEqual(league["member_count"], len(members))
            if league["status"] == "active":
                self.assertIn(league["owner_id"], [m["user_id"] for m in members])
            else:
                self.assertEqual(members, [])

    async def test_real_concurrent_create_and_join(self):
        key = str(uuid4())
        results = await asyncio.gather(*[
            self.store.create(self.owner, 77, "Replica test", None, key, self.now) for _ in range(8)])
        self.assertEqual(sum(created for _, created in results), 1)
        league = results[0][0]
        await asyncio.gather(*[self.store.join(self.bob, 77, league["invite_code"], self.now) for _ in range(8)])
        self.assertEqual(await self.db.league_memberships.count_documents({}), 2)
        await self.consistent()

    async def test_real_join_versus_close(self):
        league = await self.create()
        results = await asyncio.gather(self.store.join(self.bob, 77, league["invite_code"], self.now),
                                       self.store.leave(league["_id"], self.owner, self.now), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                self.assertIsInstance(result, LeagueError)
                self.assertIn(result.code, ("admin_cannot_leave", "league_not_found"))
        await self.consistent()

    async def test_real_transaction_abort_rolls_back_both_collections(self):
        await self.store.ensure_indexes()
        league_id = ObjectId()

        async def abort(session):
            await self.db.private_leagues.insert_one(
                {"_id": league_id, "invite_code": "A" * 12, "owner_id": self.owner,
                 "season_id": 77, "create_request_id": str(uuid4())}, session=session)
            await self.db.league_memberships.insert_one(
                {"league_id": league_id, "user_id": self.owner}, session=session)
            raise ValueError("intentional isolated transaction abort")

        with self.assertRaises(ValueError):
            await self.store.transaction(abort)
        self.assertEqual(await self.db.private_leagues.count_documents({}), 0)
        self.assertEqual(await self.db.league_memberships.count_documents({}), 0)
