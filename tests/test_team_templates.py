"""Agent files for advisors, planned folders and the project file pointer."""

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from aiset import init_team


def advisor():
    return {"id": "payments", "name": "Pia", "role": "Payments Advisor", "zone": "advisor", "color": "#06b6d4",
            "kind": "advisor", "focus": "Stripe, PCI-DSS", "knowledge": "payments.md", "duty": ""}


def planned_owner():
    return {"id": "backend", "name": "Deniz", "role": "Backend Engineer", "zone": "backend", "color": "#3b82f6",
            "knowledge": "backend.md", "duty": "API", "repos": ["backend"],
            "stack": "Python · FastAPI", "checks": ["pytest"]}


class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = os.path.join(self.tmp.name, "ws")
        os.makedirs(self.ws)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, extra, layout=None):
        roster = init_team.core_roster(self.ws, "Demo")
        roster["members"].extend(extra)
        if layout:
            roster["layout"] = layout
        os.makedirs(os.path.join(self.ws, ".claude", "team", "knowledge"))
        init_team.write_agents(self.ws, roster, [], False)
        init_team.write_briefs(self.ws, roster)
        return roster

    def agent(self, id_):
        with open(os.path.join(self.ws, ".claude", "agents", id_ + ".md"), encoding="utf-8") as f:
            return f.read()

    def test_advisor_file_is_read_only(self):
        self.build([advisor()])
        text = self.agent("payments")
        self.assertRegex(text, r"(?m)^tools: Read, Grep, Glob, Bash, WebSearch, WebFetch$")
        self.assertIn("Stripe, PCI-DSS", text)
        self.assertIn("STATUS: ok", text)

    def test_web_research_tools_only_for_pm_and_advisors(self):
        self.build([advisor()])
        for id_ in ("pm", "payments"):
            tools = re.search(r"(?m)^tools: (.*)$", self.agent(id_)).group(1).split(", ")
            self.assertIn("WebSearch", tools, id_)
            self.assertIn("WebFetch", tools, id_)
        for id_ in ("tester", "integration-checker"):
            self.assertNotIn("Web", re.search(r"(?m)^tools: (.*)$", self.agent(id_)).group(1), id_)

    def test_web_research_needs_approval(self):
        self.build([advisor()])
        pm = self.agent("pm")
        self.assertIn("## Web research", pm)
        self.assertIn("AskUserQuestion", pm.split("## Web research", 1)[1].split("\n## ", 1)[0])
        self.assertIn("RESEARCH:", pm)
        adv = self.agent("payments")
        self.assertIn("## Web research", adv)
        self.assertIn("RESEARCH:", adv)

    def test_advisor_brief_is_created(self):
        self.build([advisor()])
        with open(os.path.join(self.ws, ".claude", "team", "knowledge", "payments.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("STATUS: stub", text)
        self.assertIn("Stripe, PCI-DSS", text)

    def test_planned_folder_owner(self):
        self.build([planned_owner()], layout="multi-repo")
        text = self.agent("backend")
        for part in ("backend", "Python · FastAPI", "`pytest`", "git init"):
            self.assertIn(part, text)
        self.tearDown()
        self.setUp()
        self.build([planned_owner()], layout="monorepo")
        self.assertNotIn("git init", self.agent("backend"))

    def test_every_template_points_to_project_md(self):
        self.build([advisor(), planned_owner()])
        for id_ in ("pm", "tester", "integration-checker", "payments", "backend"):
            self.assertIn(".claude/team/project.md", self.agent(id_), id_)

    def test_team_table_shows_advisor_focus(self):
        self.build([advisor()])
        row = [ln for ln in self.agent("pm").splitlines() if ln.startswith("| `payments`")]
        self.assertTrue(row)
        self.assertIn("Stripe, PCI-DSS", row[0])


if __name__ == "__main__":
    unittest.main()
