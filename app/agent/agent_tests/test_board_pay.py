"""Pay and the whole posting from Ashby and Lever boards.

Ashby sends a structured "compensation" block only when the request adds
includeCompensation=true: a "Salary" component with interval "1 YEAR", a
currencyCode, minValue, and maxValue, next to components with no numbers; a
job with no pay has nulls and empty lists.

A Lever posting's requirements are in "lists", and its closing section, where
a pay line usually sits, is "additionalPlain". Keeping only descriptionPlain
(the opening) meant a Lever posting was scored on its intro alone: no stated
minimums and no pay.

Two more things, so rows already in the tracker catch up at the next full
run: a row whose pay is filled in is scored again in the same run, and a
stored snapshot under half the length of a fresh capture is replaced.

Every posting, company, and figure here is made up. No network.
    python3 app/agent/agent_tests/test_board_pay.py
"""
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.pop("NOTION_TOKEN", None)

import ats_tools  # noqa: E402
import fit_scoring as fs  # noqa: E402
import job_search_agent as agent  # noqa: E402


class Reply:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def read(reader, slug, body):
    """Run one board reader against a made-up answer. Returns (jobs, the addresses asked for)."""
    asked = []

    def fake(fn, url, **kw):
        asked.append(url)
        return Reply(body)

    with mock.patch.object(ats_tools, "request_with_retry", fake):
        return reader(slug), asked


def pay_of(job):
    return agent.extract_salary_min(job["salary_text"], job["description"])


def uuid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


SALARY = {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD",
          "minValue": 142000, "maxValue": 168000}
EQUITY = {"compensationType": "EquityPercentage", "interval": "NONE", "currencyCode": None,
          "minValue": None, "maxValue": None}
NO_PAY = {"compensationTierSummary": None, "scrapeableCompensationSalarySummary": None,
          "compensationTiers": [], "summaryComponents": []}


def tier(title, low, high, **over):
    part = dict(SALARY, id="s-" + title, summary=f"Cash Range ${low} - ${high}", minValue=low, maxValue=high)
    part.update(over)
    return {"id": "t-" + title, "tierSummary": "", "title": title, "additionalInformation": None,
            "components": [dict(EQUITY, id="e-" + title, summary="Offers Equity"), part]}


def ashby_job(n, title, compensation="absent", text="About the role. You will own the roadmap."):
    job = {"id": uuid(n), "title": title, "location": "Remote U.S.", "isRemote": True, "workplaceType": "Remote",
           "publishedAt": "2026-11-09T15:04:05.000+00:00", "jobUrl": f"https://jobs.ashbyhq.com/harborline/{uuid(n)}",
           "descriptionPlain": text}
    if compensation != "absent":
        job["compensation"] = compensation
    return job


