"""Boards and sites the kit never reads or opens (SOURCES.md).

Workday and Rippling boards are never read: the daily check skips them, even
an older Workday entry that was turned on, the lead lookup never asks them,
and no reader for them is registered. A Workday link, or a careers page that
points at Workday, makes the company one to check by hand, and the link
itself is never opened. LinkedIn, Workday, and Rippling links pasted into Add
a Posting (or pulled in by Claude) are never opened either: the user pastes
the posting text with them. Made-up companies. No network.
    python3 app/agent/agent_tests/test_never_read_boards.py
"""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))
os.environ.pop("NOTION_TOKEN", None)

import ats_tools  # noqa: E402
import lead_resolver  # noqa: E402
import tracker_cli  # noqa: E402
import wizard  # noqa: E402

WD = {"tenant": "ferncastle", "instance": "wd5", "board": "Ferncastle_External"}
WD_LINK = "https://ferncastle.wd5.myworkdayjobs.com/Ferncastle_External/job/Remote-USA/Made-Up-Role_R9100005"
COMPANIES = [
    {"name": "Ferncastle", "platform": "workday", "slug": WD, "workday_ok": True},
    {"name": "Harborline", "platform": "rippling", "slug": "harborline", "rippling_ok": True},
    {"name": "Quillco", "platform": "greenhouse", "slug": "quillco"},
]


def never_fetch(url, *a, **k):
    raise AssertionError(f"the kit opened {url}")


class Boards(unittest.TestCase):
    def test_no_reader_is_registered_for_them(self):
        self.assertEqual(ats_tools.NEVER_READ, frozenset({"workday", "rippling"}))
        for platform in ats_tools.NEVER_READ:
            with self.subTest(platform=platform):
                self.assertNotIn(platform, ats_tools.FETCHERS)
                self.assertFalse(ats_tools.board_read(platform))
        page = (HERE.parent.parent / "wizard_page.html").read_text(encoding="utf-8")
        self.assertIn('const NOT_READ = ["workday", "rippling"];', page)

    def test_the_daily_fetch_skips_them_even_if_a_reader_turns_up(self):
        called = []
        fetchers = {p: (lambda s, p=p: called.append(p) or []) for p in ("workday", "rippling", "greenhouse")}
        err = io.StringIO()
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", COMPANIES), \
                mock.patch.object(ats_tools, "load_found_boards", lambda: {"boards": [], "queue": []}), \
                mock.patch.dict(ats_tools.FETCHERS, fetchers), contextlib.redirect_stderr(err):
            ats_tools.fetch_all_confirmed()
        self.assertEqual(called, ["greenhouse"])
        log = err.getvalue()
        self.assertIn("Ferncastle: skipped (the kit doesn't read Workday boards; check its careers page by hand)", log)
        self.assertIn("Harborline: skipped (the kit doesn't read Rippling boards; check its careers page by hand)", log)
        self.assertNotIn("failed", log)

    def test_the_lead_lookup_never_asks_them(self):
        called = []
        lead_resolver._RUN_CACHE.clear()
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", COMPANIES), \
                mock.patch.dict(lead_resolver.FETCHERS, {"workday": lambda s: called.append(s) or [{"title": "x"}],
                                                         "rippling": lambda s: called.append(s) or [{"title": "y"}]}):
            self.assertEqual(lead_resolver.fetch_board("workday", WD), [])
            self.assertEqual(lead_resolver.fetch_board("rippling", "harborline"), [])
        lead_resolver._RUN_CACHE.clear()
        self.assertEqual(called, [])
        self.assertIsNone(lead_resolver.board_from_url(WD_LINK))

    def test_they_are_never_followed(self):
        found = {"boards": [{"name": "Ferncastle", "platform": "workday", "slug": WD, "status": "on"},
                            {"name": "Quillco", "platform": "lever", "slug": "quillco", "status": "on"}], "queue": []}
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", []), \
                mock.patch.object(ats_tools, "load_found_boards", lambda: found):
            self.assertEqual([c["name"] for c in ats_tools.followed_companies()], ["Quillco"])


