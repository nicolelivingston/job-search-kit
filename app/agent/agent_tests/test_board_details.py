"""Workday links: the kit never reads a Workday board (SOURCES.md), but it still
recognizes a Workday address, so a company on Workday is named and becomes one
to check by hand, and the posting IDs in Workday links still match. Made-up
boards, no network.
    python3 app/agent/agent_tests/test_board_details.py
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import person  # noqa: E402
import ats_tools  # noqa: E402
import lead_resolver  # noqa: E402

TITLE = person.wanted_title()
OTHER = "Facilities Coordinator"
BOARD = {"tenant": "lumenfold", "instance": "wd5", "board": "Lumenfold_External"}


class WorkdayAddresses(unittest.TestCase):
    def test_full_address_from_a_link(self):
        f = ats_tools.workday_params_from_url
        self.assertEqual(f("https://lumenfold.wd5.myworkdayjobs.com/en-US/Lumenfold_External/job/Remote-USA/Made-Up-Role_R9100005"), BOARD)
        self.assertEqual(f("https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External"), BOARD)
        self.assertEqual(f('<a href="https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External">Jobs</a>'), BOARD)
        for bad in ("https://lumenfold.wd5.myworkdayjobs.com/", "https://lumenfold.wd5.myworkdayjobs.com/wday/cxs/x",
                    "https://job-boards.greenhouse.io/lumenfold", "", None):
            self.assertIsNone(f(bad), bad)
        self.assertIsNone(lead_resolver.board_from_url("https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External/job/x_R9100005"))
        self.assertEqual(lead_resolver.board_from_url("https://jobs.lever.co/lumenfold/00000000-0000-4000-8000-000000000003"),
                         ("lever", "lumenfold"))

    def test_careers_page_with_a_workday_link(self):
        page = '<html><a href="https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External">See open roles</a></html>'
        self.assertEqual(ats_tools.detect_ats("https://lumenfold.example.com/careers", html=page)["matches"], {"workday": BOARD})
        # the tenant alone can't be read, so it isn't offered as a board
        bare = '<html><script src="https://lumenfold.wd5.myworkdayjobs.com/"></script><a href="https://jobs.ashbyhq.com/lumenfold">Jobs</a></html>'
        self.assertEqual(ats_tools.detect_ats("https://lumenfold.example.com/careers", html=bare)["matches"], {"ashby": "lumenfold"})

    def test_a_workday_board_is_never_read(self):
        lead_resolver._RUN_CACHE.clear()
        called = []
        on = [{"name": "Lumenfold", "platform": "workday", "slug": BOARD, "workday_ok": True}]   # an old switch counts for nothing
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", on), \
             mock.patch.dict(lead_resolver.FETCHERS, {"workday": lambda s: called.append(s) or [{"title": TITLE}]}):
            self.assertEqual(lead_resolver.fetch_board("workday", BOARD), [])
        lead_resolver._RUN_CACHE.clear()
        self.assertEqual(called, [])
        self.assertNotIn("workday", ats_tools.FETCHERS)
        self.assertFalse(hasattr(ats_tools, "fetch_workday"))

    def test_posting_ids_in_links(self):
        import os
        os.environ.pop("NOTION_TOKEN", None)
        import job_search_agent as jsa
        ids = {"https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External/job/Remote-USA/Made-Up-Role_R9100005": "_r9100005",
               "https://lumenfold.wd5.myworkdayjobs.com/Lumenfold_External/job/Remote/Role_JR9100008-1?source=x": "_jr9100008-1",
               "https://jobs.smartrecruiters.com/Lumenfold/910000000000001-made-up-role": "910000000000001",
               "https://job-boards.greenhouse.io/lumenfold/jobs/9100009": "9100009",
               "https://jobs.ashbyhq.com/lumenfold/00000000-0000-4000-8000-000000000004": "00000000-0000-4000-8000-000000000004",
               "https://lumenfold.example.com/careers": ""}
        for url, want in ids.items():
            self.assertEqual(jsa._job_id_from_url(url), want, url)


if __name__ == "__main__":
    unittest.main(verbosity=2)
