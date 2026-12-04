"""Selection migration: plan, transactional apply, idempotency, drift and staleness refusals, revert."""
import asyncio
import copy
import unittest
from datetime import UTC, datetime, timedelta

from bson import ObjectId

from app.services.selection_migration import (
    APPLY_ACTION,
    MigrationError,
    apply_plan,
    build_plan,
    dumps,
    fingerprints,
    loads,
    revert,
    revert_document,
)
from app.services.sport5_selection import SELECTION, SELECTION_HISTORY, Sport5Selection
from tests.db.fake_mongo import FakeDatabase
from tests.teams.data import player as model_player

S, R = 12, 290
FETCHED = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
NOW = FETCHED + timedelta(minutes=30)
FIXTURES = [{"id": 1, "round_id": R, "team_a_id": 100, "team_b_id": 200, "skip_points_calculation": False}]


def p(pid, team_id=100, missing=0, name=None):
    return model_player(pid, team_id, "MID", 5e6).model_copy(update={"missing_status_code": missing, "name": name or f"Player {pid}"})


# Sport5 now: 1, 3, 4, 6 selectable; 2 and 5 hidden (NotInRoster); 7 and 8 new (8 has the same name as 2).
FRESH = [p(1), p(2, missing=2), p(3), p(4), p(5, missing=2), p(6), p(7, 200), p(8, name="Player 2")]


def stored(pid, in_pool=True, **extra):
    return {"_id": ObjectId(), "season_id": S, "id": pid, "team_id": 100, "name": f"Player {pid}", "position": "MID",
            "position_code": 3, "price": 5e6, "missing_status_code": 0, "in_pool": in_pool, "synced_at": datetime(2026, 12, 3), **extra}


def make_db():
    db = FakeDatabase()
    db.seasons.docs.append({"_id": 1, "id": S, "current_round_id": R})
    db.players.docs += [stored(1), stored(2, missing_status_code=2), stored(3), stored(9, in_pool=False)]
    db.player_exclusions.docs += [{"_id": ObjectId(), "season_id": S, "player_id": pid, "reason": "not_registered"} for pid in (4, 5, 6)]
    db.player_eligibility.docs.append({"_id": 1, "season_id": S, "player_id": 3, "status": "not_verified", "selectable": False})
    db.fantasy_teams.docs.append({"_id": ObjectId(), "season_id": S, "user_id": "u", "version": 2,
                                  "squad": {"starters": {"MID": [1, 2]}, "bench": {}, "captain_id": 1, "vice_captain_id": 2},
                                  "rounds": {"289": {"squad": {"starters": {"MID": [1, 2]}, "bench": {}}}}})
    return db


BACKUP = {"kind": "player_cleanup_backup", "season_id": S, "candidate_ids": [4, 5], "collections": {
    "players": [{"_id": ObjectId(), "season_id": S, "id": 4, "team_id": 100, "name": "Player 4", "official_points": 11, "in_pool": True},
                {"_id": ObjectId(), "season_id": S, "id": 5, "team_id": 100, "name": "Player 5", "in_pool": True}],
    "player_season_stats": [{"_id": ObjectId(), "season_id": S, "player_id": 4, "appearances": 3}]}}


def plan_for(db):
    plan = asyncio.run(build_plan(db, S, R, FETCHED, FRESH, FIXTURES, copy.deepcopy(BACKUP), "src.json", "sha", now=FETCHED))
    return loads(dumps(plan))  # exactly what the CLI writes and reads back


def snapshot(db):
    return {name: sorted(dumps(d) for d in db[name].docs) for name in
            ("players", "player_season_stats", "player_exclusions", SELECTION, SELECTION_HISTORY, "player_eligibility",
             "fantasy_teams", "seasons")}


