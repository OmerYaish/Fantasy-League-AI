"""Matchday states in GET /api/me/results (Step 17E.3): pending scoring vs. never entered vs. not yet played.

Uses the four-matchday test season of tests/teams (rounds 801-804; every match is reported final 115 minutes
after kickoff, which only counts once that time has passed). Nothing here runs score-round: results are
written directly, as score-round would store them.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from unittest import mock

from app.repositories.scoring import MatchdayResultsStore
from app.repositories.teams import TeamRecord
from app.services.deadlines import DeadlineUnverifiable
from app.services.matchday_status import matchday_statuses
from tests.teams.data import SEASON_ID, squad
from tests.teams.test_round_entries import R1, R2, R3, R4, EntryTestCase, between, lock


def nonempty(snapshot):
    return {name: docs for name, docs in snapshot.items() if docs}


def run(coro):
    return asyncio.run(coro)


class MatchdayStatusApiTest(EntryTestCase):
    def setUp(self):
        super().setUp()
        self.results = MatchdayResultsStore(self.db)
        run(self.results.ensure_indexes())

    def body(self, client):
        res = client.get("/api/me/results")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def states(self, client):
        return {m["round_id"]: (m["state"], m["entered"]) for m in self.body(client)["matchdays"]}

    def store(self, client, rid, status, total, *, correct=False):
        stored = run(self.results.get(user_id=client.user.key, season_id=SEASON_ID, round_id=rid))
        doc = {"user_id": client.user.key, "team_id": 1, "season_id": SEASON_ID, "round_id": rid, "status": status,
               "total": total, "entry": {"round_id": rid}, "players": [], "computed_at": self.now.astimezone(UTC)}
        self.assertTrue(run(self.results.write(doc, stored, new_revision=correct, now=self.now.astimezone(UTC))))

    def test_a_future_matchday_with_a_saved_squad_is_upcoming_not_overdue(self):
        self.saved(self.alice, squad(), None)
        states = self.states(self.alice)
        self.assertEqual(states, {R1: ("upcoming", True), R2: ("upcoming", True), R3: ("upcoming", True), R4: ("upcoming", True)})
        self.assertEqual(self.body(self.alice)["results"], [])

    def test_a_user_without_a_team_has_entered_nothing(self):
        self.assertEqual({s for s in self.states(self.bob).values()}, {("upcoming", False)})
        self.now = between(1)
        states = self.states(self.bob)
        self.assertEqual((states[R1], states[R2], states[R3]), (("not_entered", False), ("not_entered", False), ("upcoming", False)))

    def test_a_matchday_in_progress_is_not_awaiting_scoring(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        self.assertEqual(self.states(self.alice)[R1], ("in_progress", True))

    def test_a_completed_matchday_without_a_score_awaits_scoring(self):
        self.lock_first_matchday()
        body = self.body(self.alice)
        r1 = next(m for m in body["matchdays"] if m["round_id"] == R1)
        self.assertEqual((r1["state"], r1["entered"], r1["entry_round_id"], r1["round_index"]), ("awaiting_score", True, R1, 1))
        self.assertIsNotNone(r1["completed_at"])
        self.assertEqual(body["results"], [])  # no zero is invented for it

    def test_a_late_joiner_never_took_part_in_earlier_matchdays(self):
        self.now = between(0)
        self.saved(self.alice, squad(), None)  # first save: the entry for matchday 2
        self.now = between(1)
        states = self.states(self.alice)
        self.assertEqual(states[R1], ("not_entered", False))
        self.assertEqual(states[R2], ("awaiting_score", True))
        self.assertEqual(states[R3], ("upcoming", True))  # the saved squad carries forward

    def test_missed_matchdays_carry_the_last_squad_and_await_scoring(self):
        self.lock_first_matchday()
        self.now = between(1)
        body = self.body(self.alice)
        r2 = next(m for m in body["matchdays"] if m["round_id"] == R2)
        self.assertEqual((r2["state"], r2["entry_round_id"]), ("awaiting_score", R1))

    def test_scored_matchdays_keep_their_own_status_and_corrections(self):
        self.lock_first_matchday()
        self.now = between(2)
        self.store(self.alice, R1, "provisional", 30)
        self.store(self.alice, R2, "incomplete", None)
        self.assertEqual(self.states(self.alice), {R1: ("scored", True), R2: ("scored", True), R3: ("awaiting_score", True),
                                                   R4: ("upcoming", True)})
        self.store(self.alice, R1, "final", 31, correct=True)
        results = {r["round_id"]: (r["status"], r["total"], r["revision"]) for r in self.body(self.alice)["results"]}
        self.assertEqual(results[R1], ("final", 31, 2))
        self.assertEqual(results[R2][:2], ("incomplete", None))

    def test_guests_are_refused_and_users_only_see_their_own_states(self):
        self.lock_first_matchday()
        anonymous = self.alice.__class__(self.alice.app)
        self.assertEqual(anonymous.get("/api/me/results").status_code, 401)
        self.assertEqual(self.states(self.alice)[R1], ("awaiting_score", True))
        self.assertEqual(self.states(self.bob)[R1], ("not_entered", False))

    def test_reading_states_writes_nothing(self):
        self.lock_first_matchday()
        self.now = lock(1) + timedelta(minutes=3)  # matchday 2 in progress and never observed by a page load
        self.bob.get("/api/auth/me")  # refreshes both sessions' last-seen time (auth, not this endpoint)
        self.alice.get("/api/auth/me")
        before = nonempty(self.db.snapshot())
        self.assertEqual(self.states(self.alice)[R2], ("in_progress", True))
        self.assertEqual(self.states(self.bob)[R2], ("not_entered", False))
        # No observed-lock marker, index or team document is written (the in-memory fake lists a collection once read).
        self.assertEqual(nonempty(self.db.snapshot()), before)

    def test_an_unverifiable_schedule_claims_nothing_pending(self):
        self.lock_first_matchday()
        self.store(self.alice, R1, "final", 30)
        with mock.patch("app.api.points.matchday_schedule", side_effect=DeadlineUnverifiable("x")):
            body = self.body(self.alice)
        self.assertIsNone(body["matchdays"])
        self.assertEqual([r["total"] for r in body["results"]], [30])


class MatchdayStatusUnitTest(EntryTestCase):
    def test_a_stored_result_wins_even_while_the_matchday_is_in_progress(self):
        self.saved(self.alice, squad(), None)
        self.now = lock(0) + timedelta(minutes=3)
        team = TeamRecord.from_doc(self.team_doc(self.alice))
        rows = matchday_statuses(team, self.matchdays(), [R1], self.now.astimezone(UTC))
        self.assertEqual((rows[0]["state"], rows[0]["completed_at"]), ("scored", None))
        self.assertEqual([r["round_id"] for r in rows], [R1, R2, R3, R4])

    def test_no_team_and_no_schedule(self):
        self.assertEqual(matchday_statuses(None, [], [], datetime(2026, 9, 1, tzinfo=UTC)), [])
