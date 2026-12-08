"""Workable boards, a board the kit can't read, and the hand check on a page
scraper.

Workable: the reader asks the public endpoint Workable's help center gives
for an account's published jobs and builds each posting's link on the
company's own board path, so each company is its own board. An answer in an
unexpected shape raises, so the board shows as failed and never as a quiet 0.
A Workable board is added from the company's careers page or board link.

A careers page that points at a kind of board the kit has no reader for
becomes a company to check by hand, never a board that fails on every run.

A hand check ("zero_ok") quiets a board read from a feed. It never quiets a
board read by scraping a page (ats_tools.SCRAPER_PLATFORMS), because a page
scraper can read 0 forever after the page changes.

Made-up companies and postings. No network.
    python3 app/agent/agent_tests/test_board_readers.py
"""
import os
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))
os.environ.pop("NOTION_TOKEN", None)

import ats_tools  # noqa: E402
import invariants as inv  # noqa: E402
import job_search_agent as agent  # noqa: E402
import wizard  # noqa: E402


class Reply:
    def __init__(self, body, code=200):
        self._body, self.status_code = body, code

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ats_tools.requests.HTTPError(str(self.status_code))


def read(body, code=200):
    asked = []

    def fake(fn, url, **kw):
        asked.append(url)
        return Reply(body, code)

    with mock.patch.object(ats_tools, "request_with_retry", fake):
        return ats_tools.fetch_workable("quillco"), asked


def job(code, title, **over):
    j = {"title": title, "code": "", "shortcode": code, "country": "United States", "state": "Ohio",
         "city": "Columbus", "department": "Operations", "telecommuting": False, "workplace_type": "on_site",
         "published_on": "2026-11-12", "created_at": "2026-11-10", "employment_type": "Full-time",
         "url": f"https://apply.workable.com/j/{code}", "shortlink": f"https://apply.workable.com/j/{code}",
         "application_url": f"https://apply.workable.com/j/{code}/apply",
         "description": "<p>Quillco prints shipping labels.</p><ul><li>Own the label queue</li>"
                        "<li>Work with support &amp; billing</li></ul>"}
    j.update(over)
    return j


