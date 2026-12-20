"""Undecided rows expire (agent.EXPIRE_DAYS, off by default).

With the setting on, a row still at Interested that the user hasn't marked
Applying or Passed, and whose reason they didn't write, is closed EXPIRE_DAYS
after it was written, with "Expired <date>" at the front of its Label Reason.
Rows the user decided, is drafting, or wrote a reason on are never touched.
Nothing expires in the first EXPIRE_NOTICE_DAYS after the rule is turned on,
and the digest lists Strong fit and Possible fit rows about to go. The
invariants warn on a row past its expiry that is still open, and an expired
row is not a wrongly closed one. Made-up rows only. No network.
    python3 app/agent/agent_tests/test_expiry.py
"""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fit_scoring as fs  # noqa: E402
import job_search_agent as jsa  # noqa: E402
import invariants  # noqa: E402

STAMP = f" Scored 2026-11-26 by agent {fs.RUBRIC_VERSION}."
START = date(2026, 11, 1)   # the day the rule was turned on


def page(pid, company, created, verdict="Possible fit", status="Interested", label=None, score=6.9,
         role="Senior Analyst"):
    def rt(s):
        return {"type": "rich_text", "rich_text": [{"plain_text": s}] if s else []}
    if label is None:
        label = f"{verdict} (missing 1 required). Tier B, 69/100." + STAMP
    return {"id": pid, "created_time": f"{created}T15:04:05.000Z" if created else None, "properties": {
        "Role": {"type": "title", "title": [{"plain_text": role}]},
        "Company": rt(company), "Job Posting": {"type": "url", "url": f"https://example.com/{pid}"},
        "Overall Verdict": {"type": "select", "select": {"name": verdict} if verdict else None},
        "Label Reason": rt(label), "Notes": rt(""), "Score Breakdown": rt(""),
        "Role Fit Score": {"type": "number", "number": score},
        "Status": {"type": "status", "status": {"name": status}}}}


ROWS = [
    page("old-possible", "Ledgerly", "2026-11-10"),
    page("old-poor", "Northwind", "2026-11-12", verdict="Poor fit", score=3.6,
         label="Poor fit (no base pay posted), left open. Tier C, 36/100." + STAMP),
    page("old-strong", "Acme", "2026-11-12", verdict="Strong fit", score=8.1,
         label="Strong fit: meets every stated requirement. Tier A, 81/100." + STAMP),
    page("old-blank", "Quillco", "2026-11-12", verdict=None, label=""),
    page("applying", "Harborline", "2026-11-12", verdict="Applying"),
    page("passed", "Ferncastle", "2026-11-09", verdict="Passed"),
    page("drafting", "Ledgerly", "2026-11-06", status="Drafting Resume"),
    page("own-reason", "Northwind", "2026-11-10", label="Waiting to hear back on another role first."),
    page("young", "Quillco", "2026-11-24"),
    page("no-created", "Acme", None),
]


