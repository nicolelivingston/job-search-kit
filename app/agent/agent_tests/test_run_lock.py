"""One run at a time (run_lock.py).

The case: a full run that slept through most of the morning overlapped the
quick runs after it. Each read the tracker before the others had written, and
each wrote the same new posting: three open rows for one posting.

No network, no real processes: the lock file lives in a temp folder and the
"is that process alive" answer is passed in.
    python3 app/agent/agent_tests/test_run_lock.py
"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import run_lock                  # noqa: E402
import run_stats                 # noqa: E402
import job_search_agent as jsa   # noqa: E402

D = datetime
ALIVE = lambda pid: True     # noqa: E731
GONE = lambda pid: False     # noqa: E731


class Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_second_run_steps_aside(self):
        lock = self.tmp / "a.lock"
        ok, msg = run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 20, 8, 6, 30), pid=101, alive=ALIVE)
        self.assertTrue(ok, msg)
        ok, msg = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 9, 0, 23), pid=202, alive=ALIVE)
        self.assertFalse(ok)
        self.assertIn("full run", msg)
        self.assertIn("08:06", msg)
        self.assertIn("101", msg)
        self.assertEqual(json.loads(lock.read_text())["pid"], 101)
        self.assertTrue(run_lock.mine(lock_file=lock, pid=101))
        self.assertFalse(run_lock.mine(lock_file=lock, pid=202))
        run_lock.release(lock_file=lock, pid=202)
        self.assertTrue(lock.exists())                   # a run that never held it can't release it
        run_lock.release(lock_file=lock, pid=101)
        self.assertFalse(lock.exists())
        ok, msg = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 15, 10, 16), pid=303, alive=ALIVE)
        self.assertTrue(ok, msg)

    def test_a_crashed_run_does_not_block(self):
        lock = self.tmp / "b.lock"
        run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 20, 8, 6, 30), pid=101, alive=ALIVE)
        ok, msg = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 9, 0, 23), pid=202, alive=GONE)
        self.assertTrue(ok, msg)
        self.assertEqual(json.loads(lock.read_text())["pid"], 202)
        self.assertIn("stale", msg)
        lock.write_text("not json {")
        ok, msg = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 10, 0, 0), pid=404, alive=ALIVE)
        self.assertTrue(ok, msg)

    def test_a_run_that_slept_past_its_lock(self):
        lock = self.tmp / "c.lock"
        run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 20, 8, 6, 30), pid=101, alive=ALIVE)
        ok, _ = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 10, 0, 0), pid=202, alive=ALIVE)
        self.assertFalse(ok)                              # under the limit, a live run keeps it
        ok, msg = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 20, 11, 5, 41), pid=202, alive=ALIVE)
        self.assertTrue(ok, msg)                          # three hours old: taken over
        self.assertIn("hours", msg)
        self.assertFalse(run_lock.mine(lock_file=lock, pid=101))
        run_lock.release(lock_file=lock, pid=101)
        self.assertTrue(lock.exists())                    # the old run's exit leaves the new lock alone

    def test_the_full_run_waits_out_a_quick_run(self):
        lock = self.tmp / "d.lock"
        run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 14, 9, 56, 0), pid=202, alive=ALIVE)
        naps = []

        def nap(seconds):
            naps.append(seconds)
            if len(naps) == 3:
                run_lock.release(lock_file=lock, pid=202)
        ok, msg = run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 14, 9, 56, 0), pid=101, alive=ALIVE,
                                   wait=300, sleep=nap)
        self.assertTrue(ok, msg)
        self.assertEqual(len(naps), 3)
        lock = self.tmp / "e.lock"
        run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 14, 9, 56, 0), pid=202, alive=ALIVE)
        naps.clear()
        ok, _ = run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 14, 9, 56, 0), pid=101, alive=ALIVE,
                                 wait=60, sleep=naps.append)
        self.assertFalse(ok)
        self.assertTrue(naps and sum(naps) <= 60)
        lock = self.tmp / "f.lock"
        run_lock.acquire("full", lock_file=lock, now=D(2026, 11, 14, 9, 56, 0), pid=101, alive=ALIVE)
        naps.clear()
        ok, _ = run_lock.acquire("quick", lock_file=lock, now=D(2026, 11, 14, 9, 56, 1), pid=202, alive=ALIVE,
                                 wait=0, sleep=naps.append)
        self.assertFalse(ok)
        self.assertEqual(naps, [])                        # a quick run never waits

    def test_main_skips_cleanly_and_releases(self):
        lock = self.tmp / "g.lock"
        run_lock.acquire("full", lock_file=lock, now=datetime.now(), pid=999999, alive=ALIVE)
        out, touched = io.StringIO(), []
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(run_stats, "DRY_RUN", False))
            stack.enter_context(mock.patch.object(run_lock, "LOCK_FILE", lock))
            stack.enter_context(mock.patch.object(run_lock, "_pid_alive", ALIVE))
            stack.enter_context(mock.patch.object(run_lock, "_is_agent", ALIVE))
            stack.enter_context(mock.patch.object(jsa, "hours_since_last_full_run", return_value=1.0))
            for name in ("network_ok", "check_notion_schema", "fetch_all_sources", "load_seen", "save_seen",
                         "write_digest", "write_tracker_snapshot", "send_fresh_alerts", "_settings_update"):
                stack.enter_context(mock.patch.object(jsa, name, side_effect=lambda *a, _n=name, **k: touched.append(_n)))
            stack.enter_context(redirect_stdout(out))
            stack.enter_context(redirect_stderr(io.StringIO()))
            jsa.main(quick=True)
        text = out.getvalue()
        self.assertEqual(touched, [])
        self.assertIn("skipped", text)
        self.assertIn("another run", text)
        self.assertNotIn("=== Quick run started", text)    # board health counts run headers
        self.assertEqual(json.loads(lock.read_text())["pid"], 999999)

        lock = self.tmp / "h.lock"
        held = []
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(run_stats, "DRY_RUN", False))
            stack.enter_context(mock.patch.object(run_lock, "LOCK_FILE", lock))
            stack.enter_context(mock.patch.object(jsa, "hours_since_last_full_run", return_value=1.0))
            stack.enter_context(mock.patch.object(jsa, "_settings_update", lambda: None))
            stack.enter_context(mock.patch.object(jsa, "network_ok", side_effect=lambda: held.append(lock.exists()) or False))
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(redirect_stderr(io.StringIO()))
            jsa.main(quick=True)
        self.assertEqual(held, [True])
        self.assertFalse(lock.exists())

    def test_a_run_that_lost_its_lock_writes_nothing(self):
        lock = self.tmp / "i.lock"
        run_lock.acquire("quick", lock_file=lock, now=datetime.now(), pid=12345, alive=ALIVE)   # a newer run
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(run_stats, "DRY_RUN", False))
            stack.enter_context(mock.patch.object(run_lock, "LOCK_FILE", lock))
            stack.enter_context(mock.patch.object(jsa, "_RUN_HOLDS_LOCK", True))
            stack.enter_context(mock.patch.object(jsa, "_LOCK_LOST_SAID", False))
            sent = []
            stack.enter_context(mock.patch.object(jsa, "request_with_retry", side_effect=lambda *a, **k: sent.append(a)))
            stack.enter_context(redirect_stderr(io.StringIO()))
            self.assertFalse(jsa.patch_page("00000000-0000-4000-8000-000000000201", {"Status": {}}))
            self.assertFalse(jsa.update_status("00000000-0000-4000-8000-000000000201", "Closed"))
            self.assertIsNone(jsa.create_company_page("Ledgerly", "greenhouse"))
        self.assertEqual(sent, [])

    def test_windows_never_signals_a_process(self):
        # os.kill(pid, 0) ends the process on Windows, so it is never called there
        with mock.patch.object(run_lock, "IS_WINDOWS", True), mock.patch("os.kill") as kill:
            run_lock._pid_alive(4242)
        kill.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
