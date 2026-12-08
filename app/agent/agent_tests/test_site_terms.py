"""Each job site's own terms (SOURCES.md), checked with saved shapes only.

- Remotive, Himalayas, and We Work Remotely are read once a day: a quick run
  asks none of them, a full run asks each once, and the weekly skills watch
  counts the full run's own postings instead of asking again (run by hand, it
  leaves Remotive out).
- The network check asks no job site's feed, and the Remotive request
  carries the kit's name.
- We Work Remotely keeps the link, not the text: after a full run that reads
  one of its postings (agent_tests/fixtures/wwr_feed_sample.xml), none of the
  posting's words are anywhere in the data folder or the run's output. A
  rescore reads the day's feed in memory, Add a Posting keeps the link only,
  and text an older version saved is removed.
- A 429 from a job site or board stops that site for the run with one log
  line, and a board lookup made while a board is on hold is not remembered
  as a miss. Notion's 429 is waited out for its Retry-After seconds, then
  tried again.

Runs as the test person in KIT_SETTINGS_DIR, on a copy of that person's
settings with the built-in tracker. Made-up companies. No network: every
request is answered by a stub.
    python3 app/agent/agent_tests/test_site_terms.py
"""
import atexit
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
AGENT = HERE.parent
FIXTURES = HERE / "fixtures"
sys.path[:0] = [str(AGENT), str(AGENT.parent), str(HERE)]
import person  # noqa: E402

CANARY = "Zarvox"            # in the saved We Work Remotely posting (fixtures/wwr_feed_sample.xml)
OLD_CANARY = "Quorbin"       # in text an older version saved for a We Work Remotely posting
BOARD_CANARY = "Plimsoll"    # in text saved for a company board's posting, which stays
TITLE = person.wanted_title()
TODAY = date(2026, 12, 7)
WWR_OLD = "https://weworkremotely.com/remote-jobs/harborline-made-up-role-9100004"
WWR_CLOSED = "https://weworkremotely.com/remote-jobs/quillco-made-up-role-9100005"
BOARD_LINK = "https://job-boards.greenhouse.io/tessaway/jobs/9100006"


def make_settings(tmp):
    """A copy of the test person's settings with the built-in tracker and the data folder in tmp."""
    src = person.settings_dir()
    s = Path(tmp) / "settings"
    shutil.copytree(src, s)
    (s / "app.json").write_text(json.dumps({"tracker": "local"}))
    paths = json.loads((s / "paths.json").read_text()) if (s / "paths.json").exists() else {}
    paths["data_dir"] = str(Path(tmp) / "data")
    bank = (src / paths["bank_dir"]).resolve() if paths.get("bank_dir") else None
    kg = (src / paths["keyword_groups"]) if paths.get("keyword_groups") else \
        (bank / "keyword-groups.json" if bank else src / "keyword-groups.json")
    shutil.copy(kg, s / "keyword-groups.json")
    paths["keyword_groups"] = "keyword-groups.json"
    if bank:
        paths["bank_dir"] = str(bank)
    (s / "paths.json").write_text(json.dumps(paths))
    c = json.loads((s / "criteria.json").read_text())
    for k in ("NOTION_DATABASE_ID", "NOTION_COMPANIES_DATABASE_ID"):
        c["agent"].pop(k, None)
    (s / "criteria.json").write_text(json.dumps(c))
    return s


def wwr_xml(canary=CANARY):
    """The saved We Work Remotely feed, filled in with a posting this person would want."""
    c = person.criteria()["fit_scoring"]
    low = int(c["PAY_TARGET"]) + 10000
    years = min(5, int(c.get("YEARS_CLAIMABLE") or 5))
    return ((FIXTURES / "wwr_feed_sample.xml").read_text(encoding="utf-8")
            .replace("{TITLE}", escape(TITLE)).replace("{YEARS_LABEL}", escape(c.get("YEARS_LABEL", "years of experience")))
            .replace("{YEARS}", str(years)).replace("{PAY}", f"${low:,} to ${low + 30000:,}")
            .replace(CANARY, canary))


TMP = tempfile.mkdtemp(prefix="kit-site-terms-")
atexit.register(shutil.rmtree, TMP, True)
SETTINGS = make_settings(TMP)
DATA = Path(TMP) / "data"
os.environ["KIT_SETTINGS_DIR"] = str(SETTINGS)
os.environ.pop("NOTION_TOKEN", None)
os.environ.pop("AGENT_DRY_RUN", None)

