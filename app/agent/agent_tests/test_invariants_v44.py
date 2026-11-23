"""Invariant fixes: duplicate rows listed with every full row id, a row the
user closed by hand is not the agent's close, a small board that stays empty
is noted, and a failure email that didn't send is retried on the next run.
Also: the tracker snapshot ends each row with its full row id.

All made-up rows; no network.
    python3 app/agent/agent_tests/test_invariants_v44.py
"""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import invariants                # noqa: E402
import job_search_agent as jsa   # noqa: E402
import fit_scoring as fs         # noqa: E402
import notion_q                  # noqa: E402

TODAY = date(2026, 11, 22)
IDS = ["00000000-0000-4000-8000-000000000301", "00000000-0000-4000-8000-000000000302",
       "00000000-0000-4000-8000-000000000303"]


def row(pid, created, **kw):
    r = {"id": pid, "company": "Harborline", "role": "Senior Product Manager", "status": "Interested",
         "verdict": "Possible fit", "tier": fs.TIER_NAMES["B"], "label": "", "pay_basis": "Base",
         "posted": "2026-11-18", "verified": None, "health": None, "applied": None, "drafting_started": None,
         "resume_versions": None, "override": None, "outcome": None, "score": 6.1, "url": None,
         "created": created[:10], "created_at": created, "edited": "2026-11-22", "edited_by": None,
         "breakdown": f"{fs.RUBRIC_VERSION} score 61/100. Tier B."}
    r.update(kw)
    return r


class Duplicates(unittest.TestCase):
    def test_one_line_per_group_with_every_full_id_oldest_first(self):
        rows = [row(IDS[2], "2026-11-20T16:05:00.000Z"), row(IDS[0], "2026-11-20T13:06:00.000Z"),
                row(IDS[1], "2026-11-20T14:00:00.000Z")]
        fails = [t for lv, t in invariants.check_rows(rows, [], [], TODAY) if "duplicate" in t]
        self.assertEqual(fails, ["duplicate open rows (3): Harborline, Senior Product Manager: "
                                 + ", ".join(IDS) + " (oldest first)"])


class ClosedByHand(unittest.TestCase):
    def test_only_the_agents_close_is_a_failure(self):
        url = "https://job-boards.greenhouse.io/harborline/jobs/9158204713"
        key = jsa.posting_key(url)
        mine = row(IDS[0], "2026-11-01T10:00:00.000Z", status="Closed", url=url, edited_by="user-1")
        agent = row(IDS[1], "2026-11-01T10:00:00.000Z", status="Closed", url=url, edited_by="agent-1",
                    role="Staff Product Manager")
        found = [t for _lv, t in invariants.check_rows([], [], [mine, agent], TODAY, fetched_keys={key},
                                                       covered_boards=set(), agent_id="agent-1")]
        live = [t for t in found if "still live" in t]
        self.assertEqual(live, ["closed today while still live on its board: Harborline, Staff Product Manager"])
        # with no agent id known (a local tracker), every close is checked, as before
        found = [t for _lv, t in invariants.check_rows([], [], [mine], TODAY, fetched_keys={key}, covered_boards=set())]
        self.assertTrue([t for t in found if "still live" in t])

    def test_local_tracker_has_no_agent_id(self):
        with mock.patch.object(jsa, "TRACKER_MODE", "local"):
            self.assertIsNone(invariants.agent_user_id())


