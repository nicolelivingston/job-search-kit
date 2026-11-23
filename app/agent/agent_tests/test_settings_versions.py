"""Settings folders made by older kits keep working after an update.

fixtures/settings-v0.1.0/ holds the settings files exactly as v0.1.0 shipped
them (the blank template and one example person). Every module that reads
settings at import time must load from them, the setup page must read them,
and the settings update step (kit_settings.migrate) must leave them byte for
byte unchanged until a real migration exists. A setting that disappears from
the current templates without a version bump fails here.
    python3 app/agent/agent_tests/test_settings_versions.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
KIT = APP.parent
OLD = HERE / "fixtures" / "settings-v0.1.0"
sys.path.insert(0, str(APP))
import kit_settings   # noqa: E402

MODULES = ["agent/job_search_agent.py", "agent/fit_scoring.py", "agent/invariants.py",
           "agent/market_report.py", "resume/presend_gate.py", "resume/build_resume.py",
           "resume/build_letter.py", "wizard.py", "setup_model.py"]


def keys(folder):
    out = set()
    for f in sorted(Path(folder).glob("*.json")):
        for section, v in json.loads(f.read_text()).items():
            if isinstance(v, dict) and f.name != "app.json":
                out |= {f"{f.name}:{section}.{k}" for k in v}
            else:
                out.add(f"{f.name}:{section}")
    return out


class OldSettings(unittest.TestCase):
    def folder(self, which):
        """A Job Search folder: the old settings plus a bank and a data folder."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        shutil.copytree(OLD / which, root / "settings")
        bank = KIT / ("examples/priya-healthtech-pm/Evidence Bank" if which == "priya" else "templates/Evidence Bank")
        shutil.copytree(bank, root / "Evidence Bank")
        (root / "data").mkdir()
        return root / "settings"

    def test_every_module_loads(self):
        for which in ("template", "priya"):
            s = self.folder(which)
            env = dict(os.environ, KIT_SETTINGS_DIR=str(s), AGENT_DRY_RUN="1")
            for m in MODULES:
                path = APP / m
                code = (f"import sys, runpy; sys.path[:0] = [{str(path.parent)!r}, {str(APP)!r}, {str(APP / 'agent')!r}]; "
                        f"import importlib; importlib.import_module({path.stem!r})")
                with self.subTest(settings=which, module=m):
                    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(path.parent),
                                       capture_output=True, text=True, timeout=120)
                    self.assertEqual(r.returncode, 0, r.stderr[-1500:])

    def test_setup_page_reads_them(self):
        import setup_model
        for which in ("template", "priya"):
            with self.subTest(settings=which):
                answers = setup_model.read_answers(self.folder(which))
                self.assertIsInstance(answers, dict)
                self.assertTrue(answers)

    def test_update_brings_a_v0_folder_forward(self):
        """v0.1.0 folders reach the current version: the v2 step removes the two
        retired 48-hour-rule settings, the v3 step the unused remote.co feed,
        the v4 step adds the new remote-with-a-catch phrases, the v5 step
        adds the 90-day age band, and the v6 step adds the player-coach
        phrases (after one backup), and nothing else changes."""
        for which in ("template", "priya"):
            s = self.folder(which)
            before = {f.name: f.read_bytes() for f in s.iterdir()}
            calls = []
            changes, warning = kit_settings.migrate(s, backup=lambda: calls.append(1))
            with self.subTest(settings=which):
                self.assertIsNone(warning)
                self.assertEqual(calls, [1])
                self.assertEqual(len(changes), 6, changes)
                self.assertTrue(all(any(k in c for k in ("ASK_EXPIRY_DAYS", "NO_DECISION_VERDICT", "REMOTE_CO_FEEDS",
                                                         "remote-with-a-catch", "more than 90 days", "player-coach"))
                                    for c in changes))
                after = {f.name: f.read_bytes() for f in s.iterdir()}
                self.assertEqual({n for n in before if before[n] != after.get(n)}, {"criteria.json", "app.json"})
                agent = json.loads((s / "criteria.json").read_text())["agent"]
                self.assertFalse(set(kit_settings.RETIRED_V2) & set(agent))
                feeds = json.loads((s / "criteria.json").read_text())["board_feeds"]
                self.assertNotIn("REMOTE_CO_FEEDS", feeds)
                # the remote-with-a-catch rule now reads the same as a new folder's
                rule = lambda folder: next(h["$tuple"] for h in json.loads((Path(folder) / "criteria.json").read_text())
                                           ["fit_scoring"]["HARD_RULES"] if h["$tuple"][0] == "remote-catch")
                self.assertEqual(rule(s), rule(KIT / "templates" / "settings"))
                # ...and so do the age bands
                bands = lambda folder: json.loads((Path(folder) / "criteria.json").read_text())["fit_scoring"]["FRESHNESS_BANDS"]
                self.assertEqual(bands(s), bands(KIT / "templates" / "settings"))
                self.assertEqual(kit_settings.folder_settings_version(s), kit_settings.SETTINGS_VERSION)
                # a second run changes nothing
                changes, warning = kit_settings.migrate(s, backup=lambda: self.fail("no backup expected"))
                self.assertEqual((changes, warning), ([], None))