class PlanTest(unittest.TestCase):
    def test_plan_restores_inserts_and_reports_exactly(self):
        db = make_db()
        before = snapshot(db)
        plan = plan_for(db)
        self.assertEqual(snapshot(db), before)  # the dry run reads only
        self.assertEqual(plan["restore"]["player_ids"], [4])          # excluded, offered by Sport5, in the backup
        self.assertEqual(plan["insert"]["player_ids"], [7, 8])        # new Sport5 ids
        self.assertEqual(plan["lift_exclusions"]["player_ids"], [4])
        r = plan["report"]
        self.assertEqual(r["unrestorable_excluded"], [6])             # excluded but not backed up: never invented
        self.assertEqual(r["excluded_staying_excluded"], [5, 6])
        self.assertEqual(r["api_after"]["total"], 5)                  # 1, 3, 4, 7, 8
        self.assertEqual(r["selectable_not_listed_after"], [6])
        self.assertEqual(r["stored_not_selectable"], {"not_in_roster": [2]})
        self.assertEqual(r["stored_missing_from_sport5"], [9])
        self.assertEqual([(s["unselectable_after"], s["entry_players_unselectable_after"]) for s in r["saved_squads"]], [([2], [2])])
        restored = plan["restore"]["players"][0]
        # Original document id kept; Sport5 fields refreshed from the fresh response, as a sync would write them.
        self.assertEqual((restored["_id"], restored["official_points"], restored["in_pool"], restored["synced_at"]),
                         (BACKUP["collections"]["players"][0]["_id"], None, True, datetime(2026, 12, 4, 12, 0)))
        self.assertEqual(plan["restore"]["player_season_stats"], BACKUP["collections"]["player_season_stats"])  # history as backed up


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.plan = plan_for(self.db)

    def test_apply_writes_exactly_the_plan(self):
        teams_before = dumps(self.db.fantasy_teams.docs)
        eligibility_before = dumps(self.db.player_eligibility.docs)
        result = asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        self.assertEqual((result["status"], result["players_inserted"], result["season_stats_inserted"], result["exclusions_lifted"]),
                         ("applied", 3, 1, 1))
        v = result["validation"]
        self.assertEqual((v["selection_is_plan"], v["api_players"], v["expected_api_players"], v["exclusions_still_active"]),
                         (True, 5, 5, 0))
        self.assertEqual(len(self.db.player_exclusions.docs), 3)  # lifted, not deleted
        lifted = next(d for d in self.db.player_exclusions.docs if d["player_id"] == 4)
        self.assertEqual(lifted["lifted_by"], self.plan["plan_id"])
        names = [d for d in self.db.players.docs if d["name"] == "Player 2"]
        self.assertEqual(sorted(d["id"] for d in names), [2, 8])  # same name, different Sport5 ids: never merged
        self.assertEqual(dumps(self.db.fantasy_teams.docs), teams_before)  # saved squads untouched
        self.assertEqual(dumps(self.db.player_eligibility.docs), eligibility_before)  # UEFA evidence untouched
        self.assertEqual(self.db[SELECTION].docs[0]["selectable_ids"], [1, 3, 4, 6, 7, 8])

    def test_second_apply_is_a_no_op(self):
        asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        after = snapshot(self.db)
        log = len(self.db.maintenance_log.docs)
        again = asyncio.run(apply_plan(self.db, self.plan, now=NOW + timedelta(minutes=1)))
        self.assertEqual(again["status"], "already_applied")
        self.assertEqual((snapshot(self.db), len(self.db.maintenance_log.docs)), (after, log))

    def test_drift_or_stale_source_refuses_and_writes_nothing(self):
        before = snapshot(self.db)
        with self.assertRaisesRegex(MigrationError, "old"):
            asyncio.run(apply_plan(self.db, self.plan, now=FETCHED + timedelta(hours=49)))
        self.db.players.docs.append(stored(7))  # a sync stored player 7 meanwhile
        with self.assertRaisesRegex(MigrationError, "already stored"):
            asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        self.db.players.docs.pop()
        self.db.seasons.docs[0]["current_round_id"] = R + 1  # the round moved on
        with self.assertRaisesRegex(MigrationError, "current round"):
            asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        self.db.seasons.docs[0]["current_round_id"] = R
        self.assertEqual(snapshot(self.db), before)
        self.assertEqual([d for d in self.db.maintenance_log.docs if d.get("action") == APPLY_ACTION], [])


