import copy
from datetime import UTC, datetime, timedelta

from bson import ObjectId
from pymongo.errors import ConnectionFailure

from app.core.canonical import canonical_sha256
from app.repositories.teams import TeamRecord
from app.services.round_entries import squad_for_round
from app.services.squad_window import matchday_schedule
from tests.leagues.base import LeagueCase
from tests.teams.data import LEAGUE, SEASON_ID, league_fixtures, league_rounds, squad, swap
from tests.teams.test_round_entries import lock
from tests.teams.test_teams_api import SAME_ORIGIN

R1, R2, R3, R4 = LEAGUE


class MemberSquadTest(LeagueCase):
    def setUp(self):
        super().setUp()
        self.teams = {c.user.key: self.saved_team(c) for c in (self.alice, self.bob, self.carol)}
        self.league = self.created()
        for client in (self.bob, self.carol):
            self.join(client, self.league["invite_code"])
        self.now = lock(1).astimezone(UTC) + timedelta(days=2)

    def url(self, round_id=R1, target=None, league=None, season_id=SEASON_ID):
        league = league or self.league
        member = self.member(target or self.bob, league["id"])
        return f"/api/leagues/{league['id']}/members/{member['_id']}/rounds/{round_id}/squad?season_id={season_id}"

    def body(self, round_id=R1, target=None):
        response = self.alice.get(self.url(round_id, target))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def error(self, code, status, *, url=None, client=None):
        response = (client or self.alice).get(url or self.url())
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["detail"]["code"], code)
        self.assertNotIn('"squad":', response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def result(self, *, round_id=R1, total=7, status="final"):
        doc = self.teams[self.bob.user.key]
        schedule = matchday_schedule(league_rounds(), league_fixtures(), self.now)[0]
        locked = squad_for_round(TeamRecord.from_doc(doc), schedule, round_id)
        result = {"user_id": self.bob.user.key, "team_id": doc["_id"], "season_id": SEASON_ID,
                  "round_id": round_id, "status": status, "total": total,
                  "entry": {"round_id": locked.entry_round_id, "version": locked.team_version,
                            "squad_hash": canonical_sha256(locked.squad)},
                  "players": [{"player_id": 1, "official_points": 0, "contribution": 0, "email": "hidden@example.com"},
                              {"player_id": 11, "official_points": -3, "contribution": -6},
                              {"player_id": 21, "official_points": None, "contribution": None}]}
        self.db["matchday_results"].docs.append(result)
        return result

    def test_locked_entry_is_exposed_but_editable_squad_and_private_fields_are_not(self):
        doc = self.teams[self.bob.user.key]
        doc["squad"] = {"private_editable_lineup": [999999]}
        doc["version"] = 99
        body = self.body()
        self.assertEqual(body["squad"], squad())
        self.assertEqual(body["formation"], "4-4-2")
        self.assertEqual(body["manager_name"], self.bob.user.display_name)
        self.assertEqual(len(body["players"]), 15)
        for forbidden in ("private_editable_lineup", "999999", "email", "google_sub", "user_id", "invite_code",
                          "squad_hash", "committed_at", "owner_id"):
            self.assertNotIn(forbidden, str(body))

    def test_carry_forward_uses_latest_eligible_entry_and_own_entry_wins(self):
        self.assertEqual(self.body(R2)["carried_from_round_id"], R1)
        doc = self.teams[self.bob.user.key]
        entry = copy.deepcopy(doc["rounds"][str(R1)])
        entry.update(squad=swap(squad(), 11, 15), version=2,
                     committed_at=(lock(1) - timedelta(days=1)).astimezone(UTC).replace(tzinfo=None),
                     deadline=lock(1).astimezone(UTC).replace(tzinfo=None))
        doc["rounds"][str(R2)] = entry
        self.assertEqual(self.body(R1)["squad"], squad())
        own = self.body(R2)
        self.assertIsNone(own["carried_from_round_id"])
        self.assertEqual(own["squad"], entry["squad"])

    def test_no_participation_is_invented_before_first_eligible_entry(self):
        self.db["fantasy_teams"].docs.remove(self.teams[self.bob.user.key])
        self.teams[self.bob.user.key] = self.saved_team(self.bob, first_round=R2)
        self.error("squad_not_entered", 404)
        self.assertEqual(self.body(R2)["squad"], squad())

    def test_before_at_and_after_authoritative_lock(self):
        deadline = lock(0).astimezone(UTC)
        self.now = deadline - timedelta(microseconds=1)
        self.error("round_unlocked", 423)
        for offset in (timedelta(), timedelta(microseconds=1)):
            self.now = deadline + offset
            self.assertEqual(datetime.fromisoformat(self.body()["locked_at"]), deadline)
        self.error("round_unlocked", 423, url=self.url(R4))

    def test_squad_and_standings_unlock_before_kickoff_without_any_stored_result(self):
        deadline = lock(0).astimezone(UTC)
        self.db.reject_writes = True
        for offset, state in (
            (timedelta(seconds=-1), "upcoming"),
            (timedelta(), "in_progress"),
            (timedelta(seconds=1), "in_progress"),
            (timedelta(minutes=29, seconds=59), "in_progress"),
            (timedelta(minutes=31), "in_progress"),
            (timedelta(days=1), "awaiting_score"),
        ):
            with self.subTest(offset=offset):
                self.now = deadline + offset
                standings = self.alice.get(f"/api/leagues/{self.league['id']}/rounds/{R1}/standings")
                if offset < timedelta():
                    self.assertEqual(standings.status_code, 423)
                    self.error("round_unlocked", 423)
                    continue
                self.assertEqual(standings.status_code, 200, standings.text)
                member_id = str(self.member(self.bob, self.league["id"])["_id"])
                row = next(e for e in standings.json()["entries"] if e["member_id"] == member_id)
                self.assertEqual(next(r for r in row["rounds"] if r["round_id"] == R1)["state"], state)
                self.assertIsNone(row["points"])
                body = self.body()
                self.assertEqual(datetime.fromisoformat(body["locked_at"]), deadline)
                self.assertEqual(body["squad"], squad())
                self.assertEqual(body["result"], {"state": "not_scored", "total_points": None, "players": []})
        self.assertEqual(self.db["matchday_results"].docs, [])

    def test_entry_committed_exactly_at_or_after_its_deadline_is_not_eligible(self):
        entry = self.teams[self.bob.user.key]["rounds"][str(R1)]
        for offset in (timedelta(), timedelta(seconds=1)):
            entry["committed_at"] = entry["deadline"] + offset
            self.error("squad_unavailable", 503)

    def test_guest_nonmember_and_cross_league_member_cannot_read(self):
        outsider = self.sign_in("outsider")
        self.error("league_not_found", 404, client=outsider)
        self.assertEqual(self.guest.get(self.url()).status_code, 401)
        other = self.created(self.carol, name="Another league")
        cross = self.url().replace(self.league["id"], other["id"])
        self.error("league_not_found", 404, url=cross)
        self.join(self.alice, other["invite_code"])
        self.error("member_not_found", 404, url=cross)

    def test_removed_requester_removed_target_and_voluntary_leaver_are_denied(self):
        bob_id = str(self.member(self.bob, self.league["id"])["_id"])
        self.alice.delete(f"/api/leagues/{self.league['id']}/members/{bob_id}", headers=SAME_ORIGIN)
        self.error("member_not_found", 404)
        self.error("league_not_found", 404, client=self.bob)
        self.leave(self.carol, self.league["id"])
        self.error("member_not_found", 404, url=self.url(target=self.carol))

    def test_season_round_and_member_ids_are_validated(self):
        self.error("round_not_found", 404, url=self.url(season_id=SEASON_ID + 1))
        self.error("round_not_found", 404, url=self.url(round_id=999999))
        self.error("league_not_found", 404, url=self.url().replace(self.league["id"], "not-an-id"))
        member_id = str(self.member(self.bob, self.league["id"])["_id"])
        self.error("member_not_found", 404, url=self.url().replace(member_id, str(ObjectId())))
        self.assertEqual(self.alice.get(self.url().split("?")[0]).status_code, 422)

    def test_current_season_switch_cannot_substitute_cross_season_team_or_result(self):
        original = self.teams[self.bob.user.key]
        other = self.saved_team(self.bob, season_id=SEASON_ID + 1)
        other["rounds"][str(R1)]["squad"] = swap(squad(), 11, 15)
        self.db["seasons"].docs[0]["is_current"] = False
        self.db["seasons"].docs.append({**self.db["seasons"].docs[0], "id": SEASON_ID + 1, "is_current": True})
        result = self.result()
        self.db["matchday_results"].docs[:] = [{**result, "season_id": SEASON_ID + 1, "total": 9999}]
        body = self.body()
        self.assertEqual(body["squad"], original["rounds"][str(R1)]["squad"])
        self.assertIsNone(body["result"]["total_points"])
        self.db["fantasy_teams"].docs.remove(original)
        self.error("squad_not_entered", 404)

    def test_missing_legacy_and_invalid_entry_evidence_fail_closed(self):
        doc = self.teams[self.bob.user.key]
        original = copy.deepcopy(doc["rounds"])
        mutations = ({}, {"bad": original[str(R1)]},
                     {str(R1): {**original[str(R1)], "deadline": None}},
                     {str(R1): {**original[str(R1)], "version": True}},
                     {str(R1): {**original[str(R1)], "committed_at": "yesterday"}},
                     {str(R1): {**original[str(R1)], "source": "unknown"}})
        for entries in mutations:
            with self.subTest(entries=entries):
                doc["rounds"] = entries
                self.error("squad_unavailable", 503)

    def test_malformed_historical_squad_is_not_repaired_from_current_team(self):
        entry = self.teams[self.bob.user.key]["rounds"][str(R1)]
        for invalid in (squad(captain_id=999), squad(vice_captain_id=squad()["captain_id"]),
                        swap(squad(), 11, 12), squad(bench={"GK": None, "DEF": None, "MID": None, "FWD": None})):
            entry["squad"] = invalid
            self.error("squad_unavailable", 503)

    def test_missing_and_retired_player_metadata_do_not_remove_historical_players(self):
        self.db["players"].docs[:] = [p for p in self.db["players"].docs if p["id"] != 1]
        next(p for p in self.db["players"].docs if p["id"] == 11)["in_pool"] = False
        body = self.body()
        by_id = {p["id"]: p for p in body["players"]}
        self.assertFalse(by_id[1]["metadata_available"])
        self.assertIsNone(by_id[1]["name"])
        self.assertTrue(by_id[11]["metadata_available"])
        self.assertEqual(len(by_id), 15)
        self.assertEqual(body["squad"], squad())

    def test_missing_zero_negative_incomplete_and_corrected_points_are_not_reconstructed(self):
        self.db["official_round_points"].docs.append({"season_id": SEASON_ID, "round_id": R1,
                                                      "player_id": 1, "points": 9999})
        self.assertEqual(self.body()["result"], {"state": "not_scored", "total_points": None, "players": []})
        result = self.result(total=0)
        scored = self.body()["result"]
        self.assertEqual(scored["total_points"], 0)
        self.assertEqual([p["official_points"] for p in scored["players"]], [0, -3, None])
        self.assertEqual(scored["players"][1]["contribution"], -6)
        self.assertNotIn("hidden@example.com", str(scored))
        result.update(total=-7, status="provisional")
        self.assertEqual(self.body()["result"]["total_points"], -7)
        result.update(status="incomplete", total=500)
        incomplete = self.body()["result"]
        self.assertEqual((incomplete["state"], incomplete["total_points"]), ("incomplete", None))
        self.assertEqual(incomplete["players"][0]["official_points"], 0)
        self.assertNotIn("provisional", str(incomplete))
        self.assertNotIn("final", str(incomplete))

    def test_mismatched_results_and_unknown_player_lines_cannot_expose_other_squads(self):
        result = self.result()
        result["entry"]["squad_hash"] = "wrong"
        self.assertEqual(self.body()["result"], {"state": "unavailable", "total_points": None, "players": []})
        result["entry"]["squad_hash"] = canonical_sha256(squad())
        result["players"].append({"player_id": 999999, "official_points": 99})
        body = self.body()
        self.assertEqual(body["result"]["state"], "unavailable")
        self.assertNotIn("999999", str(body))

    def test_missing_or_inconsistent_fixture_and_feed_deadlines_fail_closed(self):
        fixture = self.db["fixtures"].docs[0]
        kickoff = fixture["kickoff"]
        fixture["kickoff"] = None
        self.error("squad_unavailable", 503)
        fixture["kickoff"] = kickoff
        self.db["seasons"].docs[0]["transfer_window_end"] = kickoff + timedelta(days=1)
        self.error("squad_unavailable", 503)

    def test_observed_lock_moved_into_future_is_not_disclosed(self):
        self.now = lock(0).astimezone(UTC) + timedelta(hours=1)
        self.db["observed_round_locks"].docs.append({"season_id": SEASON_ID, "round_id": R1,
                                                     "locks_at": lock(0).astimezone(UTC).replace(tzinfo=None)})
        for fixture in self.db["fixtures"].docs:
            if fixture["round_id"] == R1:
                fixture["kickoff"] += timedelta(days=3)
                fixture["ended_at"] += timedelta(days=3)
        self.error("squad_unavailable", 503)

    def test_earlier_fixture_deadline_does_not_expose_a_still_mutable_entry(self):
        self.now = lock(0).astimezone(UTC) - timedelta(hours=1)
        for fixture in self.db["fixtures"].docs:
            if fixture["round_id"] == R1:
                fixture["kickoff"] -= timedelta(days=1)
                fixture["ended_at"] -= timedelta(days=1)
        self.error("squad_unavailable", 503)

    def test_deadline_moved_during_read_rejects_stale_disclosure(self):
        def move():
            for fixture in self.db["fixtures"].docs:
                if fixture["round_id"] == R1:
                    fixture["kickoff"] += timedelta(days=40)
                    fixture["ended_at"] += timedelta(days=40)
        self.db.before["matchday_results.find"] = move
        self.error("round_unlocked", 423)

    def test_membership_revocation_during_read_rejects_requester_and_target(self):
        for client, code in ((self.alice, "league_not_found"), (self.bob, "member_not_found")):
            member = self.member(client, self.league["id"])
            def revoke():
                member["state"] = "removed"
                self.db["private_leagues"].docs[0]["revision"] += 1
            self.db.before["matchday_results.find"] = revoke
            self.error(code, 404)
            member["state"] = "active"

    def test_roster_change_and_invalid_observed_evidence_fail_closed(self):
        def change():
            self.db["private_leagues"].docs[0]["revision"] += 1
        self.db.before["matchday_results.find"] = change
        self.error("membership_conflict", 409)
        self.db["observed_round_locks"].docs.append({"season_id": SEASON_ID, "round_id": R1, "locks_at": None})
        self.error("squad_unavailable", 503)

    def test_get_success_and_failures_are_strictly_read_only(self):
        self.result()
        before = {name: docs for name, docs in self.db.snapshot().items() if docs}
        indexes = {name: copy.deepcopy(c.indexes) for name, c in self.db._collections.items()}
        attempts = self.db.transaction_attempts
        self.db.reject_writes = True
        self.body()
        self.body(R2)
        self.error("round_unlocked", 423, url=self.url(R4))
        self.assertEqual(before, {name: docs for name, docs in self.db.snapshot().items() if docs})
        self.assertEqual(indexes, {name: c.indexes for name, c in self.db._collections.items() if name in indexes})
        self.assertEqual(attempts, self.db.transaction_attempts)

    def test_database_failure_is_explicit_not_a_success_shaped_empty_squad(self):
        self.db.fail_on["matchday_results.find"] = ConnectionFailure("isolated read failure")
        self.error("league_unavailable", 503)
