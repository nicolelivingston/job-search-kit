"""Research spend on a Tier C row is judged by dates.

A daily-refresh screen's text is kept on purpose when a rescore later drops
the row to the lowest tier, so any screen on a Tier C row read as spend. The
run report now names a row only when its screen is dated on or after the day
the row went to Tier C, which it learns from a small file of tier dates
(tier_since.json in the data folder). No tier date, no flag. Made-up rows.
No network.
    python3 app/agent/agent_tests/test_tier_c_screen.py
"""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import invariants          # noqa: E402
import fit_scoring as fs   # noqa: E402

TIER_A, TIER_C = fs.TIER_NAMES["A"], fs.TIER_NAMES["C"]
ROW_ID = "00000000-0000-4000-8000-000000000501"
LABEL = ("Poor fit (missing 3 required): \"experience keeping a forklift fleet maintenance log\". "
         "Qualifications screened 2026-11-02 by daily refresh: passes scheduling; fails the fleet log. "
         "Agent label before screening: Strong fit: meets every stated requirement. Tier A, 76/100.")


def row(tier, label):
    return {"id": ROW_ID, "company": "Harborline", "role": "Scheduling Lead", "status": "Interested",
            "verdict": "Poor fit", "tier": tier, "label": label, "pay_basis": "Base", "posted": "2026-09-24",
            "verified": "2026-11-26", "health": None, "applied": None, "drafting_started": None,
            "resume_versions": None, "override": None, "outcome": None, "score": 4.9, "url": None,
            "created": "2026-11-01", "created_at": "2026-11-01T10:00:00.000Z", "edited": "2026-11-26",
            "edited_by": None, "breakdown": f"{fs.RUBRIC_VERSION} score 49/100. Tier C."}


def spend(findings):
    return [t for _lv, t in findings if "spend on a C" in t]


class TierDates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "tier_since.json"

    def since(self, rows, day):
        return invariants.update_tier_since(rows, day, self.path)

    def test_the_whole_sequence(self):
        # screened at A on Nov 2, dropped to C on Nov 26: the old screen is not spend
        first = row(TIER_C, LABEL)
        since = self.since([first], date(2026, 11, 26))
        self.assertEqual(since[ROW_ID], {"tier": TIER_C, "since": "2026-11-26"})
        self.assertEqual(spend(invariants.check_rows([first], [], [], date(2026, 11, 26), tier_since=since)), [])

        # screened again on Nov 27 while already C: that one is spend
        later = row(TIER_C, LABEL + " Qualifications screened 2026-11-27 by daily refresh: fails two.")
        since = self.since([later], date(2026, 11, 28))
        self.assertEqual(since[ROW_ID]["since"], "2026-11-26")           # the date holds while the tier holds
        found = spend(invariants.check_rows([later], [], [], date(2026, 11, 28), tier_since=since))
        self.assertEqual(len(found), 1, found)
        self.assertIn("screened by the daily refresh on 2026-11-27, after it went to Tier C on 2026-11-26", found[0])

        # back up on Nov 29, down again on Nov 30: the Nov 27 screen came before this drop
        since = self.since([row(TIER_A, LABEL)], date(2026, 11, 29))
        self.assertEqual(since[ROW_ID], {"tier": TIER_A, "since": "2026-11-29"})
        down = row(TIER_C, later["label"])
        since = self.since([down], date(2026, 11, 30))
        self.assertEqual(spend(invariants.check_rows([down], [], [], date(2026, 11, 30), tier_since=since)), [])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))[ROW_ID]["since"], "2026-11-30")

        # a row that closes drops out of the file
        self.assertNotIn(ROW_ID, self.since([], date(2026, 12, 1)))

    def test_no_tier_date_is_never_flagged_on_a_guess(self):
        later = row(TIER_C, LABEL + " Qualifications screened 2026-11-27 by daily refresh: fails two.")
        self.assertEqual(spend(invariants.check_rows([later], [], [], date(2026, 11, 28), tier_since={})), [])
        self.assertEqual(spend(invariants.check_rows([later], [], [], date(2026, 11, 28))), [])

    def test_a_damaged_file_starts_over_and_never_raises(self):
        self.path.write_text("{not json", encoding="utf-8")
        since = self.since([row(TIER_C, LABEL)], date(2026, 11, 26))
        self.assertEqual(since[ROW_ID]["since"], "2026-11-26")
        self.path.write_text('["a list"]', encoding="utf-8")
        self.assertEqual(self.since([row(TIER_C, LABEL)], date(2026, 11, 27))[ROW_ID]["since"], "2026-11-27")
        missing = Path(self.tmp.name) / "no-such-folder" / "tier_since.json"
        self.assertIn(ROW_ID, invariants.update_tier_since([row(TIER_C, LABEL)], date(2026, 11, 26), missing))

    def test_the_file_lives_in_the_data_folder(self):
        self.assertEqual(invariants.TIER_SINCE_FILE.name, "tier_since.json")
        self.assertEqual(invariants.TIER_SINCE_FILE.parent, invariants.STATE_FILE.parent)


if __name__ == "__main__":
    unittest.main(verbosity=1)
