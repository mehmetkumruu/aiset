"""Setup states of aiset-init: empty folder, pending draft, locked (done) and legacy rosters."""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from aiset import init_team, registry  # noqa: E402


class SetupStatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.ws = os.path.join(self.root, "workspace")
        os.makedirs(self.ws)
        self.bin_dir = os.path.join(self.root, "bin")
        self.old_home = os.environ.get("AISET_HOME")
        os.environ["AISET_HOME"] = os.path.join(self.root, ".aiset")
        self.out = []

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("AISET_HOME", None)
        else:
            os.environ["AISET_HOME"] = self.old_home
        self.tmp.cleanup()

    def add_repo(self, name):
        d = os.path.join(self.ws, name)
        os.makedirs(os.path.join(d, ".git"))
        with open(os.path.join(d, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write(f"[project]\nname = '{name}'\n")

    def write_roster(self, roster):
        team_dir = os.path.join(self.ws, ".claude", "team")
        os.makedirs(team_dir, exist_ok=True)
        with open(os.path.join(team_dir, "roster.json"), "w", encoding="utf-8") as f:
            json.dump(roster, f)

    def run_init(self, *args):
        with (
            patch.object(sys, "argv", ["aiset-init", self.ws, "--team", "Demo", *args]),
            patch.object(registry, "scripts_dir", return_value=(self.bin_dir, True)),
            patch("builtins.print", side_effect=lambda *a, **k: self.out.append(" ".join(map(str, a)))),
        ):
            init_team.main()
        with open(os.path.join(self.ws, ".claude", "team", "roster.json"), encoding="utf-8") as f:
            return json.load(f)

    def owner_of(self, roster, repo):
        return next((m for m in roster["members"] if repo in (m.get("repos") or [])), None)

    def member(self, mid, repos, **extra):
        return {"id": mid, "name": mid.title(), "role": "Backend Engineer", "zone": "eng", "color": "#22c55e",
                "knowledge": mid + ".md", "repos": repos, "stack": "Python", "checks": [], "duty": "x", **extra}

    def fixed(self):
        return [
            {"id": "pm", "name": "Patron", "role": "Project Manager", "zone": "pm", "color": "#ec4899",
             "knowledge": None, "duty": "pm"},
            {"id": "tester", "name": "Derya", "role": "QA Engineer", "zone": "qa", "color": "#eab308",
             "knowledge": None, "duty": "qa", "model": "haiku"},
        ]

    def test_empty_folder_gets_pending_core_team(self):
        with open(os.path.join(self.ws, "idea.md"), "w", encoding="utf-8") as f:
            f.write("an idea\n")
        roster = self.run_init()
        self.assertEqual([m["id"] for m in roster["members"]], ["pm", "tester", "integration-checker"])
        self.assertEqual(roster["setup"], "pending")
        self.assertNotIn("layout", roster)
        self.assertTrue(os.path.isfile(os.path.join(self.ws, ".claude", "agents", "pm.md")))

    def test_code_without_git_still_stops(self):
        with open(os.path.join(self.ws, "app.py"), "w", encoding="utf-8") as f:
            f.write("print(1)\n")
        with self.assertRaises(SystemExit) as cm:
            self.run_init()
        self.assertIn("git init", str(cm.exception))

    def test_existing_roster_with_code_but_no_scannable_repo_does_not_stop(self):
        os.makedirs(os.path.join(self.ws, ".git"))
        os.makedirs(os.path.join(self.ws, "backend", "cmd"))
        with open(os.path.join(self.ws, "backend", "cmd", "main.go"), "w", encoding="utf-8") as f:
            f.write("package main\n")
        self.write_roster({"team": "Demo", "setup": "done", "layout": "monorepo",
                           "members": self.fixed() + [self.member("backend", ["backend"])]})
        roster = self.run_init()
        self.assertEqual(roster["setup"], "done")
        self.assertIsNotNone(self.owner_of(roster, "backend"))

    def test_new_populated_roster_is_pending(self):
        self.add_repo("service")
        roster = self.run_init()
        self.assertEqual(roster["setup"], "pending")
        self.assertEqual(roster["layout"], "multi-repo")
        self.assertIsNotNone(self.owner_of(roster, "service"))

    def test_pending_next_text_starts_the_pm_not_the_briefs(self):
        self.add_repo("service")
        self.run_init()
        text = "\n".join(self.out)
        self.assertIn("sets the team up first", text)
        self.assertNotIn("build the knowledge briefs", text)

    def test_legacy_next_text_keeps_the_briefs(self):
        self.add_repo("service")
        self.write_roster({"team": "Demo", "members": self.fixed() + [self.member("service", ["service"])]})
        self.run_init()
        self.assertIn("build the knowledge briefs", "\n".join(self.out))

    def test_done_roster_does_not_auto_add(self):
        self.add_repo("service")
        self.add_repo("mobile")
        self.write_roster({"team": "Demo", "setup": "done", "layout": "multi-repo",
                           "members": self.fixed() + [self.member("service", ["service"])]})
        roster = self.run_init()
        self.assertIsNone(self.owner_of(roster, "mobile"))
        text = "\n".join(self.out)
        self.assertIn("mobile", text)
        self.assertIn("aiset team", text)

    def test_done_roster_stack_group_does_not_auto_assign(self):
        self.add_repo("service")
        self.add_repo("mobile")
        self.write_roster({"team": "Demo", "setup": "done", "group": "stack",
                           "members": self.fixed() + [self.member("python-backend", ["service"])]})
        roster = self.run_init()
        self.assertIsNone(self.owner_of(roster, "mobile"))

    def test_legacy_roster_keeps_auto_add(self):
        self.add_repo("service")
        self.add_repo("mobile")
        self.write_roster({"team": "Demo", "members": self.fixed() + [self.member("service", ["service"])]})
        roster = self.run_init()
        self.assertIsNotNone(self.owner_of(roster, "mobile"))
        self.assertNotIn("setup", roster)
        self.assertNotIn("layout", roster)

    def test_pending_roster_adds_to_draft(self):
        self.add_repo("service")
        self.add_repo("mobile")
        self.write_roster({"team": "Demo", "setup": "pending",
                           "members": self.fixed() + [self.member("service", ["service"])]})
        roster = self.run_init()
        self.assertIsNotNone(self.owner_of(roster, "mobile"))
        self.assertEqual(roster["setup"], "pending")


if __name__ == "__main__":
    unittest.main()
