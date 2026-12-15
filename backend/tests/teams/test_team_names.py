import asyncio
import copy
from unittest import mock

from fastapi.testclient import TestClient

from app.repositories.teams import TeamNameLocked, TeamStore
from tests.teams.data import LEAGUE, SEASON_ID, squad
from tests.teams.test_round_entries import EntryTestCase, lock
from tests.teams.test_teams_api import SAME_ORIGIN

URL = "/api/me/team/name"


class TeamNameTest(EntryTestCase):
    def name(self, value, client=None, **extra):
        return (client or self.alice).put(URL, json={"name": value, **extra}, headers=SAME_ORIGIN)

    def unnamed(self):
        self.saved(self.alice, squad(), None)
        doc = self.team_doc(self.alice)
        doc["name"] = "קבוצה ללא שם"
        return doc

    def test_first_save_requires_a_valid_real_name_without_creating_a_placeholder(self):
        invalid = [None, "", "  ", "קבוצה ללא שם", " קבוצה ללא שם ", "x" * 31,
                   "team\n", "\tteam", "team\x00name", "team\x7fname", "team\u202ename"]
        for value in invalid:
            with self.subTest(value=repr(value)):
                response = self.alice.put("/api/me/team", json={
                    "squad": squad(), "expected_version": None, "name": value,
                }, headers=SAME_ORIGIN)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"]["code"], "invalid_team_name")
        missing = self.alice.put("/api/me/team", json={"squad": squad()}, headers=SAME_ORIGIN)
        self.assertEqual(missing.status_code, 422)
        self.assertEqual(self.db["fantasy_teams"].docs, [])

    def test_first_name_is_trimmed_and_survives_reload_with_plain_text_and_unicode(self):
        name = "🏆" * 30
        response = self.alice.put("/api/me/team", json={
            "squad": squad(), "name": f"  {name}  ",
        }, headers=SAME_ORIGIN)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.load(self.alice)["team"]["name"], name)
        self.assertEqual(self.team_doc(self.alice)["name"], name)
        self.assertEqual(self.team_doc(self.alice)["user_id"], self.alice.user.key)
        self.saved(self.bob, squad(), None)
        self.team_doc(self.bob)["name"] = None
        self.assertEqual(self.name("<b>Champions</b>", self.bob).json()["name"], "<b>Champions</b>")

    def test_legacy_missing_blank_null_and_default_names_can_be_named_once_even_at_lock(self):
        doc = self.unnamed()
        original = copy.deepcopy(doc)
        self.now = lock(0)
        protected = {key: copy.deepcopy(self.db[key].docs) for key in
                     ("observed_round_locks", "matchday_results", "official_round_points")}
        for old in (None, "", "  \u00a0 ", "קבוצה ללא שם", " קבוצה ללא שם ", "missing"):
            with self.subTest(old=old):
                doc.clear()
                doc.update(copy.deepcopy(original))
                if old == "missing":
                    doc.pop("name")
                else:
                    doc["name"] = old
                before = copy.deepcopy(doc)
                response = self.name("  אלופות אירופה  ")
                self.assertEqual(response.status_code, 200, response.text)
                saved = self.team_doc(self.alice)
                self.assertEqual(saved, {**before, "name": "אלופות אירופה"})
                again = self.name("שם אחר")
                self.assertEqual(again.status_code, 409)
                self.assertEqual(again.json()["detail"]["code"], "team_name_locked")
                self.assertEqual(self.team_doc(self.alice), saved)
                # The fake replaces documents just like MongoDB; seed the next legacy case in the current one.
                doc = saved
        self.assertEqual(protected, {key: self.db[key].docs for key in protected})

    def test_name_cannot_be_changed_or_cleared_through_squad_save(self):
        self.saved(self.alice, squad(), None)
        before = copy.deepcopy(self.team_doc(self.alice))
        for value in ("שם חדש", "", None):
            response = self.alice.put("/api/me/team", json={
                "squad": squad(captain_id=31), "expected_version": 1, "name": value,
            }, headers=SAME_ORIGIN)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(self.team_doc(self.alice), before)
        response = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.team_doc(self.alice)["name"], before["name"])

    def test_invalid_legacy_naming_is_read_only(self):
        self.unnamed()
        before = copy.deepcopy(self.team_doc(self.alice))
        for value in (" ", "x" * 31, "קבוצה ללא שם", "team\n", "a\u200fb"):
            self.assertEqual(self.name(value).status_code, 422)
            self.assertEqual(self.team_doc(self.alice), before)

    def test_only_the_authenticated_owner_can_name_their_current_season_team(self):
        self.unnamed()
        before = copy.deepcopy(self.team_doc(self.alice))
        self.assertEqual(self.name("Bob", self.bob).status_code, 404)
        forged = self.name("Bob", self.bob, user_id=str(self.alice.user.key))
        self.assertEqual(forged.status_code, 422)
        response = self.bob.put(URL + f"?user_id={self.alice.user.key}", json={"name": "Bob"}, headers=SAME_ORIGIN)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.name("Alice", season_id=SEASON_ID - 1).status_code, 422)
        self.assertEqual(TestClient(self.alice.app).put(URL, json={"name": "Guest"}, headers=SAME_ORIGIN).status_code, 401)
        for headers in ({}, {"Origin": "https://evil.example.com"}):
            self.assertEqual(self.alice.put(URL, json={"name": "Other"}, headers=headers).status_code, 403)
        self.assertEqual(self.team_doc(self.alice), before)

    def test_concurrent_requests_that_both_read_unnamed_have_exactly_one_winner(self):
        self.unnamed()
        store = TeamStore(self.db)
        collection = self.db["fantasy_teams"]
        original = collection.find_one

        async def race():
            ready = asyncio.Event()
            reads = 0

            async def read(*args, **kwargs):
                nonlocal reads
                doc = await original(*args, **kwargs)
                reads += 1
                if reads == 2:
                    ready.set()
                await ready.wait()
                return doc

            with mock.patch.object(collection, "find_one", new=read):
                return await asyncio.gather(
                    store.set_name_once(self.alice.user.key, SEASON_ID, "First"),
                    store.set_name_once(self.alice.user.key, SEASON_ID, "Second"), return_exceptions=True)

        results = asyncio.run(race())
        self.assertEqual(sum(isinstance(value, TeamNameLocked) for value in results), 1, results)
        winner = next(value for value in results if not isinstance(value, Exception))
        self.assertEqual(self.team_doc(self.alice)["name"], winner.name)

    def test_squad_save_does_not_overwrite_a_concurrently_saved_name(self):
        self.unnamed()
        store = TeamStore(self.db)

        async def race():
            return await asyncio.gather(
                store.set_name_once(self.alice.user.key, SEASON_ID, "Permanent"),
                store.update(self.alice.user.key, SEASON_ID, 1, squad(captain_id=31), None, self.now,
                             deadline=lock(0), round_id=LEAGUE[0]))

        asyncio.run(race())
        saved = self.team_doc(self.alice)
        self.assertEqual((saved["name"], saved["version"], saved["squad"]["captain_id"]), ("Permanent", 2, 31))
