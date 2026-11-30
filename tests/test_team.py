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


if __name__ == "__main__":
    unittest.main()
