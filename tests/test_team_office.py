"""The office state carries the team setup marker and advisors."""

import os
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from aiset.core import Office


def _roster(**extra):
    roster = {
        "members": [
            {"id": "pm", "name": "PM", "role": "Project Manager", "zone": "pm"},
            {"id": "adv", "name": "Ada", "role": "Reviewer", "zone": "advisor"},
        ],
        "helpers": [],
    }
    roster.update(extra)
    return roster


class OfficeSetupStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("AISET_HOME")
        os.environ["AISET_HOME"] = os.path.join(self.tmp.name, ".aiset")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("AISET_HOME", None)
        else:
            os.environ["AISET_HOME"] = self.old_home
        self.tmp.cleanup()

    def _state(self, roster):
        office = Office(roster)
        office.scan()
        return office.state()

    def test_state_carries_setup(self):
        self.assertEqual(self._state(_roster(setup="pending"))["setup"], "pending")
        self.assertEqual(self._state(_roster(setup="done"))["setup"], "done")
        self.assertIsNone(self._state(_roster())["setup"])

    def test_advisor_member_keeps_its_zone(self):
        members = self._state(_roster())["members"]
        self.assertEqual(
            {m["id"]: m["zone"] for m in members}.get("adv"), "advisor"
        )


if __name__ == "__main__":
    unittest.main()
