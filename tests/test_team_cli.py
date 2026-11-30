"""aiset team: show, propose, apply (once, while pending), add-owner / assign (after setup) and redo."""

import contextlib
import glob
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from aiset import cli, init_team, registry, team  # noqa: E402
from aiset.sync_names import SETUP_START  # noqa: E402


class TeamCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.ws = os.path.join(self.root, "workspace")
        os.makedirs(self.ws)
        self.bin_dir = os.path.join(self.root, "bin")
        self.old_env = {k: os.environ.get(k) for k in ("AISET_HOME", "AISET_WORKSPACE")}
        os.environ["AISET_HOME"] = os.path.join(self.root, ".aiset")
        os.environ["AISET_WORKSPACE"] = self.ws
        self.team_dir = os.path.join(self.ws, ".claude", "team")
        self.agents = os.path.join(self.ws, ".claude", "agents")

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    # -- helpers ------------------------------------------------------------------------------------------

    def add_repo(self, name):
        d = os.path.join(self.ws, name)
        os.makedirs(os.path.join(d, ".git"))
        with open(os.path.join(d, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write(f"[project]\nname = '{name}'\n")

    def run_init(self):
        with (
            patch.object(sys, "argv", ["aiset-init", self.ws, "--team", "Demo"]),
            patch.object(registry, "scripts_dir", return_value=(self.bin_dir, True)),
            patch("builtins.print"),
        ):
            init_team.main()
        return self.roster()

    def roster(self):
        with open(os.path.join(self.team_dir, "roster.json"), encoding="utf-8") as f:
            return json.load(f)

    def save_roster(self, roster):
        with open(os.path.join(self.team_dir, "roster.json"), "w", encoding="utf-8") as f:
            json.dump(roster, f)

    def team(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf), \
                patch.object(registry, "scripts_dir", return_value=(self.bin_dir, True)):
            code = team.main(list(args))
        return code, buf.getvalue()

    def write_proposal(self, members, **kw):
        os.makedirs(os.path.join(self.team_dir, "setup"), exist_ok=True)
        with open(os.path.join(self.team_dir, "setup", "proposal.json"), "w", encoding="utf-8") as f:
            json.dump({"team": "Demo", "members": members, **kw}, f)

    def code_of(self, out):
        m = re.search(r"confirm code: ([0-9a-f]{12})", out)
        self.assertTrue(m, out)
        return m.group(1)

    def backend(self, **kw):
        return {"id": "backend", "name": "Deniz", "kind": "owner", "role": "Backend Engineer", "repos": ["backend"],
                "stack": "Python · FastAPI", "checks": ["pytest"], "model": "sonnet", **kw}

    def payments(self):
        return {"id": "payments", "name": "Selin", "kind": "advisor", "role": "Payments Advisor",
                "focus": "Stripe, refunds, PCI-DSS", "model": "sonnet"}

    def apply_empty(self, **kw):
        self.run_init()
        self.write_proposal([self.backend(), self.payments()], **kw)
        code, out = self.team("propose")
        self.assertEqual(code, 0, out)
        return self.team("apply", "--confirm", self.code_of(out))

    # -- tests --------------------------------------------------------------------------------------------

    def test_apply_full_flow_empty_project(self):
        code, out = self.apply_empty()
        self.assertEqual(code, 0, out)
        roster = self.roster()
        self.assertEqual(roster["setup"], "done")
        self.assertTrue(os.path.isfile(os.path.join(self.agents, "payments.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.agents, "backend.md")))
        self.assertTrue(glob.glob(os.path.join(self.team_dir, "setup", "applied-*.json")))
        self.assertIn("next session", out)
        with open(os.path.join(self.agents, "pm.md"), encoding="utf-8") as f:
            self.assertNotIn(SETUP_START, f.read())
        self.assertFalse(os.path.isdir(os.path.join(self.ws, ".git")))  # multi-repo: nothing created

    def test_propose_shows_changes_and_writes_nothing(self):
        self.run_init()
        before = self.roster()
        self.write_proposal([self.backend(), self.payments(), {"id": "tester", "model": "sonnet"}])
        code, out = self.team("propose")
        self.assertEqual(code, 0, out)
        self.assertIn("added", out)
        self.assertIn("changed", out)
        self.assertEqual(self.roster(), before)
        code, out = self.team("propose", "--json")
        data = json.loads(out)
        self.assertEqual(data["errors"], [])
        changes = {r["id"]: r["change"] for r in data["members"]}
        self.assertEqual(changes["backend"], "added")
        self.assertEqual(changes["tester"], "changed")
        self.assertEqual(changes["pm"], "")

    def test_propose_reports_errors(self):
        self.run_init()
        self.write_proposal([self.backend(model="gpt")])
        code, out = self.team("propose")
        self.assertEqual(code, 1)
        self.assertIn("gpt", out)
        self.assertNotIn("confirm code", out)

    def test_propose_warns_about_unknown_skills(self):
        self.run_init()
        self.write_proposal([self.backend(skills={"nope": "x", "simplify": "y"})])
        with patch("aiset.kit.inventory", return_value={"skills": [{"name": "simplify"}], "mcp": []}):
            code, out = self.team("propose")
        self.assertEqual(code, 0, out)
        self.assertIn("nope", out)
        from aiset import kit
        with patch("aiset.kit.inventory", side_effect=kit.KitError("no claude")):
            code, out = self.team("propose")
        self.assertEqual(code, 0, out)

    def test_apply_rejects_changed_proposal(self):
        self.run_init()
        self.write_proposal([self.backend()])
        code, out = self.team("propose")
        old = self.code_of(out)
        self.write_proposal([self.backend(name="Ece")])
        code, out = self.team("apply", "--confirm", old)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.roster()["setup"], "pending")
        self.assertFalse(os.path.exists(os.path.join(self.agents, "backend.md")))

    def test_apply_only_when_pending(self):
        code, out = self.apply_empty()
        self.assertEqual(code, 0, out)
        code, out = self.team("propose")
        code, out = self.team("apply", "--confirm", self.code_of(out))
        self.assertEqual(code, 1, out)

    def test_apply_monorepo_runs_git_init(self):
        code, out = self.apply_empty(layout="monorepo")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isdir(os.path.join(self.ws, ".git")))
        self.assertEqual(self.roster()["layout"], "monorepo")

    def test_apply_multi_repo_does_not_git_init(self):
        code, out = self.apply_empty(layout="multi-repo")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.isdir(os.path.join(self.ws, ".git")))

    def test_dropped_member_file_kept_if_edited(self):
        roster = self.run_init()
        roster["members"].append({"id": "old", "name": "Eski", "role": "Engineer", "kind": "owner", "zone": "eng",
                                  "knowledge": "old.md", "repos": ["legacy"], "stack": "Go", "checks": [], "duty": "x"})
        self.save_roster(roster)
        init_team.write_agents(self.ws, roster, [], False)
        path = os.path.join(self.agents, "old.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(init_team.MARKER, ""))
        self.write_proposal([self.backend()])
        code, out = self.team("propose")
        code, out = self.team("apply", "--confirm", self.code_of(out))
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(path))
        self.assertIn("old", out)
        self.assertIn("kept", out)
        self.assertNotIn("old", [m["id"] for m in self.roster()["members"]])

    def test_dropped_member_generated_file_removed(self):
        roster = self.run_init()
        roster["members"].append({"id": "old", "name": "Eski", "role": "Engineer", "kind": "owner", "zone": "eng",
                                  "knowledge": "old.md", "repos": ["legacy"], "stack": "Go", "checks": [], "duty": "x"})
        self.save_roster(roster)
        init_team.write_agents(self.ws, roster, [], False)
        self.write_proposal([self.backend()])
        code, out = self.team("propose")
        code, out = self.team("apply", "--confirm", self.code_of(out))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.agents, "old.md")))

    def test_add_owner_locked_rules(self):
        self.add_repo("service")
        roster = self.run_init()
        common = ["--id", "mobile", "--name", "Ece", "--role", "Mobile Engineer", "--stack", "Flutter",
                  "--checks", "flutter test", "--why", "the app is next"]
        code, out = self.team("add-owner", "--folder", "mobile", *common)
        self.assertEqual(code, 1, out)  # still pending: the setup proposal adds owners
        roster["setup"] = "done"
        self.save_roster(roster)
        code, out = self.team("add-owner", "--folder", "service", *common)
        self.assertEqual(code, 1, out)
        code, out = self.team("add-owner", "--folder", "mobile", *common)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.roster(), roster)
        code, out = self.team("add-owner", "--folder", "mobile", *common, "--confirm", self.code_of(out))
        self.assertEqual(code, 0, out)
        mobile = next(m for m in self.roster()["members"] if "mobile" in (m.get("repos") or []))
        self.assertEqual(mobile["id"], "mobile")
        self.assertEqual(mobile["checks"], ["flutter test"])
        self.assertEqual(mobile["model"], "sonnet")  # no --model: the engineer default
        self.assertTrue(os.path.isfile(os.path.join(self.agents, "mobile.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.team_dir, "knowledge", "mobile.md")))
        self.assertIn("next session", out)
        code, out = self.team("add-owner", "--folder", "web", *common, "--confirm", "000000000000")
        self.assertEqual(code, 1, out)

    def test_assign(self):
        code, out = self.apply_empty()
        self.assertEqual(code, 0, out)
        code, out = self.team("assign", "--folder", "backend", "--to", "backend")
        self.assertEqual(code, 1, out)  # already owned
        code, out = self.team("assign", "--folder", "worker", "--to", "payments")
        self.assertEqual(code, 1, out)  # an advisor owns nothing
        code, out = self.team("assign", "--folder", "worker", "--to", "backend")
        self.assertEqual(code, 0, out)
        code, out = self.team("assign", "--folder", "worker", "--to", "backend", "--confirm", self.code_of(out))
        self.assertEqual(code, 0, out)
        backend = next(m for m in self.roster()["members"] if m["id"] == "backend")
        self.assertIn("worker", backend["repos"])

    def test_redo_sets_pending(self):
        code, out = self.apply_empty()
        self.assertEqual(code, 0, out)
        before = self.roster()["members"]
        code, out = self.team("redo")
        self.assertEqual(code, 0, out)
        roster = self.roster()
        self.assertEqual(roster["setup"], "pending")
        self.assertEqual(roster["members"], before)
        with open(os.path.join(self.agents, "pm.md"), encoding="utf-8") as f:
            self.assertIn(SETUP_START, f.read())

    def test_show(self):
        code, out = self.apply_empty()
        code, out = self.team("show", "--json")
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual(data["setup"], "done")
        self.assertEqual(data["planned"], ["backend"])
        kinds = {m["id"]: m["kind"] for m in data["members"]}
        self.assertEqual(kinds["payments"], "advisor")
        self.assertEqual(kinds["backend"], "owner")
        code, out = self.team()
        self.assertEqual(code, 0, out)
        self.assertIn("payments", out)

    def test_runs_as_a_file(self):
        self.run_init()
        p = subprocess.run([sys.executable, os.path.join(SRC, "aiset", "team.py"), "show", "--json", "--workspace", self.ws],
                           check=False, capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["setup"], "pending")

    def test_cli_dispatch(self):
        self.run_init()
        buf = io.StringIO()
        with patch.object(sys, "argv", ["aiset", "team", "show", "--json"]), contextlib.redirect_stdout(buf):
            code = cli.main()
        self.assertEqual(code, 0)
        self.assertIn("setup", json.loads(buf.getvalue()))


if __name__ == "__main__":
    unittest.main()
