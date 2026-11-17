"""Backend dotenv loading must not depend on the launch directory."""
import os
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import config


class EnvironmentLoadingTest(unittest.TestCase):
    def test_backend_env_is_loaded_instead_of_launch_directory_env(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            module = root / "backend" / "app" / "core" / "config.py"
            module.parent.mkdir(parents=True)
            shutil.copyfile(config.__file__, module)
            backend_env = module.parents[2] / ".env"
            backend_env.write_text("MONGODB_URI=mongodb://127.0.0.1:27017/backend\n", encoding="utf-8")
            (root / ".env").write_text("MONGODB_URI=mongodb://127.0.0.1:27017/wrong\n", encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(root)
                with mock.patch.dict(os.environ, {}, clear=True):
                    loaded = runpy.run_path(str(module))
                    settings_type = loaded["Settings"]
                    self.assertEqual(loaded["settings"].mongodb_uri.get_secret_value(),
                                     "mongodb://127.0.0.1:27017/backend")
                    self.assertIsNone(settings_type(_env_file=None).mongodb_uri)
                    with mock.patch.dict(os.environ, {"MONGODB_URI": "mongodb://127.0.0.1:27017/environment"}):
                        self.assertEqual(settings_type().mongodb_uri.get_secret_value(),
                                         "mongodb://127.0.0.1:27017/environment")
            finally:
                os.chdir(previous)
