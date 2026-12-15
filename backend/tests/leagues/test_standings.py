import copy
from datetime import UTC, timedelta

from bson import ObjectId
from bson.int64 import Int64
from pymongo.errors import ConnectionFailure

from app.core.canonical import canonical_sha256
from app.repositories.teams import TeamRecord
from app.services.round_entries import squad_for_round
from app.services.squad_window import matchday_schedule
from tests.leagues.base import LeagueCase
from tests.teams.data import LEAGUE, SEASON_ID, league_fixtures, league_rounds, squad
from tests.teams.test_round_entries import lock
from tests.teams.test_teams_api import SAME_ORIGIN

R1, R2, R3, R4 = LEAGUE


class StandingsTest(LeagueCase):
    def setUp(self):
        super().setUp()
        self.team_docs = {client.user.key: self.saved_team(client) for client in (self.alice, self.bob, self.carol)}
        self.league = self.created()
        for client in (self.bob, self.carol):
            self.assertEqual(self.join(client, self.league["invite_code"]).status_code, 200)
        self.now = lock(1).astimezone(UTC) + timedelta(days=2)

    def url(self, round_id=None):
        suffix = "" if round_id is None else f"/rounds/{round_id}"
        return f"/api/leagues/{self.league['id']}{suffix}/standings"

    def result(self, client, round_id, total, status="final"):
        doc = self.team_docs[client.user.key]
        matchdays = matchday_schedule(league_rounds(), league_fixtures(), self.now)[0]
        locked = squad_for_round(TeamRecord.from_doc(doc), matchdays, round_id)
        result = {"user_id": client.user.key, "team_id": doc["_id"], "season_id": SEASON_ID,
                  "round_id": round_id, "round_index": LEAGUE.index(round_id) + 1,
                  "status": status, "total": total, "revision": 1, "computed_at": self.now,
                  "entry": {"round_id": locked.entry_round_id, "version": locked.team_version,
                            "squad_hash": canonical_sha256(locked.squad), "committed_at": locked.committed_at,
                            "carried_forward": locked.entry_round_id != round_id},
                  "players": [{"private_lineup": True}], "captain_id": 123}
        self.db["matchday_results"].docs.append(result)
        return result

    def body(self, round_id=None, client=None):
        response = (client or self.alice).get(self.url(round_id))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def row(self, body, client):
        member_id = str(self.member(client, self.league["id"])["_id"])
        return next(e for e in body["entries"] if e["member_id"] == member_id)

    def round_row(self, entry, round_id):
        return next(r for r in entry["rounds"] if r["round_id"] == round_id)

    def test_partial_total_is_known_but_unranked_and_carry_forward_counts(self):
        self.result(self.alice, R1, 10)
        self.result(self.alice, R2, 2)
        self.result(self.bob, R1, 20)
        self.result(self.carol, R1, 0)
        self.result(self.carol, R2, -4)
        body = self.body()
        alice, bob, carol = [self.row(body, c) for c in (self.alice, self.bob, self.carol)]
        self.assertEqual((alice["total_points"], alice["rank"]), (12, 1))
        self.assertEqual((carol["total_points"], carol["rank"]), (-4, 2))
        self.assertEqual((bob["total_points"], bob["known_total"], bob["rank"], bob["score_state"]),
                         (None, 20, None, "partial"))
        self.assertEqual(bob["coverage"]["awaiting_round_ids"], [R2])
        self.assertEqual(alice["coverage"]["counted_rounds"], 2)
        self.assertEqual([self.round_row(alice, r)["state"] for r in (R3, R4)], ["upcoming", "upcoming"])

    def test_actual_zero_negative_and_incomplete_are_distinct(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        self.result(self.alice, R1, 0)
        self.result(self.bob, R1, Int64(-5), "provisional")
        incomplete = self.result(self.carol, R1, None, "incomplete")
        body = self.body(R1)
        self.assertEqual([(e["points"], e["rank"]) for e in body["entries"]], [(0, 1), (-5, 2), (None, None)])
        carol = self.row(body, self.carol)
        self.assertEqual(self.round_row(carol, R1)["state"], "incomplete")
        self.assertEqual(carol["coverage"]["incomplete_round_ids"], [R1])
        self.assertIsNone(carol["known_total"])
        incomplete["total"] = 100
        self.assertIsNone(self.row(self.body(), self.carol)["total_points"])

    def test_competition_ties_are_server_ranked(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        dave = self.sign_in("dave")
        self.team_docs[dave.user.key] = self.saved_team(dave)
        self.join(dave, self.league["invite_code"])
        for client, points in ((self.alice, 10), (self.bob, 5), (self.carol, 5), (dave, -1)):
            self.result(client, R1, points)
        for round_id in (None, R1):
            body = self.body(round_id)
            self.assertEqual([e["rank"] for e in body["entries"]], [1, 2, 2, 4])
            self.assertEqual([e["tied"] for e in body["entries"]], [False, True, True, False])

    def test_one_time_name_is_authoritative_without_changing_scores_or_ranks(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        self.team_docs[self.alice.user.key]["name"] = "קבוצה ללא שם"
        self.result(self.alice, R1, 0)
        self.result(self.bob, R1, -3)
        before = {rid: self.body(rid) for rid in (None, R1)}
        results = copy.deepcopy(self.db["matchday_results"].docs)
        memberships = copy.deepcopy(self.db["league_memberships"].docs)
        team = copy.deepcopy(self.team_docs[self.alice.user.key])
        response = self.alice.put("/api/me/team/name", json={"name": "שם חדש וקבוע"}, headers=SAME_ORIGIN)
        self.assertEqual(response.status_code, 200, response.text)
        for rid in (None, R1):
            after = self.body(rid)
            for entry in before[rid]["entries"]:
                if entry["is_current_user"]:
                    entry["team_name"] = "שם חדש וקבוע"
            self.assertEqual(after, before[rid])
        self.assertEqual(self.db["matchday_results"].docs, results)
        self.assertEqual(self.db["league_memberships"].docs, memberships)
        current = next(d for d in self.db["fantasy_teams"].docs if d["user_id"] == self.alice.user.key)
        self.assertEqual(current, {**team, "name": "שם חדש וקבוע"})

    def test_late_join_includes_previous_legitimate_results(self):
        dave = self.sign_in("late")
        self.team_docs[dave.user.key] = self.saved_team(dave)
        self.result(dave, R1, 7)
        self.result(dave, R2, 9)
        self.assertEqual(self.join(dave, self.league["invite_code"]).status_code, 200)
        row = self.row(self.body(client=dave), dave)
        self.assertEqual((row["total_points"], row["coverage"]["counted_rounds"]), (16, 2))
        self.assertEqual(self.member(dave, self.league["id"])["joined_at"].replace(tzinfo=UTC), self.now)

    def test_result_before_first_eligible_entry_is_not_counted_or_called_missing(self):
        old = self.team_docs[self.bob.user.key]
        self.db["fantasy_teams"].docs.remove(old)
        self.team_docs[self.bob.user.key] = self.saved_team(self.bob, first_round=R2)
        result = self.result(self.bob, R2, 7)
        self.db["matchday_results"].docs.append({**result, "round_id": R1, "total": 999})
        row = self.row(self.body(), self.bob)
        self.assertEqual((row["total_points"], row["known_total"], row["coverage"]["counted_rounds"]), (7, 7, 1))
        self.assertEqual(self.round_row(row, R1), {"round_id": R1, "round_index": 1,
                                                 "state": "not_entered", "points": None})
        self.assertEqual(row["coverage"]["awaiting_round_ids"], [])
        self.assertIsNone(self.row(self.body(R1), self.bob)["rank"])

    def test_no_results_returns_roster_without_fabricated_zeroes(self):
        body = self.body()
        self.assertEqual(len(body["entries"]), 3)
        for entry in body["entries"]:
            self.assertEqual((entry["total_points"], entry["known_total"], entry["rank"]), (None, None, None))
            self.assertEqual(entry["score_state"], "pending")
            self.assertEqual(entry["coverage"]["awaiting_round_ids"], [R1, R2])

    def test_in_progress_round_is_not_overdue_until_results_start_appearing(self):
        self.now = lock(0).astimezone(UTC) + timedelta(hours=1)
        before = self.body()
        self.assertTrue(all(self.round_row(e, R1)["state"] == "in_progress" for e in before["entries"]))
        self.assertTrue(all(e["coverage"]["awaiting_round_ids"] == [] for e in before["entries"]))
        self.result(self.alice, R1, 3, "provisional")
        after = self.body()
        self.assertEqual(self.row(after, self.alice)["total_points"], 3)
        self.assertEqual(self.row(after, self.bob)["coverage"]["awaiting_round_ids"], [R1])

    def test_corrections_are_read_from_current_results_without_rescoring(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        corrected = self.result(self.alice, R1, 3, "provisional")
        self.result(self.bob, R1, 4)
        self.assertEqual(self.row(self.body(), self.alice)["rank"], 2)
        corrected.update(total=9, revision=2, status="final")
        self.db["matchday_result_revisions"].docs.append({**corrected, "total": 9999, "revision": 1})
        after = self.body()
        self.assertEqual((self.row(after, self.alice)["total_points"], self.row(after, self.alice)["rank"]), (9, 1))
        self.assertNotIn("provisional", str(after))
        self.assertNotIn("final", str(after))

    def test_no_editable_squad_player_points_or_private_result_details_are_used(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        self.result(self.alice, R1, 8)
        self.team_docs[self.alice.user.key]["squad"] = squad(captain_id=31)
        self.team_docs[self.alice.user.key]["version"] = 99
        self.db["official_round_points"].docs.append({"season_id": SEASON_ID, "round_id": R1,
                                                      "player_id": 31, "points": 9999})
        body = self.body()
        self.assertEqual(self.row(body, self.alice)["total_points"], 8)
        text = str(body)
        for forbidden in ("google_sub", "example.com", "invite_code", "squad_hash", "captain_id", "private_lineup",
                          "user_id", "team_id", "owner_id", "provisional", "final"):
            self.assertNotIn(forbidden, text)

    def test_standings_are_strictly_read_only_even_with_expired_auth_touch_interval(self):
        self.result(self.alice, R1, 5)
        before = {name: docs for name, docs in self.db.snapshot().items() if docs}
        indexes = {name: copy.deepcopy(c.indexes) for name, c in self.db._collections.items()}
        attempts = self.db.transaction_attempts
        self.db.reject_writes = True
        for round_id in (None, R1, R2):
            response = self.alice.get(self.url(round_id))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.alice.get(self.url(R4)).status_code, 423)
        self.assertEqual(before, {name: docs for name, docs in self.db.snapshot().items() if docs})
        self.assertEqual(indexes, {name: c.indexes for name, c in self.db._collections.items() if name in indexes})
        self.assertEqual(attempts, self.db.transaction_attempts)

    def test_nonmembers_leavers_removed_members_and_guests_cannot_read(self):
        outsider = self.sign_in("outsider")
        self.leave(self.bob, self.league["id"])
        member_id = str(self.member(self.carol, self.league["id"])["_id"])
        self.alice.delete(f"/api/leagues/{self.league['id']}/members/{member_id}", headers=SAME_ORIGIN)
        for round_id in (None, R1):
            for client in (outsider, self.bob, self.carol):
                self.assertEqual(client.get(self.url(round_id)).status_code, 404)
            self.assertEqual(self.guest.get(self.url(round_id)).status_code, 401)

    def test_cross_season_and_future_results_are_excluded(self):
        self.result(self.alice, R1, 4)
        self.result(self.alice, R2, 5)
        future = self.result(self.alice, R4, 999)
        self.db["matchday_results"].docs.append({**future, "season_id": SEASON_ID + 1, "round_id": R1, "total": 9000})
        self.saved_team(self.alice, season_id=SEASON_ID + 1)
        season = self.db["seasons"].docs[0]
        season["is_current"] = False
        self.db["seasons"].docs.append({**season, "id": SEASON_ID + 1, "is_current": True})
        row = self.row(self.body(), self.alice)
        self.assertEqual(row["total_points"], 9)
        self.assertEqual(self.round_row(row, R4)["state"], "upcoming")
        self.assertEqual(self.alice.get(self.url(R4)).status_code, 423)
        self.assertEqual(self.alice.get(self.url(123456)).status_code, 404)

    def test_unverified_schedule_retains_only_eligible_known_totals_and_withholds_rank(self):
        self.result(self.alice, R1, 8)
        self.db["fixtures"].docs[:] = [f for f in self.db["fixtures"].docs if f["round_id"] != R2]
        body = self.body()
        row = self.row(body, self.alice)
        self.assertFalse(body["coverage_verified"])
        self.assertEqual((row["known_total"], row["total_points"], row["rank"]), (8, None, None))
        self.assertEqual(self.round_row(row, R2)["state"], "unavailable")
        self.assertEqual(self.row(self.body(R1), self.alice)["points"], 8)
        self.db["fixtures"].docs[0]["kickoff"] = None
        invalid = self.body()
        self.assertFalse(invalid["coverage_verified"])
        self.assertTrue(all(e["known_total"] is None and e["rank"] is None for e in invalid["entries"]))

    def test_observed_lock_moved_into_future_is_not_treated_as_an_open_round(self):
        self.now = lock(0).astimezone(UTC) + timedelta(hours=1)
        self.db["observed_round_locks"].docs.append({"season_id": SEASON_ID, "round_id": R1,
                                                     "locks_at": lock(0).astimezone(UTC).replace(tzinfo=None)})
        for fixture in self.db["fixtures"].docs:
            if fixture["round_id"] == R1:
                fixture["kickoff"] += timedelta(days=3)
                fixture["ended_at"] += timedelta(days=3)
        body = self.body()
        self.assertFalse(body["coverage_verified"])
        self.assertTrue(all(self.round_row(e, R1)["state"] == "unavailable" for e in body["entries"]))
        self.assertNotIn(R1, [r["round_id"] for r in body["available_rounds"]])
        self.assertEqual(self.alice.get(self.url(R1)).status_code, 503)

    def test_invalid_result_reference_or_total_is_unavailable_not_a_score(self):
        self.now = lock(0).astimezone(UTC) + timedelta(days=2)
        first = self.result(self.alice, R1, 10)
        second = self.result(self.bob, R1, True)
        first["entry"]["squad_hash"] = "wrong"
        row = self.row(self.body(), self.alice)
        self.assertEqual((row["total_points"], row["rank"]), (None, None))
        self.assertEqual(row["coverage"]["unavailable_round_ids"], [R1])
        self.assertEqual(self.round_row(self.row(self.body(), self.bob), R1)["state"], "unavailable")
        second["total"] = 5
        second["team_id"] = ObjectId()
        self.assertEqual(self.round_row(self.row(self.body(), self.bob), R1)["state"], "unavailable")

    def test_missing_entry_metadata_is_not_fabricated_participation(self):
        self.result(self.alice, R1, 10)
        self.team_docs[self.alice.user.key]["rounds"] = {}
        body = self.body()
        self.assertFalse(body["coverage_verified"])
        self.assertTrue(body["schedule_verified"])
        row = self.row(body, self.alice)
        self.assertEqual((row["total_points"], row["known_total"], row["rank"]), (None, None, None))
        self.assertFalse(row["coverage"]["verified"])
        self.assertEqual(self.round_row(row, R1)["state"], "unavailable")

    def test_membership_revocation_during_read_rejects_stale_response(self):
        def revoke():
            member = self.member(self.bob, self.league["id"])
            member["state"] = "removed"
            league = self.db["private_leagues"].docs[0]
            league["revision"] += 1
            league["member_count"] -= 1

        self.db.before["matchday_results.find"] = revoke
        self.assertEqual(self.bob.get(self.url()).status_code, 404)
        self.assert_consistent()

    def test_database_failure_does_not_return_an_empty_success(self):
        self.db.fail_on["matchday_results.find"] = ConnectionFailure("isolated read failure")
        self.assertEqual(self.alice.get(self.url()).status_code, 503)

    def test_roster_change_during_read_rejects_stale_members(self):
        def leave():
            self.member(self.carol, self.league["id"])["state"] = "left"
            league = self.db["private_leagues"].docs[0]
            league["revision"] += 1
            league["member_count"] -= 1

        self.db.before["matchday_results.find"] = leave
        response = self.alice.get(self.url(R1))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "membership_conflict")
        self.assert_consistent()

    def test_available_rounds_and_direct_access_follow_exact_lock_not_kickoff_or_scores(self):
        self.db.reject_writes = True
        deadline = lock(2).astimezone(UTC)
        for seconds in (-1, 0, 1):
            with self.subTest(seconds=seconds):
                self.now = deadline + timedelta(seconds=seconds)
                available = self.body()["available_rounds"]
                self.assertEqual([r["round_id"] for r in available], [R1, R2] if seconds < 0 else [R1, R2, R3])
                response = self.alice.get(self.url(R3))
                self.assertEqual(response.status_code, 423 if seconds < 0 else 200, response.text)
                if seconds < 0:
                    self.assertEqual(response.json()["detail"]["code"], "standings_locked")
                    self.assertNotIn("entries", response.json())
                else:
                    row = self.row(response.json(), self.bob)
                    self.assertEqual(self.round_row(row, R3)["state"], "in_progress")
                    self.assertIsNone(row["points"])
                    self.assertIsNone(row["rank"])
                self.assertEqual(self.alice.get(self.url(R4)).status_code, 423)
        self.assertEqual(self.db["matchday_results"].docs, [])

    def test_unverifiable_locks_are_omitted_and_direct_requests_fail_closed(self):
        self.db["fixtures"].docs[:] = [f for f in self.db["fixtures"].docs if f["round_id"] != R2]
        self.assertEqual([r["round_id"] for r in self.body()["available_rounds"]], [R1])
        self.assertEqual(self.alice.get(self.url(R2)).status_code, 503)
        self.db["observed_round_locks"].docs.append({"season_id": SEASON_ID, "round_id": R1, "locks_at": None})
        self.assertEqual(self.body()["available_rounds"], [])
        self.assertEqual(self.alice.get(self.url(R1)).status_code, 503)

    def test_deadline_moved_during_standings_read_rejects_stale_direct_access(self):
        def move():
            for fixture in self.db["fixtures"].docs:
                if fixture["round_id"] == R1:
                    fixture["kickoff"] += timedelta(days=60)
                    fixture["ended_at"] += timedelta(days=60)
        self.db.before["matchday_results.find"] = move
        response = self.alice.get(self.url(R1))
        self.assertEqual(response.status_code, 423, response.text)
        self.assertNotIn("entries", response.json())
