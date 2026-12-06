"""Rippling boards: read only when the user turned one on.

The reader asks the feed a Rippling board page loads, a page of 50 listings
at a time. A job with several locations is listed once per location under the
same id, so its locations are merged into one posting. Postings on the user's
title list get one more request for the posting text and the day the posting
was created. An answer in an unexpected shape raises, so the board shows as
failed and never as a quiet 0.

A Rippling board is off until the user turns it on for that company
("rippling_ok": true), the same switch a Workday board has ("workday_ok"):
the daily fetch skips it, the lead lookup never asks it, and it is never
followed on its own. It is added from the company's careers page or board
link, never from a name.

Made-up companies and postings. No network.
    python3 app/agent/agent_tests/test_rippling_board.py
"""
import contextlib
import io
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent))
os.environ.pop("NOTION_TOKEN", None)

import ats_tools  # noqa: E402
import company_follow  # noqa: E402
import job_search_agent as agent  # noqa: E402
import lead_resolver  # noqa: E402
import wizard  # noqa: E402

API = "https://ats.rippling.com/api/v2/board/harborline/jobs"
DOCK, ROUTES, NIGHT, YARD = (f"00000000-0000-4000-8000-00000000910{n}" for n in (1, 2, 3, 4))


class Reply:
    def __init__(self, body, code=200):
        self._body, self.status_code = body, code

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ats_tools.requests.HTTPError(str(self.status_code))


class Board:
    """A made-up Rippling board: pages of listings, and one record per job."""

    def __init__(self, pages, records=None, broken=()):
        self.pages, self.records, self.broken, self.asked = pages, records or {}, set(broken), []

    def __call__(self, fn, url, **kw):
        self.asked.append(url)
        if url.startswith(API + "?"):
            page = int(parse_qs(urlsplit(url).query)["page"][0])
            return Reply(self.pages(page) if callable(self.pages) else self.pages[page])
        jid = url[len(API) + 1:]
        return Reply({}, 500) if jid in self.broken else Reply(self.records.get(jid, {}))

    def lists(self):
        return [u for u in self.asked if u.startswith(API + "?")]

    def details(self):
        return sorted(u[len(API) + 1:] for u in self.asked if not u.startswith(API + "?"))


def read(board, titles=r"lead"):
    err = io.StringIO()
    with mock.patch.object(ats_tools, "request_with_retry", board), \
            mock.patch.object(ats_tools, "DETAIL_TITLE_RE", re.compile(titles, re.I) if titles else None), \
            contextlib.redirect_stderr(err):
        return ats_tools.fetch_rippling("harborline")


def place(name, kind="ON_SITE", **over):
    loc = {"name": name, "city": "", "state": "", "country": "", "workplaceType": kind}
    loc.update(over)
    return loc


def item(jid, title, *places, **over):
    j = {"id": jid, "name": title, "url": f"https://ats.rippling.com/harborline/jobs/{jid}",
         "department": {"name": "Operations"}, "language": "en-US", "locations": list(places)}
    j.update(over)
    return j


def page(items, n=0, of=1):
    return {"items": items, "page": n, "pageSize": 50, "totalItems": len(items), "totalPages": of}


RECORDS = {
    DOCK: {"id": DOCK, "name": "Dock Lead", "createdOn": "2026-11-12T15:04:05Z",
           "description": {"company": "<p>Harborline moves freight between river ports.</p>",
                           "role": "<ul><li>Run the dock schedule</li><li>Work with dispatch &amp; billing</li></ul>",
                           "notes": None}},
    NIGHT: {"id": NIGHT, "name": "Night Shift Lead", "createdAt": "2026-11-20",
            "description": "<p>Nights at the Columbus yard.</p><p>Base pay: $61,000 - $68,000 a year.</p>"},
}


