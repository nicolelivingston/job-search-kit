"""Every fetch path honors the board budget and the source budget.

The case: one hanging board used to hold a run for many times its own budget,
because the budget was one deadline for the whole batch (the per-board budget
times the number of batches). Enough hanging boards to fill every worker slot
would have lost every board queued behind them. A few fetchers also kept a
60-second timeout and three attempts after the shared settings came in.

Budgets are scaled down so the suite stays fast: 1 second stands in for the
90-second board budget. No network: boards and sources are fakes, and
requests is stubbed.
    python3 app/agent/agent_tests/test_fetch_budget.py
"""
import io
import sys
import threading
import time
import unittest
from contextlib import ExitStack, redirect_stderr
from pathlib import Path
from unittest import mock

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import ats_tools                 # noqa: E402
import board_feeds               # noqa: E402
import job_search_agent as jsa   # noqa: E402

BUDGET, MARGIN = 1.0, 1.0
N_BOARDS = 40
HANG = 30
release = threading.Event()        # set at the end so the fake hangs unwind


def fake_boards(hanging):
    boards = [{"name": f"Board {i:03d}", "platform": "fake", "slug": f"b{i}"} for i in range(N_BOARDS)]
    for i in hanging:
        boards[i]["name"] = f"Hanging {i:03d}"
        boards[i]["slug"] = "hang"
    return boards


def fake_fetch(slug):
    if slug == "hang":
        release.wait(HANG)
        return []
    return [{"id": f"fake-{slug}", "title": "Senior Product Manager", "company": slug, "url": f"https://x.test/{slug}"}]


def run_boards(hanging, stage=None):
    err = io.StringIO()
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(ats_tools, "followed_companies", lambda: fake_boards(hanging)))
        stack.enter_context(mock.patch.dict(ats_tools.FETCHERS, {"fake": fake_fetch}))
        stack.enter_context(mock.patch.object(ats_tools, "FETCH_SOURCE_BUDGET", BUDGET))
        if stage is not None:
            stack.enter_context(mock.patch.object(ats_tools, "FETCH_STAGE_BUDGET", stage))
        stack.enter_context(redirect_stderr(err))
        t0 = time.time()
        jobs = ats_tools.fetch_all_confirmed()
        return jobs, time.time() - t0, err.getvalue()


class Budgets(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        release.set()

    def test_one_hanging_board(self):
        jobs, took, log = run_boards(hanging=[N_BOARDS - 5])
        self.assertLessEqual(took, BUDGET + MARGIN)
        self.assertEqual(len(jobs), N_BOARDS - 1)
        self.assertIn(f"Hanging {N_BOARDS - 5:03d} failed", log)
        self.assertIn("abandoned", log)

    def test_every_worker_slot_hanging(self):
        jobs, took, log = run_boards(hanging=list(range(ats_tools.FETCH_WORKERS)))
        self.assertLessEqual(took, BUDGET + MARGIN)
        self.assertEqual(len(jobs), N_BOARDS - ats_tools.FETCH_WORKERS)

    def test_every_board_hanging_ends_at_the_stage_budget(self):
        stage = 3.0
        jobs, took, log = run_boards(hanging=list(range(N_BOARDS)), stage=stage)
        self.assertLessEqual(took, stage + MARGIN)
        self.assertEqual(jobs, [])
        self.assertEqual(log.count(" failed: "), N_BOARDS)

    def test_a_hanging_source(self):
        def hanging_source():
            release.wait(HANG)
            return []
        err = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(ats_tools, "FETCH_STAGE_BUDGET", BUDGET))
            stack.enter_context(mock.patch.object(jsa, "fetch_remotive", hanging_source))
            stack.enter_context(mock.patch.object(jsa, "fetch_remoteok", lambda: [{"id": "rok-1"}]))
            stack.enter_context(mock.patch.object(jsa, "fetch_all_confirmed", lambda: [{"id": "gh-1"}, {"id": "gh-2"}]))
            stack.enter_context(mock.patch.object(jsa, "fetch_board_feeds", lambda: [{"id": "wwr-1"}]))
            stack.enter_context(mock.patch.object(jsa, "fetch_linkedin_alerts", lambda: []))
            stack.enter_context(redirect_stderr(err))
            t0 = time.time()
            all_jobs = jsa.fetch_all_sources()
            took = time.time() - t0
        self.assertLessEqual(took, BUDGET + MARGIN)
        self.assertEqual([j["id"] for j in all_jobs], ["rok-1", "gh-1", "gh-2", "wwr-1"])
        self.assertEqual(ats_tools.FETCH_STAGE_BUDGET, 600)

    def test_run_concurrently_keeps_its_contract(self):
        slow_done = threading.Event()

        def slow():
            time.sleep(0.6)
            slow_done.set()
            return "late"
        res = ats_tools.run_concurrently([("a", lambda: 1), ("slow", slow), ("boom", lambda: 1 / 0), ("b", lambda: 2)],
                                         workers=2, budget=0.2, label="board")
        self.assertEqual(list(res), ["a", "slow", "boom", "b"])
        self.assertEqual((res["a"][0], res["a"][2], res["b"][0]), (1, None, 2))
        self.assertIsInstance(res["boom"][2], ZeroDivisionError)
        self.assertIsNone(res["slow"][0])
        self.assertIsInstance(res["slow"][2], TimeoutError)
        slow_done.wait(2)
        time.sleep(0.05)
        self.assertIsNone(res["slow"][0])   # its late answer doesn't replace the timeout


class SharedTimeout(unittest.TestCase):
    def test_every_fetch_path_uses_the_shared_settings(self):
        calls = []

        def stub(url, **kwargs):
            calls.append((url, kwargs.get("timeout")))
            raise requests.exceptions.ReadTimeout("stubbed")
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(requests, "get", stub))
            stack.enter_context(mock.patch.object(requests, "post", stub))
            stack.enter_context(mock.patch("time.sleep", lambda s: None))
            stack.enter_context(redirect_stderr(io.StringIO()))
            stack.enter_context(mock.patch.object(jsa.logger, "warning", lambda *a, **k: None))
            for fn in (jsa.fetch_remotive, jsa.fetch_remoteok, board_feeds.fetch_weworkremotely,
                       board_feeds.fetch_himalayas, board_feeds.fetch_working_nomads,
                       lambda: ats_tools.fetch_workday("acme", "wd1", "External")):
                try:
                    fn()
                except requests.RequestException:
                    pass
        self.assertTrue(calls)
        self.assertEqual({t for _u, t in calls}, {ats_tools.FETCH_TIMEOUT}, calls)


if __name__ == "__main__":
    unittest.main(verbosity=2)
