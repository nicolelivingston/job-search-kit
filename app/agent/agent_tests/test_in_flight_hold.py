"""No refresh screen at a company with an application in flight.

A refresh that reads the user's open rows skips a company where the user has
an application in flight (Status Applied or Interviewing). The invariants
warn when an open row there carries a refresh screen ("Qualifications
screened <date>") dated on or after the day the user applied. Made-up rows
only. No network.
    python3 app/agent/agent_tests/test_in_flight_hold.py
"""
import sys
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fit_scoring as fs  # noqa: E402
import invariants  # noqa: E402


def open_row(company="Ledgerly", label="", status="Interested", role="Senior Analyst"):
    return {"id": "r-" + role, "company": company, "role": role, "status": status, "verdict": "Possible fit",
            "tier": "B - light refresh", "label": label, "pay_basis": "Base",
            "breakdown": f"{fs.RUBRIC_VERSION} score 60/100", "posted": "2026-11-20", "verified": None,
            "health": None, "applied": None, "drafting_started": None, "resume_versions": None,
            "override": "", "outcome": None, "score": 6.0, "url": None, "created": "2026-11-20",
            "created_at": "2026-11-20T10:00:00.000Z", "edited": "", "edited_by": None}


def applied(company="Ledgerly", status="Applied", on="2026-11-25"):
    return {"company": company, "role": "Analyst", "status": status, "applied": on,
            "drafting_started": "2026-11-24", "resume_versions": 1}


def warnings(open_rows, applied_rows):
    out = invariants.check_rows(open_rows, applied_rows, [], date(2026, 12, 1))
    return [t for _, t in out if "in flight" in t]


class InFlightHold(unittest.TestCase):
    def test_a_screen_after_applying_warns(self):
        w = warnings([open_row(label="Qualifications screened 2026-11-27: meets the stated minimums.")], [applied()])
        self.assertEqual(len(w), 1)
        self.assertIn("2026-11-27", w[0])
        self.assertIn("applied 2026-11-25", w[0])

    def test_interviewing_counts_and_company_names_match_loosely(self):
        w = warnings([open_row(company="  ledgerly ", label="Qualifications screened 2026-11-30.")],
                     [applied(company="Ledgerly", status="Interviewing")])
        self.assertEqual(len(w), 1)

    def test_a_screen_before_applying_is_history(self):
        self.assertEqual(warnings([open_row(label="Qualifications screened 2026-11-21.")], [applied()]), [])

    def test_no_application_in_flight_no_warning(self):
        self.assertEqual(warnings([open_row(label="Qualifications screened 2026-11-27.")],
                                  [applied(status="Rejected")]), [])
        self.assertEqual(warnings([open_row(company="Northwind", label="Qualifications screened 2026-11-27.")],
                                  [applied()]), [])

    def test_the_in_flight_row_itself_is_not_flagged(self):
        self.assertEqual(warnings([open_row(status="Applied", label="Qualifications screened 2026-11-27.")],
                                  [applied()]), [])


if __name__ == "__main__":
    unittest.main()
