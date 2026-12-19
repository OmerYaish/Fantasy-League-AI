"""Only Vercel's Production environment may open MongoDB; local runs are unaffected."""
from __future__ import annotations

import unittest

from app.core.config import Settings
from app.core.database import create_client

URI = "mongodb://user:pass@127.0.0.1:1/?directConnection=true"


def settings(**values) -> Settings:
    return Settings(_env_file=None, mongodb_uri=URI, mongodb_timeout_ms=50, **values)


class DatabaseGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_and_production_get_a_client(self):
        for s in (settings(), settings(vercel="1", vercel_env="production")):
            client = create_client(s)
            self.assertIsNotNone(client)
            await client.close()

    def test_preview_and_unknown_vercel_environments_get_none(self):
        for env in ("preview", "development", None, "Production"):
            with self.subTest(env=env), self.assertLogs("app.core.database", "WARNING"):
                self.assertIsNone(create_client(settings(vercel="1", vercel_env=env)))

    def test_no_uri_still_means_no_client(self):
        self.assertIsNone(create_client(Settings(_env_file=None, mongodb_uri=None, vercel="1", vercel_env="production")))


if __name__ == "__main__":
    unittest.main()