class Reader(unittest.TestCase):
    def setUp(self):
        self.board = Board({
            0: page([item(DOCK, "Dock Lead", place("Columbus, OH")),
                     item(DOCK, "Dock Lead", place("United States", "REMOTE")),
                     item(ROUTES, "Route Planner", place("Columbus, OH", "HYBRID")),
                     "not a job", None, {"name": "No Id"}], 0, 2),
            1: page([item(NIGHT, "Night Shift Lead", place("", city="Columbus", state="Ohio", country="United States")),
                     item(DOCK, "Dock Lead", place("Columbus, OH")),
                     item(YARD, "Yard Hand", url="https://harborline.example/jobs/yard", locations=None)], 1, 2),
        }, RECORDS)
        self.jobs = read(self.board)
        self.by = {j["title"]: j for j in self.jobs}

    def test_the_list_is_read_a_page_at_a_time(self):
        self.assertEqual(self.board.lists(), [f"{API}?page=0&pageSize=50", f"{API}?page=1&pageSize=50"])

    def test_a_job_listed_once_per_location_is_one_posting(self):
        self.assertEqual(sorted(self.by), ["Dock Lead", "Night Shift Lead", "Route Planner", "Yard Hand"])
        self.assertEqual(len(self.jobs), 4)
        self.assertEqual(self.by["Dock Lead"]["location"], "Columbus, OH; Remote, United States")

    def test_the_fields(self):
        j = self.by["Route Planner"]
        self.assertEqual(j["id"], f"rippling-harborline-{ROUTES}")
        self.assertEqual(j["source"], "Rippling:harborline")
        self.assertEqual(j["company"], "harborline")
        self.assertEqual(j["url"], f"https://ats.rippling.com/harborline/jobs/{ROUTES}")
        self.assertEqual((j["published"], j["salary_text"], j["description"]), ("", "", ""))
        self.assertNotIn("_jid", j)
        self.assertNotIn("_where", j)

    def test_remote_and_hybrid_are_said_in_words(self):
        self.assertEqual(self.by["Route Planner"]["location"], "Columbus, OH (Hybrid)")
        self.assertEqual(ats_tools._rippling_location(place("", "REMOTE")), "Remote")
        self.assertEqual(ats_tools._rippling_location(place("Remote - Ohio", "REMOTE")), "Remote - Ohio")

    def test_a_location_with_no_name_is_built_from_its_parts(self):
        self.assertEqual(self.by["Night Shift Lead"]["location"], "Columbus, Ohio, United States")
        self.assertEqual(ats_tools._rippling_location({"city": 7, "state": None, "country": "Canada"}), "Canada")
        self.assertEqual(ats_tools._rippling_location("Columbus"), "")

    def test_only_titles_on_the_users_list_get_their_posting_text(self):
        self.assertEqual(self.board.details(), sorted([DOCK, NIGHT]))
        self.assertEqual(self.by["Dock Lead"]["description"],
                         "Harborline moves freight between river ports.\n"
                         "Run the dock schedule\nWork with dispatch & billing")
        self.assertEqual(self.by["Dock Lead"]["published"], "2026-11-12")
        self.assertIn("$61,000 - $68,000", self.by["Night Shift Lead"]["description"])
        self.assertEqual(self.by["Night Shift Lead"]["published"], "2026-11-20")

    def test_no_title_list_means_no_second_request(self):
        board = Board({0: page([item(DOCK, "Dock Lead", place("Columbus, OH"))])}, RECORDS)
        self.assertEqual(read(board, titles=None)[0]["description"], "")
        self.assertEqual(board.details(), [])

    def test_a_posting_text_that_fails_keeps_the_listing(self):
        board = Board({0: page([item(DOCK, "Dock Lead", place("Columbus, OH"))])}, RECORDS, broken=[DOCK])
        jobs = read(board)
        self.assertEqual([(j["title"], j["description"]) for j in jobs], [("Dock Lead", "")])

    def test_a_link_off_the_companys_board_path_is_written_as_that_path(self):
        self.assertEqual(self.by["Yard Hand"]["url"], f"https://ats.rippling.com/harborline/jobs/{YARD}")
        for link in (f"https://ats.rippling.com/de-DE/harborline/jobs/{YARD}",
                     f"https://ats.rippling.com/northwind/jobs/{YARD}", "", None, 7):
            with self.subTest(link=link):
                board = Board({0: page([item(YARD, "Yard Hand", url=link)])})
                self.assertEqual(read(board)[0]["url"], f"https://ats.rippling.com/harborline/jobs/{YARD}")

    def test_odd_fields_never_stop_the_board(self):
        self.assertEqual(self.by["Yard Hand"]["location"], "")
        board = Board({0: page([item(YARD, None, "Columbus", 7, place("Columbus, OH"))])})
        self.assertEqual([(j["title"], j["location"]) for j in read(board)], [("", "Columbus, OH")])

    def test_an_empty_board_is_an_empty_list(self):
        board = Board({0: page([], 0, 0)})
        self.assertEqual(read(board), [])
        self.assertEqual(len(board.asked), 1)

    def test_an_unexpected_answer_raises(self):
        for body in ({"error": "not found"}, [], {"items": "none"}, None):
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    read(Board({0: body}))
        with self.assertRaises(ats_tools.requests.HTTPError):
            read(_Refused())

    def test_jobs_that_cannot_be_read_are_a_failed_board_and_never_an_empty_one(self):
        with self.assertRaises(ValueError):
            read(Board({0: page([{"name": "Dock Lead"}, "x"])}))

    def test_a_feed_that_never_ends_still_does(self):
        board = Board(lambda n: page([item(f"00000000-0000-4000-8000-0000009100{n:02d}", f"Hand {n}")], n, 10 ** 6))
        with mock.patch.object(ats_tools, "RIPPLING_MAX_PAGES", 3):
            jobs = read(board)
        self.assertEqual((len(jobs), len(board.lists())), (3, 3))

    def test_with_no_page_count_the_list_is_read_while_pages_come_back_full(self):
        def hands(first, n):
            return [item(f"00000000-0000-4000-8000-00000091{i:04d}", f"Hand {i}") for i in range(first, first + n)]
        for count in (None, "many"):
            with self.subTest(count=count):
                pages = {0: {"items": hands(0, 50)}, 1: {"items": hands(50, 3)}, 2: {"items": hands(53, 1)}}
                if count:
                    pages = {n: dict(p, totalPages=count) for n, p in pages.items()}
                board = Board(pages)
                self.assertEqual((len(read(board)), len(board.lists())), (53, 2))
        short = Board({0: {"items": hands(0, 2)}, 1: {"items": hands(2, 1)}})
        self.assertEqual((len(read(short)), len(short.lists())), (2, 1))

    def test_a_job_id_is_the_same_in_a_job_link_and_its_apply_link(self):
        link = f"https://ats.rippling.com/harborline/jobs/{DOCK}"
        self.assertEqual(agent.posting_key(link), agent.posting_key(link + "/apply?src=board"))
        self.assertNotEqual(agent.posting_key(link), agent.posting_key(f"https://ats.rippling.com/harborline/jobs/{ROUTES}"))

    def test_each_company_is_its_own_board(self):
        a = agent._board_scope(f"https://ats.rippling.com/harborline/jobs/{DOCK}")
        b = agent._board_scope(f"https://ats.rippling.com/northwind/jobs/{ROUTES}")
        self.assertEqual(a, ("ats.rippling.com", "harborline"))
        self.assertNotEqual(a, b)
        self.assertTrue(agent.closer_judges(a))

    def test_the_reader_is_registered(self):
        self.assertIs(ats_tools.FETCHERS["rippling"], ats_tools.fetch_rippling)
        self.assertEqual(wizard.board_link("rippling", "harborline"), "https://ats.rippling.com/harborline/jobs")
        self.assertEqual(wizard.PLATFORM_LABEL["rippling"], "Rippling")
        self.assertIn('rippling:"Rippling"', PAGE)


