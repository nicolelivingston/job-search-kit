"""Fit scoring v4.5: stretch rows follow the user's work-location choice.

Stretch rows (fit_scoring.STRETCH, off unless the user sets a pay line) used
to show only postings known to be remote unless the user also turned
"remote_only" off. Now, when "remote_only" isn't set, it follows the
work-location choice: on for a remote-only search, off for a user who accepts
hybrid or onsite work. The user's own "remote_only" still wins. The travel
screen, the other v4.5 change, has its own file (test_travel_requirement.py).
Runs as the test person in KIT_SETTINGS_DIR with made-up postings. No network.
    python3 app/agent/agent_tests/test_scoring_v45.py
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


REMOTE = "Fully remote."
HYBRID = "Hybrid: three days a week in our Columbus office."
TEXT = ("{where} Requirements: {years}+ {label}. "
        "Required: experience with mainframe batch scheduling. Required: a current forklift license. "
        "Base salary ${low:,} to ${high:,}.")


def posting(pay, where):
    c = person.criteria()["fit_scoring"]
    years = min(5, int(c.get("YEARS_CLAIMABLE") or 5))
    return TEXT.format(where=where, years=years, label=c.get("YEARS_LABEL", "years of experience"),
                       low=pay, high=pay + 20000)


def two_misses(pay, where, remote):
    """A posting with two made-up minimums the person can't claim, scored 60
    before the cap for every test person (the level points take up the slack)."""
    job = person.sample_job()
    fam = [("Mainframe batch scheduling", fs._rx("mainframe batch scheduling")),
           ("Forklift license", fs._rx("forklift license"))]
    real = fs.level_score

    def run():
        return fs.score_posting(job["title"], posting(pay, where), pay, {}, "Harborline", age_days=20,
                                remote_hint=remote, salary_text=job["salary_text"])

    with Patch(fs, MINIMUM_FAMILIES=list(fs.MINIMUM_FAMILIES) + fam):
        shift = 60 - run()["score_uncapped"]
        with Patch(fs, level_score=lambda title: real(title) + shift):
            return run()


class RemoteOnlyFollowsTheWorkChoice(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(fs.RUBRIC_VERSION, "v4.5")

    def test_unset_follows_the_work_choice(self):
        self.assertTrue(fs.stretch_remote_only(None, "remote"))
        self.assertFalse(fs.stretch_remote_only(None, "remote_or_hybrid"))
        self.assertFalse(fs.stretch_remote_only(None, "any"))

    def test_the_users_own_setting_wins(self):
        self.assertTrue(fs.stretch_remote_only(True, "remote_or_hybrid"))
        self.assertTrue(fs.stretch_remote_only(True, "any"))
        self.assertFalse(fs.stretch_remote_only(False, "remote"))

    def test_this_person_gets_the_value_their_settings_give(self):
        own = (person.criteria()["fit_scoring"].get("STRETCH") or {}).get("remote_only")
        self.assertEqual(fs.STRETCH_REMOTE_ONLY, fs.stretch_remote_only(own, fs.WORK_MODE))


class APersonWhoAcceptsHybridWork(unittest.TestCase):
    """A made-up person: remote or hybrid, commuting to Columbus, up to three
    office days a week, with a stretch pay line and no "remote_only" set."""

    def setUp(self):
        self.line = int(fs.PAY_TARGET) + 50000
        self.person = Patch(fs, WORK_MODE="remote_or_hybrid", COMMUTE_RE=fs._rx("Columbus"),
                            MAX_OFFICE_DAYS=3, ONSITE_OK=False, STRETCH_PAY_MIN=self.line,
                            STRETCH_REMOTE_ONLY=fs.stretch_remote_only(None, "remote_or_hybrid"))
        self.person.__enter__()

    def tearDown(self):
        self.person.__exit__()

    def test_a_hybrid_posting_over_the_line_is_a_stretch_row(self):
        r = two_misses(self.line + 10000, HYBRID, remote=False)
        self.assertEqual(len(r["missing_minimums"]), 2, r["breakdown"])
        self.assertFalse(r["hard_skip"], r["breakdown"])
        self.assertTrue(r["stretch"], r["breakdown"])
        self.assertEqual(r["score"], fs.STRETCH_CAP, r["breakdown"])
        self.assertEqual(r["verdict"], "Possible fit")
        label = fs.label_reason(r)
        self.assertIn("Possible fit, stretch", label)
        self.assertNotIn("known remote", label)
        self.assertNotIn("known remote", r["breakdown"])

    def test_a_remote_posting_is_still_a_stretch_row(self):
        r = two_misses(self.line + 10000, REMOTE, remote=True)
        self.assertTrue(r["stretch"], r["breakdown"])

    def test_under_the_pay_line_is_not(self):
        r = two_misses(self.line - 10000, HYBRID, remote=False)
        self.assertFalse(r["stretch"], r["breakdown"])
        self.assertEqual(r["verdict"], "Poor fit")

    def test_an_office_outside_the_commute_area_is_still_left_out(self):
        elsewhere = HYBRID.replace("Columbus", "Spokane")
        r = two_misses(self.line + 10000, elsewhere, remote=False)
        self.assertTrue(r["hard_skip"], r["breakdown"])
        self.assertFalse(r["stretch"], r["breakdown"])

    def test_remote_only_set_by_hand_keeps_hybrid_postings_out(self):
        with Patch(fs, STRETCH_REMOTE_ONLY=fs.stretch_remote_only(True, "remote_or_hybrid")):
            r = two_misses(self.line + 10000, HYBRID, remote=False)
            self.assertFalse(r["stretch"], r["breakdown"])
            again = two_misses(self.line + 10000, REMOTE, remote=True)
            self.assertTrue(again["stretch"], again["breakdown"])
            self.assertIn("known remote", fs.label_reason(again))


class ARemoteOnlySearch(unittest.TestCase):
    def test_only_postings_known_to_be_remote_are_stretch_rows(self):
        line = int(fs.PAY_TARGET) + 50000
        with Patch(fs, WORK_MODE="remote", STRETCH_PAY_MIN=line,
                   STRETCH_REMOTE_ONLY=fs.stretch_remote_only(None, "remote")):
            known = two_misses(line + 10000, REMOTE, remote=True)
            not_known = two_misses(line + 10000, REMOTE, remote=False)
        self.assertTrue(known["stretch"], known["breakdown"])
        self.assertFalse(not_known["stretch"], not_known["breakdown"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
