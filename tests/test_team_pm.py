"""The PM's team setup block (only while setup is pending), advisor rules and the team lock."""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from aiset import init_team, registry, sync_names  # noqa: E402
from aiset.sync_names import SETUP_END, SETUP_START, set_setup  # noqa: E402


class TeamPMTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "ws")
        os.makedirs(self.ws)
        self.old_home = os.environ.get("AISET_HOME")
        os.environ["AISET_HOME"] = os.path.join(self.tmp.name, "home")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("AISET_HOME", None)
        else:
            os.environ["AISET_HOME"] = self.old_home
        self.tmp.cleanup()

    def pm_text(self, setup=None):
        roster = init_team.core_roster(self.ws, "Demo")
        roster.pop("setup", None)
        if setup:
            roster["setup"] = setup
        init_team.write_agents(self.ws, roster, [], False)
        with open(os.path.join(self.ws, ".claude", "agents", "pm.md"), encoding="utf-8") as f:
            return f.read(), roster

    def test_setup_block_only_while_pending(self):
        text, roster = self.pm_text()
        self.assertNotIn(SETUP_START, text)
        pending = set_setup(text, {**roster, "setup": "pending"})
        self.assertIn(SETUP_START, pending)
        self.assertIn(SETUP_END, pending)
        self.assertIn("aiset team propose", pending)
        self.assertIn("proposal.json", pending)
        self.assertIn(".claude/team/project.md", pending)
        # placed after the Team section, before the request flow
        self.assertLess(pending.index("## Team\n"), pending.index(SETUP_START))
        self.assertLess(pending.index(SETUP_END), pending.index("## How a request goes"))
        self.assertEqual(set_setup(pending, {**roster, "setup": "pending"}), pending)
        for done in ({**roster, "setup": "done"}, roster):
            cleared = set_setup(pending, done)
            self.assertNotIn(SETUP_START, cleared)
            self.assertNotIn("aiset team propose", cleared)
            self.assertEqual(set_setup(cleared, done), cleared)

    def test_restart_line_uses_pm_command(self):
        text, roster = self.pm_text()
        custom = set_setup(text, {**roster, "setup": "pending", "pmCommand": "shop-pm"})
        self.assertIn("`shop-pm` in this folder", custom)
        no_cmd = {k: v for k, v in roster.items() if k != "pmCommand"}
        default = set_setup(text, {**no_cmd, "setup": "pending"})
        self.assertIn("`claude --agent pm` in this folder", default)
        self.assertNotIn("demo-pm", default)

    def test_paths_come_from_team_dir_not_the_text(self):
        bare = "# PM\n\n## Team\n\n| a | b |\n\n## How a request goes\n\nwork\n"
        roster = {"team": "Demo", "setup": "pending", "members": []}
        rel = set_setup(bare, roster)
        self.assertIn("`.claude/team/project.md`", rel)
        self.assertIn("`.claude/team/setup/proposal.json`", rel)
        given = set_setup(bare, roster, "C:\\ws\\.claude\\team")
        self.assertIn("`C:/ws/.claude/team/project.md`", given)
        self.assertIn("`C:/ws/.claude/team/setup/proposal.json`", given)
        # init passes its own team dir
        text, _ = self.pm_text("pending")
        team_dir = self.ws.replace("\\", "/") + "/.claude/team"
        self.assertIn(f"`{team_dir}/setup/proposal.json`", text)

    def test_first_init_names_the_launcher(self):
        bin_dir = os.path.join(self.tmp.name, "bin")
        with patch.object(sys, "argv", ["aiset-init", self.ws, "--team", "Demo"]), \
                patch.object(registry, "scripts_dir", return_value=(bin_dir, True)), patch("builtins.print"):
            init_team.main()
        with open(os.path.join(self.ws, ".claude", "agents", "pm.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(SETUP_START, text)
        self.assertIn("`demo-pm` in this folder", text)

    def test_init_writes_block_when_pending(self):
        text, _ = self.pm_text("pending")
        self.assertIn(SETUP_START, text)
        self.assertEqual(text.count(SETUP_START), 1)

    def test_pm_has_advisor_and_lock_rules(self):
        text, _ = self.pm_text()
        self.assertIn("advisor", text)
        self.assertIn("aiset team add-owner", text)
        self.assertIn("never run `aiset team redo`", text.replace("Never run", "never run"))
        self.assertNotIn("{{", text)

    def test_sync_removes_block_after_done(self):
        text, roster = self.pm_text("pending")
        agents = os.path.join(self.ws, ".claude", "agents")
        self.assertIn(SETUP_START, text)
        with patch.object(sync_names, "AGENTS", agents):
            sync_names.sync({**roster, "setup": "done"})
        with open(os.path.join(agents, "pm.md"), encoding="utf-8") as f:
            after = f.read()
        self.assertNotIn(SETUP_START, after)
        self.assertIn("## How a request goes", after)

    def test_sync_writes_block_with_workspace_team_dir(self):
        text, roster = self.pm_text()
        agents = os.path.join(self.ws, ".claude", "agents")
        self.assertNotIn(SETUP_START, text)
        with patch.object(sync_names, "AGENTS", agents):
            sync_names.sync({**roster, "setup": "pending"})
        with open(os.path.join(agents, "pm.md"), encoding="utf-8") as f:
            after = f.read()
        team_dir = self.ws.replace("\\", "/") + "/.claude/team"
        self.assertIn(f"`{team_dir}/setup/proposal.json`", after)


if __name__ == "__main__":
    unittest.main()