class Workable(unittest.TestCase):
    def setUp(self):
        self.feed = {"name": "Quillco", "description": "", "jobs": [
            job("9100A1B2C3", "Label Queue Lead"),
            job("9100D4E5F6", "Billing Specialist", telecommuting=True, workplace_type="remote"),
            job("9100A7B8C9", "Support Lead", workplace_type="hybrid", published_on=None),
            job("9100D0E1F2", "Night Shift Lead", city="", state="", country="", telecommuting=True),
            job("", "No Shortcode"), "not a job", None,
            job("9100A3B4C5", "Odd Fields", description=None, city=None, state=7, published_on="", created_at=None),
        ]}
        self.jobs, self.asked = read(self.feed)
        self.by = {j["title"]: j for j in self.jobs}

    def test_one_request_to_the_public_endpoint(self):
        self.assertEqual(self.asked, ["https://www.workable.com/api/accounts/quillco?details=true"])

    def test_each_job_with_a_shortcode_is_read(self):
        self.assertEqual(sorted(self.by), ["Billing Specialist", "Label Queue Lead", "Night Shift Lead", "Odd Fields",
                                           "Support Lead"])

    def test_the_fields(self):
        j = self.by["Label Queue Lead"]
        self.assertEqual(j["id"], "workable-quillco-9100A1B2C3")
        self.assertEqual(j["source"], "Workable:quillco")
        self.assertEqual(j["company"], "quillco")
        self.assertEqual(j["url"], "https://apply.workable.com/quillco/j/9100A1B2C3/")
        self.assertEqual(j["location"], "Columbus, Ohio, United States")
        self.assertEqual(j["published"], "2026-11-12")
        self.assertEqual(j["salary_text"], "")
        self.assertEqual(j["description"],
                         "Quillco prints shipping labels.\nOwn the label queue\nWork with support & billing")

    def test_remote_and_hybrid_are_said_in_words(self):
        self.assertEqual(self.by["Billing Specialist"]["location"], "Remote, Columbus, Ohio, United States")
        self.assertEqual(self.by["Support Lead"]["location"], "Columbus, Ohio, United States (Hybrid)")
        self.assertEqual(self.by["Night Shift Lead"]["location"], "Remote")

    def test_the_created_date_stands_in_for_a_missing_publish_date(self):
        self.assertEqual(self.by["Support Lead"]["published"], "2026-11-10")

    def test_odd_fields_never_stop_the_board(self):
        j = self.by["Odd Fields"]
        self.assertEqual((j["description"], j["published"], j["location"]), ("", "", "United States"))

    def test_an_empty_board_is_an_empty_list(self):
        self.assertEqual(read({"name": "Quillco", "jobs": []})[0], [])

    def test_an_unexpected_answer_raises(self):
        for body in ({"error": "not found"}, [], {"jobs": "none"}):
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    read(body)
        with self.assertRaises(ats_tools.requests.HTTPError):
            read({}, code=404)

    def test_jobs_that_cannot_be_read_are_a_failed_board_not_an_empty_one(self):
        with self.assertRaises(ValueError):
            read({"name": "Quillco", "jobs": [{"title": "Label Queue Lead", "id": "9100A1B2C3"}, "x"]})

    def test_each_company_is_its_own_board(self):
        a = agent._board_scope("https://apply.workable.com/quillco/j/9100A1B2C3/")
        b = agent._board_scope("https://apply.workable.com/harborline/j/9100D4E5F6/")
        self.assertEqual(a, ("apply.workable.com", "quillco"))
        self.assertNotEqual(a, b)
        self.assertTrue(agent.closer_judges(a))

    def test_the_reader_is_registered(self):
        self.assertIs(ats_tools.FETCHERS["workable"], ats_tools.fetch_workable)
        self.assertEqual(wizard.board_link("workable", "quillco"), "https://apply.workable.com/quillco/")
        self.assertEqual(wizard.PLATFORM_LABEL["workable"], "Workable")
        page = (HERE.parent.parent / "wizard_page.html").read_text(encoding="utf-8")
        self.assertIn('workable:"Workable"', page)

    def test_every_followed_platform_has_a_label_and_a_link(self):
        for platform in ats_tools.FETCHERS:
            with self.subTest(platform=platform):
                self.assertIn(platform, wizard.PLATFORM_LABEL)
        self.assertNotIn("workable", __import__("company_follow").FOLLOW_PLATFORMS)   # never followed on its own


