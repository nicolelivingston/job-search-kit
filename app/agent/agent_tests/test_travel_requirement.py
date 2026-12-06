"""The travel screen reads travel requirements, not statistics.

A percent counts only when the posting words it as a travel requirement: the
percent comes right after "travel" (with wording such as "up to", "about", or
"Requirement:" between them), "travel" comes right after the percent ("15%
travel"), or "travel", a few words, a quantity word, then the percent. A line
about travelers, travel bookings, or a share of customers is not a
requirement. A range reads as its high end, and the first travel requirement
in the posting is the one that counts. Every line here is made up. No network.
    python3 app/agent/agent_tests/test_travel_requirement.py
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fit_scoring as fs  # noqa: E402
import person  # noqa: E402

REQUIREMENTS = [
    ("This role calls for up to 15% travel to client offices and company events.", 15),
    ("REPORTS TO: Director of Operations • TRAVEL REQUIREMENTS: 0% - 5% • SCHEDULE: Full time", 5),
    ("Able to travel up to 25% for customer workshops and two team gatherings a year.", 25),
    ("You can travel approximately 20%, depending on the season.", 20),
    ("Work location: Remote • Travel Requirement: Less than 10% • Benefits: premiums 100% paid", 10),
    ("Travel up to 25% each year to our offices for planning weeks.", 25),
    ("Remote. Travel up to 40% to customer sites.", 40),
    ("Remote. Occasional travel, about 10%.", 10),
    ("Travel: 10-15%", 15),
    ("Travel required: 25%", 25),
    ("Travel is required (up to 20%).", 20),
    ("Up to 30% domestic travel.", 30),
    ("Willingness to travel 10% of the time.", 10),
    ("This role involves 5-10% travel.", 10),
    ("Expect to spend 15% of your time traveling to customer sites.", 15),
    ("Must be able to travel to customer sites up to 25% of the time.", 25),
    ("Travel expectations: ~10%", 10),
    ("Travel 20% - 40% depending on the season.", 40),
    ("Travel for this role is expected, around 35%.", 35),
    ("Some travelling, no more than 5%.", 5),
]

STATISTICS = [
    "Our app is a favorite of budget travelers, and 60% of our customers book on a phone.",
    "More than 60% of our customers are under 35, the fastest-growing group of travelers.",
    "Phones now account for 55% of travel bookings.",
    "Customers cut their business travel spend by 20% in the first year.",
    "Travelers who book early save 35% on average.",
    "Travel demand grew 12% last year, and 45% of travel companies plan to hire.",
    "The travel industry is about 10% of the world's economy.",
    "Every employee gets a 15% travel discount.",
    "No travel is required. The 401(k) match is 4%.",
    "Remote. Benefits include 100% paid premiums and a travel stipend.",
    "Fully remote. This role does not require travel.",
    "Our travel insurance product grew 80% this year.",
    "60% of our customers are travelers.",
    "Travel bookings grew 40% last year.",
]


class TravelRequirement(unittest.TestCase):
    def test_requirement_lines_read_the_right_number(self):
        for text, want in REQUIREMENTS:
            with self.subTest(text=text):
                self.assertEqual(fs.travel_requirement_pct(text), want)

    def test_statistics_are_not_requirements(self):
        for text in STATISTICS:
            with self.subTest(text=text):
                self.assertIsNone(fs.travel_requirement_pct(text))

    def test_a_range_reads_as_its_high_end(self):
        self.assertEqual(fs.travel_requirement_pct("Travel: 10-25%"), 25)
        self.assertEqual(fs.travel_requirement_pct("10% to 25% travel, mostly in the spring."), 25)
        self.assertEqual(fs.travel_requirement_pct("Travel requirement: 0% – 5%"), 5)

    def test_the_first_travel_line_wins(self):
        text = ("About us: 70% of travel bookings start on a phone. "
                "What you need: travel up to 10%. Later in the year, 40% travel during launch month.")
        self.assertEqual(fs.travel_requirement_pct(text), 10)

    def test_nothing_to_read(self):
        self.assertIsNone(fs.travel_requirement_pct(""))
        self.assertIsNone(fs.travel_requirement_pct(None))
        self.assertIsNone(fs.travel_requirement_pct("Remote. Some travel to customer sites."))
        self.assertIsNone(fs.travel_requirement_pct("We reimburse 100% of travel costs for the yearly gathering."))


class HardScreen(unittest.TestCase):
    """The hard screen keeps the user's own line (fit_scoring.TRAVEL_SKIP_PCT)."""

    def setUp(self):
        self.line = fs.TRAVEL_SKIP_PCT
        if not isinstance(self.line, int) or not 10 <= self.line <= 90:
            self.skipTest("this person's travel line leaves no room for the checks")
        self.title = person.wanted_title()

    def travel_reasons(self, text):
        verdict, reasons = fs.hard_screen(self.title, text)[:2]
        return verdict, [r for r in reasons if r.startswith("Travel ")]

    def test_at_the_line_is_left_out(self):
        verdict, reasons = self.travel_reasons(f"Remote. Travel up to {self.line}% to customer sites.")
        self.assertEqual(verdict, "skip")
        self.assertEqual(reasons, [f"Travel {self.line}%"])

    def test_under_the_line_is_flagged_with_its_number(self):
        under = self.line - 5
        verdict, reasons = self.travel_reasons(f"Remote. Occasional travel, about {under}%.")
        self.assertEqual(reasons, [f"Travel {under}% stated"])

    def test_a_range_is_judged_on_its_high_end(self):
        low, high = self.line - 5, self.line + 5
        verdict, reasons = self.travel_reasons(f"Remote. Travel {low}% - {high}% depending on the season.")
        self.assertEqual(verdict, "skip")
        self.assertEqual(reasons, [f"Travel {high}%"])

    def test_no_number_adds_no_travel_reason(self):
        self.assertEqual(self.travel_reasons("Remote. Some travel to customer sites.")[1], [])

    def test_a_statistic_adds_no_travel_reason(self):
        text = ("Remote, United States. Our app is a favorite of budget travelers, and 60% of our "
                "customers book on a phone. You will own the roadmap for bookings.")
        self.assertEqual(self.travel_reasons(text)[1], [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