class Expiry(unittest.TestCase):
    def setUp(self):
        self.patches = {}
        self.saved = jsa.EXPIRE_DAYS
        jsa.EXPIRE_DAYS = 14

    def tearDown(self):
        jsa.EXPIRE_DAYS = self.saved

    def fake_patch(self, page_id, properties=None, icon_url=None):
        self.patches[page_id] = properties
        return True

    def run_on(self, today, rows=ROWS, start=START):
        with mock.patch.object(jsa, "query_open_rows", return_value=rows), \
                mock.patch.object(jsa, "patch_page", self.fake_patch):
            return jsa.expire_undecided_rows(today, start=start)

    def test_off_by_default(self):
        jsa.EXPIRE_DAYS = self.saved
        self.assertEqual(jsa.EXPIRE_DAYS, 0)
        self.assertIsNone(jsa.expiry_date(ROWS[0], START))
        self.assertEqual(self.run_on(date(2027, 1, 1)), 0)
        self.assertEqual(self.patches, {})

    def test_due_dates(self):
        self.assertEqual(jsa.expiry_date(page("a", "Acme", "2026-11-20"), START), date(2026, 12, 4))
        self.assertIsNone(jsa.expiry_date(page("b", "Acme", None), START))

    def test_notice_after_the_rule_is_turned_on(self):
        late_start = date(2026, 12, 1)
        self.assertEqual(jsa.expiry_date(page("a", "Acme", "2026-10-01"), late_start),
                         date(2026, 12, 1 + jsa.EXPIRE_NOTICE_DAYS))
        self.assertEqual(self.run_on(date(2026, 12, 5), start=late_start), 0)

    def test_the_start_day_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "expiry_start.json"
            self.assertEqual(jsa.expiry_start(date(2026, 12, 1), path), date(2026, 12, 1))
            self.assertEqual(jsa.expiry_start(date(2026, 12, 9), path), date(2026, 12, 1))

    def test_undecided_rows_past_their_days_close(self):
        n = self.run_on(date(2026, 11, 28))
        self.assertEqual(n, 4)
        self.assertEqual(set(self.patches), {"old-possible", "old-poor", "old-strong", "old-blank"})
        p = self.patches["old-possible"]
        self.assertEqual(p["Status"], {"status": {"name": "Closed"}})
        lbl = p["Label Reason"]["rich_text"][0]["text"]["content"]
        self.assertTrue(lbl.startswith("Expired 2026-11-28: no decision in 14 days (first seen 2026-11-10)."), lbl)
        self.assertIn("Possible fit (missing 1 required)", lbl)
        self.assertTrue(jsa.EXPIRED_LABEL.search(lbl))
        self.assertTrue(all("Overall Verdict" not in v for v in self.patches.values()))

    def test_the_users_rows_are_left_alone(self):
        self.run_on(date(2026, 12, 31))
        for pid in ("applying", "passed", "drafting", "own-reason", "no-created"):
            self.assertNotIn(pid, self.patches)

    def test_a_long_label_fits(self):
        long_label = "Possible fit (moderate fit). " + "x" * 1900 + STAMP
        self.run_on(date(2026, 12, 5), rows=[page("long", "Acme", "2026-11-10", label=long_label)])
        lbl = self.patches["long"]["Label Reason"]["rich_text"][0]["text"]["content"]
        self.assertLessEqual(len(lbl), 1900)

    def test_a_reopened_row_gets_one_note(self):
        lbl = "Expired 2026-11-20: no decision in 14 days (first seen 2026-11-06). Mark it Applying to bring it back. " \
              "Possible fit (moderate fit)." + STAMP
        self.run_on(date(2026, 12, 5), rows=[page("again", "Acme", "2026-11-06", label=lbl)])
        new = self.patches["again"]["Label Reason"]["rich_text"][0]["text"]["content"]
        self.assertEqual(new.count("Expired "), 1)

    def test_expiring_soon_section(self):
        rows = [page("soon", "Ledgerly", "2026-11-20"), page("soon-poor", "Northwind", "2026-11-20", verdict="Poor fit"),
                page("later", "Acme", "2026-11-30")]
        with mock.patch.object(jsa, "query_open_rows", return_value=rows):
            section = jsa.expiring_section(date(2026, 12, 2), start=START)
        self.assertTrue(section.startswith("## Expiring soon"))
        self.assertIn("Ledgerly", section)
        self.assertNotIn("Northwind", section)   # Poor fit rows aren't a decision owed
        self.assertNotIn("Acme", section)        # not due within EXPIRE_SOON_DAYS


class ExpiryInvariants(unittest.TestCase):
    def setUp(self):
        self.saved = jsa.EXPIRE_DAYS
        jsa.EXPIRE_DAYS = 14

    def tearDown(self):
        jsa.EXPIRE_DAYS = self.saved

    def row(self, **kw):
        r = {"id": "r1", "company": "Ledgerly", "role": "Senior Analyst", "status": "Interested",
             "verdict": "Possible fit", "tier": "B - light refresh", "label": "Possible fit. Scored by agent v4.7.",
             "pay_basis": "Base", "breakdown": f"{fs.RUBRIC_VERSION} score 60/100", "posted": "2026-11-01",
             "verified": None, "health": None, "applied": None, "drafting_started": None,
             "resume_versions": None, "override": "", "outcome": None, "score": 6.0, "url": None,
             "created": "2026-11-01", "created_at": "2026-11-01T10:00:00.000Z", "edited": "", "edited_by": None}
        r.update(kw)
        return r

    def check(self, open_rows=(), closed_today=(), fetched=None, today=date(2026, 12, 1)):
        with mock.patch.object(jsa, "expiry_start", return_value=START):
            return invariants.check_rows(list(open_rows), [], list(closed_today), today, fetched_keys=fetched)

    def test_past_expiry_and_open_warns(self):
        out = self.check([self.row()])
        self.assertTrue(any("expiry and still open" in t for _, t in out), out)

    def test_off_means_no_warning(self):
        jsa.EXPIRE_DAYS = 0
        out = invariants.check_rows([self.row()], [], [], date(2026, 12, 1))
        self.assertFalse(any("expiry" in t for _, t in out), out)

    def test_an_expired_row_is_not_a_wrong_close(self):
        url = "https://job-boards.greenhouse.io/ledgerly/jobs/9147302618"
        closed = self.row(status="Closed", url=url,
                          label="Expired 2026-11-28: no decision in 14 days (first seen 2026-11-10). "
                                "Mark it Applying to bring it back.")
        out = self.check(closed_today=[closed], fetched={jsa.posting_key(url)})
        self.assertFalse(any("still live" in t for _, t in out), out)


if __name__ == "__main__":
    unittest.main()
