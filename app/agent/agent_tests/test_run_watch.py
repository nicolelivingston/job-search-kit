"""Missed-run alert (run_watch.py) and the whole-day digest.

The case: the computer was off or asleep for a whole day, the agent never ran,
and nothing said so. The invariants check runs after the full run, so it
can't catch a run that never starts. And the digest covered one run, so a day
whose quick runs wrote rows could still say "0 new matches".

No network; the state and digest files live in a temp folder.
    python3 app/agent/agent_tests/test_run_watch.py
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import person                    # noqa: E402
import run_watch                 # noqa: E402
import job_search_agent as jsa   # noqa: E402
import fit_scoring as fs         # noqa: E402

SLOTS = [(8, 0), (11, 0), (14, 0), (17, 0), (20, 0)]   # the kit's default schedule
D = datetime


class MissedRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "watch.json"

    def test_the_default_schedule_is_read(self):
        self.assertEqual(run_watch.slot_times()[:1], [(8, 0)])
        self.assertEqual(run_watch.missed_runs_alert(SLOTS), 5)     # one day's worth by default

    def test_an_afternoon_asleep_stays_quiet(self):
        runs = [D(2026, 11, 16, 8, 2)]
        self.assertIsNone(run_watch.check(runs, D(2026, 11, 16, 20, 30), self.state, send=None, slots=SLOTS))

    def test_a_whole_day_missed_alerts_once(self):
        runs = [D(2026, 11, 15, 20, 1)]
        sent = []
        now = D(2026, 11, 17, 8, 3)
        text = run_watch.check(runs, now, self.state, send=lambda s, b: sent.append(s) or True, slots=SLOTS)
        self.assertIsNotNone(text)
        self.assertIn("missed 5 scheduled runs", text)
        self.assertEqual(len(sent), 1)
        # the next run in the same gap says it again in the digest, but doesn't send again
        again = run_watch.check(runs, D(2026, 11, 17, 8, 4), self.state, send=lambda s, b: sent.append(s) or True,
                                slots=SLOTS)
        self.assertIsNotNone(again)
        self.assertEqual(len(sent), 1)

    def test_a_late_run_is_not_a_miss(self):
        self.assertIsNone(run_watch.latest_gap([D(2026, 11, 16, 8, 0)], D(2026, 11, 16, 11, 5), SLOTS))

    def test_no_schedule_means_no_check(self):
        self.assertIsNone(run_watch.check([D(2026, 11, 1, 8, 0)], D(2026, 11, 17, 8, 0), self.state, slots=[]))


class WholeDayDigest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.p = [mock.patch.object(jsa, "DIGEST_DAY_FILE", self.tmp / "day.json"),
                  mock.patch.object(jsa, "DIGEST_FILE", self.tmp / "digest.md")]
        for p in self.p:
            p.start()
            self.addCleanup(p.stop)

    def match(self, company, n):
        job = person.sample_job(id=f"gh-{company.lower()}-916482730{n}", company=company,
                                url=f"https://job-boards.greenhouse.io/{company.lower()}/jobs/916482730{n}")
        result = {"tier": "A", "score": 80, "verdict": "Strong fit", "evidence": "made-up evidence"}
        return (job, result, "Clear", 150000)

    def test_quick_runs_and_the_full_run_add_up(self):
        day = date(2026, 11, 22)
        jsa.write_digest([self.match("Ledgerly", 1)], 1, 0, history={}, today=day, run_kind="full",
                         now=D(2026, 11, 22, 8, 5), extra_sections=["## A section from the full run"])
        jsa.write_digest([self.match("Quillco", 2)], 1, 0, history={}, today=day, run_kind="quick",
                         now=D(2026, 11, 22, 11, 2), notes=["The job agent missed 5 scheduled runs."])
        jsa.write_digest([], 0, 0, history={}, today=day, run_kind="quick", now=D(2026, 11, 22, 14, 1))
        text = (self.tmp / "digest.md").read_text()
        self.assertIn("3 runs (08:05 full, 11:02 quick, 14:01 quick)", text)
        self.assertIn("2 new match(es), 2 written", text)
        self.assertIn("Ledgerly", text)
        self.assertIn("Quillco", text)
        self.assertIn("missed 5 scheduled runs", text)
        self.assertIn("A section from the full run", text)       # a quick run keeps the full run's sections
        self.assertNotIn("Skip", text)                            # a retired label name

    def test_a_new_day_starts_over(self):
        jsa.write_digest([self.match("Ledgerly", 1)], 1, 0, history={}, today=date(2026, 11, 22),
                         now=D(2026, 11, 22, 8, 5))
        jsa.write_digest([], 0, 0, history={}, today=date(2026, 11, 23), now=D(2026, 11, 23, 8, 5))
        text = (self.tmp / "digest.md").read_text()
        self.assertNotIn("Ledgerly", text)
        self.assertIn("No new Tier A or B matches today", text)

    def test_the_day_file_keeps_finished_lines_only(self):
        jsa.write_digest([self.match("Ledgerly", 1)], 1, 0, history={}, today=date(2026, 11, 22),
                         now=D(2026, 11, 22, 8, 5))
        day = json.loads((self.tmp / "day.json").read_text())
        item = next(iter(day["items"].values()))
        self.assertEqual(set(item), {"line", "sort"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