class AshbyPay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        feed = {"apiVersion": "1", "jobs": [
            ashby_job(1, "Scheduling Lead, Made Up", {
                "compensationTierSummary": "$142K – $168K • Offers Equity",
                "scrapeableCompensationSalarySummary": "$142K - $168K",
                "compensationTiers": [tier("only", 142000, 168000)],
                "summaryComponents": [EQUITY, SALARY]}),
            ashby_job(2, "Scheduling Lead, Pay In The Text", NO_PAY,
                      "About the role. Base pay: $118,000 - $131,000 a year."),
            ashby_job(3, "Support Specialist, Hourly", dict(NO_PAY, summaryComponents=[
                dict(SALARY, interval="1 HOUR", minValue=41, maxValue=52)])),
            ashby_job(4, "Scheduling Lead, Other Currency", dict(NO_PAY, summaryComponents=[
                dict(SALARY, currencyCode="CAD", minValue=121000, maxValue=137000)])),
            ashby_job(5, "Scheduling Lead, Two Zones", dict(NO_PAY, compensationTiers=[
                tier("Zone A", 151000, 183000), tier("Zone B", 134000, 162000)])),
            ashby_job(6, "Scheduling Lead, No Block"),
            ashby_job(7, "Scheduling Lead, Null Block", None),
            ashby_job(8, "Scheduling Lead, Odd Block", {"summaryComponents": [None, "x", dict(SALARY, minValue="abc")],
                                                        "compensationTiers": "none"}),
            ashby_job(9, "Scheduling Lead, Top Only", dict(NO_PAY, summaryComponents=[dict(SALARY, minValue=None)])),
            ashby_job(10, "Scheduling Lead, One Figure", dict(NO_PAY, summaryComponents=[
                dict(SALARY, minValue=127000.0, maxValue=127000.0)])),
        ]}
        cls.jobs, cls.asked = read(ats_tools.fetch_ashby, "harborline", feed)
        cls.by = {j["title"].split(", ")[-1]: j for j in cls.jobs}

    def test_the_request_asks_for_pay(self):
        self.assertEqual(len(self.asked), 1)
        self.assertIn("/posting-api/job-board/harborline", self.asked[0])
        self.assertIn("includeCompensation=true", self.asked[0])

    def test_every_job_is_returned(self):
        self.assertEqual(len(self.jobs), 10)

    def test_a_yearly_dollar_salary_becomes_the_pay_line(self):
        j = self.by["Made Up"]
        self.assertIn("$142,000 - $168,000", j["salary_text"])
        self.assertEqual(pay_of(j), 142000)                               # the low end is base pay
        self.assertTrue(fs.PAY_RANGE_RE.search(j["salary_text"]))         # a range, not one flat figure

    def test_the_other_fields_are_as_before(self):
        j = self.by["Made Up"]
        self.assertEqual(j["id"], f"ashby-harborline-{uuid(1)}")
        self.assertEqual(j["location"], "Remote U.S.")
        self.assertTrue(j["url"].endswith(f"/harborline/{uuid(1)}"))
        self.assertEqual(j["published"], "2026-11-09")
        self.assertEqual(j["description"], "About the role. You will own the roadmap.")

    def test_no_pay_in_the_block_still_reads_the_posting_text(self):
        j = self.by["Pay In The Text"]
        self.assertEqual(j["salary_text"], "")
        self.assertEqual(pay_of(j), 118000)

    def test_nothing_else_becomes_a_pay_line_and_nothing_raises(self):
        for name in ("Hourly", "Other Currency", "No Block", "Null Block", "Odd Block", "Top Only"):
            with self.subTest(job=name):
                j = self.by[name]
                self.assertEqual(j["salary_text"], "")
                self.assertIsNone(pay_of(j))

    def test_two_pay_zones_give_the_lowest_bottom_and_the_highest_top(self):
        j = self.by["Two Zones"]
        self.assertIn("$134,000 - $183,000", j["salary_text"])
        self.assertEqual(pay_of(j), 134000)

    def test_one_figure_for_both_ends_is_written_once(self):
        j = self.by["One Figure"]
        self.assertEqual(j["salary_text"].count("$127,000"), 1)
        self.assertEqual(pay_of(j), 127000)


LEVER_ID = uuid(21)


def lever_job(**over):
    job = {"id": LEVER_ID, "text": "Scheduling Lead, Made Up", "country": "US", "workplaceType": "remote",
           "categories": {"commitment": "Full-time", "department": "Operations", "location": "United States",
                          "team": "Operations"},
           "createdAt": 1794236645000, "hostedUrl": f"https://jobs.lever.co/harborline/{LEVER_ID}",
           "applyUrl": f"https://jobs.lever.co/harborline/{LEVER_ID}/apply",
           "descriptionPlain": "Harborline makes booking tools for small clinics.\n\nThe role\nYou will own the reminder product.",
           "description": "<div>Harborline makes booking tools for small clinics.</div><div>The role</div>",
           "lists": [
               {"text": "Responsibilities",
                "content": "<li>Own the plan for appointment reminders</li><li>Work with support &amp; design every day</li>"},
               {"text": "What we're looking for",
                "content": "<li>6+ years of experience running booking or reminder tools</li>"
                           "<li>Experience keeping a forklift fleet maintenance log</li>"
                           "<li>Clear writing and comfort with long spreadsheets</li>"}],
           "additionalPlain": "Estimated annual salary range: $126,000 - $149,000 USD, plus a yearly bonus.\n\n"
                              "Benefits include medical, dental, and vision coverage, and a 401(k) plan.",
           "additional": "<div>Estimated annual salary range</div>",
           "opening": "", "openingPlain": "", "descriptionBody": "", "descriptionBodyPlain": ""}
    job.update(over)
    return job


