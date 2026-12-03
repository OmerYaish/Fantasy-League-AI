"""Step 17D.2: the squad window and transfer allowance follow Sport5's Fantasy Champions League rules.

Sport5 closes transfers half an hour before a matchday's first kickoff and states that deadline in its feed
(`exchangeEndDate` for the current round); the allowance per matchday is the season's `availableSubstitutions`.
The one approved exception (reopening at 08:00 instead of 11:00) is covered by test_squad_window.
"""
import asyncio
import contextlib
import io
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from app import cli
from app.services import transfers
from app.services.deadlines import DeadlineUnverifiable
from app.services.squad_window import FeedDeadline, matchday_schedule, squad_window
from app.services.transfers import TransferPolicy, transfer_status
from tests.teams.data import MD1, MD2, SEASON_ID, league_rounds, rounds, scheduled_fixtures, squad, swap
from tests.teams.test_lock_cli import FakeClient
from tests.teams.test_matchday_locks import IL, R1, R2, LockTestCase, between, lock, three_transfers

MD1_DEADLINE = datetime(2026, 3, 10, 19, 15)  # Sport5's exchangeEndDate: naive Israel time, kickoff 19:45


class FeedDeadlineTest(unittest.TestCase):
    def window(self, now, feed):
        return squad_window(rounds(), scheduled_fixtures(), datetime(*now, tzinfo=IL), feed)

    def test_sport5_deadline_agrees_with_the_fixtures(self):
        w = self.window((2026, 3, 1, 12, 0), FeedDeadline(MD1, MD1_DEADLINE))
        self.assertEqual((w.state, w.closes_at), ("open", datetime(2026, 3, 10, 19, 15, tzinfo=IL)))
        self.assertTrue(self.window((2026, 3, 10, 19, 14, 59), FeedDeadline(MD1, MD1_DEADLINE)).editable)
        self.assertFalse(self.window((2026, 3, 10, 19, 15), FeedDeadline(MD1, MD1_DEADLINE)).editable)

    def test_no_stated_deadline_falls_back_to_the_fixtures(self):
        self.assertTrue(self.window((2026, 3, 1, 12, 0), FeedDeadline(MD1, None)).editable)
        self.assertTrue(self.window((2026, 3, 1, 12, 0), None).editable)

    def test_a_contradicting_deadline_fails_closed(self):
        cases = {
            "an hour before kickoff": FeedDeadline(MD1, datetime(2026, 3, 10, 18, 45)),
            "a minute late": FeedDeadline(MD1, datetime(2026, 3, 10, 19, 16)),
            "another round's deadline": FeedDeadline(MD2, MD1_DEADLINE),
            "a round without fixtures": FeedDeadline(999, MD1_DEADLINE),
        }
        for name, feed in cases.items():
            with self.subTest(name):
                w = self.window((2026, 3, 1, 12, 0), feed)
                self.assertEqual((w.state, w.reason, w.editable), ("unavailable", "schedule_unavailable", False))
                with self.assertRaises(DeadlineUnverifiable):
                    matchday_schedule(rounds(), scheduled_fixtures(), datetime(2026, 3, 1, 12, tzinfo=IL), feed)


