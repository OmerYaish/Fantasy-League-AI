"""The `lock-squads` command as a scheduler runs it: exit codes, output and idempotency (fake MongoDB, fake clock)."""
import asyncio
import contextlib
import io
import unittest
from datetime import UTC, timedelta
from unittest import mock

from app import cli
from app.repositories.teams import TeamStore
from tests.db.fake_mongo import FakeDatabase
from tests.teams.data import SEASON_ID, fixture, league_fixtures, league_players, league_rounds, seed, squad
from tests.teams.test_matchday_locks import BEFORE, R1, lock


class FakeClient:
    def __init__(self, db):
        self.db = db

    def __getitem__(self, name):
        return self.db

    async def close(self):
        pass


class LockCliTest(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        seed(self.db, fixtures=league_fixtures(), players=league_players(), season_rounds=league_rounds())
        self.now = BEFORE
        self.db.clock = lambda: self.now.astimezone(UTC).replace(tzinfo=None)
        patches = [mock.patch.object(cli, "create_client", lambda _settings: FakeClient(self.db)),
                   mock.patch.object(cli, "now_utc", lambda: self.now.astimezone(UTC))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        store = TeamStore(self.db)
        asyncio.run(store.create("user-key-1", SEASON_ID, squad(), None, BEFORE.astimezone(UTC), deadline=lock(0)))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["lock-squads", *args])
        return code, out.getvalue() + err.getvalue()

    def test_scheduled_runs_before_during_and_after_a_lock(self):
        self.assertEqual(self.run_cli("--check")[0], 0)
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("not_due", out)
        self.assertEqual(self.db["squad_locks"].docs, [])

        self.now = lock(0) + timedelta(minutes=5)  # the job did not run at the lock: monitoring notices
        code, out = self.run_cli("--check")
        self.assertEqual(code, 1)
        self.assertIn("OVERDUE", out)
        code, out = self.run_cli("--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.db["squad_locks"].docs, [])

        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("complete", out)
        self.assertEqual(len(self.db["squad_locks"].docs), 1)
        self.assertEqual(self.run_cli("--check")[0], 0)
        code, out = self.run_cli()  # every later scheduled run is a no-op
        self.assertEqual((code, len(self.db["squad_locks"].docs)), (0, 1))
        self.assertIn("already_complete", out)
        self.assertNotIn("user-key-1", out)

    def test_failures_exit_nonzero_without_details(self):
        from pymongo.errors import ConnectionFailure
        self.now = lock(0) + timedelta(minutes=5)
        self.db.fail_on["squad_locks.insert_one"] = ConnectionFailure("unreachable: db-host.example.invalid")
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("safe to re-run", out)
        self.assertNotIn("example.invalid", out)
        self.assertEqual(self.run_cli("--check")[0], 1)  # still pending: monitoring keeps alerting
        self.db.fail_on.clear()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.run_cli("--check")[0], 0)

    def test_connection_setup_failure_is_reported_without_details(self):
        from pymongo.errors import ConfigurationError

        def offline(_settings):
            raise ConfigurationError("The DNS query name does not exist: _mongodb._tcp.cluster0.secret-host.example")

        with mock.patch.object(cli, "create_client", offline):
            code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("ConfigurationError", out)
        self.assertNotIn("secret-host", out)

    def test_unverifiable_schedule_refuses_to_lock(self):
        broken = league_fixtures()[:-1] + [fixture(8031, league_rounds()[3].id, None)]
        seed(self.db, fixtures=broken, players=league_players(), season_rounds=league_rounds())
        self.now = lock(0) + timedelta(minutes=5)
        for args in ((), ("--check",)):
            code, out = self.run_cli(*args)
            self.assertEqual(code, 1)
            self.assertIn("cannot be verified", out)
        self.assertEqual(self.db["squad_locks"].docs, [])

    def test_unknown_round(self):
        code, out = self.run_cli("--round-id", "999")
        self.assertEqual(code, 1)
        self.assertEqual(self.db["matchday_locks"].docs, [])
        self.assertEqual(self.run_cli("--round-id", str(R1))[0], 0)


if __name__ == "__main__":
    unittest.main()
