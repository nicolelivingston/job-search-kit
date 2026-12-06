"""The location check, both directions.

"Remote" with a named place the user doesn't work from is that place's
posting ("Brazil - Remote", "Remote (Poland)"), and a location that lists
several places passes when one of them is one of the user's own
("Remote, United Kingdom; Remote, United States"). The kit doesn't assume
where the user lives: the user's own places are agent.US_LOCATION_KEYWORDS
(whatever country those are set to), and the list of places the kit knows by
name (agent.PLACE_KEYWORDS) holds the United States along with everywhere
else. Names that are also everyday town names elsewhere (Georgia, Jordan,
Lebanon) are left off that list, and namesakes ("New Mexico", "Ontario, CA")
are set aside. Every location here is made up. No network.
    python3 app/agent/agent_tests/test_location_gate.py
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


def as_user(home, excluded, regions):
    """Patches that make the location check run as a made-up user who works
    from `home`, with `excluded` places and `regions` they don't work from,
    looking for remote work."""
    return [mock.patch.object(agent, "US_LOCATION_PATTERNS", [agent._phrase_pattern(k) for k in home]),
            mock.patch.object(agent, "HOME_DOTTED_PATTERN", agent._dotted_pattern(home)),
            mock.patch.object(agent, "LOCATION_REJECT_PATTERNS", [(k, agent._phrase_pattern(k)) for k in excluded]),
            mock.patch.object(agent, "NON_US_REGION_PATTERNS", [(k, agent._phrase_pattern(k)) for k in regions]),
            mock.patch.object(agent, "_WORK_MODE", "remote"),
            mock.patch.object(agent, "_COMMUTE", [])]


class Base(unittest.TestCase):
    HOME, EXCLUDED, REGIONS = (), (), ()

    def setUp(self):
        for p in as_user(self.HOME, self.EXCLUDED, self.REGIONS):
            p.start()
            self.addCleanup(p.stop)

    def turned_away(self, locations):
        for loc in locations:
            with self.subTest(location=loc):
                self.assertIsNotNone(agent.location_rejection_reason(loc))

    def passes(self, locations):
        for loc in locations:
            with self.subTest(location=loc):
                self.assertIsNone(agent.location_rejection_reason(loc))


class AUserInTheUnitedStates(Base):
    HOME = ("us", "usa", "united states", "americas", "amer")
    EXCLUDED = ("australia", "france", "germany", "india", "ireland", "netherlands", "singapore", "spain",
                "sweden", "uk", "united kingdom")
    REGIONS = ("emea", "apac", "latam", "iberia", "europe", "apj", "anz", "asia")

    def test_remote_with_a_place_elsewhere_is_turned_away(self):
        self.turned_away([
            "Brazil - Remote", "Mexico - Remote", "Ontario - Remote", "Remote (Poland)", "Remote (Portugal)",
            "remote - chile", "remote belgium", "remote finland", "Remote - EU", "Remote (Japan)",
            "Remote, Haifa, Israel", "Remote - Latin America", "Remote - Scotland", "Remote, Toronto",
            "Remote - Quebec", "Remote (South Africa)", "Remote - Vietnam", "Remote, Peru", "Remote (Switzerland)",
            "Remote - Toronto, Ontario", "Remote - Toronto, Ontario, CA", "Remote (Ontario)", "Remote - U.K.",
            "Remote (U.A.E.)"])

    def test_the_reason_names_the_place(self):
        self.assertEqual(agent.location_rejection_reason("Brazil - Remote"),
                         "remote, but for a place you don't work from 'Brazil - Remote' (matched 'brazil')")

    def test_remote_at_home_still_passes(self):
        self.passes([
            "remote", "Remote - anywhere", "Remote (Worldwide)", "remote u.s.", "u.s remote", "Remote (U.S.)",
            "Remote, USA", "US - Remote", "Remote US", "Remote - United States", "United States",
            "Any city, United States", "Remote - Americas", "tennessee - memphis (remote)", "Remote - Ohio",
            "Remote (Mountain Time)", "tucson, az; omaha, ne; or remote", "remote / flexible",
            "Remote - multiple locations", "wa remote (wa & or only); u.s. remote"])

    def test_places_that_share_a_name_with_one_elsewhere_still_pass(self):
        self.passes([
            "Remote - New Mexico", "Santa Fe, New Mexico, United States", "Remote - New England", "Remote, Georgia",
            "Remote - Lebanon, PA", "Remote (Jordan, UT)", "Remote - North America", "Ontario, CA (Remote)",
            "Remote - Ontario, California"])

    def test_several_places_pass_when_one_is_home(self):
        self.passes([
            "Remote, United Kingdom; Remote, United States", "Remote - US or UK", "Remote, US or Mexico",
            "Remote - U.S. or Mexico", "Remote - U.S. or EMEA", "Remote, Germany | Remote, United States",
            "Remote (US or Canada)", "Canada; United States"])

    def test_several_places_with_none_at_home_are_turned_away(self):
        self.turned_away([
            "London, UK; Remote", "Remote, Germany | Remote, Spain", "Remote - Canada or Mexico",
            "Remote - UK or Ireland", "Pune, India (US hours)", "India - Remote (US shift)"])

    def test_what_was_turned_away_before_still_is(self):
        self.turned_away([
            "canada - toronto (remote)", "remote canada", "germany - munich (remote)", "spain - madrid (remote)",
            "united kingdom - leeds (remote)", "remote uk", "sweden (remote)", "remote - singapore", "remote france",
            "remote - emea", "remote - india", "remote netherlands", "Remote (Europe)", "Any city, Canada",
            "Calgary, Alberta, Canada", "Pune, India", "Chicago Office", "Denver", "Hybrid - Seattle",
            "Lisbon (hybrid)", "Austin, TX | Raleigh, NC | Columbus, OH", ""])

    def test_what_passed_before_with_home_named_still_does(self):
        self.passes(["Chicago, Illinois, United States", "Remote - United States", "remote, usa", "US-Remote",
                     "Remote (USA)", "Portland, OR, US"])

    def test_an_empty_place_list_turns_the_rule_off(self):
        with mock.patch.object(agent, "PLACE_PATTERNS", []), mock.patch.object(agent, "PLACE_DOTTED_PATTERN", None):
            self.passes(["Brazil - Remote", "Remote (Poland)"])


class AUserInTheUnitedKingdom(Base):
    """The same check for a made-up user who works from somewhere else: the
    United States is then a place like any other."""
    HOME = ("uk", "united kingdom", "great britain", "england", "scotland", "wales")
    EXCLUDED = ("india", "philippines")
    REGIONS = ("apac", "latam", "apj", "anz", "asia", "americas")

    def test_home_passes(self):
        self.passes(["remote", "Remote - UK", "Remote (U.K.)", "Leeds, United Kingdom", "Remote, Scotland",
                     "Remote - England"])

    def test_remote_in_the_united_states_is_somewhere_else(self):
        self.turned_away(["Remote - United States", "Remote (US)", "US - Remote", "Remote U.S.", "Remote, USA",
                          "Remote (Poland)", "Remote - Americas", "Brazil - Remote"])

    def test_several_places_pass_when_one_is_home(self):
        self.passes(["Remote, United Kingdom; Remote, United States", "Remote - US or UK",
                     "Remote, Germany | Remote, United Kingdom"])
        self.turned_away(["Remote, Germany | Remote, United States", "Remote - US or Canada"])


class Patterns(unittest.TestCase):
    def test_dotted_abbreviations(self):
        rx = agent._dotted_pattern(["us", "usa", "amer", "americas"])
        for text in ("Remote U.S.", "U.S remote", "Remote (U.S.A.)", "remote u. s."):
            self.assertTrue(rx.search(text), text)
        for text in ("Remote US", "bus depot", "Remote - Americas", "p.u.s.h"):
            self.assertFalse(rx.search(text), text)
        self.assertIsNone(agent._dotted_pattern(["americas", "united states"]))

    def test_namesakes(self):
        rx = agent._namesake_pattern(["new mexico", "ontario, ca"])
        self.assertTrue(rx.search("Remote - New  Mexico"))
        self.assertTrue(rx.search("Ontario,CA (Remote)"))
        self.assertFalse(rx.search("Toronto, Ontario, Canada"))
        self.assertIsNone(agent._namesake_pattern([]))

    def test_the_place_list_names_every_default_home_too(self):
        # nothing assumes where the user lives: the United States is on the list
        names = {kw for kw, _ in agent.PLACE_PATTERNS}
        self.assertTrue({"united states", "usa", "us", "united kingdom", "germany", "japan"} <= names, names)


class ThisPerson(unittest.TestCase):
    """As the test person in KIT_SETTINGS_DIR, with their own settings."""

    def test_remote_alone_and_their_own_places_pass(self):
        self.assertIsNone(agent.location_rejection_reason("Remote"))
        for kw in agent.US_LOCATION_KEYWORDS:
            with self.subTest(place=kw):
                self.assertIsNone(agent.location_rejection_reason(f"Remote - {kw}"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