class _Refused(Board):
    def __init__(self):
        super().__init__({})

    def __call__(self, fn, url, **kw):
        self.asked.append(url)
        return Reply({}, 404)


PAGE = (HERE.parent.parent / "wizard_page.html").read_text(encoding="utf-8")


class BoardLinks(unittest.TestCase):
    def name_in(self, text):
        m = re.search(ats_tools.STATIC_PATTERNS["rippling"], text)
        return m.group(1) if m else None

    def test_a_board_link_names_its_company(self):
        for link in ("https://ats.rippling.com/harborline/jobs",
                     f"https://ats.rippling.com/harborline/jobs/{DOCK}",
                     f"https://ats.rippling.com/harborline/jobs/{DOCK}/apply",
                     "https://ats.rippling.com/harborline/jobs?page=2",
                     "https://ats.rippling.com/harborline",
                     "https://ats.rippling.com/harborline/",
                     "https://ats.rippling.com/de-DE/harborline/jobs",
                     '<a href="https://ats.rippling.com/harborline/jobs">Open roles</a>',
                     "<a href='https://ats.rippling.com/harborline'>Open roles</a>"):
            with self.subTest(link=link):
                self.assertEqual(self.name_in(link), "harborline")

    def test_other_rippling_addresses_name_no_company(self):
        for link in ("https://ats.rippling.com/api/v2/board/harborline/jobs",
                     "https://ats.rippling.com/jobs",
                     "https://ats.rippling.com/",
                     "https://ats.rippling.com/embed.js",
                     "https://ats.rippling.com/static/app.css",
                     "https://ats.rippling.com/harborline/apply",
                     "https://www.rippling.com/careers",
                     "https://harborline.example/careers"):
            with self.subTest(link=link):
                self.assertIsNone(self.name_in(link))

    def test_a_company_named_like_a_language_code_is_still_a_company(self):
        self.assertEqual(self.name_in("https://ats.rippling.com/ab-CD/jobs"), "ab-CD")


