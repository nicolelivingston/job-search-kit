"""Location in doubt.

A role is often posted more than once: on the company's own board and on a
feed, or once per country. When every copy that passed the location check
named no place at all ("Remote - Anywhere") and another copy names a place
the user doesn't work from (and none of the user's own places), the row gets
one "Location in doubt" line in Role Red Flags and stays open. A role is
flagged once (doubt_flagged in the posting history), so a line the user
removes stays removed. The digest lists the flagged rows that are Strong fit,
Possible fit, or Applying. Every company, title, and location here is made
up. No network.
    python3 app/agent/agent_tests/test_location_doubt.py
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.pop("NOTION_TOKEN", None)

import job_search_agent as agent  # noqa: E402

TODAY = date(2026, 12, 20)


def as_user(home, excluded=(), regions=("emea", "apac", "latam")):
    """Patches that make the location check run as a made-up user who works
    from `home`, looking for remote work."""
    return [mock.patch.object(agent, "US_LOCATION_PATTERNS", [agent._phrase_pattern(k) for k in home]),
            mock.patch.object(agent, "HOME_DOTTED_PATTERN", agent._dotted_pattern(home)),
            mock.patch.object(agent, "LOCATION_REJECT_PATTERNS", [(k, agent._phrase_pattern(k)) for k in excluded]),
            mock.patch.object(agent, "NON_US_REGION_PATTERNS", [(k, agent._phrase_pattern(k)) for k in regions]),
            mock.patch.object(agent, "_WORK_MODE", "remote"),
            mock.patch.object(agent, "_COMMUTE", [])]


US_USER = ["united states", "usa", "us", "americas"]
UK_USER = ["united kingdom", "uk", "england"]


def entry(id_locs, flagged=None):
    """A posting history entry: {job id: location}."""
    e = {"ids": {i: "2026-12-18" for i in id_locs}, "locations": {l: "2026-12-18" for l in id_locs.values()},
         "id_locs": dict(id_locs)}
    if flagged:
        e["doubt_flagged"] = flagged
    return e


def history():
    return {
        # in doubt: the only copy that passed names no place, a feed copy names another country
        "ledgerly::senior product analyst": entry({"wwr-91001": "remote - anywhere",
                                                    "himalayas-91002": "colombia"}),
        # one role, posted for two countries: the passed copy names the user's own place, no doubt
        "northwind::staff analyst": entry({"gh-northwind-91003": "remote - united states",
                                           "gh-northwind-91004": "remote - spain"}),
        # nothing turned away for its place, no doubt
        "acme::analytics lead": entry({"wwr-91005": "remote"}),
        # the same company under a feed's spelling ("Job Board" is set aside)
        "quillco job board::data analyst": entry({"wwr-91006": "remote, anywhere in the world"}),
        "quillco::data analyst": entry({"lever-quillco-91007": "remote france"}),
        # in doubt, but flagged on an earlier day
        "harborline::insights manager": entry({"remotive-91008": "remote",
                                               "remotive-91009": "remote - portugal"}, flagged="2026-12-10"),
    }


def row(pid, company, role, verdict="Possible fit", score=6.9, flags=""):
    def rt(s):
        return {"type": "rich_text", "rich_text": [{"plain_text": s}] if s else []}
    return {"id": pid, "properties": {
        "Role": {"type": "title", "title": [{"plain_text": role}]},
        "Company": rt(company), "Role Red Flags": rt(flags),
        "Job Posting": {"type": "url", "url": f"https://example.com/jobs/{pid}"},
        "Overall Verdict": {"type": "select", "select": {"name": verdict} if verdict else None},
        "Role Fit Score": {"type": "number", "number": score}}}


ROWS = [
    row("00000000-0000-4000-8000-000000000001", "Ledgerly", "Senior Product Analyst"),
    row("00000000-0000-4000-8000-000000000002", "Northwind", "Staff Analyst"),
    row("00000000-0000-4000-8000-000000000003", "Acme", "Analytics Lead"),
    row("00000000-0000-4000-8000-000000000004", "Quillco", "Data Analyst (Remote)", verdict="Poor fit", score=3.1,
        flags="Posted 70 days ago."),
    row("00000000-0000-4000-8000-000000000005", "Harborline", "Insights Manager"),
]


class Base(unittest.TestCase):
    home = US_USER

    def setUp(self):
        self.patchers = as_user(self.home)
        for p in self.patchers:
            p.start()
        self.patches = {}

    def tearDown(self):
        for p in self.patchers:
            p.stop()

    def fake_patch(self, page_id, properties=None, icon_url=None):
        self.patches[page_id] = properties
        return True

    def flag(self, hist, rows=ROWS, only=None):
        with mock.patch.object(agent, "query_open_rows", return_value=rows), \
                mock.patch.object(agent, "patch_page", self.fake_patch):
            return agent.flag_location_doubt(hist, TODAY, only=only)


class Readings(Base):
    def test_names_no_place(self):
        for loc in ("Remote", "Remote - Anywhere", "Anywhere in the World", "Fully remote", "Worldwide"):
            self.assertTrue(agent.names_no_place(loc), loc)
        for loc in ("", None, "Remote - Spain", "Remote (US)", "Northwind HQ"):
            self.assertFalse(agent.names_no_place(loc), loc)

    def test_names_place_elsewhere(self):
        for loc in ("Colombia", "Remote France", "Canada - Toronto (Remote)", "Remote - EMEA"):
            self.assertTrue(agent.names_place_elsewhere(loc), loc)
        for loc in ("", "Remote", "Remote - United States", "Remote, US or Canada", "Remote - U.S."):
            self.assertFalse(agent.names_place_elsewhere(loc), loc)


class UkUser(Base):
    """Nothing assumes the user lives in the US."""
    home = UK_USER

    def test_places_follow_the_users_own(self):
        self.assertFalse(agent.names_place_elsewhere("Remote - United Kingdom"))
        self.assertTrue(agent.names_place_elsewhere("Remote - United States"))

    def test_a_us_copy_puts_a_uk_users_row_in_doubt(self):
        hist = {"ferncastle::product analyst": entry({"wwr-91010": "remote", "gh-ferncastle-91011": "remote - usa"})}
        doubt = agent.location_doubt(hist, "Ferncastle", "Product Analyst")
        self.assertEqual(doubt["other"], ["remote - usa"])
        self.assertEqual(doubt["sources"], ["the company's own board"])


class Doubt(Base):
    def test_when_a_role_is_in_doubt(self):
        h = history()
        d = agent.location_doubt(h, "Ledgerly", "Senior Product Analyst")
        self.assertEqual(d, {"own": ["remote - anywhere"], "other": ["colombia"], "sources": ["Himalayas"]})
        self.assertIsNone(agent.location_doubt(h, "Northwind", "Staff Analyst"))   # its own copy names a place
        self.assertIsNone(agent.location_doubt(h, "Acme", "Analytics Lead"))       # nothing elsewhere
        self.assertIsNone(agent.location_doubt(h, "Nobody", "Analyst"))            # not in the history

    def test_two_spellings_of_one_company_are_one_role(self):
        d = agent.location_doubt(history(), "Quillco", "Data Analyst (Remote)")
        self.assertEqual(d["other"], ["remote france"])
        self.assertEqual(d["sources"], ["the company's own board"])

    def test_note(self):
        note = agent.location_doubt_note(agent.location_doubt(history(), "Ledgerly", "Senior Product Analyst"), TODAY)
        self.assertTrue(note.startswith("Location in doubt (2026-12-20): "))
        self.assertIn('"remote - anywhere"', note)
        self.assertIn('(Himalayas) says "colombia"', note)

    def test_a_broken_history_never_raises(self):
        self.assertIsNone(agent.location_doubt_for({"x::y": "not an entry"}, {"company": "X", "title": "Y"}))
        self.assertIsNone(agent.location_doubt_for(history(), {}))


class FlagPass(Base):
    def test_full_pass_flags_once_and_keeps_existing_text(self):
        h = history()
        flagged = self.flag(h)
        ids = sorted(self.patches)
        self.assertEqual(ids, ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000004"])
        text = self.patches["00000000-0000-4000-8000-000000000004"]["Role Red Flags"]["rich_text"][0]["text"]["content"]
        self.assertTrue(text.startswith("Posted 70 days ago. Location in doubt (2026-12-20)"), text)
        self.assertEqual(set(self.patches["00000000-0000-4000-8000-000000000001"]), {"Role Red Flags"})
        self.assertEqual([r["score"] for r in flagged], [69, 31])
        self.assertEqual(h["ledgerly::senior product analyst"]["doubt_flagged"], "2026-12-20")
        self.assertEqual(h["quillco job board::data analyst"]["doubt_flagged"], "2026-12-20")
        self.assertEqual(h["quillco::data analyst"]["doubt_flagged"], "2026-12-20")
        # a second pass, after the user took the line off one row, writes nothing
        self.patches.clear()
        self.assertEqual(self.flag(h), [])
        self.assertEqual(self.patches, {})

    def test_only_the_roles_a_quick_run_names(self):
        only = {(agent.company_key("Ledgerly"), agent.norm_title("Senior Product Analyst"))}
        self.assertEqual([r["company"] for r in self.flag(history(), only=only)], ["Ledgerly"])
        self.patches.clear()
        self.assertEqual(self.flag(history(), only=set()), [])   # nothing named, nothing read
        self.assertEqual(self.patches, {})

    def test_a_line_written_with_the_row_is_remembered_not_repeated(self):
        h = history()
        rows = [row("00000000-0000-4000-8000-000000000001", "Ledgerly", "Senior Product Analyst",
                    flags="Location in doubt (2026-12-19): written with the row.")]
        self.assertEqual(self.flag(h, rows=rows), [])
        self.assertEqual(self.patches, {})
        self.assertEqual(h["ledgerly::senior product analyst"]["doubt_flagged"], "2026-12-20")

    def test_a_bad_row_is_skipped(self):
        rows = [{"id": "00000000-0000-4000-8000-000000000009", "properties": None}] + ROWS[:1]
        self.assertEqual(len(self.flag(history(), rows=rows)), 1)

    def test_mark_on_a_new_row(self):
        h = history()
        agent.mark_location_doubt(h, "Quillco", "Data Analyst", "2026-12-20")
        self.assertEqual(h["quillco::data analyst"]["doubt_flagged"], "2026-12-20")
        self.assertEqual(h["quillco job board::data analyst"]["doubt_flagged"], "2026-12-20")


class Saved(Base):
    def test_history_keeps_the_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "posting_history.json"
            h = {"ledgerly::senior product analyst": {**entry({"wwr-91001": "remote"}), "doubt_flagged": "2026-12-20"}}
            h["ledgerly::senior product analyst"]["ids"] = {"wwr-91001": "2026-12-19"}
            h["ledgerly::senior product analyst"]["locations"] = {"remote": "2026-12-19"}
            with mock.patch.object(agent, "POSTING_HISTORY_FILE", path):
                agent.save_history(h, TODAY)
            saved = json.loads(path.read_text())
            self.assertEqual(saved["ledgerly::senior product analyst"]["doubt_flagged"], "2026-12-20")

    def test_digest_section(self):
        doubt = agent.location_doubt(history(), "Ledgerly", "Senior Product Analyst")
        rows = [agent._doubt_row("p1", "Ledgerly", "Senior Product Analyst", "Strong fit", 82, doubt,
                                 "https://example.com/jobs/91001"),
                agent._doubt_row("p2", "Acme", "Analytics Lead", "Poor fit", 31, doubt, None)]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(agent, "DIGEST_DAY_FILE", Path(tmp) / "day.json"), \
                    mock.patch.object(agent, "DIGEST_FILE", Path(tmp) / "digest.md"):
                agent.write_digest([], 0, 0, history={}, today=TODAY, now=datetime(2026, 12, 20, 9, 0),
                                   location_doubts=rows)
                text = (Path(tmp) / "digest.md").read_text()
                # a day file from an older version has no "doubt" section
                day = json.loads((Path(tmp) / "day.json").read_text())
                day.pop("doubt")
                (Path(tmp) / "day.json").write_text(json.dumps(day))
                agent.write_digest([], 0, 0, history={}, today=TODAY, now=datetime(2026, 12, 20, 10, 0))
        self.assertIn("1 open row(s) have a location in doubt", text)
        self.assertIn("## Location in doubt", text)
        self.assertIn("**Senior Product Analyst** at Ledgerly - Strong fit, 82/100", text)
        self.assertNotIn("Acme", text)   # Poor fit is flagged on the tracker, not listed


if __name__ == "__main__":
    unittest.main(verbosity=1)