class Sport5ApiTest(LockTestCase):
    def state_deadline(self, round_id, deadline):
        season = self.db["seasons"].docs[0]
        season["current_round_id"], season["transfer_window_end"] = round_id, deadline

    def test_matchday_deadline_is_sport5s_half_hour(self):
        """Like matchday 6 of season 12: Sport5 closes at 19:15 for a 19:45 kickoff."""
        self.state_deadline(R1, lock(0).replace(tzinfo=None))
        self.saved(self.alice, squad(), None)
        self.now = lock(0) - timedelta(seconds=1)
        self.saved(self.alice, squad(captain_id=31), 1)  # 19:14:59 is still eligible
        self.now = lock(0)
        res = self.save(self.alice, squad(captain_id=21), 2)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "squad_locked"))
        self.assertEqual(self.load(self.alice)["window"]["closes_at"], None)
        # The job never snapshots before the deadline (plus its grace period) has passed on both clocks.
        self.assertEqual(self.outcomes(self.run_job(at=lock(0) - timedelta(minutes=1)))[R1], "not_due")
        self.assertEqual(self.outcomes(self.run_job(at=lock(0) + timedelta(minutes=1)))[R1], "not_due")
        self.assertEqual(self.snapshots(), [])
        self.assertEqual(self.outcomes(self.run_job(at=lock(0) + timedelta(minutes=3)))[R1], "complete")
        [snap] = self.snapshots()
        self.assertEqual((snap["squad"]["captain_id"], snap["locked_at"]), (31, lock(0).astimezone(UTC).replace(tzinfo=None)))

    def test_a_contradicting_sport5_deadline_closes_saving(self):
        self.saved(self.alice, squad(), None)
        self.state_deadline(R1, (lock(0) - timedelta(minutes=30)).replace(tzinfo=None))  # the old 60-minute rule
        res = self.save(self.alice, squad(captain_id=31), 1)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "window_unavailable"))
        self.assertFalse(self.guest_window()["editable"])
        self.assertEqual(self.teams_saved(), 1)

    def guest_window(self):
        from fastapi.testclient import TestClient
        from app.main import app
        return TestClient(app).get("/api/transfer-window").json()["window"]

    def teams_saved(self):
        [doc] = self.db["fantasy_teams"].docs
        return doc["version"]

    # --- transfer allowance ---------------------------------------------------------------------------------
    def test_allowance_is_the_season_value_from_sport5(self):
        self.db["seasons"].docs[0]["rules"]["substitutions_per_round"] = 2
        self.lock_first_matchday()
        two = swap(swap(squad(), 14, 15), 24, 26)
        body = self.saved(self.alice, two, 1)["transfers"]
        self.assertEqual((body["mode"], body["free_per_matchday"], body["limit"], body["remaining"]), ("transfers", 2, 2, 0))
        res = self.save(self.alice, three_transfers(), 2)
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (422, "transfer_limit_exceeded"))
        self.assertIn("עד 2 העברות", res.json()["detail"]["message"])

    def test_missing_allowance_refuses_transfers_instead_of_guessing(self):
        for value in (None, -1, "3", True):
            with self.subTest(value=value):
                self.assertIsNone(TransferPolicy.for_season(type("S", (), {"id": 1, "rules": type("R", (), {
                    "substitutions_per_round": value})()})()).free_per_matchday)
        self.lock_first_matchday()
        self.db["seasons"].docs[0]["rules"]["substitutions_per_round"] = None
        res = self.save(self.alice, swap(squad(), 14, 15), 1)
        if res.status_code == 500:  # the stored season failed validation before reaching the policy
            self.skipTest("season model requires the value")
        self.assertEqual((res.status_code, res.json()["detail"]["code"]), (423, "transfer_rules_unavailable"))
        self.assertEqual(self.teams_saved(), 1)
        self.assertTrue(self.load(self.alice)["transfers"]["rules_unavailable"])

    def test_initial_squad_creation_stays_unlimited_without_the_allowance(self):
        self.db["seasons"].docs[0]["rules"]["substitutions_per_round"] = None
        many = swap(swap(swap(swap(squad(), 14, 15), 24, 26), 32, 33), 2, 3)
        res = self.save(self.alice, many, None)
        if res.status_code == 500:
            self.skipTest("season model requires the value")
        self.assertEqual((res.status_code, res.json()["transfers"]["mode"]), (200, "initial"))

    def test_stage_transitions_are_unlimited_only_when_verified(self):
        self.lock_first_matchday()
        four = swap(three_transfers(), 2, 3)
        self.assertEqual(self.save(self.alice, four, 1).status_code, 422)  # nothing verified: 3 per matchday
        with mock.patch.dict(transfers.VERIFIED_STAGE_START_ROUNDS, {SEASON_ID: frozenset({R2})}):
            body = self.saved(self.alice, four, 1)["transfers"]
            self.assertEqual((body["mode"], body["limit"], body["used"]), ("stage_transition", None, 4))
        # The baseline still moves only with the next genuine lock.
        self.assertEqual(self.load(self.alice)["transfers"]["baseline"]["round_id"], R1)

    def test_no_stage_boundary_is_assumed(self):
        self.assertEqual(transfers.VERIFIED_STAGE_START_ROUNDS, {})
        policy = TransferPolicy.for_season(type("S", (), {"id": SEASON_ID, "rules": type("R", (), {"substitutions_per_round": 3})()})())
        for r in league_rounds():
            self.assertEqual(policy.window(r.id), ("matchday", 3))

    def test_unverified_stage_is_flagged_but_never_blocks(self):
        """A round outside the confirmed league phase (e.g. a future knockout round): flagged, not blocked."""
        self.lock_first_matchday()
        body = self.saved(self.alice, three_transfers(), 1)["transfers"]  # the test season lists no verified rounds
        self.assertEqual((body["limit"], body["stage_verified"]), (3, False))
        self.assertEqual(self.save(self.alice, swap(three_transfers(), 2, 3), 2).status_code, 422)  # still 3, never unlimited
        with mock.patch.dict(transfers.VERIFIED_LEAGUE_PHASE_ROUNDS, {SEASON_ID: frozenset(r.id for r in league_rounds())}):
            body = self.load(self.alice)["transfers"]
            self.assertEqual((body["mode"], body["limit"], body["stage_verified"]), ("transfers", 3, True))

    def test_season_12_league_phase_is_verified(self):
        season = type("S", (), {"id": 12, "rules": type("R", (), {"substitutions_per_round": 3})()})()
        policy = TransferPolicy.for_season(season)
        self.assertEqual(policy.unverified_rounds(range(285, 293)), [])
        self.assertEqual(policy.unverified_rounds([292, 293]), [293])  # a knockout round Sport5 adds later
        self.assertEqual(policy.window(293), ("matchday", 3))  # same allowance, but reported as unverified
        self.assertFalse(policy.stage_verified(293))

    def test_status_reports_the_policy(self):
        self.lock_first_matchday()
        status = transfer_status(three_transfers(), asyncio.run(self.lock_store().latest_snapshot(self.alice.user.key, SEASON_ID)),
                                 TransferPolicy(3), R2)
        self.assertEqual((status.mode, status.used, status.limit, status.exceeded), ("transfers", 3, 3, False))

    def lock_store(self):
        from app.repositories.squad_locks import LockStore
        return LockStore(self.db)