class SmallBoard(unittest.TestCase):
    def log(self, days, count):
        lines = []
        for d in days:
            lines.append(f"=== Run started 2026-11-{d:02d}T08:00:00 ===")
            lines.append(f"  Quillco: {count(d)} postings")
        return "\n".join(lines) + "\n"

    def test_a_small_board_dark_for_two_weeks_is_a_warn(self):
        text = self.log(range(1, 23), lambda d: 2 if d <= 5 else 0)
        found = invariants.board_health(text, TODAY, [{"name": "Quillco"}])
        self.assertEqual([lv for lv, _t in found], ["WARN"], found)
        self.assertIn("small board has shown no postings for 17 days", found[0][1])

    def test_not_yet(self):
        text = self.log(range(1, 23), lambda d: 2 if d <= 12 else 0)
        self.assertEqual(invariants.board_health(text, TODAY, [{"name": "Quillco"}]), [])

    def test_a_hand_check_quiets_it(self):
        text = self.log(range(1, 23), lambda d: 2 if d <= 5 else 0)
        self.assertEqual(invariants.board_health(text, TODAY, [{"name": "Quillco", "zero_ok": "2026-11-20"}]), [])


class EmailRetry(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name, val in (("PENDING_FILE", self.tmp / "pending.json"), ("STATE_FILE", self.tmp / "state.json")):
            p = mock.patch.object(invariants, name, val)
            p.start()
            self.addCleanup(p.stop)
        for name, val in (("GMAIL_ADDRESS", "user@example.com"), ("GMAIL_APP_PASSWORD", "test-only")):
            p = mock.patch.object(jsa, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_a_failed_send_is_kept_and_sent_next_run(self):
        fails = ["duplicate open rows (2): Ledgerly, Senior Product Manager: a, b (oldest first)"]
        with mock.patch.object(invariants, "_send_failure_email", return_value="Server not connected"):
            self.assertFalse(invariants.email_if_new(fails, TODAY))
        pending = json.loads(invariants.PENDING_FILE.read_text())
        self.assertEqual((pending["day"], pending["fails"]), (TODAY.isoformat(), fails))
        self.assertEqual(set(pending), {"day", "fails", "error", "failed_at"})   # finished lines, no row data
        with mock.patch.object(invariants, "_send_failure_email", return_value="still down"):
            self.assertFalse(invariants.retry_pending_email())
        self.assertTrue(invariants.PENDING_FILE.exists())
        sent = []
        with mock.patch.object(invariants, "_send_failure_email", side_effect=lambda f, note="": sent.append(note)):
            self.assertTrue(invariants.retry_pending_email())
        self.assertIn("Delayed", sent[0])
        self.assertFalse(invariants.PENDING_FILE.exists())
        self.assertEqual(json.loads(invariants.STATE_FILE.read_text())["fails"], fails)
        self.assertFalse(invariants.retry_pending_email())   # nothing left to send

    def test_a_sent_email_clears_the_pending_file(self):
        invariants.PENDING_FILE.write_text(json.dumps({"day": "2026-11-21", "fails": ["x"]}))
        with mock.patch.object(invariants, "_send_failure_email", return_value=None):
            self.assertTrue(invariants.email_if_new(["y"], TODAY))
        self.assertFalse(invariants.PENDING_FILE.exists())


class SnapshotIds(unittest.TestCase):
    def page(self, pid, company, status="Interested", applied=None):
        props = {"Company": {"type": "rich_text", "rich_text": [{"plain_text": company}]},
                 "Role": {"type": "title", "title": [{"plain_text": "Senior Product Manager"}]},
                 "Status": {"type": "status", "status": {"name": status}}}
        if applied:
            props["Date Applied"] = {"type": "date", "date": {"start": applied}}
        return {"id": pid, "created_time": "2026-11-20T15:00:00.000Z", "last_edited_time": "2026-11-20T15:00:00.000Z",
                "url": None, "properties": props}

    def test_every_row_shows_its_full_id(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.object(notion_q, "SNAPSHOT_FILE", tmp / "snap.md"):
            text = notion_q.write_snapshot(open_pages=[self.page(p, "Harborline") for p in IDS],
                                           sent_pages=[self.page("00000000-0000-4000-8000-000000000399", "Acme",
                                                                 "Rejected", "2026-11-01")])
        for pid in IDS + ["00000000-0000-4000-8000-000000000399"]:
            self.assertIn(pid, text)
        self.assertEqual(len({l for l in text.splitlines() if "Harborline" in l}), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
