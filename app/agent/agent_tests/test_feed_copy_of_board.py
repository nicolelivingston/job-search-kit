"""A feed copy of a posting the company's own board already carried is not
written as a new role.

The case: a board posting the agent saw weeks ago turned up on a job feed
under a new id. The main loop skipped the seen board id before it recorded
the company and title, so the feed copy passed as a new role: a row with the
feed's link, today as its posted date, no age deduction, at the top of the
list. Now the board posting stands in for it and goes through the same checks
as any posting; no row when it fails one.

No network: the whole run is faked, in dry-run mode (the smoke test's setup).
    python3 app/agent/agent_tests/test_feed_copy_of_board.py
"""
import io
import json
import logging
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import person                    # noqa: E402
import job_search_agent as jsa   # noqa: E402
import run_stats                 # noqa: E402
import invariants                # noqa: E402
import notion_q                  # noqa: E402

BOARD_URL = "https://job-boards.greenhouse.io/northwind/jobs/9173520846"
BOARD_ID = "gh-northwind-9173520846"
FEED_URL = "https://weworkremotely.com/remote-jobs/northwind-made-up-role"
FEED_ID = "wwr-" + FEED_URL


def board(**kw):
    job = person.sample_job(id=BOARD_ID, company="Northwind", url=BOARD_URL, source="Greenhouse:northwind",
                            published="2026-08-03", location="Remote, USA")
    job.update({"ats_platform": "greenhouse", "ats_slug": "northwind", "notion_page_id": None})
    job.update(kw)
    return job


def feed(**kw):
    job = person.sample_job(id=FEED_ID, company="Northwind", url=FEED_URL, source="We Work Remotely",
                            published="2026-11-20", location="Remote - Anywhere")
    job.update(kw)
    return job


def _fake_http(name):
    def fn(url, **kwargs):
        body = {"results": [], "has_more": False}
        if url.rstrip("/").endswith(f"/v1/databases/{jsa.NOTION_DATABASE_ID}"):
            body = {"properties": {k: {} for k in jsa.REQUIRED_APP_PROPERTIES}}
        return run_stats._FakeResponse(body)
    fn.__name__ = name
    return fn


def run(boards, feeds, seen):
    """One quick dry run. Returns (rows created, the log)."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        out = io.StringIO()
        with ExitStack() as stack:
            for p in (
                mock.patch.object(run_stats, "DRY_RUN", True),
                mock.patch.object(run_stats, "STATS_FILE", t / "stats.jsonl"),
                mock.patch.object(run_stats, "DRY_RUN_FILE", t / "writes.jsonl"),
                mock.patch.object(jsa, "NOTION_TOKEN", "x"),
                mock.patch.object(jsa, "SEEN_JOBS_FILE", t / "seen.json"),
                mock.patch.object(jsa, "STALE_MISS_FILE", t / "miss.json"),
                mock.patch.object(jsa, "load_history", return_value={}),
                mock.patch.object(jsa, "load_seen", return_value=seen),
                mock.patch.object(jsa, "save_history"),
                mock.patch.object(jsa, "fetch_remotive", return_value=[]),
                mock.patch.object(jsa, "fetch_remoteok", return_value=[]),
                mock.patch.object(jsa, "fetch_all_confirmed", return_value=boards),
                mock.patch.object(jsa, "fetch_board_feeds", return_value=feeds),
                mock.patch.object(jsa, "fetch_linkedin_alerts", return_value=[]),
                mock.patch.object(jsa, "check_notion_schema", return_value=True),
                mock.patch.object(jsa, "network_ok", return_value=True),
                mock.patch.object(jsa, "notify"),
                mock.patch.object(jsa.requests, "get", _fake_http("get")),
                mock.patch.object(jsa.requests, "post", _fake_http("post")),
                mock.patch.object(jsa.requests, "patch", _fake_http("patch")),
                mock.patch.object(notion_q, "SNAPSHOT_FILE", t / "snap.md"),
                mock.patch.object(invariants, "run_after_agent"),
            ):
                stack.enter_context(p)
            stack.enter_context(redirect_stdout(out))
            stack.enter_context(redirect_stderr(out))
            handler = logging.StreamHandler(out)
            logging.getLogger().addHandler(handler)
            try:
                jsa.main(quick=True)
            finally:
                logging.getLogger().removeHandler(handler)
        writes = ([json.loads(l) for l in (t / "writes.jsonl").read_text().splitlines()]
                  if (t / "writes.jsonl").exists() else [])
        rows = [w["payload"]["properties"] for w in writes
                if w["url"].endswith("/v1/pages")
                and w["payload"].get("parent", {}).get("database_id") == jsa.NOTION_DATABASE_ID]
        return rows, out.getvalue()


def text(prop):
    return "".join(x.get("text", {}).get("content", "") for x in (prop or {}).get("rich_text", []))


class FeedCopy(unittest.TestCase):
    def test_the_board_posting_stands_in_for_its_feed_copy(self):
        seen = {BOARD_ID}
        rows, log = run([board()], [feed()], seen)
        self.assertEqual(len(rows), 1, log[-2000:])
        row = rows[0]
        self.assertEqual(row["Job Posting"]["url"], BOARD_URL)
        self.assertEqual(row["Posted Date"]["date"]["start"], "2026-08-03")   # the board's date, not the feed's
        self.assertIn("We Work Remotely", text(row.get("Notes")))
        self.assertTrue({BOARD_ID, FEED_ID} <= seen, seen)

    def test_the_board_postings_own_result_stands(self):
        seen = {BOARD_ID}
        rows, log = run([board(location="Toronto, Canada")], [feed()], seen)
        self.assertEqual(rows, [])
        self.assertIn(FEED_ID, seen)

    def test_judged_in_the_same_run_writes_one_row(self):
        seen = set()
        rows, log = run([board()], [feed()], seen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Job Posting"]["url"], BOARD_URL)
        self.assertIn("its result stands", log)

    def test_another_company_with_the_same_title_is_its_own_role(self):
        seen = {BOARD_ID}
        rows, log = run([board()], [feed(company="Harborline", id="wwr-harborline-1",
                                         url="https://weworkremotely.com/remote-jobs/harborline-made-up-role")], seen)
        self.assertEqual([r["Company"]["rich_text"][0]["text"]["content"] for r in rows], ["Harborline"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