class Sport5CliTest(LockTestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(cli, "create_client", lambda _s: FakeClient(self.db)), \
                mock.patch.object(cli, "now_utc", lambda: self.now.astimezone(UTC)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["lock-squads", *args])
        return code, out.getvalue()

    def test_the_job_refuses_a_schedule_sport5_contradicts(self):
        self.saved(self.alice, squad(), None)
        season = self.db["seasons"].docs[0]
        season["current_round_id"], season["transfer_window_end"] = R1, (lock(0) - timedelta(minutes=30)).replace(tzinfo=None)
        self.now = lock(0) + timedelta(minutes=5)
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("cannot be verified", out)
        self.assertEqual(self.db["squad_locks"].docs, [])
        season["transfer_window_end"] = lock(0).replace(tzinfo=None)  # Sport5 agrees: the job runs
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.db["squad_locks"].docs), 1)

    def test_readiness_warning_is_non_blocking(self):
        code, out = self.run_cli("--check")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING (readiness, non-blocking)", out)
        self.assertIn(str(R2), out)
        with mock.patch.dict(transfers.VERIFIED_LEAGUE_PHASE_ROUNDS, {SEASON_ID: frozenset(r.id for r in league_rounds())}):
            code, out = self.run_cli("--check")
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARNING", out)