class LeverWholePosting(unittest.TestCase):
    def setUp(self):
        jobs, _ = read(ats_tools.fetch_lever, "harborline", [lever_job()])
        self.job = jobs[0]
        self.text = self.job["description"]

    def test_every_part_is_read_in_page_order(self):
        d = self.text
        self.assertIn("You will own the reminder product.", d)                       # the opening
        self.assertIn("Responsibilities", d)                                         # each list under its heading
        self.assertIn("What we're looking for", d)
        self.assertIn("$126,000 - $149,000", d)                                      # the closing section
        self.assertIn("401(k)", d)
        order = [d.find("You will own"), d.find("Responsibilities"), d.find("What we're looking for"),
                 d.find("Estimated annual")]
        self.assertNotIn(-1, order)
        self.assertEqual(order, sorted(order))

    def test_list_items_are_one_per_line_with_no_html_left(self):
        d = self.text
        self.assertIn("reminder tools\nExperience keeping a forklift", d)
        self.assertNotIn("remindersWork", d)
        self.assertNotIn("<", d)
        self.assertIn("support & design", d)

    def test_base_pay_is_read_from_the_closing_section(self):
        self.assertEqual(pay_of(self.job), 126000)

    def test_the_scorer_reads_the_requirements_item_by_item(self):
        items = fs.required_items(fs._clean(self.text))
        self.assertTrue(any("forklift" in i for i in items), items)
        self.assertTrue(any("6+ years" in i for i in items), items)
        self.assertFalse(any("plan for appointment reminders" in i for i in items), items)

    def test_the_snapshot_carries_the_requirements(self):
        snap = agent.make_snapshot(self.text)
        self.assertIn("What we're looking for", snap)
        self.assertIn("forklift", snap)

    def test_the_other_fields_are_as_before(self):
        j = self.job
        self.assertEqual(j["id"], f"lever-harborline-{LEVER_ID}")
        self.assertEqual(j["title"], "Scheduling Lead, Made Up")
        self.assertEqual(j["url"], f"https://jobs.lever.co/harborline/{LEVER_ID}")
        self.assertEqual(j["location"], "United States (remote)")

    def test_a_posting_with_only_an_opening_reads_as_it_did(self):
        old = lever_job()
        for k in ("lists", "additionalPlain", "additional", "opening", "openingPlain", "descriptionBody",
                  "descriptionBodyPlain"):
            old.pop(k)
        jobs, _ = read(ats_tools.fetch_lever, "harborline", [old])
        self.assertEqual(jobs[0]["description"].strip(), old["descriptionPlain"].strip())
        self.assertEqual(jobs[0]["salary_text"], "")

    def test_levers_own_pay_range_and_odd_shapes(self):
        jobs, _ = read(ats_tools.fetch_lever, "harborline", [
            lever_job(id="a1", additionalPlain="Benefits include medical and dental.",
                      salaryRange={"min": 113000, "max": 139000, "currency": "USD", "interval": "per-year-salary"},
                      salaryDescriptionPlain="Base pay depends on location. A bonus is offered."),
            lever_job(id="a2", additionalPlain="", salaryRange={"min": 121000, "max": 137000, "currency": "CAD",
                                                                 "interval": "per-year-salary"}),
            lever_job(id="a3", additionalPlain="", salaryRange={"min": 41, "max": 52, "currency": "USD",
                                                                 "interval": "per-hour-wage"}),
            lever_job(id="a4", lists=None, additionalPlain=None, additional=None, salaryRange="n/a"),
            lever_job(id="a5", lists=[None, "x", {"text": None, "content": None},
                                      {"content": "<li>Only an item here to read</li>"}]),
        ])
        a = {x["id"].rsplit("-", 1)[-1]: x for x in jobs}
        self.assertEqual(len(jobs), 5)                                               # odd shapes never stop the board
        self.assertIn("$113,000 - $139,000", a["a1"]["salary_text"])                 # yearly, in US dollars
        self.assertEqual(pay_of(a["a1"]), 113000)
        self.assertIn("A bonus is offered.", a["a1"]["description"])                 # the pay note is kept
        self.assertEqual(a["a2"]["salary_text"], "")                                 # another currency
        self.assertIsNone(pay_of(a["a2"]))
        self.assertEqual(a["a3"]["salary_text"], "")                                 # an hourly wage
        self.assertIn("You will own the reminder product.", a["a4"]["description"])
        self.assertIn("Only an item here to read", a["a5"]["description"])


def rt(s):
    return {"type": "rich_text", "rich_text": [{"plain_text": s}] if s else []}


