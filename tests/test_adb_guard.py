"""adb 崩溃或卡住时要能返回，不能把挂机线程一直停住。"""
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import douyin_guaji.adb as adb


def _reset_adb():
    adb._failures = 0
    adb._command_count = 0
    adb._last_restart = 0.0
    adb._server_started = time.monotonic()


def _server_command(args):
    return list(args)[-1:] in (["kill-server"], ["start-server"])


class AdbGuardTest(unittest.TestCase):
    def setUp(self):
        _reset_adb()

    def test_commands_have_a_timeout_and_do_not_wait_on_stdin(self):
        seen = {}

        def fake(args, **kwargs):
            seen["timeout"] = kwargs.get("timeout")
            seen["stdin"] = kwargs.get("stdin")
            return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            adb.run(["adb", "devices"])
            self.assertEqual(seen["timeout"], adb._DEFAULT_TIMEOUT)
            self.assertIs(seen["stdin"], subprocess.DEVNULL)
            adb.run(["adb", "devices"], timeout=8)
            self.assertEqual(seen["timeout"], 8)

    def test_timeout_returns_instead_of_raising(self):
        def fake(args, **kwargs):
            if _server_command(args):
                return subprocess.CompletedProcess(args, 0)
            raise subprocess.TimeoutExpired(args, kwargs.get("timeout") or 30)

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            result = adb.run(["adb", "devices"], capture=True)
            self.assertEqual(result.returncode, 124)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(adb.command_output(["adb", "devices"]), "")
            with self.assertRaises(subprocess.CalledProcessError):
                adb.run(["adb", "devices"], check=True)

    def test_two_timeouts_restart_the_server_once(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(list(args))
            if _server_command(args):
                return subprocess.CompletedProcess(args, 0)
            raise subprocess.TimeoutExpired(args, 30)

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            adb.run(["adb", "devices"], capture=True)
            adb.run(["adb", "devices"], capture=True)
        self.assertEqual(calls.count(["adb", "kill-server"]), 1)
        self.assertEqual(calls.count(["adb", "start-server"]), 1)

    def test_a_finished_command_breaks_the_timeout_streak(self):
        calls = []
        step = {"n": 0}

        def fake(args, **kwargs):
            if _server_command(args):
                calls.append(list(args))
                return subprocess.CompletedProcess(args, 0)
            step["n"] += 1
            if step["n"] == 2:
                return subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"")
            raise subprocess.TimeoutExpired(args, 30)

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            adb.run(["adb", "devices"], capture=True)
            adb.run(["adb", "devices"], capture=True)
            adb.run(["adb", "devices"], capture=True)
        self.assertEqual(calls, [])

    def test_crash_restarts_the_server_and_does_not_do_it_again_immediately(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(list(args))
            if _server_command(args):
                return subprocess.CompletedProcess(args, 0)
            return subprocess.CompletedProcess(args, -1073741819, stdout=b"", stderr=b"")

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake), \
                mock.patch("douyin_guaji.adb.time.sleep"):
            result = adb.run(["adb", "devices"], capture=True)
            self.assertLess(result.returncode, 0)
            calls.clear()
            adb.run(["adb", "devices"], capture=True)
        self.assertNotIn(["adb", "kill-server"], calls)

    def test_device_error_does_not_restart_the_server(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(list(args))
            return subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b"")

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            result = adb.run(["adb", "-s", "x", "shell", "echo"], capture=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(calls, [["adb", "-s", "x", "shell", "echo"]])

    def test_old_server_is_restarted_before_the_next_command(self):
        calls = []
        adb._server_started = time.monotonic() - adb._MAX_SERVER_AGE - 5

        def fake(args, **kwargs):
            calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake):
            adb.run(["adb", "devices"], capture=True)
        self.assertEqual(
            calls,
            [["adb", "kill-server"], ["adb", "start-server"], ["adb", "devices"]],
        )


class ExecOutBackoffTest(unittest.TestCase):
    def setUp(self):
        _reset_adb()
        import douyin_guaji.screen as screenmod

        self.screenmod = screenmod
        screenmod._exec_out_crashes = 0
        screenmod._exec_out_skip_until = 0.0

    def test_crash_stops_using_exec_out(self):
        calls = []

        def fake(args, **kwargs):
            calls.append((list(args), kwargs.get("timeout")))
            if _server_command(args):
                return subprocess.CompletedProcess(args, 0)
            return subprocess.CompletedProcess(args, -1073741819, stdout=b"", stderr=b"")

        screen = self.screenmod.Screen()
        with mock.patch("douyin_guaji.adb.subprocess.run", side_effect=fake), \
                mock.patch("douyin_guaji.adb.time.sleep"):
            self.assertIsNone(screen._capture_exec_out("serial"))
            used = len(calls)
            self.assertIsNone(screen._capture_exec_out("serial"))
        self.assertGreaterEqual(used, 1)
        self.assertEqual(len(calls), used)
        self.assertEqual(calls[0][1], 15)
        self.assertFalse(self.screenmod._exec_out_allowed())
