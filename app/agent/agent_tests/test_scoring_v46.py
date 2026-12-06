"""Fit scoring v4.6: a years range counts from its low end, the optional firm
years line, and a company row nobody has researched.

(1) "7-10 years" asks for 7, not 10, so a range no longer reads as a miss the
    user doesn't have.
(2) fit_scoring.YEARS_FIRM_OVER (off by default): a posting asking for that
    many years or more over what the user can claim is Poor fit, capped with
    the two-miss rows and left open; under the line it stays one miss.
(3) A company row made on arrival and never researched scores as no research.
Runs as the test person in KIT_SETTINGS_DIR with made-up postings. No network.
    python3 app/agent/agent_tests/test_scoring_v46.py
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import person  # noqa: E402
import fit_scoring as fs  # noqa: E402


class Patch:
    """Set module attributes for one test and put them back after."""
    def __init__(self, mod, **values):
        self.mod, self.values, self.saved = mod, values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = getattr(self.mod, k)
            setattr(self.mod, k, v)

    def __exit__(self, *a):
        for k, v in self.saved.items():
            setattr(self.mod, k, v)


def field_words():
    """The words the person's YEARS_RE expects after "years of" (its first
    alternative), so the made-up postings read as the person's own field."""
    rx = person.criteria()["fit_scoring"]["YEARS_RE"]
    tail = rx.rsplit("(?:", 1)[-1]
    return tail.split("|")[0].replace("\\b", "").rstrip(")")


def years_text(years):
    return (f"Fully remote. Requirements: {years} years of {field_words()}. "
            "Base salary $150,000 to $170,000.")


CLAIM = int(person.criteria()["fit_scoring"]["YEARS_CLAIMABLE"])


class RangeLowEnd(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(fs.RUBRIC_VERSION, "v4.6")

    def test_range_counts_from_its_low_end(self):
        low, high = CLAIM, CLAIM + 4
        for sep in ("-", "–", " to "):
            text = years_text(f"{low}{sep}{high}")
            self.assertEqual(fs.missing_minimums(text), [], f"range with {sep!r} read as {high}")

    def test_a_plain_number_still_misses(self):
        text = years_text(f"{CLAIM + fs.YEARS_GRACE + 2}+")
        self.assertTrue(any("claimable" in m for m in fs.missing_minimums(text)))

    def test_a_range_above_the_claim_still_misses(self):
        low = CLAIM + fs.YEARS_GRACE + 1
        text = years_text(f"{low}-{low + 3}")
        miss = [m for m in fs.missing_minimums(text) if "claimable" in m]
        self.assertTrue(miss)
        self.assertTrue(miss[0].startswith(f"{low}+"), miss[0])

    def test_pay_figures_are_not_a_range(self):
        m = next(fs.YEARS_PM_RE.finditer(years_text("10+")))
        self.assertEqual(fs._years_asked("$150,000-" + years_text("10+"), m), 10)


class FirmYears(unittest.TestCase):
    def score(self, years):
        job = person.sample_job()
        return fs.score_posting(job["title"], years_text(years), 150000, {}, "Ferncastle",
                                age_days=10, remote_hint=True, salary_text=job["salary_text"])

    def test_off_by_default(self):
        self.assertFalse(person.criteria()["fit_scoring"].get("YEARS_FIRM_OVER"))
        with Patch(fs, YEARS_FIRM_OVER=None):
            r = self.score(f"{CLAIM + 9}+")
            self.assertFalse(r["firm_years"])

    def test_far_over_is_poor_fit_and_left_open(self):
        with Patch(fs, YEARS_FIRM_OVER=6):
            r = self.score(f"{CLAIM + 6}+")
            self.assertEqual(r["firm_years"], CLAIM + 6)
            self.assertEqual(r["verdict"], "Poor fit")
            self.assertLessEqual(r["score"], fs.MIN_CAP_TWO)
            self.assertFalse(r["hard_skip"])           # left open, not a hard rule
            self.assertIn("real miss", r["breakdown"])

    def test_under_the_line_is_one_miss(self):
        with Patch(fs, YEARS_FIRM_OVER=6):
            r = self.score(f"{CLAIM + 3}+")
            self.assertFalse(r["firm_years"])
            self.assertEqual(len(r["missing_minimums"]), 1)
            self.assertNotIn("years required", r.get("skip_why") or "")
            self.assertNotIn("real miss", r["breakdown"])

    def test_firm_years_is_never_a_stretch(self):
        with Patch(fs, YEARS_FIRM_OVER=6, STRETCH_PAY_MIN=100000, STRETCH_REMOTE_ONLY=False):
            r = self.score(f"{CLAIM + 7}+")
            self.assertFalse(r["stretch"])
            self.assertEqual(r["verdict"], "Poor fit")


class UnresearchedCompany(unittest.TestCase):
    def test_new_row_scores_as_no_research(self):
        made_on_arrival = {"name": "Quillco", "verdict": "Needs research", "remote_posture": "Unknown",
                           "risk": "Not researched", "pto": "Unknown", "health": "Unknown"}
        self.assertTrue(fs.company_unresearched(made_on_arrival))
        self.assertEqual(fs.company_score(made_on_arrival), (fs.UNRESEARCHED_COMPANY_PTS, fs.UNRESEARCHED_NOTE))

    def test_no_row_scores_as_no_research(self):
        self.assertEqual(fs.company_score({})[1], fs.UNRESEARCHED_NOTE)

    def test_any_research_counts(self):
        for researched in ({"last_researched": "2026-12-01"}, {"verdict": "Pursue"},
                           {"remote_posture": "Remote-first with offices"}, {"risk": "Low"},
                           {"pto": "Strong"}, {"health": "Weak"}):
            company = {"name": "Northwind", **researched}
            self.assertFalse(fs.company_unresearched(company), researched)
            self.assertNotEqual(fs.company_score(company)[1], fs.UNRESEARCHED_NOTE)


if __name__ == "__main__":
    unittest.main()