WD_ON = {"tenant": "ferncastle", "instance": "wd5", "board": "Ferncastle_External"}
WD_OFF = {"tenant": "ledgerly", "instance": "wd1", "board": "Ledgerly_Careers"}
COMPANIES = [
    {"name": "Harborline", "platform": "rippling", "slug": "harborline", "rippling_ok": True},
    {"name": "Northwind", "platform": "rippling", "slug": "northwind"},
    {"name": "Quillco", "platform": "greenhouse", "slug": "quillco"},
    {"name": "Ferncastle", "platform": "workday", "slug": WD_ON, "workday_ok": True},
    {"name": "Ledgerly", "platform": "workday", "slug": WD_OFF},
]


class OffUntilTurnedOn(unittest.TestCase):
    def test_the_daily_fetch_reads_only_the_boards_turned_on(self):
        called = []
        fetchers = {"rippling": lambda s: called.append(("rippling", s)) or [],
                    "workday": lambda s: called.append(("workday", s["tenant"])) or [],
                    "greenhouse": lambda s: called.append(("greenhouse", s)) or []}
        err = io.StringIO()
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", COMPANIES), \
                mock.patch.object(ats_tools, "load_found_boards", lambda: {"boards": [], "queue": []}), \
                mock.patch.dict(ats_tools.FETCHERS, fetchers), contextlib.redirect_stderr(err):
            ats_tools.fetch_all_confirmed()
        self.assertEqual(sorted(called), [("greenhouse", "quillco"), ("rippling", "harborline"), ("workday", "ferncastle")])
        log = err.getvalue()
        self.assertIn("Northwind: skipped (Rippling board is off; turn it on in Setup if you want it read)", log)
        self.assertIn("Ledgerly: skipped (Workday board is off; turn it on in Setup if you want it read)", log)
        self.assertNotIn("Northwind failed", log)

    def test_each_kind_of_board_has_its_own_switch(self):
        on = ats_tools.board_on
        self.assertTrue(on({"platform": "rippling", "rippling_ok": True}))
        self.assertFalse(on({"platform": "rippling"}))
        self.assertFalse(on({"platform": "rippling", "workday_ok": True}))
        self.assertFalse(on({"platform": "workday", "rippling_ok": True}))
        self.assertTrue(on({"platform": "workday", "workday_ok": True}))
        self.assertTrue(on({"platform": "greenhouse"}))           # needs no switch

    def test_only_a_plain_yes_turns_a_board_on(self):
        for value in ("true", "yes", 1, [True], None, False):
            with self.subTest(value=value):
                self.assertFalse(ats_tools.board_on({"platform": "rippling", "rippling_ok": value}))

    def test_the_lead_lookup_never_asks_a_board_that_is_off(self):
        called = []
        lead_resolver._RUN_CACHE.clear()
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", COMPANIES), \
                mock.patch.dict(lead_resolver.FETCHERS, {"rippling": lambda s: called.append(s) or [{"title": "x"}],
                                                         "workday": lambda s: called.append(s["tenant"]) or [{"title": "y"}]}):
            self.assertEqual(lead_resolver.fetch_board("rippling", "northwind"), [])
            self.assertEqual(lead_resolver.fetch_board("rippling", "harborline"), [{"title": "x"}])
            self.assertEqual(lead_resolver.fetch_board("workday", WD_OFF), [])
            self.assertEqual(lead_resolver.fetch_board("workday", WD_ON), [{"title": "y"}])
        lead_resolver._RUN_CACHE.clear()
        self.assertEqual(called, ["harborline", "ferncastle"])

    def test_it_is_never_followed_on_its_own(self):
        found = {"boards": [{"name": "Acme", "platform": "rippling", "slug": "acme", "status": "on"},
                            {"name": "Quillco", "platform": "lever", "slug": "quillco", "status": "on"}], "queue": []}
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", []), \
                mock.patch.object(ats_tools, "load_found_boards", lambda: found):
            self.assertEqual([c["name"] for c in ats_tools.followed_companies()], ["Quillco"])
        self.assertNotIn("rippling", company_follow.FOLLOW_PLATFORMS)
        self.assertNotIn("rippling", lead_resolver.PROBE_PLATFORMS)       # never looked up from a name or a posting link
        self.assertIn("rippling", wizard.LINK_ONLY_PLATFORMS)

    def test_every_board_that_needs_turning_on_has_its_note_on_the_page(self):
        self.assertEqual(ats_tools.OPT_IN_PLATFORMS, ("workday", "rippling"))
        for platform in ats_tools.OPT_IN_PLATFORMS:
            with self.subTest(platform=platform):
                self.assertIn(platform, ats_tools.FETCHERS)
                self.assertIn(f'{platform}:"Read this {wizard.PLATFORM_LABEL[platform]} board every day.', PAGE)
                self.assertEqual(ats_tools.opt_in_key(platform), f"{platform}_ok")


