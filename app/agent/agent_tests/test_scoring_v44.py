"""Fit scoring v4.4. Runs as the test person in KIT_SETTINGS_DIR with made-up
postings. No network.
    python3 app/agent/agent_tests/test_scoring_v44.py

(1) The tier follows the final score, after the age deduction; the fit label
    still isn't changed by age.
(2) A people-manager match the posting negates ("no direct reports") is set
    aside; player-coach roles and a team that reports to you count.
(3) "First line of defense" is risk wording, never a word from the
    excluded-industries list.
(4) Stretch rows (fit_scoring.STRETCH) and (5) the lane bonus
    (fit_scoring.LANE), both off by default.
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import person  # noqa: E402
import fit_scoring as fs  # noqa: E402
import job_search_agent as jsa  # noqa: E402


def score(text=None, age=20, salary=None, remote=True, title=None, company=None, **job_changes):
    job = person.sample_job(**job_changes)
    salary = salary if salary is not None else int(fs.PAY_TARGET) + 10000
    return fs.score_posting(title or job["title"], text if text is not None else job["description"], salary,
                            company or {}, "Ledgerly", age_days=age, remote_hint=remote,
                            salary_text=job["salary_text"])


def has_rule(code):
    return any(r[0] == code for r in fs.HARD_RULES)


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


class TierFollowsTheFinalScore(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(fs.RUBRIC_VERSION, "v4.4")

    def test_an_old_posting_takes_the_tier_its_score_earns(self):
        fresh = score(age=20)
        for age in (45, 75, 120, 400):
            old = score(age=age)
            self.assertEqual(old["verdict"], fresh["verdict"], age)       # age never changes the label
            want = "A" if old["score"] >= 70 else ("B" if old["score"] >= 50 else "C")
            self.assertEqual(old["tier"], want, (age, old["breakdown"]))
            if old["tier"] != fresh["tier"]:
                self.assertIn(f"Tier {fresh['tier']} before", old["breakdown"])

    def test_a_score_that_drops_under_a_tier_line_drops_a_tier(self):
        # level points shifted so the made-up posting scores 75 when fresh:
        # Tier A, then 15 off at 120 days is 60, Tier B
        base = score(age=20)
        self.assertFalse(base["hard_skip"], base["breakdown"])
        shift = 75 - base["score"]
        real = fs.level_score
        with Patch(fs, level_score=lambda title: real(title) + shift):
            fresh, old = score(age=20), score(age=120)
        self.assertEqual((fresh["score"], fresh["tier"]), (75, "A"), fresh["breakdown"])
        self.assertEqual((old["score"], old["tier"]), (60, "B"), old["breakdown"])
        self.assertEqual(old["verdict"], fresh["verdict"])
        self.assertIn("Tier A before; the tier is set after the age deduction.", old["breakdown"])

    def test_the_invariant_allows_an_aged_strong_fit(self):
        import invariants
        row = {"id": "00000000-0000-4000-8000-000000000101", "company": "Ledgerly", "role": "Senior Product Manager",
               "status": "Interested", "verdict": "Strong fit", "tier": fs.TIER_NAMES["B"], "label": "",
               "pay_basis": "Base", "posted": "2026-06-01", "verified": None, "health": None, "applied": None,
               "drafting_started": None, "resume_versions": None, "override": None, "outcome": None,
               "score": 6.2, "url": None, "created": "2026-06-01", "edited": "2026-11-20",
               "breakdown": f"{fs.RUBRIC_VERSION} score 62/100 = ... - stale 15 after caps (open over 3 months). Tier B."}
        from datetime import date
        msgs = [t for _lv, t in invariants.check_rows([row], [], [], date(2026, 11, 22))]
        self.assertFalse([m for m in msgs if "Strong fit on a" in m], msgs)
        row["breakdown"] = f"{fs.RUBRIC_VERSION} score 62/100. Tier B."
        msgs = [t for _lv, t in invariants.check_rows([row], [], [], date(2026, 11, 22))]
        self.assertTrue([m for m in msgs if "Strong fit on a" in m], msgs)


class PeopleManagerWording(unittest.TestCase):
    def setUp(self):
        if not has_rule("people-manager"):
            self.skipTest("this person is open to managing people (no people-manager rule)")

    def screen(self, line):
        job = person.sample_job()
        return fs.hard_screen(job["title"], job["description"] + " " + line, remote_hint=True)

    def test_negated_wording_is_not_a_people_manager_role(self):
        for line in ("This role has no direct reports.",
                     "You will not have direct reports in this role.",
                     "This is an individual contributor role without direct reports.",
                     "People management is not required.",
                     "Direct reports: none."):
            v, reasons = self.screen(line)
            self.assertFalse([r for r in reasons if r.startswith("People-manager")], (line, reasons))

    def test_plain_wording_still_counts(self):
        for line in ("You will have four direct reports.",
                     "Lead as a player-coach while you grow the team.",
                     "This is a player coach role.",
                     "A team of four analysts reporting to you."):
            v, reasons = self.screen(line)
            self.assertEqual(v, "skip", (line, reasons))
            self.assertTrue([r for r in reasons if r.startswith("People-manager")], (line, reasons))

    def test_a_no_in_another_sentence_changes_nothing(self):
        v, reasons = self.screen("No relocation needed. You will have direct reports.")
        self.assertEqual(v, "skip", reasons)


class LineOfDefense(unittest.TestCase):
    def test_risk_wording_is_not_the_industry(self):
        rx = fs._rx("defense")
        with Patch(fs, EXCLUDED_INDUSTRY_RE=rx), Patch(jsa, EXCLUDE_KEYWORDS=["defense"]):
            job = person.sample_job()
            for line in ("You will partner with the first line of defense on risk appetite.",
                         "Familiar with the three lines of defense model.",
                         "Work with second-line-of-defence partners."):
                text = job["description"] + " " + line
                v, reasons = fs.hard_screen(job["title"], text, remote_hint=True)
                self.assertFalse([r for r in reasons if "hard no" in r], (line, reasons))
                self.assertIsNone(jsa.excluded_industry_word(text), line)
            # real defense work still counts, in both places
            text = job["description"] + " Build software for defense agencies."
            v, reasons = fs.hard_screen(job["title"], text, remote_hint=True)
            self.assertEqual(v, "skip", reasons)
            self.assertEqual(jsa.excluded_industry_word(text), "defense")


class Stretch(unittest.TestCase):
    TEXT = ("Fully remote. Requirements: {years}+ {label}. "
            "Required: experience with mainframe batch scheduling. Required: a current forklift license. "
            "Base salary ${low:,} to ${high:,}.")

    def posting(self, pay):
        c = person.criteria()["fit_scoring"]
        years = min(5, int(c.get("YEARS_CLAIMABLE") or 5))
        return self.TEXT.format(years=years, label=c.get("YEARS_LABEL", "years of experience"),
                                low=pay, high=pay + 20000)

    def two_misses(self, pay, remote=True):
        # two made-up minimums the person can't claim; level points shifted so
        # the posting scores 60 before the cap for every test person
        fam = [("Mainframe batch scheduling", fs._rx("mainframe batch scheduling")),
               ("Forklift license", fs._rx("forklift license"))]
        real = fs.level_score
        with Patch(fs, MINIMUM_FAMILIES=list(fs.MINIMUM_FAMILIES) + fam):
            first = score(self.posting(pay), salary=pay, remote=remote)
            shift = 60 - first["score_uncapped"]
            with Patch(fs, level_score=lambda title: real(title) + shift):
                return score(self.posting(pay), salary=pay, remote=remote)

    def test_off_by_default(self):
        self.assertIsNone(fs.STRETCH_PAY_MIN)
        r = self.two_misses(int(fs.PAY_TARGET) + 90000)
        self.assertEqual(len(r["missing_minimums"]), 2, r["breakdown"])
        self.assertFalse(r["stretch"])
        self.assertLessEqual(r["score"], fs.MIN_CAP_TWO)

    def test_on_shows_a_stretch_under_every_one_miss_row(self):
        line = int(fs.PAY_TARGET) + 50000
        # remote_only is set here; left unset it follows the work-location
        # choice (fit scoring 4.5, test_scoring_v45.py)
        with Patch(fs, STRETCH_PAY_MIN=line, STRETCH_REMOTE_ONLY=True):
            hi = self.two_misses(line + 10000)
            lo = self.two_misses(line - 10000)
            not_remote = self.two_misses(line + 10000, remote=False)
        self.assertEqual(len(hi["missing_minimums"]), 2, hi["breakdown"])
        self.assertFalse(hi["hard_skip"], hi["breakdown"])
        self.assertEqual(hi["score"], fs.STRETCH_CAP, hi["breakdown"])
        self.assertTrue(hi["stretch"], hi["breakdown"])
        self.assertEqual(hi["verdict"], "Possible fit")
        self.assertLessEqual(hi["score"], fs.STRETCH_CAP)
        self.assertLess(fs.STRETCH_CAP, fs.MIN_CAP_ONE)
        self.assertIn("shown as a stretch", hi["breakdown"])
        with Patch(fs, STRETCH_PAY_MIN=line, STRETCH_REMOTE_ONLY=True):
            self.assertIn("Possible fit, stretch", fs.label_reason(hi))
        self.assertFalse(lo["stretch"])
        self.assertEqual(lo["verdict"], "Poor fit")
        self.assertFalse(not_remote["stretch"])


class Lane(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(fs.LANE_PTS, 0)
        self.assertEqual(fs.lane_bonus("Senior Product Manager, Payments", "payments payments"), (0, ""))
        self.assertEqual(score()["parts"]["lane"], 0)

    def test_on_adds_points_before_the_caps(self):
        with Patch(fs, LANE_PTS=6, LANE_LABEL="lane", LANE_DOMAINS=("Made-Up Field",),
                   LANE_TITLE_RX=fs._rx("harbor logistics"), LANE_TEXT_RX=fs._rx("port operators", "freight brokers")):
            self.assertEqual(fs.lane_bonus("Product Manager", "", ["Made-Up Field"])[0], 6)
            self.assertEqual(fs.lane_bonus("Product Manager, Harbor Logistics", "")[0], 6)
            self.assertEqual(fs.lane_bonus("Product Manager", "Tools for port operators.")[0], 0)   # one phrase is not enough
            pts, note = fs.lane_bonus("Product Manager", "Tools for port operators and freight brokers.")
            self.assertEqual(pts, 6)
            self.assertIn("freight brokers", note)
            base = score()
            lane = score(title=person.wanted_title() + ", Harbor Logistics")
        self.assertEqual(lane["parts"]["lane"], 6)
        self.assertIn("+ lane 6", lane["breakdown"])
        self.assertGreaterEqual(lane["score_uncapped"], base["score_uncapped"])


class PayBasisAndPossibleFitCap(unittest.TestCase):
    def test_cap_kept_possible_fit(self):
        result = {"verdict": "Strong fit", "score": 84}
        props = {"Score Breakdown": {"rich_text": [{"text": {"content": "v4.4 score 84/100."}}]}}
        jsa.cap_kept_possible_fit(props, result)
        self.assertEqual(props["Role Fit Score"]["number"], round(fs.MIN_CAP_ONE / 10, 1))
        self.assertEqual(props["Research Tier"]["select"]["name"], fs.TIER_NAMES["B"])
        self.assertIn("near miss (84/100 before the cap)", props["Score Breakdown"]["rich_text"][0]["text"]["content"])
        # a Possible fit the agent also scored as Possible fit is left alone
        props = {"Score Breakdown": {"rich_text": [{"text": {"content": "x"}}]}}
        jsa.cap_kept_possible_fit(props, {"verdict": "Possible fit", "score": 66})
        self.assertNotIn("Role Fit Score", props)

    def test_blank_pay_basis_is_an_invariant_finding(self):
        import invariants
        from datetime import date
        row = {"id": "00000000-0000-4000-8000-000000000102", "company": "Northwind", "role": "Senior Product Manager",
               "status": "Interested", "verdict": "Possible fit", "tier": fs.TIER_NAMES["B"], "label": "",
               "pay_basis": None, "posted": "2026-11-01", "verified": None, "health": None, "applied": None,
               "drafting_started": None, "resume_versions": None, "override": None, "outcome": None,
               "score": 6.0, "url": None, "created": "2026-11-01", "edited": "2026-11-20",
               "breakdown": f"{fs.RUBRIC_VERSION} score 60/100. Tier B."}
        found = invariants.check_rows([row], [], [], date(2026, 11, 22))
        self.assertIn(("FAIL", "Pay Basis is blank on a %s row (set Base or Not posted): Northwind, Senior Product Manager"
                       % fs.TIER_NAMES["B"]), found)
        row["tier"] = fs.TIER_NAMES["C"]
        found = invariants.check_rows([row], [], [], date(2026, 11, 22))
        self.assertIn(("WARN", "Pay Basis is blank (set Base or Not posted): Northwind, Senior Product Manager"), found)


if __name__ == "__main__":
    unittest.main(verbosity=2)