TODAY = date(2026, 11, 27)
URL = f"https://jobs.ashbyhq.com/harborline/{uuid(1)}"
TEXT = ("Harborline makes booking tools. " * 20 + "\nWhat we're looking for\n" + "\n".join(
    f"Requirement number {n} about running booking tools in detail" for n in range(12)))
JOB = {"id": "ashby-harborline-1", "title": "Scheduling Lead, Made Up", "company": "harborline", "url": URL,
       "location": "Remote U.S.", "published": "2026-11-09", "description": TEXT,
       "salary_text": "Base salary range: $142,000 - $168,000 per year"}


def row(row_id, salary, breakdown, snapshot=None):
    return {"id": row_id, "properties": {
        "Role": {"type": "title", "title": [{"plain_text": JOB["title"]}]}, "Company": rt("Harborline"),
        "Job Posting": {"url": URL}, "Base Salary": {"number": salary},
        "Pay Basis": {"select": {"name": "Base" if salary else "Not posted"}},
        "Posting Snapshot": rt(agent.make_snapshot(TEXT) if snapshot is None else snapshot),
        "Score Breakdown": rt(breakdown), "Posting Health": {"select": None},
        "Last Verified": {"date": {"start": TODAY.isoformat()}}, "Posted Date": {"date": {"start": "2026-11-09"}}}}


def refresh(pages):
    patched = {}

    def patch(page_id, properties=None, icon_url=None):
        patched[page_id] = properties
        return True

    with mock.patch.object(agent, "query_open_rows", lambda extra_filter=None: pages), \
            mock.patch.object(agent, "patch_page", patch):
        agent.refresh_open_rows([JOB], {}, TODAY)
    return patched


def breakdown_of(props):
    return ((props.get("Score Breakdown") or {}).get("rich_text") or [{}])[0].get("text", {}).get("content", "")


class RowsCatchUp(unittest.TestCase):
    SCORED = f"{fs.RUBRIC_VERSION} score 44/100 = work 20/30. Tier C."

    def test_a_row_with_no_pay_gets_it_and_is_scored_again_in_the_same_run(self):
        got = refresh([row("no-pay", None, self.SCORED), row("has-pay", 131000, self.SCORED)])
        p = got.get("no-pay") or {}
        self.assertEqual(p.get("Base Salary"), {"number": 142000})
        self.assertEqual(p.get("Pay Basis"), {"select": {"name": "Base"}})
        mark = breakdown_of(p)
        self.assertTrue(mark.startswith(agent.PAY_ADDED_TAG), mark)
        self.assertNotIn(fs.RUBRIC_VERSION, mark)        # so the rescore pass picks the row up
        self.assertNotIn("has-pay", got)                 # a row that already has pay is left alone

    def test_a_new_snapshot_and_pay_together_carry_one_mark(self):
        got = refresh([row("short", None, self.SCORED, snapshot="Harborline makes booking tools.")])
        self.assertTrue(breakdown_of(got["short"]).startswith(agent.SNAPSHOT_REFRESHED_TAG))
        self.assertIn("Base Salary", got["short"])

    def test_an_intro_only_snapshot_is_replaced_by_one_twice_as_long(self):
        intro = ("Harborline is a company. " * 10 + "[...] The Role • You will own the product. "
                 + "It matters a great deal. " * 30)
        full = intro + " • Requirements • " + " • ".join(
            f"Requirement number {n} about the work in some detail" for n in range(90))
        self.assertGreaterEqual(len(full), 2 * len(intro))
        self.assertTrue(agent.SNAP_MARKERS.search(intro))                 # a heading of its own
        self.assertTrue(agent.snapshot_is_stale(intro, full))
        self.assertFalse(agent.snapshot_is_stale(full[: int(len(full) * 0.7)], full))   # a little shorter is kept
        self.assertFalse(agent.snapshot_is_stale(full, full))
        self.assertFalse(agent.snapshot_is_stale(intro, ""))              # an empty capture replaces nothing

    def test_the_older_rules_still_hold(self):
        self.assertTrue(agent.snapshot_is_stale("", "some text"))
        self.assertTrue(agent.snapshot_is_stale("&lt;p&gt;text", "text"))
        self.assertTrue(agent.snapshot_is_stale("plain words " * 20, "plain words " * 25))


if __name__ == "__main__":
    unittest.main(verbosity=1)