class RevertTest(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.db[SELECTION].docs.append({"_id": "old", "season_id": S, "round_id": R, "snapshot_id": "old",
                                        "selectable_ids": [1], "not_in_roster_ids": [], "club_not_in_round_ids": []})
        self.plan = plan_for(self.db)
        self.rev = loads(dumps(revert_document(self.plan, copy.deepcopy(self.db[SELECTION].docs[0]))))

    def test_revert_restores_the_previous_state(self):
        before = asyncio.run(fingerprints(self.db, S))
        asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        self.assertEqual(len(self.db[SELECTION_HISTORY].docs), 1)
        dry = asyncio.run(revert(self.db, self.rev, apply=False))
        self.assertEqual((dry["applied"], dry["players_to_remove"], dry["problems"]), (False, 3, []))
        asyncio.run(revert(self.db, self.rev, apply=True, now=NOW + timedelta(hours=1)))
        after = asyncio.run(fingerprints(self.db, S))
        for name in ("players", "player_season_stats", "player_exclusions", SELECTION, "player_eligibility", "fantasy_teams"):
            self.assertEqual(after[name], before[name], name)
        # Re-applying after a revert works (idempotency is per applied state, not per plan id forever).
        self.assertEqual(asyncio.run(apply_plan(self.db, self.plan, now=NOW + timedelta(hours=2)))["status"], "applied")

    def test_revert_refuses_when_a_later_sync_changed_an_inserted_player(self):
        asyncio.run(apply_plan(self.db, self.plan, now=NOW))
        next(d for d in self.db.players.docs if d["id"] == 7)["price"] = 6e6
        result = asyncio.run(revert(self.db, self.rev, apply=True))
        self.assertFalse(result["applied"])
        self.assertIn("changed since the apply", result["problems"][0])
        self.assertIn(7, [d["id"] for d in self.db.players.docs])


class ManualRefreshTest(unittest.TestCase):
    """After the migration, the approved selection changes only through a reviewed dry run plus an explicit apply."""

    def setUp(self):
        self.db = make_db()
        asyncio.run(apply_plan(self.db, plan_for(self.db), now=NOW))  # the approved selection: 1, 3, 4, 6, 7, 8
        self.approved = copy.deepcopy(self.db[SELECTION].docs[0])
        # Later, Sport5 hides 3, offers 2 again and adds a new player 9 (a routine sync has stored 9 meanwhile).
        self.fresh = [p(1), p(2), p(3, missing=2), p(4), p(5, missing=2), p(6), p(7, 200), p(8, name="Player 2"), p(9)]
        self.db.players.docs.append(stored(9))
        self.later = FETCHED + timedelta(days=30)

    def refresh_plan(self):
        plan = asyncio.run(build_plan(self.db, S, R, self.later, self.fresh, FIXTURES, copy.deepcopy(BACKUP), "src.json", "sha",
                                      now=self.later))
        return loads(dumps(plan))

    def test_dry_run_reports_changes_and_changes_nothing(self):
        before = snapshot(self.db)
        plan = self.refresh_plan()
        self.assertEqual(snapshot(self.db), before)
        self.assertEqual(plan["report"]["changes_vs_approved"],
                         {"became_selectable": [2, 9], "became_unselectable": [3], "approved_ids_missing_from_sport5": []})
        self.assertEqual((plan["restore"]["player_ids"], plan["insert"]["player_ids"]), ([], []))  # nothing restored or created
        self.assertEqual(Sport5Selection(S, self.db[SELECTION].docs[0]).selectable_ids(range(10)), [1, 3, 4, 6, 7, 8])

    def test_only_an_explicit_apply_changes_selectability(self):
        plan = self.refresh_plan()
        ids_before = sorted(d["id"] for d in self.db.players.docs)
        with self.assertRaisesRegex(MigrationError, "expire"):  # a reviewed plan must be applied promptly
            asyncio.run(apply_plan(self.db, plan, now=self.later + timedelta(hours=49)))
        asyncio.run(apply_plan(self.db, plan, now=self.later + timedelta(hours=1)))
        current = Sport5Selection(S, self.db[SELECTION].docs[0])
        self.assertTrue(current.available)
        self.assertEqual(current.selectable_ids(range(10)), [1, 2, 4, 6, 7, 8, 9])
        self.assertEqual(self.db[SELECTION_HISTORY].docs[-1]["snapshot_id"], self.approved["snapshot_id"])  # kept
        self.assertEqual(sorted(d["id"] for d in self.db.players.docs), ids_before)  # no player record added or removed


if __name__ == "__main__":
    unittest.main()
