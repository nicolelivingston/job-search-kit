"""Mac alerts can post through an app the user names (app.notifier_app), so
they carry its icon. When the app is missing, or opening it fails or hangs,
the kit's own alert is used, so an alert never stops. No network; nothing is
really opened.
    python3 app/agent/agent_tests/test_notifier_app.py
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

import platform_support  # noqa: E402


class Result:
    def __init__(self, code):
        self.returncode = code


class NotifierApp(unittest.TestCase):
    def test_off_by_default_and_mac_only(self):
        self.assertIsNone(platform_support.notifier_app(platform="darwin", setting=""))
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(platform_support.notifier_app(platform="win32", setting=d))
            self.assertEqual(platform_support.notifier_app(platform="darwin", setting=d), d)

    def test_a_missing_app_is_none(self):
        self.assertIsNone(platform_support.notifier_app(platform="darwin", setting="/nonexistent/Alerts.app"))

    def test_opens_the_app_with_message_then_title(self):
        calls = []
        ok = platform_support.notify_via_app("Job agent", "3 new matches", "/Apps/Alerts.app",
                                             run=lambda args, **kw: calls.append(args) or Result(0))
        self.assertTrue(ok)
        self.assertEqual(calls[0], ["open", "-n", "-g", "/Apps/Alerts.app", "--args", "3 new matches", "Job agent"])

    def test_a_failure_or_hang_falls_back(self):
        self.assertFalse(platform_support.notify_via_app("t", "m", "/Apps/Alerts.app", run=lambda *a, **k: Result(1)))

        def hang(*a, **k):
            raise subprocess.TimeoutExpired("open", 10)
        self.assertFalse(platform_support.notify_via_app("t", "m", "/Apps/Alerts.app", run=hang))

    def test_notify_uses_the_built_in_alert_when_the_app_fails(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(platform_support, "notifier_app", return_value="/Apps/Alerts.app"), \
                mock.patch.object(platform_support, "notify_via_app", return_value=False), \
                mock.patch.object(platform_support, "notify_command", return_value=(["true"], {})) as cmd, \
                mock.patch.object(platform_support.subprocess, "run") as run:
            platform_support.notify("t", "m", data_dir=d)
            cmd.assert_called_once()
            run.assert_called_once()

    def test_notify_skips_the_built_in_alert_when_the_app_posts(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(platform_support, "notifier_app", return_value="/Apps/Alerts.app"), \
                mock.patch.object(platform_support, "notify_via_app", return_value=True), \
                mock.patch.object(platform_support.subprocess, "run") as run:
            platform_support.notify("t", "m", data_dir=d)
            run.assert_not_called()
            self.assertIn('"m"', (Path(d) / "alerts.jsonl").read_text())   # the tracker banner still gets it


if __name__ == "__main__":
    unittest.main()