class InTheWizard(unittest.TestCase):
    def detect(self, url, html):
        # the page comes from here and no board is ever asked: nothing in this test reaches the network
        with mock.patch.object(wizard, "safe_fetch", lambda u: html), \
                mock.patch.object(ats_tools, "probe_slug", lambda platform, slug: None), \
                mock.patch("sys.stderr"):
            return wizard.detect_board({"url": url, "name": "Harborline"})

    def saved(self, answers):
        return (mock.patch.object(wizard.setup_model, "read_answers", lambda folder: answers),
                mock.patch.object(wizard.setup_model, "write_answers", lambda folder, a: None))

    def test_a_board_link_is_a_board(self):
        want = {"name": "Harborline", "platform": "rippling", "slug": "harborline"}
        self.assertEqual(self.detect("https://ats.rippling.com/harborline/jobs", "<html></html>")["board"], want)
        self.assertEqual(self.detect(f"https://ats.rippling.com/harborline/jobs/{DOCK}", "<html></html>")["board"], want)

    def test_a_careers_page_that_links_to_the_board_is_a_board(self):
        r = self.detect("https://harborline.example/careers",
                        '<html><a href="https://ats.rippling.com/harborline/jobs">Open roles</a></html>')
        self.assertEqual(r["board"], {"name": "Harborline", "platform": "rippling", "slug": "harborline"})

    def test_adding_the_company_leaves_its_board_off_and_says_so(self):
        answers = {"fields": {"boards": [], "custom_sites": []}}
        found = {"ok": True, "board": {"name": "Harborline", "platform": "rippling", "slug": "harborline"}}
        read, write = self.saved(answers)
        with mock.patch.object(wizard, "company_save", lambda body: {"ok": True, "id": "1"}), read, write:
            r = wizard.company_add({"name": "Harborline", "url": "https://ats.rippling.com/harborline/jobs"},
                                   detect=lambda body: found)
        self.assertEqual(r["message"], "Added. Found a Rippling board; it stays off until you turn it on "
                                       "in the company's details.")
        self.assertEqual(answers["fields"]["boards"], [{"name": "Harborline", "platform": "rippling", "slug": "harborline"}])
        self.assertFalse(ats_tools.board_on(answers["fields"]["boards"][0]))

    def test_a_board_that_needs_no_switch_is_read_from_the_start(self):
        answers = {"fields": {"boards": [], "custom_sites": []}}
        found = {"ok": True, "board": {"name": "Quillco", "platform": "smartrecruiters", "slug": "quillco"}}
        read, write = self.saved(answers)
        with mock.patch.object(wizard, "company_save", lambda body: {"ok": True, "id": "1"}), read, write:
            r = wizard.company_add({"name": "Quillco", "url": "https://jobs.smartrecruiters.com/quillco"},
                                   detect=lambda body: found)
        self.assertEqual(r["message"], "Added. The daily check will read its SmartRecruiters board.")

    def test_the_box_turns_the_board_on_and_off(self):
        boards = [{"name": "Harborline", "platform": "rippling", "slug": "harborline"},
                  {"name": "Ferncastle", "platform": "workday", "slug": WD_ON},
                  {"name": "Quillco", "platform": "greenhouse", "slug": "quillco"}]
        answers = {"fields": {"boards": boards, "custom_sites": []}}
        read, write = self.saved(answers)
        with read, write:
            off = wizard._board_for("Harborline", boards, [])
            self.assertEqual((off["label"], off["opt_in"], off["on"], off["note"]),
                             ("Rippling", True, False, "Not read daily (your choice)"))
            self.assertEqual(wizard.company_board_switch({"name": " harborline ", "ok": True}), {"ok": True})
            self.assertIs(boards[0]["rippling_ok"], True)
            self.assertNotIn("workday_ok", boards[0])
            on = wizard._board_for("Harborline", boards, [])
            self.assertEqual((on["on"], on["note"], on["workday_ok"]), (True, "Read daily", False))
            self.assertEqual(wizard.company_board_switch({"name": "Harborline", "ok": "yes"}), {"ok": True})
            self.assertIs(boards[0]["rippling_ok"], False)       # only a plain yes turns it on
            # the same switch under its first name still works for a Workday board
            self.assertEqual(wizard.company_workday({"name": "Ferncastle", "ok": True}), {"ok": True})
            self.assertIs(boards[1]["workday_ok"], True)
            self.assertNotIn("rippling_ok", boards[1])
            self.assertTrue(wizard._board_for("Ferncastle", boards, [])["workday_ok"])
            # a board that needs no switch has none
            self.assertFalse(wizard.company_board_switch({"name": "Quillco", "ok": True})["ok"])
            plain = wizard._board_for("Quillco", boards, [])
            self.assertEqual((plain["opt_in"], plain["on"], plain["note"]), (False, True, "Read daily"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