class InTheWizard(unittest.TestCase):
    def detect(self, url, html=None):
        page = never_fetch if html is None else (lambda u: html)
        with mock.patch.object(wizard, "safe_fetch", page), \
                mock.patch.object(ats_tools, "probe_slug", lambda platform, slug: None), mock.patch("sys.stderr"):
            return wizard.detect_board({"url": url, "name": "Ferncastle"})

    def test_a_workday_link_is_never_opened_and_is_checked_by_hand(self):
        for link in (WD_LINK, "https://ferncastle.wd5.myworkdayjobs.com/Ferncastle_External"):
            with self.subTest(link=link):
                r = self.detect(link)
                self.assertNotIn("board", r)
                self.assertEqual(r["unread"], "workday")
                self.assertEqual(r["custom"]["careers_url"], link)
                self.assertIn("Workday board, which the kit doesn't read", r["custom"]["note"])
                self.assertIn("by hand", r["custom"]["note"])

    def test_a_careers_page_that_points_at_workday_is_checked_by_hand(self):
        r = self.detect("https://ferncastle.example/careers",
                        '<html><a href="https://ferncastle.wd5.myworkdayjobs.com/Ferncastle_External">Open roles</a></html>')
        self.assertNotIn("board", r)
        self.assertEqual(r["unread"], "workday")
        self.assertIn("Workday board, which the kit doesn't read", r["custom"]["note"])

    def test_adding_that_company_says_why(self):
        answers = {"fields": {"boards": [], "custom_sites": []}}
        found = {"ok": True, "unread": "workday", "custom": {"name": "Ferncastle", "careers_url": WD_LINK, "note": "n"}}
        with mock.patch.object(wizard, "company_save", lambda body: {"ok": True, "id": "1"}), \
                mock.patch.object(wizard.setup_model, "read_answers", lambda folder: answers), \
                mock.patch.object(wizard.setup_model, "write_answers", lambda folder, a: None):
            r = wizard.company_add({"name": "Ferncastle", "url": WD_LINK}, detect=lambda body: found)
        self.assertEqual(r["message"], "Added. Its jobs are on a Workday board, which the kit doesn't read "
                                       "(Workday's terms limit automated tools), so check its careers page by hand.")
        self.assertEqual(answers["fields"]["boards"], [])

    def test_an_older_workday_entry_shows_as_not_read(self):
        b = wizard._board_for("Ferncastle", COMPANIES, [])
        self.assertEqual((b["label"], b["read"], b["note"]), ("Workday", False, "Not read; check its careers page by hand"))
        self.assertTrue(wizard._board_for("Quillco", COMPANIES, [])["read"])
        self.assertFalse(hasattr(wizard, "company_workday"))


class PastedLinks(unittest.TestCase):
    def test_which_sites_are_never_opened(self):
        f = wizard.no_fetch_site
        for url, want in (("https://www.linkedin.com/jobs/view/91000001/", "LinkedIn"),
                          ("https://linkedin.com/jobs/view/91000001", "LinkedIn"),
                          (WD_LINK, "Workday"), ("https://www.workday.com/en-us/company/careers.html", "Workday"),
                          ("https://ats.rippling.com/harborline/jobs/00000000-0000-4000-8000-000000009101", "Rippling"),
                          ("https://notlinkedin.com/jobs/1", None), ("https://linkedin.com.example/jobs", None),
                          ("https://job-boards.greenhouse.io/quillco/jobs/9100009", None), ("", None), ("not a link", None)):
            with self.subTest(url=url):
                self.assertEqual(f(url), want)

    def test_add_a_posting_asks_for_the_text(self):
        with mock.patch.object(wizard, "agent", lambda: {"jsa": None, "fs": None}):
            for url in ("https://www.linkedin.com/jobs/view/91000001/", WD_LINK):
                with self.subTest(url=url):
                    r = wizard.tracker_add({"url": url, "title": "Made-Up Role", "company": "Ferncastle"}, fetch=never_fetch)
                    self.assertFalse(r["ok"])
                    self.assertIn("Paste the posting text too", r["message"])

    def test_claude_never_pulls_one_in(self):
        root = wizard.settings_dir().parent.resolve()
        out = root / "Applications" / "Ferncastle (drafting)" / "posting.md"
        r = tracker_cli.fetch_posting(WD_LINK, str(out), fetch=never_fetch)
        self.assertFalse(r["ok"])
        self.assertIn("doesn't open Workday links", r["message"])
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
