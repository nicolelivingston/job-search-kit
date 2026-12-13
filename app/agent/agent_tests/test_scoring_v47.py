"""Fit scoring v4.7: rows tied at a cap get an order, and the optional pay
under target rule.

(1) rank_score: the score before the caps, less any age deduction, comes
    back with every result (the tracker's Uncapped Score column), and is
    never lower than the score itself.
(2) fit_scoring.PAY_UNDER_TARGET (off by default): base at or over the floor
    but under the target is capped, unless nothing required is missing and
    the company's verdict is Pursue. With "outside_lane": "hide" and a lane
    set, a row under target outside the lane is Poor fit, left open.
Runs as the test person in KIT_SETTINGS_DIR with made-up postings. No network.
    python3 app/agent/agent_tests/test_scoring_v47.py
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


CRIT = person.criteria()["fit_scoring"]
FLOOR, TARGET = int(CRIT["PAY_HARD_FLOOR"]), int(CRIT["PAY_TARGET"])
UNDER = (FLOOR + TARGET) // 2
CLAIM = int(CRIT["YEARS_CLAIMABLE"])
LANE_WORDS = ("ledger reconciliation", "month-end close")


def text(extra="", years=None):
    job = person.sample_job()
    body = job["description"]
    if years is not None:
        body = body.replace("Requirements:", f"Requirements: {years}+ years of {field_words()}.")
    return body + (" " + extra if extra else "")


def field_words():
    rx = CRIT["YEARS_RE"]
    tail = rx.rsplit("(?:", 1)[-1]
    return tail.split("|")[0].replace("\\b", "").rstrip(")")


def score(body, salary, company=None, age_days=10):
    job = person.sample_job()
    return fs.score_posting(job["title"], body, salary, company or {}, "Harborline",
                            age_days=age_days, remote_hint=True, salary_text=f"${salary:,}")


class RankScore(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(fs.RUBRIC_VERSION, "v4.7")

    def test_every_result_has_one_at_or_over_the_score(self):
        for body in (text(), text(years=CLAIM + fs.YEARS_GRACE + 2)):
            r = score(body, TARGET + 10000)
            self.assertIn("rank_score", r)
            self.assertGreaterEqual(r["rank_score"], r["score"])

    def test_a_capped_row_ranks_by_its_score_before_the_cap(self):
        with Patch(fs, MIN_CAP_ONE=20, ONE_MISS_STRONG_MIN=101):
            r = score(text(years=CLAIM + fs.YEARS_GRACE + 2), TARGET + 10000)
            self.assertEqual(len(r["missing_minimums"]), 1)
            self.assertEqual(r["score"], 20)
            self.assertEqual(r["rank_score"], r["score_uncapped"])
            self.assertGreater(r["rank_score"], r["score"])

    def test_age_comes_off_the_rank_too(self):
        with Patch(fs, MIN_CAP_ONE=20, ONE_MISS_STRONG_MIN=101):
            fresh = score(text(years=CLAIM + fs.YEARS_GRACE + 2), TARGET + 10000, age_days=10)
            old = score(text(years=CLAIM + fs.YEARS_GRACE + 2), TARGET + 10000, age_days=120)
            self.assertLess(old["stale_pts"], 0)
            self.assertLess(old["rank_score"], fresh["rank_score"])
            self.assertGreaterEqual(old["rank_score"], old["score"])

    def test_written_only_when_the_tracker_has_the_column(self):
        r = score(text(), TARGET + 10000)
        saved = dict(jsa.APP_PROPERTY_IDS)
        try:
            jsa.APP_PROPERTY_IDS.clear()
            self.assertNotIn("Uncapped Score", jsa.scoring_properties(r))
            jsa.APP_PROPERTY_IDS["Uncapped Score"] = "x"
            props = jsa.scoring_properties(r)
            self.assertEqual(props["Uncapped Score"], {"number": round(r["rank_score"] / 10, 1)})
        finally:
            jsa.APP_PROPERTY_IDS.clear()
            jsa.APP_PROPERTY_IDS.update(saved)

    def test_the_built_in_tracker_has_the_column(self):
        import local_tracker
        self.assertIn("Uncapped Score", local_tracker.SCHEMA["applications"])


class PayUnderTarget(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse((person.criteria()["fit_scoring"].get("PAY_UNDER_TARGET") or {}).get("cap"))
        with Patch(fs, PAY_UNDER_TARGET_CAP=None):
            r = score(text(), UNDER)
            self.assertFalse(r["pay_capped"])
            self.assertFalse(r["pay_hidden"])

    def test_under_target_is_capped(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30):
            r = score(text(), UNDER)
            self.assertTrue(r["pay_capped"])
            self.assertLessEqual(r["score"], 30)
            self.assertLessEqual(r["score_uncapped"], 30)   # never a near miss
            self.assertIn("capped at 30", r["breakdown"])
            self.assertFalse(r["hard_skip"])

    def test_at_target_or_under_the_floor_is_not_this_rule(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30):
            self.assertFalse(score(text(), TARGET)["pay_capped"])
            self.assertFalse(score(text(), FLOOR - 1000)["pay_capped"])

    def test_pursue_with_nothing_missing_is_not_capped(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30):
            r = score(text(), UNDER, company={"name": "Quillco", "verdict": "Pursue"})
            self.assertEqual(r["missing_minimums"], [])
            self.assertFalse(r["pay_capped"])

    def test_pursue_with_a_miss_is_still_capped(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30):
            r = score(text(years=CLAIM + fs.YEARS_GRACE + 2), UNDER, company={"name": "Quillco", "verdict": "Pursue"})
            self.assertTrue(r["pay_capped"])
            self.assertFalse(r["one_miss_strong"])

    def test_hide_needs_a_lane(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30, PAY_UNDER_TARGET_HIDE=True, LANE_SET=False):
            r = score(text(), UNDER)
            self.assertTrue(r["pay_capped"])
            self.assertFalse(r["pay_hidden"])

    def test_outside_the_lane_is_poor_fit_left_open(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30, PAY_UNDER_TARGET_HIDE=True, LANE_SET=True,
                   LANE_TEXT_RX=fs._rx(*LANE_WORDS), LANE_TITLE_RX=None, LANE_DOMAINS=()):
            r = score(text(), UNDER)
            self.assertTrue(r["pay_hidden"])
            self.assertEqual(r["verdict"], "Poor fit")
            self.assertIn("outside your", r["skip_why"])
            self.assertLessEqual(r["score"], fs.MIN_CAP_TWO)
            self.assertFalse(r["hard_skip"])

    def test_inside_the_lane_keeps_the_cap(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30, PAY_UNDER_TARGET_HIDE=True, LANE_SET=True,
                   LANE_TEXT_RX=fs._rx(*LANE_WORDS), LANE_TITLE_RX=None, LANE_DOMAINS=()):
            r = score(text("You will own " + " and ".join(LANE_WORDS) + "."), UNDER)
            self.assertTrue(r["pay_capped"])
            self.assertFalse(r["pay_hidden"])

    def test_pursue_is_never_hidden(self):
        with Patch(fs, PAY_UNDER_TARGET_CAP=30, PAY_UNDER_TARGET_HIDE=True, LANE_SET=True,
                   LANE_TEXT_RX=fs._rx(*LANE_WORDS), LANE_TITLE_RX=None, LANE_DOMAINS=()):
            r = score(text(years=CLAIM + fs.YEARS_GRACE + 2), UNDER, company={"name": "Quillco", "verdict": "Pursue"})
            self.assertTrue(r["pay_capped"])
            self.assertFalse(r["pay_hidden"])

    def test_lane_match_works_without_lane_points(self):
        with Patch(fs, LANE_PTS=0, LANE_TEXT_RX=fs._rx(*LANE_WORDS), LANE_TITLE_RX=None, LANE_DOMAINS=()):
            self.assertTrue(fs.lane_match("Analyst", " and ".join(LANE_WORDS)))
            self.assertEqual(fs.lane_bonus("Analyst", " and ".join(LANE_WORDS)), (0, ""))


if __name__ == "__main__":
    unittest.main()
