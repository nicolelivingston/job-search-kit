"""The not-verified check and the stale closer use one rule.

The closer never judges a row whose link is a job site read by feed or a
LinkedIn link: those only list recent postings, so a posting missing from
them says nothing about the job. The run report's "on a fetched board but not
verified" note counted every host in the day's fetch as a fetched board, so
it named rows the closer is built to leave alone. Both now ask
job_search_agent.closer_judges. Made-up rows and links. No network.
    python3 app/agent/agent_tests/test_stale_scope.py
"""
import sys
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import invariants                # noqa: E402
import job_search_agent as jsa   # noqa: E402
import fit_scoring as fs         # noqa: E402

TODAY = date(2026, 11, 26)
FEED = jsa.FEED_HOSTS[0]


def row(n, company, url, verified):
    return {"id": f"00000000-0000-4000-8000-{n:012d}", "company": company, "role": "Scheduling Lead",
            "status": "Interested", "verdict": "Possible fit", "tier": fs.TIER_NAMES["B"], "label": "",
            "pay_basis": "Base", "posted": "2026-10-21", "verified": verified, "health": None, "applied": None,
            "drafting_started": None, "resume_versions": None, "override": None, "outcome": None, "score": 6.1,
            "url": url, "created": "2026-10-21", "created_at": "2026-10-21T14:00:00.000Z", "edited": "2026-11-26",
            "edited_by": None, "breakdown": f"{fs.RUBRIC_VERSION} score 61/100. Tier B."}


ROWS = [
    row(401, "Ledgerly", "https://www.linkedin.com/jobs/view/9100000401/", "2026-10-24"),
    row(402, "Northwind", f"https://{FEED}/jobs/northwind-scheduling-lead", "2026-11-18"),
    row(403, "Ferncastle", f"https://{jsa.FEED_HOSTS[-1]}/jobs/ferncastle-scheduling-lead", "2026-10-28"),
    row(404, "Harborline", "https://jobs.ashbyhq.com/harborline/00000000-0000-4000-8000-000000000404", "2026-11-03"),
    row(405, "Quillco", "https://apply.workable.com/quillco/j/9100A1B2C3/", "2026-11-05"),
]
# the day's fetch carried other postings from every one of those hosts
FETCHED = ["https://www.linkedin.com/jobs/view/9100000499/", f"https://{FEED}/jobs/acme-made-up-role",
           f"https://{jsa.FEED_HOSTS[-1]}/jobs/acme-other-role",
           "https://jobs.ashbyhq.com/harborline/00000000-0000-4000-8000-000000000499",
           "https://apply.workable.com/quillco/j/9100D4E5F6/"]


class OneRule(unittest.TestCase):
    def setUp(self):
        keys = {jsa.posting_key(u) for u in FETCHED} - {None}
        covered = {jsa._board_scope(u) for u in FETCHED} - {None}
        found = invariants.check_rows(ROWS, [], [], TODAY, keys, covered)
        self.named = [t for _lv, t in found if "not verified" in t]

    def test_board_rows_are_still_named(self):
        self.assertTrue(any("Harborline" in t for t in self.named), self.named)
        self.assertTrue(any("Quillco" in t for t in self.named), self.named)

    def test_feed_and_linkedin_rows_are_left_alone(self):
        for company in ("Ledgerly", "Northwind", "Ferncastle"):
            with self.subTest(company=company):
                self.assertFalse(any(company in t for t in self.named), self.named)

    def test_the_closer_judges_everything_but_feeds_and_linkedin(self):
        links = FETCHED + [r["url"] for r in ROWS] + [
            "https://job-boards.greenhouse.io/ledgerly/jobs/9158204713",
            "https://jobs.lever.co/northwind/00000000-0000-4000-8000-000000000406",
            "https://jobs.smartrecruiters.com/Ferncastle/910000000000001",
            "https://careers.harborline.example/jobs/91"]
        for url in links:
            with self.subTest(url=url):
                scope = jsa._board_scope(url)
                feed = scope[0].endswith(jsa.FEED_HOSTS + ("linkedin.com",))
                self.assertEqual(jsa.closer_judges(scope), not feed)

    def test_no_scope_is_never_judged(self):
        self.assertFalse(jsa.closer_judges(None))


if __name__ == "__main__":
    unittest.main(verbosity=1)