class AddingACompany(unittest.TestCase):
    def detect(self, url, html):
        # the page comes from here and no board is ever asked: nothing in this test reaches the network
        with mock.patch.object(wizard, "safe_fetch", lambda u: html), \
                mock.patch.object(ats_tools, "probe_slug", lambda platform, slug: None), \
                mock.patch("sys.stderr"):
            return wizard.detect_board({"url": url, "name": "Quillco"})

    def test_a_workable_board_link_is_a_board(self):
        r = self.detect("https://apply.workable.com/quillco/", "<html></html>")
        self.assertEqual(r["board"], {"name": "Quillco", "platform": "workable", "slug": "quillco"})

    def test_a_careers_page_that_links_to_workable_is_a_board(self):
        r = self.detect("https://quillco.example/careers",
                        '<html><a href="https://apply.workable.com/quillco/">Open roles</a></html>')
        self.assertEqual(r["board"], {"name": "Quillco", "platform": "workable", "slug": "quillco"})

    def test_a_short_job_link_names_no_board(self):
        # apply.workable.com/j/<code> has no company in it; the page it opens does
        r = self.detect("https://apply.workable.com/j/9100A1B2C3",
                        '<html><link rel="canonical" href="https://apply.workable.com/quillco/j/9100A1B2C3/"></html>')
        self.assertEqual(r["board"], {"name": "Quillco", "platform": "workable", "slug": "quillco"})
        r = self.detect("https://apply.workable.com/j/9100A1B2C3", "<html></html>")
        self.assertNotIn("board", r)

    def test_a_board_the_kit_cannot_read_is_one_to_check_by_hand(self):
        r = self.detect("https://quillco.example/careers",
                        '<html><a href="https://quillco.recruitee.com/">Open roles</a></html>')
        self.assertNotIn("board", r)
        self.assertEqual(r["custom"]["careers_url"], "https://quillco.example/careers")
        self.assertIn("Recruitee", r["custom"]["note"])
        self.assertIn("by hand", r["custom"]["note"])

    def test_adding_that_company_says_so(self):
        answers = {"fields": {"boards": [], "custom_sites": []}}
        found = {"ok": True, "unread": "recruitee",
                 "custom": {"name": "Quillco", "careers_url": "https://quillco.example/careers", "note": "n"}}
        with mock.patch.object(wizard, "company_save", lambda body: {"ok": True, "id": "1"}), \
                mock.patch.object(wizard.setup_model, "read_answers", lambda folder: answers), \
                mock.patch.object(wizard.setup_model, "write_answers", lambda folder, a: None):
            r = wizard.company_add({"name": "Quillco", "url": "https://quillco.example/careers"},
                                   detect=lambda body: found)
        self.assertIn("Recruitee board, a kind the kit doesn't read yet", r["message"])
        self.assertEqual(answers["fields"]["boards"], [])
        self.assertEqual(answers["fields"]["custom_sites"][0]["name"], "Quillco")

    def test_a_board_with_no_reader_already_on_the_list_is_skipped_and_not_failed(self):
        import contextlib
        import io
        boards = [{"name": "Quillco", "platform": "recruitee", "slug": "quillco"},
                  {"name": "Harborline", "platform": "workable", "slug": "harborline"}]
        asked = []

        def fake(fn, url, **kw):
            asked.append(url)
            return Reply({"name": "Harborline", "jobs": [job("9100A1B2C3", "Label Queue Lead")]})

        err = io.StringIO()
        with mock.patch.object(ats_tools, "followed_companies", lambda: boards), \
                mock.patch.object(ats_tools, "request_with_retry", fake), contextlib.redirect_stderr(err):
            jobs = ats_tools.fetch_all_confirmed()
        self.assertEqual([j["company"] for j in jobs], ["Harborline"])
        self.assertEqual(len(asked), 1)
        log = err.getvalue()
        self.assertIn("Quillco: skipped (the kit has no reader for a recruitee board", log)
        self.assertNotIn("Quillco failed", log)
        self.assertIn("Harborline: 1 postings", log)

    def test_a_readable_board_wins_over_one_the_kit_cannot_read(self):
        r = self.detect("https://quillco.example/careers",
                        '<html><a href="https://quillco.recruitee.com/">Old</a>'
                        '<a href="https://jobs.lever.co/quillco">Open roles</a></html>')
        self.assertEqual(r["board"]["platform"], "lever")

    def test_every_platform_a_page_can_point_at_is_read_or_named(self):
        unread = sorted(p for p in ats_tools.STATIC_PATTERNS if not ats_tools.board_read(p))
        self.assertEqual(unread, ["recruitee", "workday"])   # a new pattern needs a reader, or it is checked by hand as above


START = date(2026, 11, 1)


def log(days):
    out = []
    for i, boards in enumerate(days):
        out.append(f"\n=== Run started {(START + timedelta(days=i)).isoformat()}T08:00:00 ===")
        for name, n in boards.items():
            out.append(f"  {name}: {n} postings")
        out.append("Fetched 120 total postings.")
    return "\n".join(out) + "\n"


class HandCheckAndScrapers(unittest.TestCase):
    def setUp(self):
        self.text = log([{"Quillco": 0, "Harborline": 0} for _ in range(8)])
        self.today = START + timedelta(days=7)
        self.boards = [{"name": "Quillco", "platform": "workable", "zero_ok": "2026-11-05"},
                       {"name": "Harborline", "platform": "careers-page", "zero_ok": "2026-11-05"}]

    def named(self, findings):
        return sorted(m.rsplit(": ", 1)[1].split(" (")[0] for _lv, m in findings)

    def test_the_kit_has_no_page_scraper_today(self):
        self.assertEqual(set(ats_tools.SCRAPER_PLATFORMS), set())
        self.assertEqual(inv.board_health(self.text, self.today, self.boards), [])   # both hand checks stand

    def test_a_hand_check_never_quiets_a_page_scraper(self):
        with mock.patch.object(inv, "SCRAPER_PLATFORMS", frozenset({"careers-page"})):
            found = inv.board_health(self.text, self.today, self.boards)
        self.assertEqual(self.named(found), ["Harborline"])     # the feed board's hand check still stands


if __name__ == "__main__":
    unittest.main(verbosity=1)
