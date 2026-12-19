"""反复读设置不能把 PATH 撑过 Windows 环境变量上限。"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from douyin_guaji import paths


class AdbPathTest(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("PATH", "")

    def tearDown(self):
        os.environ["PATH"] = self._saved

    def test_repeated_calls_keep_a_single_copy(self):
        original = os.path.normpath(os.path.join(os.getcwd(), "system"))
        adb_dir = os.path.normpath(os.path.join(os.getcwd(), "adb"))
        os.environ["PATH"] = original
        for _ in range(50):
            paths._ensure_adb_on_path(adb_dir)
        self.assertEqual(os.environ["PATH"], adb_dir + os.pathsep + original)
        self.assertLess(len(os.environ["PATH"]), paths._ENV_VALUE_LIMIT)

    def test_collapses_copies_already_stacked_on_path(self):
        original = os.path.normpath(os.path.join(os.getcwd(), "system"))
        adb_dir = os.path.normpath(os.path.join(os.getcwd(), "adb"))
        os.environ["PATH"] = os.pathsep.join([adb_dir] * 400 + [original])
        self.assertGreater(len(os.environ["PATH"]), 1000)
        paths._ensure_adb_on_path(adb_dir)
        self.assertEqual(os.environ["PATH"], adb_dir + os.pathsep + original)

    def test_does_not_assign_when_result_would_exceed_the_limit(self):
        original = "x" * (paths._ENV_VALUE_LIMIT - 5)
        adb_dir = os.path.normpath(os.path.join(os.getcwd(), "adb"))
        os.environ["PATH"] = original
        paths._ensure_adb_on_path(adb_dir)
        self.assertEqual(os.environ["PATH"], original)

    def test_ensure_dirs_updates_path_through_the_single_copy_helper(self):
        seen = []

        def record(adb_dir):
            seen.append(Path(adb_dir))

        with mock.patch.object(paths.Path, "mkdir"), \
             mock.patch.object(paths.Path, "exists", return_value=True), \
             mock.patch.object(paths, "_ensure_adb_on_path", side_effect=record):
            paths.ensure_dirs()
            paths.ensure_dirs()
        self.assertEqual(seen, [paths._bundle_root() / "adb", paths._bundle_root() / "adb"])


if __name__ == "__main__":
    unittest.main()
