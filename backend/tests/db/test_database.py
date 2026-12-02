import asyncio
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.core.database import create_client


class CreateClientTest(unittest.TestCase):
    def test_no_uri_means_no_client(self):
        self.assertIsNone(create_client(Settings(_env_file=None, mongodb_uri=None)))

    def test_client_is_lazy_and_uses_configured_timeout(self):
        settings = Settings(_env_file=None, mongodb_uri="mongodb://127.0.0.1:1/", mongodb_timeout_ms=1234)
        client = create_client(settings)  # does not connect yet; port 1 is never contacted
        try:
            self.assertEqual(client.options.server_selection_timeout, 1.234)
        finally:
            asyncio.run(client.close())

    def test_uri_is_not_exposed_in_settings_repr(self):
        settings = Settings(_env_file=None, mongodb_uri="mongodb+srv://user:db-pass-123@example.net/",
                            google_client_secret="google-pass-456", session_secret="session-pass-789" * 3)
        for value in ("db-pass-123", "google-pass-456", "session-pass-789"):
            self.assertNotIn(value, repr(settings))


class LifespanTest(unittest.TestCase):
    def test_app_starts_without_database_configuration(self):
        with mock.patch.object(main, "settings", Settings(_env_file=None, mongodb_uri=None)):
            with TestClient(main.app) as api:
                self.assertIsNone(main.app.state.db)
                self.assertEqual(api.get("/api/health").status_code, 200)
                self.assertEqual(api.get("/api/teams").status_code, 503)

    def test_database_handle_is_set_and_client_closed(self):
        settings = Settings(_env_file=None, mongodb_uri="mongodb://127.0.0.1:1/", mongodb_database="test_db")
        with mock.patch.object(main, "settings", settings):
            with TestClient(main.app):
                self.assertEqual(main.app.state.db.name, "test_db")
                client = main.app.state.db.client
            with self.assertRaises(Exception):  # closed clients refuse new operations
                asyncio.run(client.test_db.teams.find_one({}))


if __name__ == "__main__":
    unittest.main()