class Versions(unittest.TestCase):
    def test_v3_removes_the_retired_scoring_rules(self):
        files = {"criteria.json": {"board_feeds": {"WWR_FEEDS": ["x"], "REMOTE_CO_FEEDS": ["y"]},
                                   "fit_scoring": {"INFRA_DOMAIN": "a", "PLANNING_DOMAIN": "b",
                                                   "AI_BUSINESS_BONUS": {"points": 4}, "WORK_CAP": 30}}}
        changes = kit_settings.MIGRATIONS[2](files)
        self.assertEqual(len(changes), 4)
        self.assertEqual(files["criteria.json"], {"board_feeds": {"WWR_FEEDS": ["x"]}, "fit_scoring": {"WORK_CAP": 30}})
        self.assertEqual(kit_settings.MIGRATIONS[2](files), [])

    def test_v4_adds_the_remote_catch_phrases(self):
        mine = ["remote-friendly", "my own phrase", "not remote only"]
        files = {"criteria.json": {"fit_scoring": {"HARD_RULES": [
            {"$tuple": ["remote-hybrid", {"$rx": ["hybrid"]}, "skip", "Fails fully-remote rule"]},
            {"$tuple": ["remote-catch", {"$rx": list(mine)}, "ask", "Remote with a catch; check wording"]}]}}}
        changes = kit_settings.MIGRATIONS[3](files)
        self.assertEqual(len(changes), 1)
        self.assertIn(f"added {len(kit_settings.REMOTE_CATCH_V4) - 1} phrases", changes[0])   # one was already there
        rules = {h["$tuple"][0]: h["$tuple"][1]["$rx"] for h in files["criteria.json"]["fit_scoring"]["HARD_RULES"]}
        self.assertEqual(rules["remote-catch"][:3], mine)   # the folder's own phrases, in order
        self.assertEqual(set(rules["remote-catch"]), set(mine) | set(kit_settings.REMOTE_CATCH_V4))
        self.assertEqual(rules["remote-hybrid"], ["hybrid"])
        self.assertEqual(kit_settings.MIGRATIONS[3](files), [])   # a second run changes nothing
        # a folder without the rule (or without hard rules at all) is left alone
        for other in ({"criteria.json": {"fit_scoring": {"HARD_RULES": [{"$tuple": ["contract", {"$rx": ["1099"]}, "skip", "x"]}]}}},
                      {"criteria.json": {"fit_scoring": {}}}, {}):
            before = json.dumps(other, sort_keys=True)
            self.assertEqual(kit_settings.MIGRATIONS[3](other), [])
            self.assertEqual(json.dumps(other, sort_keys=True), before)
        # every phrase is a pattern the scorer can build
        import re
        for p in kit_settings.REMOTE_CATCH_V4:
            re.compile(p[1:] if p.startswith("~") else re.escape(p))

    def test_v5_adds_the_90_day_age_band(self):
        band = lambda *t: {"$tuple": list(t)}
        kit = [band(7, 5, "posted this week"), band(60, -5, "open 1 to 2 months"), band(None, -10, "open over 2 months")]
        files = {"criteria.json": {"fit_scoring": {"FRESHNESS_BANDS": list(kit)}}}
        changes = kit_settings.MIGRATIONS[4](files)
        self.assertEqual(len(changes), 1)
        self.assertIn("more than 90 days", changes[0])
        self.assertEqual(files["criteria.json"]["fit_scoring"]["FRESHNESS_BANDS"],
                         kit[:-1] + [band(90, -10, "open over 2 months"), band(None, -15, "open over 3 months")])
        self.assertEqual(kit_settings.MIGRATIONS[4](files), [])   # a second run changes nothing
        # bands the user changed, or a folder without them, are left alone
        mine = [band(7, 5, "posted this week"), band(None, -20, "open over a week")]
        for other in ({"criteria.json": {"fit_scoring": {"FRESHNESS_BANDS": list(mine)}}},
                      {"criteria.json": {"fit_scoring": {"FRESHNESS_BANDS": []}}}, {"criteria.json": {"fit_scoring": {}}}, {}):
            before = json.dumps(other, sort_keys=True)
            self.assertEqual(kit_settings.MIGRATIONS[4](other), [])
            self.assertEqual(json.dumps(other, sort_keys=True), before)

    def test_v6_adds_the_player_coach_phrases(self):
        mine = ["direct reports", "my own phrase"]
        files = {"criteria.json": {"fit_scoring": {"HARD_RULES": [
            {"$tuple": ["contract", {"$rx": ["1099"]}, "skip", "Contract or temporary"]},
            {"$tuple": ["people-manager", {"$rx": list(mine)}, "skip", "People-manager role (direct reports)"]}]}}}
        changes = kit_settings.MIGRATIONS[5](files)
        self.assertEqual(len(changes), 1)
        self.assertIn("player-coach", changes[0])
        rules = {h["$tuple"][0]: h["$tuple"][1]["$rx"] for h in files["criteria.json"]["fit_scoring"]["HARD_RULES"]}
        self.assertEqual(rules["people-manager"], mine + list(kit_settings.PEOPLE_MANAGER_V6))
        self.assertEqual(rules["contract"], ["1099"])
        self.assertEqual(kit_settings.MIGRATIONS[5](files), [])   # a second run changes nothing
        # a user open to managing people has no such rule: nothing is added
        for other in ({"criteria.json": {"fit_scoring": {"HARD_RULES": [{"$tuple": ["contract", {"$rx": ["1099"]}, "skip", "x"]}]}}},
                      {"criteria.json": {"fit_scoring": {}}}, {}):
            before = json.dumps(other, sort_keys=True)
            self.assertEqual(kit_settings.MIGRATIONS[5](other), [])
            self.assertEqual(json.dumps(other, sort_keys=True), before)
        import re
        for p in kit_settings.PEOPLE_MANAGER_V6:
            re.compile(p[1:])

    def test_template_carries_the_current_version(self):
        self.assertEqual(kit_settings.folder_settings_version(KIT / "templates" / "settings"),
                         kit_settings.SETTINGS_VERSION)

    def test_every_version_has_a_step(self):
        self.assertEqual(sorted(kit_settings.MIGRATIONS), list(range(kit_settings.SETTINGS_VERSION)))

    def test_removed_settings_need_a_bump(self):
        # Renaming or removing a setting breaks older folders unless a migration
        # moves it. Bump SETTINGS_VERSION, add the step, then update this baseline.
        gone = keys(OLD / "template") - keys(KIT / "templates" / "settings")
        if kit_settings.SETTINGS_VERSION in (5, 6):   # v6 only adds phrases
            self.assertEqual(gone, {f"criteria.json:agent.{k}" for k in kit_settings.RETIRED_V2}
                             | {"criteria.json:board_feeds.REMOTE_CO_FEEDS"},
                             "settings removed or renamed since v0.1.0 without a migration")

    def test_newer_settings_warn_and_write_nothing(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "app.json").write_text(json.dumps({"settings_version": kit_settings.SETTINGS_VERSION + 5}))
        before = (d / "app.json").read_bytes()
        changes, warning = kit_settings.migrate(d, backup=lambda: self.fail("no backup expected"))
        self.assertEqual(changes, [])
        self.assertIn("newer version of the kit", warning)
        self.assertEqual((d / "app.json").read_bytes(), before)

    def test_a_real_step_backs_up_then_writes(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "app.json").write_text(json.dumps({"tracker": "local"}))
        (d / "criteria.json").write_text(json.dumps({"agent": {"OLD_NAME": 3}}))
        (d / "resume.json").write_text(json.dumps({"presend_gate": {}}))
        untouched = (d / "resume.json").read_bytes()

        def rename(files):
            a = files["criteria.json"]["agent"]
            a["NEW_NAME"] = a.pop("OLD_NAME")
            return ["renamed OLD_NAME to NEW_NAME"]
        order = []
        saved = dict(kit_settings.MIGRATIONS)
        kit_settings.MIGRATIONS[0] = lambda files: (order.append("step"), rename(files))[1]
        try:
            changes, warning = kit_settings.migrate(d, backup=lambda: order.append("backup"))
        finally:
            kit_settings.MIGRATIONS.clear()
            kit_settings.MIGRATIONS.update(saved)
        self.assertEqual(changes, ["renamed OLD_NAME to NEW_NAME"])
        self.assertEqual(order, ["step", "backup"])
        self.assertEqual(json.loads((d / "criteria.json").read_text()), {"agent": {"NEW_NAME": 3}})
        self.assertEqual(kit_settings.folder_settings_version(d), kit_settings.SETTINGS_VERSION)
        self.assertEqual((d / "resume.json").read_bytes(), untouched)


if __name__ == "__main__":
    unittest.main(verbosity=2)
