"""UEFA portraits on the hosted site: the mapping file ships in the Vercel function bundle and Vercel's settings serve
it exactly as a local run does. Read-only: only the repository's own mapping file is read."""
import json
import re
import unittest
from pathlib import Path

from app.core.config import Settings
from app.services.portraits import SERVED_STATUSES, PortraitStore

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / "backend" / "data" / "uefa" / "player_portraits" / "season_12.json"


def glob_regex(pattern: str) -> re.Pattern:
    """Enough of minimatch for `{a,b}` alternatives of `dir/**` patterns."""
    alternatives = pattern.strip("{}").split(",")
    return re.compile("|".join(re.escape(a).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") for a in alternatives))


class PortraitDeploymentTest(unittest.TestCase):
    def test_the_mapping_file_is_not_excluded_from_the_backend_bundle(self):
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        excluded = glob_regex(config["services"]["backend"]["functions"]["**/*.py"]["excludeFiles"])
        for path in ("data/uefa/player_portraits/season_12.json", "backend/data/uefa/player_portraits/season_12.json"):
            self.assertIsNone(excluded.fullmatch(path), path)  # either base the patterns may be read from
        self.assertIsNotNone(excluded.fullmatch("tests/test_portraits_deploy.py"))  # tests stay out

    def test_vercel_serves_the_same_portraits_as_a_local_run(self):
        local = Settings(_env_file=None)
        hosted = Settings(_env_file=None, vercel="1", vercel_env="production")
        urls = PortraitStore(hosted.uefa_portraits_dir, hosted.portraits_enabled).urls(12)
        self.assertEqual(urls, PortraitStore(local.uefa_portraits_dir, local.portraits_enabled).urls(12))
        doc = json.loads(MAPPING.read_text(encoding="utf-8"))["portraits"]
        expected = {int(pid): p["url"] for pid, p in doc.items() if p.get("image_status") in SERVED_STATUSES}
        self.assertEqual(urls, expected)  # each player keeps exactly its own mapped portrait
        self.assertGreater(len(urls), 900)
        self.assertTrue(all(u.startswith("https://img.uefa.com/") for u in urls.values()))

    def test_portraits_can_still_be_switched_off(self):
        off = Settings(_env_file=None, vercel="1", uefa_portraits_enabled=False)
        self.assertEqual(PortraitStore(off.uefa_portraits_dir, off.portraits_enabled).urls(12), {})


class SharedCacheDefaultTest(unittest.TestCase):
    def test_the_shared_prediction_cache_is_off_unless_enabled(self):
        self.assertFalse(Settings(_env_file=None).recommendations_shared_cache)
        self.assertFalse(Settings(_env_file=None, vercel="1", vercel_env="production").recommendations_shared_cache)


if __name__ == "__main__":
    unittest.main()