import requests  # noqa: E402
import ats_tools  # noqa: E402
import board_feeds  # noqa: E402
import company_follow  # noqa: E402
import fit_scoring  # noqa: E402
import job_search_agent as jsa  # noqa: E402
import kit_settings  # noqa: E402
import lead_resolver  # noqa: E402
import local_tracker  # noqa: E402
import market_report  # noqa: E402
import wizard  # noqa: E402


class Resp:
    """A stub HTTP answer."""
    def __init__(self, status=200, body=None, text="", headers=None):
        self.status_code, self.ok, self._body = status, status < 400, body
        self.text, self.content, self.headers = text, text.encode(), headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


def wwr_job(url=None, canary=CANARY):
    job = board_feeds._parse_rss(wwr_xml(canary), "We Work Remotely", "wwr")[0]
    if url:
        job["url"] = url
    return job


def rt(s):
    return {"rich_text": [{"text": {"content": s}}]}


def reset_tracker():
    shutil.rmtree(DATA / "tracker", ignore_errors=True)
    local_tracker.configure(DATA, jsa.NOTION_DATABASE_ID, jsa.NOTION_COMPANIES_DATABASE_ID)
    jsa.OPEN_ROWS_CACHE = None
    jsa.FEED_TEXT.clear()


def add_row(url, status="Interested", snapshot="", breakdown="v4.0 score 60/100.", label="", verdict="Possible fit"):
    props = {"Role": {"title": [{"text": {"content": TITLE}}]}, "Company": rt("Harborline"),
             "Job Posting": {"url": url}, "Status": {"status": {"name": status}},
             "Score Breakdown": rt(breakdown), "Role Fit Score": {"number": 6.0},
             "Overall Verdict": {"select": {"name": verdict}}, "Pay Basis": {"select": {"name": "Base"}}}
    if snapshot:
        props["Posting Snapshot"] = rt(snapshot)
    if label:
        props["Label Reason"] = rt(label)
    r = local_tracker.handle("post", "https://api.notion.com/v1/pages",
                             {"json": {"parent": {"database_id": jsa.NOTION_DATABASE_ID}, "properties": props}})
    return r.json()["id"]


def pages():
    f = DATA / "tracker" / "applications.json"
    return json.loads(f.read_text(encoding="utf-8"))["pages"] if f.exists() else {}


def plain(page, name):
    p = page["properties"].get(name) or {}
    v = p.get(p.get("type"))
    if p.get("type") in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v or [])
    return v


# ---------------------------------------------------------------- once a day

class OnceADay(unittest.TestCase):
    def fetch(self, quick):
        called = []

        def rec(name):
            return lambda *a, **k: called.append(name) or []
        err = io.StringIO()
        with mock.patch.object(jsa, "fetch_remotive", rec("Remotive")), \
                mock.patch.object(board_feeds, "fetch_weworkremotely", rec("We Work Remotely")), \
                mock.patch.object(board_feeds, "fetch_himalayas", rec("Himalayas")), \
                mock.patch.object(board_feeds, "fetch_working_nomads", rec("Working Nomads")), \
                mock.patch.object(jsa, "fetch_remoteok", rec("RemoteOK")), \
                mock.patch.object(jsa, "fetch_all_confirmed", rec("company boards")), \
                mock.patch.object(jsa, "fetch_linkedin_alerts", rec("LinkedIn alerts")), \
                contextlib.redirect_stderr(err):
            jsa.fetch_all_sources(quick=quick) if quick else jsa.fetch_all_sources()
        return sorted(called), err.getvalue()

    def test_a_quick_run_asks_none_of_them(self):
        called, log = self.fetch(quick=True)
        self.assertEqual(called, ["LinkedIn alerts", "RemoteOK", "Working Nomads", "company boards"])
        self.assertEqual(board_feeds.ONCE_A_DAY, ("Remotive", "Himalayas", "We Work Remotely"))
        self.assertEqual(log.count("a quick run skips them"), 1, log)

    def test_a_full_run_asks_each_of_them_once(self):
        called, _log = self.fetch(quick=False)
        self.assertEqual(called, sorted(["Remotive", "We Work Remotely", "Himalayas", "Working Nomads",
                                         "RemoteOK", "company boards", "LinkedIn alerts"]))


