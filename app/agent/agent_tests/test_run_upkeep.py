"""The day's upkeep runs even when the computer sleeps, and the digest and
the checks say what changed.

- A full run that lost its lock is not the day's full run, and a quick run
  past the hour after the scheduled full run becomes the full run on a day
  none has finished (full_run_due).
- Two days with no full run that kept its lock and ended within an hour is
  one alert, once per stretch (run_watch.check_full_runs).
- A run asks a Mac to stay awake and gives the request and the lock back
  whatever happens (keep_awake, let_sleep, main).
- An open Poor fit row reads MIN_CAP_TWO or lower at Tier C after every full
  run (cap_poor_fit_rows), and the invariants warn when one doesn't.
- A row already in the tracker that a rescore turns Strong fit is listed in
  the digest.
- A board that was listing postings and answers 404 is warned about the same
  day.
- A We Work Remotely "<Company> Job Board" name is the company, and a LinkedIn
  card whose long title wraps onto a second line keeps its company and place.
Made-up companies, rows, and logs. No network; files live in a temp folder.
    python3 app/agent/agent_tests/test_run_upkeep.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.pop("NOTION_TOKEN", None)

import person                    # noqa: E402,F401  (sets up the test person)
import board_feeds               # noqa: E402
import fit_scoring as fs         # noqa: E402
import invariants as inv         # noqa: E402
import job_search_agent as jsa   # noqa: E402
import linkedin_alerts           # noqa: E402
import run_lock                  # noqa: E402
import run_stats                 # noqa: E402
import run_watch                 # noqa: E402

D = datetime
CAP = fs.MIN_CAP_TWO / 10


def stats_line(ts, run="full", seconds=90, **kw):
    return {"ts": ts.isoformat(timespec="seconds"), "run": run, "seconds": seconds, "dry_run": False, **kw}


class FullRunDue(unittest.TestCase):
    def due(self, records, now, retry_hour=9):
        with mock.patch.object(run_stats, "read_recent", lambda days: records), \
                mock.patch.object(jsa, "full_run_retry_hour", lambda: retry_hour):
            return jsa.full_run_due(now)

    def test_a_run_that_lost_its_lock_is_not_the_full_run(self):
        records = [stats_line(D(2026, 12, 1, 8, 2)), stats_line(D(2026, 12, 2, 13, 40), seconds=19000, lock_lost=True)]
        with mock.patch.object(run_stats, "read_recent", lambda days: records):
            hours = jsa.hours_since_last_full_run(D(2026, 12, 2, 14, 0))
        self.assertGreater(hours, 29)

    def test_no_full_run_today_after_the_retry_hour(self):
        records = [stats_line(D(2026, 12, 1, 20, 30))]            # yesterday evening, under a day old
        self.assertIsNone(self.due(records, D(2026, 12, 2, 8, 30)))  # before the retry hour: wait for the full run
        why = self.due(records, D(2026, 12, 2, 11, 0))
        self.assertIn("No full run has finished today", why)

    def test_a_finished_full_run_today_means_quick(self):
        records = [stats_line(D(2026, 12, 2, 8, 3))]
        self.assertIsNone(self.due(records, D(2026, 12, 2, 11, 0)))

    def test_nothing_on_record_means_full(self):
        self.assertIn("No full run in the last", self.due([], D(2026, 12, 2, 11, 0)))

    def test_the_retry_hour_follows_the_schedule(self):
        import schedule
        with mock.patch.object(schedule, "schedule", lambda: {"full": "07:30", "quick": []}):
            self.assertEqual(jsa.full_run_retry_hour(), 8)
        with mock.patch.object(schedule, "schedule", side_effect=OSError("unreadable")):
            self.assertEqual(jsa.full_run_retry_hour(), 9)

    def test_a_question_that_fails_never_stops_the_run(self):
        ran = []
        with mock.patch.object(jsa, "full_run_due", side_effect=ValueError("bad stats line")), \
                mock.patch.object(run_lock, "acquire", lambda kind, wait=0: (True, None)), \
                mock.patch.object(run_lock, "release", lambda: None), \
                mock.patch.object(jsa, "keep_awake", lambda: None), \
                mock.patch.object(jsa, "_run", lambda quick: ran.append(quick)), \
                mock.patch.object(run_stats, "DRY_RUN", False):
            jsa.main(quick=True)
        self.assertEqual(ran, [True])


class FullRunWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "state.json"

    def test_two_days_of_slow_runs_alert_once(self):
        records = [stats_line(D(2026, 12, 1, 8, 2)),
                   stats_line(D(2026, 12, 2, 14, 50), seconds=24000),
                   stats_line(D(2026, 12, 3, 12, 10), seconds=15000, lock_lost=True),
                   stats_line(D(2026, 12, 3, 17, 0), run="quick", seconds=40)]
        sent = []
        now = D(2026, 12, 3, 18, 0)
        line = run_watch.check_full_runs(records, now, state_file=self.state,
                                         send=lambda s, b: sent.append((s, b)) or True)
        self.assertIn("has not finished cleanly in 2 days", line)
        self.assertEqual(len(sent), 1)
        self.assertIn("lost its lock", sent[0][1])
        run_watch.check_full_runs(records, now + timedelta(hours=3), state_file=self.state,
                                  send=lambda s, b: sent.append((s, b)) or True)
        self.assertEqual(len(sent), 1)                       # once per stretch
        self.assertIn("full_run_alerted", json.loads(self.state.read_text()))

    def test_a_clean_run_clears_it(self):
        records = [stats_line(D(2026, 12, 1, 8, 2)), stats_line(D(2026, 12, 3, 9, 1))]
        self.assertIsNone(run_watch.check_full_runs(records, D(2026, 12, 3, 18, 0), state_file=self.state))

    def test_a_computer_that_was_off_is_left_to_the_missed_run_alert(self):
        records = [stats_line(D(2026, 12, 1, 8, 2))]
        self.assertIsNone(run_watch.full_run_gap(records, D(2026, 12, 4, 9, 0)))

    def test_the_two_alerts_keep_each_others_notes(self):
        self.state.write_text(json.dumps({"alerted_gap": "2026-11-30T08:00"}))
        records = [stats_line(D(2026, 12, 1, 8, 2)), stats_line(D(2026, 12, 2, 14, 50), seconds=24000),
                   stats_line(D(2026, 12, 3, 12, 0), seconds=20000)]
        run_watch.check_full_runs(records, D(2026, 12, 3, 18, 0), state_file=self.state, send=lambda s, b: True)
        state = json.loads(self.state.read_text())
        self.assertEqual(state.get("alerted_gap"), "2026-11-30T08:00")
        self.assertIn("full_run_alerted", state)


class FakeProc:
    def __init__(self, code=None):
        self.code, self.terminated = code, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


class KeepAwake(unittest.TestCase):
    def test_asks_only_on_a_mac_and_only_when_on(self):
        calls = []
        with mock.patch.object(jsa.subprocess, "Popen", lambda args, **kw: calls.append(args) or FakeProc()), \
                mock.patch.object(run_stats, "DRY_RUN", False):
            with mock.patch.object(jsa, "IS_MAC", False), mock.patch.object(jsa, "KEEP_AWAKE_MINUTES", 20):
                self.assertIsNone(jsa.keep_awake())
            with mock.patch.object(jsa, "IS_MAC", True), mock.patch.object(jsa, "KEEP_AWAKE_MINUTES", 0):
                self.assertIsNone(jsa.keep_awake())
            with mock.patch.object(jsa, "IS_MAC", True), mock.patch.object(jsa, "KEEP_AWAKE_MINUTES", 20):
                self.assertIsNotNone(jsa.keep_awake())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:3], [jsa.CAFFEINATE, "-i", "-s"])
        self.assertIn(str(os.getpid()), calls[0])
        self.assertIn("1200", calls[0])

    def test_a_dry_run_never_asks(self):
        with mock.patch.object(jsa, "IS_MAC", True), mock.patch.object(jsa, "KEEP_AWAKE_MINUTES", 20), \
                mock.patch.object(run_stats, "DRY_RUN", True):
            self.assertIsNone(jsa.keep_awake())

    def test_let_sleep_gives_the_request_back(self):
        p = FakeProc()
        jsa.let_sleep(p)
        self.assertTrue(p.terminated)
        jsa.let_sleep(None)
        jsa.let_sleep(FakeProc(code=0))                 # ended by itself: a line in the log, no error

    def test_the_lock_is_given_back_whatever_happens(self):
        released, slept = [], []
        with mock.patch.object(run_lock, "acquire", lambda kind, wait=0: (True, None)), \
                mock.patch.object(run_lock, "release", lambda: released.append(1)), \
                mock.patch.object(jsa, "keep_awake", side_effect=OSError("no caffeinate")), \
                mock.patch.object(jsa, "let_sleep", lambda p: slept.append(p)), \
                mock.patch.object(run_stats, "DRY_RUN", False):
            with self.assertRaises(OSError):
                jsa.main(quick=False)
        self.assertEqual(released, [1])
        self.assertEqual(slept, [None])

    def test_the_stats_line_says_it_asked(self):
        seen = {}
        with mock.patch.object(run_lock, "acquire", lambda kind, wait=0: (True, None)), \
                mock.patch.object(run_lock, "release", lambda: None), \
                mock.patch.object(jsa, "keep_awake", lambda: FakeProc()), \
                mock.patch.object(jsa, "_run", lambda quick: seen.update(jsa.STATS.run_facts)), \
                mock.patch.object(run_stats, "DRY_RUN", False):
            jsa.main(quick=False)
        self.assertTrue(seen.get("kept_awake"))
        self.assertNotIn("kept_awake", jsa.STATS.run_facts)   # cleared after the run


def page(pid, verdict, score, tier, company="Ferncastle", role="Senior Product Manager"):
    return {"id": pid, "properties": {
        "Company": {"rich_text": [{"plain_text": company, "text": {"content": company}}]},
        "Role": {"title": [{"plain_text": role, "text": {"content": role}}]},
        "Overall Verdict": {"select": {"name": verdict}},
        "Role Fit Score": {"number": score},
        "Research Tier": {"select": {"name": fs.TIER_NAMES[tier]}},
        "Score Breakdown": {"rich_text": [{"plain_text": f"{fs.RUBRIC_VERSION} score 84/100.",
                                           "text": {"content": f"{fs.RUBRIC_VERSION} score 84/100."}}]}}}


class PoorFitRowsReadPoor(unittest.TestCase):
    def test_a_poor_fit_row_is_set_to_the_cap_and_tier_c(self):
        rows = [page("00000000-0000-4000-8000-000000000301", "Poor fit", 8.4, "A"),
                page("00000000-0000-4000-8000-000000000302", "Poor fit", CAP, "C"),
                page("00000000-0000-4000-8000-000000000303", "Poor fit", 3.1, "B")]
        patched = {}
        with mock.patch.object(jsa, "query_open_rows", lambda flt=None: rows), \
                mock.patch.object(jsa, "patch_page", lambda pid, props: patched.update({pid: props}) or True):
            n = jsa.cap_poor_fit_rows(date(2026, 12, 6))
        self.assertEqual(n, 2)
        first = patched["00000000-0000-4000-8000-000000000301"]
        self.assertEqual(first["Role Fit Score"]["number"], round(CAP, 1))
        self.assertEqual(first["Research Tier"]["select"]["name"], fs.TIER_NAMES["C"])
        self.assertNotIn("Overall Verdict", first)                       # the verdict stands
        self.assertIn("the row read 8.4/10 at Tier A", first["Score Breakdown"]["rich_text"][0]["text"]["content"])
        third = patched["00000000-0000-4000-8000-000000000303"]
        self.assertNotIn("Role Fit Score", third)                         # already low; only the tier moves

    def test_the_pass_never_breaks_the_run(self):
        with mock.patch.object(jsa, "query_open_rows", side_effect=RuntimeError("tracker down")):
            self.assertEqual(jsa.cap_poor_fit_rows(date(2026, 12, 6)), 0)
        rows = [{"id": "00000000-0000-4000-8000-000000000304", "properties": None},
                page("00000000-0000-4000-8000-000000000305", "Poor fit", 7.7, "A")]
        with mock.patch.object(jsa, "query_open_rows", lambda flt=None: rows), \
                mock.patch.object(jsa, "patch_page", lambda pid, props: True):
            self.assertEqual(jsa.cap_poor_fit_rows(date(2026, 12, 6)), 1)

    def test_the_invariants_warn_on_one_left_over(self):
        r = {"id": "00000000-0000-4000-8000-000000000306", "company": "Harborline", "role": "Product Manager",
             "status": "Interested", "verdict": "Poor fit", "tier": fs.TIER_NAMES["A"], "label": "",
             "pay_basis": "Base", "breakdown": fs.RUBRIC_VERSION, "posted": "2026-11-20", "verified": "2026-12-05",
             "applied": None, "drafting_started": None, "resume_versions": None, "override": "", "outcome": None,
             "score": 8.4, "url": "https://job-boards.greenhouse.io/harborline/jobs/9161234567",
             "created": "2026-11-20", "edited": "2026-12-05"}
        warns = [t for lv, t in inv.check_rows([r], [], [], date(2026, 12, 6)) if lv == "WARN"]
        self.assertTrue(any(t.startswith("Poor fit but 8.4/10 at Tier A") for t in warns), warns)


class RescoredStrongInTheDigest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for p in (mock.patch.object(jsa, "DIGEST_DAY_FILE", self.tmp / "day.json"),
                  mock.patch.object(jsa, "DIGEST_FILE", self.tmp / "digest.md")):
            p.start()
            self.addCleanup(p.stop)

    def test_listed_first_and_kept_through_the_day(self):
        turned = [{"page_id": "00000000-0000-4000-8000-000000000311", "company": "Northwind",
                   "role": "Senior Product Manager", "was": "Possible fit", "score": 78, "tier": "A",
                   "salary_min": 160000, "age_days": 4, "evidence": "made-up evidence",
                   "url": "https://jobs.ashbyhq.com/northwind/00000000-0000-4000-8000-000000000312"}]
        jsa.write_digest([], 0, 0, history={}, today=date(2026, 12, 6), now=D(2026, 12, 6, 8, 5),
                         rescored_strong=turned)
        jsa.write_digest([], 0, 0, history={}, today=date(2026, 12, 6), run_kind="quick", now=D(2026, 12, 6, 11, 2))
        text = (self.tmp / "digest.md").read_text()
        self.assertIn("## Turned Strong fit in a rescore", text)
        self.assertIn("Strong fit now (was Possible fit)", text)
        self.assertIn("1 row(s) already in the tracker turned Strong fit", text)

    def test_an_older_day_file_still_works(self):
        (self.tmp / "day.json").write_text(json.dumps({"date": "2026-12-06", "runs": [], "items": {}, "ghost": {},
                                                       "extra": [], "notes": []}))
        jsa.write_digest([], 0, 0, history={}, today=date(2026, 12, 6), now=D(2026, 12, 6, 11, 2))
        self.assertIn("No new Tier A or B matches today", (self.tmp / "digest.md").read_text())


class BoardNotFound(unittest.TestCase):
    def test_a_404_on_every_run_today_warns_the_same_day(self):
        day1, day2 = date(2026, 12, 4), date(2026, 12, 5)
        text = (f"\n=== Run started {day1.isoformat()}T08:00:00 ===\n  Quillco: 6 postings\n  Harborline: 12 postings\n"
                f"\n=== Run started {day2.isoformat()}T08:00:00 ===\n"
                "  [warn] Quillco failed: 404 Client Error: Not Found for url\n"
                "  [warn] Harborline failed: HTTPError 503\n"
                f"\n=== Quick run started {day2.isoformat()}T11:00:00 ===\n"
                "  [warn] Quillco failed: 404 Client Error: Not Found for url\n"
                "  [warn] Harborline failed: HTTPError 503\n")
        f = inv.board_health(text, day2, [{"name": "Quillco"}, {"name": "Harborline"}])
        warned = [m for lv, m in f if lv == "WARN"]
        self.assertTrue(any(m.endswith(": Quillco") and "not found" in m for m in warned), f)
        self.assertFalse(any("Harborline" in m for _lv, m in f))      # a server error waits for the FAIL


class FeedNames(unittest.TestCase):
    def test_job_board_tail_is_dropped(self):
        self.assertEqual(board_feeds.feed_company("Quillco Job Board"), "Quillco")
        self.assertEqual(jsa.company_key("Quillco  Job Board"), jsa.company_key("quillco"))
        self.assertEqual(jsa.company_key("Board Games Co"), "board games co")

    def test_wwr_item_names_the_company(self):
        xml = ("<rss><channel><item><title>Quillco Job Board: Senior Product Manager</title>"
               "<link>https://weworkremotely.com/remote-jobs/quillco-senior-product-manager</link>"
               "<region>Anywhere in the World</region><description>Made-up role.</description>"
               "</item></channel></rss>")
        jobs = board_feeds._parse_rss(xml, "We Work Remotely", "wwr")
        self.assertEqual(jobs[0]["company"], "Quillco")

    def test_a_wrapped_linkedin_title_keeps_its_company(self):
        alert = ("Product Manager, Orchard Scheduling Tools\nRemote - Americas or EMEA\nHarborline\nUnited States\n"
                 "View job: https://www.linkedin.com/jobs/view/9161234570\n"
                 "\n----------------------------------------\n"
                 "Product Manager\nFerncastle\nRemote\n"
                 "View job: https://www.linkedin.com/jobs/view/9161234571\n")
        jobs = linkedin_alerts.parse_alert_text(alert)
        self.assertEqual([(j["company"], j["location"]) for j in jobs],
                         [("Harborline", "United States"), ("Ferncastle", "Remote")])


if __name__ == "__main__":
    unittest.main()
