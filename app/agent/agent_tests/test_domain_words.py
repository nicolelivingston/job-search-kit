"""A word on the user's list of technical domains to avoid
(agent.DOMAIN_REJECT_KEYWORDS) drops a posting when it is in the job title, or
when the description uses that same word at least DOMAIN_REJECT_MIN_MENTIONS
times (default 2). One passing mention in the description is kept. Every
posting here is made up. No network.
    python3 app/agent/agent_tests/test_domain_words.py
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.pop("NOTION_TOKEN", None)

import job_search_agent as agent  # noqa: E402

ONE = ("You will own the reporting experience for our scheduling platform. You will partner with "
       "the telemetry team on alerts for slow pages.")
TWO = ("You will own our telemetry product. Customers use our telemetry suite to find slow "
       "services before their users do.")
EEO = ("You will own our reporting roadmap. We consider all applicants without regard to race, color, "
       "religion, sex, national origin, age, disability, veteran status, telemetry use, or telemetry background.")


class DomainWords(unittest.TestCase):
    def setUp(self):
        pats = [(kw, agent._phrase_pattern(kw)) for kw in ("telemetry", "kubernetes")]
        self.p = [mock.patch.object(agent, "DOMAIN_REJECT_PATTERNS", pats),
                  mock.patch.object(agent, "DOMAIN_REJECT_MIN_MENTIONS", 2)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_one_passing_mention_is_kept(self):
        self.assertIsNone(agent.domain_rejection_reason("Senior Analyst, Reporting", ONE))

    def test_twice_in_the_description_drops_it(self):
        self.assertEqual(agent.domain_rejection_reason("Senior Analyst", TWO),
                         "domain keyword 'telemetry' found 2 times in the description")

    def test_in_the_title_drops_it_on_one_mention(self):
        self.assertEqual(agent.domain_rejection_reason("Senior Analyst, Telemetry", "You will own our roadmap."),
                         "domain keyword 'telemetry' in the title")

    def test_each_word_counts_on_its_own(self):
        self.assertIsNone(agent.domain_rejection_reason(
            "Senior Analyst", "You will work with the telemetry and kubernetes teams."))

    def test_the_user_can_set_one_mention(self):
        with mock.patch.object(agent, "DOMAIN_REJECT_MIN_MENTIONS", 1):
            self.assertEqual(agent.domain_rejection_reason("Senior Analyst", ONE),
                             "domain keyword 'telemetry' found 1 time in the description")

    def test_equal_opportunity_text_still_never_counts(self):
        self.assertIsNone(agent.domain_rejection_reason("Senior Analyst", EEO))


if __name__ == "__main__":
    unittest.main(verbosity=2)
