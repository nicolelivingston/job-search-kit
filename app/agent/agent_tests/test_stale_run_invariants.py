"""A run that lost its lock skips the post-run invariants.

A full run can sleep with the computer. A later run finds the lock too old,
takes it, fetches, and writes rows. When the first run wakes it has lost its
lock and stops writing, but its own fetch never had the newer run's rows, so
its check would report them as failures. It now skips the check; the newer
run's own check covers the day. Made-up lock files. No network.
    python3 app/agent/agent_tests/test_stale_run_invariants.py
"""
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import job_search_agent as jsa   # noqa: E402
import run_lock                  # noqa: E402
import run_stats                 # noqa: E402
import invariants                # noqa: E402

ALIVE = lambda pid: True   # noqa: E731
TODAY = date(2026, 11, 27)
JOBS = [{"url": "https://jobs.ashbyhq.com/harborline/00000000-0000-4000-8000-000000000601"}]


class PostRunInvariants(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / "run.lock"
        for p in (mock.patch.object(run_stats, "DRY_RUN", False), mock.patch.object(run_lock, "LOCK_FILE", self.lock)):
            p.start()
            self.addCleanup(p.stop)
        ran = mock.patch.object(invariants, "run_after_agent")
        self.ran = ran.start()
        self.addCleanup(ran.stop)
        jsa._RUN_HOLDS_LOCK, jsa._LOCK_LOST_SAID = True, False
        self.addCleanup(lambda: setattr(jsa, "_RUN_HOLDS_LOCK", False))

    def test_a_run_that_lost_its_lock_skips_them(self):
        run_lock.acquire("quick", lock_file=self.lock, now=datetime.now(), pid=91000777, alive=ALIVE)   # a newer run
        with self.assertLogs(jsa.logger, level="WARNING") as logs:
            self.assertIs(jsa.run_post_invariants(TODAY, JOBS), False)
        self.assertFalse(self.ran.called)
        self.assertTrue(any("invariants skipped" in line for line in logs.output), logs.output)

    def test_a_run_that_holds_its_lock_runs_them_on_its_own_fetch(self):
        run_lock.acquire("full", lock_file=self.lock, now=datetime.now(), alive=ALIVE)
        self.assertIs(jsa.run_post_invariants(TODAY, JOBS), True)
        self.assertEqual(self.ran.call_args, mock.call(TODAY, all_jobs=JOBS))

    def test_an_error_in_the_check_never_breaks_the_run(self):
        run_lock.acquire("full", lock_file=self.lock, now=datetime.now(), alive=ALIVE)
        self.ran.side_effect = RuntimeError("boom")
        with self.assertLogs(jsa.logger, level="WARNING") as logs:
            self.assertIs(jsa.run_post_invariants(TODAY, JOBS), False)
        self.assertTrue(any("invariants check failed to run" in line for line in logs.output), logs.output)

    def test_a_run_outside_a_lock_still_runs_them(self):
        jsa._RUN_HOLDS_LOCK = False        # a one-off call that never took the lock
        self.assertIs(jsa.run_post_invariants(TODAY, JOBS), True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