class Requests(unittest.TestCase):
    def test_the_network_check_asks_no_job_feed(self):
        asked = []
        with mock.patch.object(jsa.requests, "get", lambda url, **k: asked.append(url) or Resp(404)):
            self.assertTrue(jsa.network_ok(urls=jsa.NETCHECK_URLS))
        hosts = {ats_tools._host(u) for u in jsa.NETCHECK_URLS}
        self.assertLessEqual(hosts, {"boards-api.greenhouse.io", "api.ashbyhq.com"}, jsa.NETCHECK_URLS)
        self.assertFalse([u for u in asked if "remotive" in u])

    def test_remotive_carries_the_kits_name(self):
        seen = {}

        def fake(fn, url, **kw):
            seen.update(kw)
            return Resp(200, {"jobs": []})
        with mock.patch.object(jsa, "request_with_retry", fake):
            jsa.fetch_remotive()
        self.assertEqual(seen.get("headers", {}).get("User-Agent"), kit_settings.user_agent())
        self.assertTrue(seen["headers"]["User-Agent"].startswith("JobSearchKit/"))


# ---------------------------------------------------------------- skills watch

class SkillsWatch(unittest.TestCase):
    def setUp(self):
        for f in DATA.glob("Market_Snapshot_*.md"):
            f.unlink()

    def test_the_full_run_hands_over_its_postings(self):
        calls = []
        jobs = [{"source": "Remotive", "id": "r-1", "title": TITLE, "company": "Harborline", "location": "Remote",
                 "salary_text": "", "description": "Remotive text", "url": "https://remotive.com/x/1"},
                {"source": "Greenhouse:tessaway", "ats_platform": "greenhouse", "id": "gh-1", "title": TITLE,
                 "company": "Tessaway", "location": "Remote", "salary_text": "", "description": "Board text",
                 "url": BOARD_LINK, "notion_page_id": None},
                dict(wwr_job(), id="wwr-1"),
                {"source": "LinkedIn", "id": "li-1", "title": TITLE, "company": "Quillco", "location": "",
                 "description": "", "url": "https://www.linkedin.com/jobs/view/9100007"}]
        with mock.patch.object(jsa, "DATA_DIR", DATA), mock.patch.object(jsa, "notify"), \
                mock.patch.object(jsa.subprocess, "run",
                                  side_effect=lambda cmd, **k: calls.append((cmd, k)) or mock.Mock(returncode=0)):
            jsa.maybe_refresh_market_snapshot(TODAY, jobs)
        cmd, kw = calls[0]
        self.assertEqual(Path(cmd[1]).name, "market_report.py")
        self.assertEqual(cmd[-1], market_report.JOBS_STDIN_FLAG)
        handed = json.loads(kw["input"])
        self.assertEqual([j["source"] for j in handed], ["Remotive", "Greenhouse:tessaway"])
        self.assertEqual(set(handed[0]), set(market_report.REPORT_FIELDS))
        self.assertNotIn(CANARY, kw["input"])   # a We Work Remotely posting is never handed on

    def run_report(self, argv, stdin=None):
        def never(*a, **k):
            raise AssertionError("the report asked a site it should not have")
        asked = []
        out = io.StringIO()
        real = market_report.jobs_from_stdin
        with mock.patch.object(sys, "argv", ["market_report.py"] + argv), \
                mock.patch.object(market_report, "jobs_from_stdin",
                                  lambda: real(io.BytesIO((stdin or "").encode("utf-8")))), \
                mock.patch.object(jsa, "fetch_remotive", never), \
                mock.patch.object(jsa, "fetch_remoteok", lambda: asked.append("RemoteOK") or []), \
                mock.patch.object(ats_tools, "fetch_all_confirmed", lambda: asked.append("boards") or []), \
                contextlib.redirect_stderr(out):
            kit_settings._cache.clear()
            market_report.main()
        snaps = sorted(DATA.glob("Market_Snapshot_*.md"))
        return asked, snaps[-1].read_text(encoding="utf-8") if snaps else ""

    def test_the_report_counts_them_without_asking_any_site(self):
        handed = [{"source": "Remotive", "title": TITLE, "company": "Harborline", "location": "Remote",
                   "salary_text": "", "description": "", "ats_platform": ""}]
        asked, report = self.run_report([market_report.JOBS_STDIN_FLAG], json.dumps(handed))
        self.assertEqual(asked, [])
        self.assertIn("from today's daily run", report)
        self.assertIn("1 live postings scanned", report)

    def test_run_by_hand_it_leaves_remotive_out(self):
        asked, report = self.run_report([])
        self.assertEqual(asked, ["RemoteOK", "boards"])
        self.assertIn("Remotive is read only by the daily run", report)

    def test_the_handed_postings_are_read_as_utf8_from_the_pipe(self):
        handed = [{"source": "Remotive", "title": "Café lead ✓", "company": "Harborline", "location": "Remote",
                   "salary_text": "", "description": "Zürich or remote", "ats_platform": ""}]
        self.assertEqual(market_report.jobs_from_stdin(io.BytesIO(json.dumps(handed, ensure_ascii=False).encode("utf-8"))),
                         handed)
        # the real pipe, as the daily run hands them over; any web request would fail at once
        env = dict(os.environ, KIT_SETTINGS_DIR=str(SETTINGS), PYTHONIOENCODING="utf-8",
                   HTTPS_PROXY="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9", NO_PROXY="")
        r = subprocess.run([sys.executable, str(AGENT / "market_report.py"), market_report.JOBS_STDIN_FLAG, "--dry-run"],
                           input=json.dumps(handed, ensure_ascii=False), capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        snaps = sorted(DATA.glob("Market_Snapshot_*.md"))
        self.assertIn("from today's daily run", snaps[-1].read_text(encoding="utf-8"))


# ---------------------------------------------------------------- We Work Remotely text

class WeWorkRemotely(unittest.TestCase):
    def setUp(self):
        reset_tracker()

    def test_the_saved_feed_shape_reads_and_is_marked(self):
        job = wwr_job()
        self.assertEqual(job["company"], "Lumenfold")
        self.assertEqual(job["title"], TITLE)
        self.assertTrue(job["url"].startswith("https://weworkremotely.com/remote-jobs/"))
        self.assertIn(CANARY, job["description"])
        self.assertTrue(board_feeds.keeps_no_text(job))
        self.assertTrue(board_feeds.text_not_kept("https://www.weworkremotely.com/remote-jobs/x"))
        self.assertFalse(board_feeds.text_not_kept("https://weworkremotely.com.example.net/x"))
        self.assertFalse(board_feeds.keeps_no_text(dict(job, url=BOARD_LINK, source="Company Site")))

    def test_scoring_with_quoting_off_keeps_none_of_its_words(self):
        job = wwr_job()
        board = dict(job, url=BOARD_LINK, source="Company Site")
        quoted = jsa.evaluate_job(board, None, today=TODAY)
        self.assertIn(CANARY, quoted["breakdown"])   # the check below would catch a quote
        result = jsa.evaluate_job(job, None, today=TODAY)
        for text in (result["breakdown"], fit_scoring.label_reason(result, TODAY), result["evidence"],
                     " ".join(result["reasons"]), " ".join(result.get("missing_minimums") or [])):
            self.assertNotIn(CANARY, text)
        self.assertIn("see the posting", result["breakdown"])
        self.assertTrue(fit_scoring.quoting_on())   # back on after the block

    def written(self, job):
        result = jsa.evaluate_job(job, None, today=TODAY)
        self.assertTrue(jsa.write_to_notion(job, result, "Clear", None))
        return next(p for p in pages().values() if p["properties"]["Job Posting"]["url"] == job["url"])

    def test_a_row_written_to_the_tracker_keeps_no_description(self):
        page = self.written(wwr_job())
        self.assertEqual(plain(page, "Posting Snapshot") or "", "")
        self.assertTrue(plain(page, "Score Breakdown").startswith(jsa.TEXT_NOT_KEPT_TAG))
        self.assertEqual(plain(page, "Role"), TITLE)
        self.assertEqual(plain(page, "Company"), "Lumenfold")
        self.assertNotIn(CANARY, json.dumps(page))
        board = self.written(dict(wwr_job(), url=BOARD_LINK, source="Company Site", id="gh-9100006"))
        self.assertIn(CANARY, plain(board, "Posting Snapshot"))   # a company's own posting keeps its text

    def test_the_daily_refresh_never_saves_its_text(self):
        job = wwr_job()
        add_row(job["url"])
        jsa.refresh_open_rows([job], {}, TODAY)
        page = next(iter(pages().values()))
        self.assertEqual(plain(page, "Posting Snapshot") or "", "")
        self.assertNotIn(CANARY, json.dumps(page))

    def test_a_rescore_reads_the_days_feed_in_memory(self):
        job = wwr_job()
        add_row(job["url"], breakdown="v4.0 score 60/100.")
        self.assertEqual(jsa.rescore_tracker(TODAY), 0)          # not in today's feed: the last score stands
        self.assertIn("v4.0 score 60/100.", plain(next(iter(pages().values())), "Score Breakdown"))
        jsa.OPEN_ROWS_CACHE = None
        jsa.remember_feed_text([job])
        self.assertEqual(jsa.rescore_tracker(TODAY), 1)
        page = next(iter(pages().values()))
        breakdown = plain(page, "Score Breakdown")
        self.assertTrue(breakdown.startswith(jsa.TEXT_NOT_KEPT_TAG), breakdown)
        self.assertIn(fit_scoring.RUBRIC_VERSION, breakdown)
        self.assertEqual(plain(page, "Posting Snapshot") or "", "")
        self.assertNotIn(CANARY, json.dumps(page))

    def test_text_an_older_version_saved_is_removed(self):
        old = wwr_job(canary=OLD_CANARY)["description"]
        open_id = add_row(WWR_OLD, snapshot=old, breakdown=f"v4.0 score 60/100. Required: '{OLD_CANARY} tooling'.")
        closed_id = add_row(WWR_CLOSED, status="Closed", snapshot=old, verdict="Poor fit",
                            label=f"Poor fit: Hybrid: \"...{OLD_CANARY} office...\" Scored 2026-11-01 by agent v4.4.")
        board_id = add_row(BOARD_LINK, snapshot=f"Board text with {BOARD_CANARY} in it.")
        self.assertEqual(jsa.forget_kept_text(TODAY), 2)
        rows = pages()
        self.assertNotIn(OLD_CANARY, json.dumps(rows))
        self.assertEqual(plain(rows[open_id], "Posting Snapshot") or "", "")
        self.assertTrue(plain(rows[open_id], "Score Breakdown").startswith(jsa.TEXT_NOT_KEPT_TAG))
        self.assertIn(fit_scoring.RUBRIC_VERSION, plain(rows[open_id], "Score Breakdown"))
        self.assertEqual(plain(rows[closed_id], "Posting Snapshot") or "", "")
        self.assertEqual(rows[closed_id]["properties"]["Status"]["status"]["name"], "Closed")
        self.assertEqual(rows[closed_id]["properties"]["Overall Verdict"]["select"]["name"], "Poor fit")
        self.assertIn("removed 2026-12-07", plain(rows[closed_id], "Score Breakdown"))
        self.assertIn("quoted the posting", plain(rows[closed_id], "Label Reason"))
        self.assertIn(BOARD_CANARY, plain(rows[board_id], "Posting Snapshot"))
        jsa.OPEN_ROWS_CACHE = None
        self.assertEqual(jsa.forget_kept_text(TODAY), 0)       # nothing left to remove

    def test_add_a_posting_keeps_the_link_not_the_text(self):
        job = wwr_job()
        with mock.patch.object(wizard, "check_public_url", lambda url, resolve=None: url):   # no lookup offline
            r = wizard.tracker_add({"url": job["url"], "text": jsa.clean_posting_text(job["description"]),
                                    "title": TITLE, "company": "Lumenfold"},
                                   fetch=lambda url: (_ for _ in ()).throw(AssertionError("opened " + url)))
        self.assertTrue(r["ok"], r)
        page = pages()[r["id"]]
        self.assertEqual(page["properties"]["Job Posting"]["url"], job["url"])
        self.assertEqual(plain(page, "Posting Snapshot") or "", "")
        self.assertNotIn(CANARY, json.dumps(page))
        self.assertNotIn(CANARY, json.dumps(r))


# ---------------------------------------------------------------- 429

class TooManyRequests(unittest.TestCase):
    def setUp(self):
        ats_tools.release_holds()
        self.addCleanup(ats_tools.release_holds)

    def test_a_429_puts_the_site_on_hold_for_the_run(self):
        asked = []

        def fake(url, **k):
            asked.append(url)
            return Resp(429) if "himalayas" in url else Resp(200, {"jobs": []})
        with self.assertRaises(ats_tools.RateLimited):
            ats_tools.request_with_retry(fake, "https://himalayas.app/jobs/api")
        self.assertTrue(ats_tools.held("himalayas.app"))
        with self.assertRaises(ats_tools.RateLimited):
            ats_tools.request_with_retry(fake, "https://himalayas.app/jobs/api?offset=100")
        self.assertEqual(len(asked), 1)                     # the second request was never sent
        self.assertEqual(ats_tools.request_with_retry(fake, "https://www.workingnomads.com/api/exposed_jobs/").status_code, 200)
        self.assertIsInstance(ats_tools.RateLimited("x"), requests.RequestException)

    def test_feeds_on_the_same_site_stop_with_one_line(self):
        asked, err = [], io.StringIO()
        feeds = ["https://weworkremotely.com/categories/remote-product-jobs.rss",
                 "https://weworkremotely.com/categories/remote-design-jobs.rss"]
        with mock.patch.object(board_feeds, "WWR_FEEDS", feeds), \
                mock.patch.object(requests, "get", lambda url, **k: asked.append(url) or Resp(429)), \
                contextlib.redirect_stderr(err):
            self.assertEqual(board_feeds.fetch_weworkremotely(), [])
        self.assertEqual(asked, feeds[:1])
        self.assertEqual(len([line for line in err.getvalue().splitlines() if "[warn]" in line]), 1, err.getvalue())

    def test_boards_on_a_site_on_hold_are_skipped_and_others_read(self):
        companies = [{"name": "Harborline", "platform": "greenhouse", "slug": "harborline"},
                     {"name": "Quillco", "platform": "greenhouse", "slug": "quillco"},
                     {"name": "Tessaway", "platform": "lever", "slug": "tessaway"}]
        asked, err = [], io.StringIO()

        def fake(url, **k):
            asked.append(url)
            return Resp(429) if "greenhouse" in url else Resp(200, [])
        with mock.patch.object(ats_tools, "CONFIRMED_COMPANIES", companies), \
                mock.patch.object(ats_tools, "load_found_boards", lambda: {"boards": [], "queue": []}), \
                mock.patch.object(requests, "get", fake), contextlib.redirect_stderr(err):
            self.assertEqual(ats_tools.fetch_all_confirmed(), [])
            with self.assertRaises(ats_tools.RateLimited):
                ats_tools.fetch_greenhouse("ferncastle")   # later in the run: not sent
        log = err.getvalue()
        self.assertIn("Harborline failed", log)
        self.assertIn("Quillco failed", log)
        self.assertIn("Tessaway: 0 postings", log)
        self.assertLessEqual(len([u for u in asked if "greenhouse" in u]), 2)
        self.assertFalse([u for u in asked if "ferncastle" in u])
        self.assertTrue(ats_tools.board_host_held())

    def test_details_stop_after_a_429_with_one_line(self):
        listing = {"content": [{"id": f"91000{i}", "name": TITLE, "location": {"remote": True}} for i in range(6)],
                   "totalFound": 6}
        asked, err = [], io.StringIO()

        def fake(url, **k):
            asked.append(url)
            return Resp(200, listing) if "?limit=" in url else Resp(429)
        with mock.patch.object(ats_tools, "DETAIL_TITLE_RE", re.compile(".")), \
                mock.patch.object(requests, "get", fake), contextlib.redirect_stderr(err):
            jobs = ats_tools.fetch_smartrecruiters("lumenfold")
        self.assertEqual(len(jobs), 6)                      # the listing stays, title-only
        self.assertEqual(err.getvalue().count("details stopped"), 1, err.getvalue())
        self.assertNotIn("detail for", err.getvalue())
        self.assertLessEqual(len(asked) - 1, ats_tools.DETAIL_WORKERS)

    def test_a_429_to_the_network_check_counts_as_online_and_holds_that_site(self):
        with mock.patch.object(jsa.requests, "get", lambda url, **k: Resp(429)):
            self.assertTrue(jsa.network_ok(urls=["https://boards-api.greenhouse.io/v1/boards"]))
        self.assertTrue(ats_tools.held("boards-api.greenhouse.io"))
        with self.assertRaises(ats_tools.RateLimited):
            ats_tools.fetch_greenhouse("harborline")

    def notion(self, answers):
        sleeps, answers = [], list(answers)
        with mock.patch.object(local_tracker, "_DATA", None), mock.patch.object(ats_tools.run_stats, "DRY_RUN", False), \
                mock.patch.object(ats_tools.time, "sleep", sleeps.append), contextlib.redirect_stderr(io.StringIO()):
            resp = ats_tools.request_with_retry(lambda url, **k: answers.pop(0),
                                                "https://api.notion.com/v1/pages/made-up-page", attempts=3)
        return resp, sleeps

    def test_notion_is_waited_out_then_tried_again(self):
        resp, sleeps = self.notion([Resp(429, headers={"Retry-After": "2"}), Resp(200, {})])
        self.assertEqual((resp.status_code, sleeps), (200, [2.0]))
        resp, sleeps = self.notion([Resp(429), Resp(429), Resp(200, {})])    # no Retry-After: 1s, then 2s
        self.assertEqual((resp.status_code, sleeps), (200, [1, 2]))
        self.assertFalse(ats_tools.held("api.notion.com"))

    def test_a_long_notion_wait_fails_the_call_instead(self):
        resp, sleeps = self.notion([Resp(429, headers={"Retry-After": "600"})])
        self.assertEqual((resp.status_code, sleeps), (429, []))
        resp, sleeps = self.notion([Resp(429, headers={"Retry-After": "120"}), Resp(200, {})])   # two minutes is waited
        self.assertEqual((resp.status_code, sleeps), (200, [120.0]))

    def hold_a_board(self):
        with self.assertRaises(ats_tools.RateLimited):
            ats_tools.request_with_retry(lambda url, **k: Resp(429), "https://api.lever.co/v0/postings/harborline")

    def test_a_lookup_while_a_board_is_on_hold_is_not_remembered(self):
        cache = {}
        self.assertIsNone(company_follow.find_board("Lumenfold", TITLE, cache=cache, today=TODAY,
                                                    fetch=lambda p, s: []))
        self.assertIn("lumenfold", json.dumps(cache).lower())           # without a hold, the miss is kept
        cache = {}
        self.hold_a_board()
        self.assertIs(company_follow.find_board("Lumenfold", TITLE, cache=cache, today=TODAY,
                                                fetch=lambda p, s: []), company_follow.LOOK_AGAIN)
        self.assertEqual(cache, {})
        with mock.patch.object(lead_resolver, "fetch_board", lambda p, s: []):
            r = lead_resolver.resolve("Lumenfold", TITLE, today=TODAY, cache=cache)
        self.assertEqual(r["status"], "no_board")
        self.assertEqual(cache, {})

    def test_a_queued_company_waits_while_a_board_is_on_hold(self):
        found = Path(TMP) / "found_boards.json"
        found.write_text(json.dumps({"boards": [], "queue": [{"company": "Lumenfold", "title": TITLE,
                                                               "url": "https://jobsite.example.com/listing/9100008"}]}))
        with mock.patch.object(ats_tools, "FOUND_BOARDS_FILE", found), \
                mock.patch.object(company_follow, "AUTO_FOLLOW", True), \
                mock.patch.object(lead_resolver, "save_board_cache", lambda c: None):
            self.hold_a_board()
            self.assertEqual(company_follow.process_queue(TODAY, fetch=lambda p, s: [], cache={}), [])
            self.assertEqual([q["company"] for q in company_follow.load()["queue"]], ["Lumenfold"])


# ---------------------------------------------------------------- whole runs

CHILD = textwrap.dedent(r'''
    import io, json, sys
    from contextlib import ExitStack, redirect_stdout
    from unittest import mock
    sys.path.insert(0, sys.argv[1])
    import job_search_agent as jsa, invariants, local_tracker
    assert jsa.TRACKER_MODE == "local" and jsa.NOTION_TOKEN == "local-tracker"
    wwr_xml, seed = sys.argv[2], json.loads(sys.argv[3])
    class R:
        def __init__(self, status=200, body=None, text=""):
            self.status_code, self.ok, self.body, self.text = status, status < 400, body, text
            self.content, self.headers = text.encode(), {}
        def json(self):
            if self.body is None: raise ValueError("no JSON")
            return self.body
        def raise_for_status(self):
            if self.status_code >= 400: raise RuntimeError(f"{self.status_code}")
    asked = []
    def fake_get(url, **kw):
        assert "api.notion.com" not in url, "Notion call reached the network"
        asked.append(url)
        if "weworkremotely.com" in url: return R(200, text=wwr_xml)
        if "remotive.com" in url: return R(200, {"jobs": []})
        if "himalayas.app" in url: return R(200, {"jobs": []})
        if "workingnomads.com" in url: return R(200, [])
        if "remoteok.com" in url: return R(200, [{"legal": "made-up notice"}])
        return R(404)
    def fake_post(url, **kw):
        raise AssertionError("unexpected POST to " + url)
    handed = []
    patches = [mock.patch.object(jsa, "fetch_all_confirmed", return_value=[]),
               mock.patch.object(jsa, "fetch_linkedin_alerts", return_value=[]),
               mock.patch.object(jsa, "screen_candidates", return_value=""),
               mock.patch.object(jsa, "notify"),
               mock.patch.object(jsa, "hours_since_last_full_run", return_value=1.0),
               mock.patch.object(jsa, "maybe_refresh_market_snapshot",
                                 lambda today, all_jobs=None: handed.append(len(all_jobs or []))),
               mock.patch.object(jsa.requests, "get", fake_get),
               mock.patch.object(jsa.requests, "post", fake_post),
               mock.patch.object(invariants, "run_after_agent")]
    for row in seed:
        local_tracker.handle("post", "https://api.notion.com/v1/pages",
                             {"json": {"parent": {"database_id": jsa.NOTION_DATABASE_ID}, "properties": row}})
    out = io.StringIO()
    with ExitStack() as st:
        for p in patches: st.enter_context(p)
        st.enter_context(redirect_stdout(out))
        jsa.main(quick=True)
        quick, asked[:] = list(asked), []
        jsa.main(quick=False)
    print(out.getvalue())
    print("ASKED " + json.dumps({"quick": quick, "full": asked, "handed": handed}))
    print("RUN_OK")
''')


class WholeRuns(unittest.TestCase):
    """A quick run, then a full run, as the scheduled runs would do them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="kit-site-terms-run-")
        settings = make_settings(cls.tmp)
        cls.data = Path(cls.tmp) / "data"
        old = wwr_job(canary=OLD_CANARY)["description"]

        def row(url, status, snapshot, label=""):
            props = {"Role": {"title": [{"text": {"content": TITLE}}]}, "Company": rt("Harborline"),
                     "Job Posting": {"url": url}, "Status": {"status": {"name": status}},
                     "Score Breakdown": rt("v4.0 score 60/100."), "Posting Snapshot": rt(snapshot),
                     "Overall Verdict": {"select": {"name": "Poor fit" if status == "Closed" else "Possible fit"}}}
            if label:
                props["Label Reason"] = rt(label)
            return props
        seed = [row(WWR_OLD, "Interested", old), row(BOARD_LINK, "Interested", f"Board text with {BOARD_CANARY}."),
                row(WWR_CLOSED, "Closed", old, f"Poor fit: Hybrid: \"...{OLD_CANARY}...\" Scored 2026-11-01 by agent v4.4.")]
        env = dict(os.environ, KIT_SETTINGS_DIR=str(settings))
        env.pop("NOTION_TOKEN", None)
        cls.proc = subprocess.run([sys.executable, "-c", CHILD, str(AGENT), wwr_xml(), json.dumps(seed)],
                                 capture_output=True, text=True, encoding="utf-8", env=env, timeout=170)
        line = next((x for x in cls.proc.stdout.splitlines() if x.startswith("ASKED ")), "ASKED {}")
        cls.asked = json.loads(line[len("ASKED "):])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self.assertIn("RUN_OK", self.proc.stdout, self.proc.stdout[-2000:] + self.proc.stderr[-3000:])

    def hosts(self, run):
        return [ats_tools._host(u) for u in self.asked[run]]

    def test_the_quick_run_asks_no_once_a_day_site(self):
        hosts = self.hosts("quick")
        for host in ("remotive.com", "himalayas.app", "weworkremotely.com"):
            self.assertNotIn(host, hosts)
        self.assertIn("remoteok.com", hosts)
        self.assertIn("www.workingnomads.com", hosts)

    def test_the_full_run_asks_each_once_a_day_site_once(self):
        hosts = self.hosts("full")
        self.assertEqual(hosts.count("remotive.com"), 1)
        self.assertEqual(hosts.count("himalayas.app"), 1)
        self.assertEqual(hosts.count("weworkremotely.com"), len(board_feeds.WWR_FEEDS))
        self.assertGreaterEqual(len(board_feeds.WWR_FEEDS), 1)
        self.assertEqual(len(self.asked["handed"]), 1)      # the skills watch gets the run's own postings

    def test_no_words_from_a_wwr_posting_are_kept_anywhere(self):
        apps = json.loads((self.data / "tracker" / "applications.json").read_text(encoding="utf-8"))["pages"]
        new = [p for p in apps.values() if "lumenfold" in p["properties"]["Job Posting"]["url"]]
        self.assertEqual(len(new), 1)                        # the posting was read and written
        self.assertEqual(plain(new[0], "Posting Snapshot") or "", "")
        found = []
        for f in self.data.rglob("*"):
            if not f.is_file():
                continue
            blobs = [f.read_bytes()]
            if f.suffix == ".zip":
                with zipfile.ZipFile(f) as z:
                    blobs += [z.read(n) for n in z.namelist()]
            for b in blobs:
                for word in (CANARY, OLD_CANARY):
                    if word.encode() in b:
                        found.append((str(f.relative_to(self.data)), word))
        self.assertEqual(found, [])
        for word in (CANARY, OLD_CANARY):
            self.assertNotIn(word, self.proc.stdout + self.proc.stderr)   # the run log is kept too
        board = [p for p in apps.values() if p["properties"]["Job Posting"]["url"] == BOARD_LINK]
        self.assertIn(BOARD_CANARY, plain(board[0], "Posting Snapshot"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
