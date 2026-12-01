"""Team proposal validation, digest and ownership helpers."""

import os
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from aiset import team


def owner(id_, repos, **kw):
    m = {"id": id_, "name": id_.title(), "role": "Backend Engineer", "repos": repos}
    m.update(kw)
    return m


def advisor(id_, focus="Payments", **kw):
    m = {"id": id_, "name": id_.title() + "X", "role": "Advisor", "kind": "advisor", "focus": focus}
    m.update(kw)
    return m


def fixed():
    return [
        {"id": "pm", "name": "Patron", "role": "PM"},
        {"id": "tester", "name": "Derya", "role": "QA"},
        {"id": "integration-checker", "name": "Kerem", "role": "IC"},
    ]


def prop(*members, **kw):
    p = {"members": list(members)}
    p.update(kw)
    return p


class TeamTest(unittest.TestCase):
    def errors(self, proposal, draft=None, scanned=None):
        return team.validate(proposal, draft or {"members": []}, scanned or [])[0]

    def assertErr(self, errs, token):
        self.assertTrue(any(token in e for e in errs), (token, errs))

    def test_empty_project_with_notes_only(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "README.md"), "w").close()
            open(os.path.join(d, "idea.txt"), "w").close()
            os.makedirs(os.path.join(d, ".git"))
            self.assertTrue(team.is_empty_project(d))
            open(os.path.join(d, "app.py"), "w").close()
            self.assertFalse(team.is_empty_project(d))

    def test_digest_is_stable_and_order_independent(self):
        a = {"team": "x", "members": [{"id": "a", "name": "b"}]}
        b = {"members": [{"name": "b", "id": "a"}], "team": "x"}
        self.assertEqual(team.proposal_digest(a), team.proposal_digest(b))
        self.assertEqual(len(team.proposal_digest(a)), 12)
        c = {"team": "y", "members": [{"id": "a", "name": "b"}]}
        self.assertNotEqual(team.proposal_digest(a), team.proposal_digest(c))

    def test_validate_rejects(self):
        self.assertEqual(self.errors(prop(owner("backend", ["backend"]))), [])
        self.assertErr(self.errors(prop(owner("backend", ["a"]), owner("backend", ["b"]))), "'backend'")
        o1 = owner("a1", ["a"], name="Same")
        o2 = owner("b1", ["b"], name="Same")
        self.assertErr(self.errors(prop(o1, o2)), "'Same'")
        self.assertErr(self.errors(prop(owner("backend", []))), "'backend'")
        self.assertErr(self.errors(prop(owner("one", ["api"]), owner("two", ["api"]))), "'api'")
        self.assertErr(self.errors(prop(owner("backend", ["../x"]))), "'../x'")
        self.assertErr(self.errors(prop(owner("backend", ["/abs"]))), "'/abs'")
        self.assertErr(self.errors(prop(advisor("sec", repos=["a"]))), "'sec'")
        self.assertErr(self.errors(prop(advisor("sec", focus=""))), "'sec'")
        self.assertErr(self.errors(prop(owner("backend", ["a"], model="gpt"))), "'gpt'")
        self.assertErr(self.errors(prop(owner("Back End", ["a"]))), "'Back End'")
        self.assertErr(self.errors(prop(owner("web", ["web"])), scanned=["api", "web"]), "'api'")
        for extra in ({"repos": ["x"]}, {"kind": "advisor"}, {"role": "Dev"}, {"focus": "f"}):
            self.assertErr(self.errors(prop({"id": "tester", **extra})), "'tester'")
        self.assertEqual(self.errors(prop({"id": "tester", "model": "opus", "skills": [], "mcp": []})), [])

    def test_fixed_members_may_be_omitted(self):
        p = prop(owner("backend", ["backend"]))
        draft = {"members": fixed()}
        self.assertEqual(self.errors(p, draft=draft), [])
        roster, dropped = team.merge(p, draft)
        ids = [m["id"] for m in roster["members"]]
        self.assertEqual(ids[:3], ["pm", "tester", "integration-checker"])
        self.assertEqual(dropped, [])

    def test_validate_warns(self):
        advs = [advisor(f"adv{i}") for i in range(4)]
        for i, a in enumerate(advs):
            a["name"] = f"N{i}"
        errs, warns = team.validate(prop(*advs), {"members": []}, [])
        self.assertEqual(errs, [])
        self.assertEqual(len([w for w in warns if "4 advisors" in w]), 1)

    def test_draft_ids_cannot_be_renamed(self):
        draft = {"members": fixed() + [owner("api", ["api"])]}
        self.assertErr(self.errors(prop(owner("api2", ["api"])), draft=draft), "'api' must keep its id")

    def test_merge_keeps_fixed_members_and_marks_done(self):
        draft = {"layout": "monorepo", "members": fixed() + [owner("old", ["old"])]}
        p = prop({"id": "tester", "model": "sonnet"}, owner("backend", ["backend"], stack="Python"), advisor("sec"))
        roster, dropped = team.merge(p, draft)
        ids = [m["id"] for m in roster["members"]]
        for fid in ("pm", "tester", "integration-checker"):
            self.assertIn(fid, ids)
        self.assertEqual(roster["setup"], "done")
        self.assertEqual(roster["layout"], "monorepo")
        by = {m["id"]: m for m in roster["members"]}
        self.assertEqual(by["sec"]["zone"], "advisor")
        self.assertEqual(by["sec"]["knowledge"], "sec.md")
        self.assertEqual(by["tester"]["model"], "sonnet")
        self.assertEqual(by["backend"]["zone"], "eng")
        self.assertEqual(by["backend"]["duty"], "backend · Python")
        self.assertEqual(dropped, ["old"])
        r2, _ = team.merge(prop(), {"members": []})
        self.assertEqual(r2["layout"], "multi-repo")

    def test_unowned_and_planned(self):
        r = {"members": [owner("root", ["."]), owner("be", ["backend"])]}
        self.assertEqual(team.unowned(r, [".", "backend", "mobile"]), ["mobile"])
        r = {"members": [owner("w", ["web"])]}
        self.assertEqual(team.planned(r, []), ["web"])

    def test_merge_keeps_draft_color_knowledge_is_always_id(self):
        draft = {"members": fixed() + [owner("api", ["api"], color="#123456", knowledge="api-notes.md")]}
        p = prop(owner("web", ["web"]), owner("api", ["api"], name="Ece"))
        roster, _ = team.merge(p, draft)
        by = {m["id"]: m for m in roster["members"]}
        self.assertEqual(by["api"]["color"], "#123456")
        self.assertEqual(by["api"]["knowledge"], "api.md")  # ruling: knowledge is always <id>.md
        self.assertEqual(by["api"]["name"], "Ece")

    def test_dot_slash_folder_is_the_same_folder(self):
        self.assertErr(self.errors(prop(owner("one", ["./api"]), owner("two", ["api"]))), "'api'")
        self.assertEqual(self.errors(prop(owner("one", ["./api"])), scanned=["api"]), [])
        self.assertEqual(team.unowned({"members": [owner("a", ["./api"])]}, ["api"]), [])

    def test_malformed_members_are_errors(self):
        self.assertErr(self.errors(prop("backend")), "'backend'")
        self.assertErr(self.errors(prop({"id": ["x"], "repos": ["a"]})), "['x']")
        self.assertErr(self.errors(prop({"id": 3, "repos": ["a"]})), "'3'")
        self.assertErr(self.errors(prop(owner("api", ["api"], skills=["x"]))), "'api'")

    def test_explicit_empty_override_clears_fixed_member(self):
        draft = {"members": [{"id": "tester", "name": "Derya", "skills": {"simplify": "x"}, "mcp": {"gh": "y"}}]}
        roster, _ = team.merge(prop({"id": "tester", "skills": {}, "mcp": []}), draft)
        tester = roster["members"][0]
        self.assertFalse(tester.get("skills"))
        self.assertFalse(tester.get("mcp"))
        roster, _ = team.merge(prop(), draft)
        self.assertEqual(roster["members"][0]["skills"], {"simplify": "x"})

    def test_quotes_and_newlines_rejected_in_text_fields(self):
        for field in ("name", "role", "stack"):
            for bad in ('Say "hi"', "two\nlines"):
                self.assertErr(self.errors(prop(owner("api", ["api"], **{field: bad}))), "'api'")
        self.assertErr(self.errors(prop(advisor("sec", focus='PCI "DSS"'))), "'sec'")
        self.assertErr(self.errors(prop(advisor("sec", focus="a\r\nb"))), "'sec'")

    def test_folders_are_single_level_safe_names(self):
        bad = ['api"\nhooks:\n  PreToolUse: calc\nx: "', "backend/api", "a\\b", "..", "C:x", "/abs", "a b", ""]
        for f in bad:
            self.assertTrue(self.errors(prop(owner("api", [f]))), repr(f))
        self.assertErr(self.errors(prop(owner("api", ["api\n"]))), "'api\n'")  # `$` would match before a final newline
        self.assertTrue(self.errors(prop(owner("api\n", ["api"]))))
        self.assertTrue(self.errors(prop(team="Demo\n")))
        self.assertTrue(self.errors(prop(owner("api", ["api"], mcp={"gh\n": "y"}))))
        self.assertErr(self.errors(prop(owner("api", "web"))), "list")
        self.assertErr(self.errors(prop(owner("api", ["web", 3]))), "'api'")
        self.assertEqual(self.errors(prop(owner("api", ["./api/"]))), [])

    def test_merge_stores_normalised_folders(self):
        roster, _ = team.merge(prop(owner("api", ["./api/"])), {"members": fixed()})
        api = next(m for m in roster["members"] if m["id"] == "api")
        self.assertEqual(api["repos"], ["api"])
        self.assertEqual(api["duty"], "api")

    def test_team_name_and_top_level_keys(self):
        self.assertErr(self.errors(prop(team='Demo"\nhooks: calc')), "team")
        self.assertErr(self.errors(prop(team="De\\mo")), "team")
        self.assertEqual(self.errors(prop(team="Bean Board")), [])
        for k in ("pmCommand", "group", "nudge"):
            self.assertErr(self.errors(prop(**{k: "x"})), k)
        self.assertErr(self.errors(prop(layout="flat")), "flat")

    def test_unknown_kind_and_backslash_rejected(self):
        self.assertErr(self.errors(prop(owner("api", ["api"], kind="boss"))), "boss")
        for field in ("name", "role", "stack"):
            self.assertErr(self.errors(prop(owner("api", ["api"], **{field: "a\\nb"}))), "'api'")
        self.assertErr(self.errors(prop(advisor("sec", focus="a\\b"))), "'sec'")

    def test_kit_names_are_safe(self):
        self.assertErr(self.errors(prop(owner("api", ["api"], mcp={"mcp__x\nhooks: calc": "y"}))), "'api'")
        self.assertErr(self.errors(prop(owner("api", ["api"], skills={"ok": "two\nlines"}))), "'api'")
        self.assertEqual(self.errors(prop(owner("api", ["api"], skills={"plugin:skill": "why"}, mcp={"github": "w"}))), [])

    def test_new_names_may_not_clash_with_fixed_members(self):
        self.assertErr(self.errors(prop(owner("api", ["api"], name="Derya")), draft={"members": fixed()}), "'Derya'")

    def test_proposal_cannot_set_knowledge_zone_duty_or_color(self):
        draft = {"members": fixed()}
        p = prop(owner("api", ["api"], knowledge="../../evil.md", zone="pm", duty="boss", color="#000000", pmCommand="x"))
        roster, _ = team.merge(p, draft)
        api = next(m for m in roster["members"] if m["id"] == "api")
        self.assertEqual(api["knowledge"], "api.md")
        self.assertEqual(api["zone"], "eng")
        self.assertEqual(api["duty"], "api")
        self.assertNotEqual(api["color"], "#000000")
        self.assertNotIn("pmCommand", api)

    def test_advisor_duty_is_its_focus(self):
        roster, _ = team.merge(prop(advisor("sec", focus="PCI-DSS")), {"members": fixed()})
        sec = next(m for m in roster["members"] if m["id"] == "sec")
        self.assertEqual(sec["duty"], "PCI-DSS")

    def test_merge_layout_falls_back_to_the_workspace(self):
        with tempfile.TemporaryDirectory() as ws:
            os.makedirs(os.path.join(ws, ".git"))
            roster, _ = team.merge(prop(), {"members": []}, ws)
            self.assertEqual(roster["layout"], "monorepo")
        roster, _ = team.merge(prop(), {"members": []})
        self.assertEqual(roster["layout"], "multi-repo")

    def test_empty_project_ignores_os_junk_and_dot_files(self):
        with tempfile.TemporaryDirectory() as d:
            for n in (".DS_Store", "Thumbs.db", "desktop.ini", ".env.example"):
                open(os.path.join(d, n), "w").close()
            self.assertTrue(team.is_empty_project(d))

    def test_advisor_tools_stay_read_only(self):
        from aiset import init_team

        with tempfile.TemporaryDirectory() as ws:
            roster = init_team.core_roster(ws, "Demo")
            roster["setup"] = "done"
            roster["members"].append({"id": "pay", "name": "Selin", "role": "Payments Advisor", "kind": "advisor",
                                      "zone": "advisor", "focus": "Stripe", "knowledge": "pay.md", "model": "opus",
                                      "skills": {"simplify": "review"}, "mcp": {"stripe": "test mode"}})
            init_team.write_agents(ws, roster, [], False)
            with open(os.path.join(ws, ".claude", "agents", "pay.md"), encoding="utf-8") as f:
                text = f.read()
        tools = [line for line in text.split("---")[1].splitlines() if line.startswith("tools:")]
        self.assertEqual(tools, ["tools: Read, Grep, Glob, Bash, WebSearch, WebFetch, Skill, mcp__stripe"])
        self.assertIn("model: opus", text)


if __name__ == "__main__":
    unittest.main()
