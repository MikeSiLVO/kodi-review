"""Offline tests for the check of a review's suggested fixes."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fixes
import review


def finding(severity, fix, line=1, **more):
    """Return a sample finding at a line of a.cpp."""
    return {"path": "a.cpp", "line": line, "severity": severity, "title": "T", "problem": "P",
            "fix": fix, **more}


class FixesTests(unittest.TestCase):
    """Asking for the check, settling its answer and putting the changed fixes in place."""

    REVIEW = {"verdict": "Needs more work", "next_step": "The author moves the lock.",
              "set_aside": [{"title": "Old"}],
              "findings": [finding("Minor", "small", 1, title="A comment names the wrong lock"),
                           finding("Serious", "lock", 2),
                           finding("Moderate", "reword", 3, message=True),
                           finding("Moderate", "check", 4)]}

    def setUp(self):
        """Work in a run folder of its own with a step output file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.output = self.dir / "output"
        for patch in (mock.patch.object(fixes, "RUN_DIR", self.dir), mock.patch("builtins.print"),
                      mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(self.output)})):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, data):
        """Write a run file as JSON."""
        (self.dir / name).write_text(json.dumps(data))

    def outputs(self):
        """Return the step outputs written so far, by name."""
        text = self.output.read_text() if self.output.exists() else ""
        return dict(line.split("=", 1) for line in text.splitlines())

    def answered(self, *entries, **more):
        """Ask about the sample review, settle these answers and return the review's new result."""
        self.write("result.json", self.REVIEW)
        fixes.cmd_ask()
        self.write("result.json", {"fixes": list(entries), **more})
        fixes.cmd_settle()
        self.write("result.json", self.REVIEW)
        fixes.cmd_apply()
        return json.loads((self.dir / "result.json").read_text())

    def test_which_fixes_get_checked(self):
        """Code fixes of every severity are checked; message ones and Minor ones on texts aren't."""
        for sample, checked in (
                (finding("Minor", "f"), True),
                (finding("Minor", "f", title="Playing a raw URL can lose local trailers"), True),
                (finding("Minor", "f", title="Header comment still names the old value"), False),
                (finding("Minor", "f", title="Typo in the new label"), False),
                (finding("Minor", "f") | {"path": "resources/strings.po"}, False),
                (finding("Moderate", "f", title="Docs promise a value Kodi refuses"), True),
                (finding("Serious", "f") | {"path": "docs/README.Ubuntu.md"}, True),
                (finding("Minor", "f", message=True), False),
                (finding("Serious", "f", message=True), False)):
            with self.subTest(sample=sample):
                self.assertIs(fixes.needs_check(sample), checked)

    def test_the_fixes_to_check_are_asked_about(self):
        """Every finding is handed over, the ones whose fix gets checked marked."""
        self.write("result.json", self.REVIEW)
        fixes.cmd_ask()
        asked = json.loads((self.dir / "fixes.json").read_text())
        self.assertEqual([(f["id"], f["fix"], f["check"]) for f in asked["findings"]],
                         [(1, "small", False), (2, "lock", True), (3, "reword", False),
                          (4, "check", True)])
        self.assertEqual((asked["set_aside"], asked["next_step"]),
                         ([{"title": "Old"}], "The author moves the lock."))
        entries = json.loads(self.outputs()["fixes"])["properties"]["fixes"]
        self.assertEqual((entries["minItems"], entries["maxItems"]), (2, 2))
        self.assertEqual(entries["items"]["properties"]["finding"]["enum"], [2, 4])

    def test_earlier_findings_the_review_leaves_open_are_handed_over(self):
        """An earlier finding goes along when open and not settled now, or when it still stands."""
        self.write("prior.json", [{"id": name, "status": status, "finding": name, "fix": "f"}
                                  for name, status in (("open", "open"), ("done", "open"),
                                                       ("wrong", "open"), ("closed", "resolved"),
                                                       ("stays", "resolved"), ("old", "fixed"))])
        self.write("result.json", {**self.REVIEW, "fixed": ["done"], "withdrawn": [{"id": "wrong"}],
                                   "stands": [{"id": "stays"}]})
        with mock.patch.object(review, "RUN_DIR", self.dir):
            fixes.cmd_ask()
        self.assertEqual(json.loads((self.dir / "fixes.json").read_text())["earlier"],
                         [{"finding": "open", "fix": "f"}, {"finding": "stays", "fix": "f"}])

    ANSWER = {"reply": "One case still fails.", "fix": "Lock it.", "withdraw": "", "accept": "",
              "fixed": False, "acknowledge": False, "praise": False}
    PRIOR = [{"id": "t1", "comment": 11, "status": "open", "path": "a.cpp", "line": 7,
              "finding": "**Minor: Race**\n\nTwo threads.", "fix": "old", "message": False},
             {"id": "t2", "comment": 12, "status": "open", "path": "b.cpp", "line": 9,
              "finding": "**Minor: Leak**\n\nNever freed.", "fix": "free it", "message": False}]

    def replied(self, about, *entries, **answer):
        """Ask about the sample answer, settle its check and return the answer's new result."""
        self.write("prior.json", self.PRIOR)
        self.write("question.json", {"finding": about})
        self.write("result.json", self.ANSWER | answer)
        with mock.patch.object(review, "RUN_DIR", self.dir):
            fixes.cmd_ask()
            self.write("result.json", {"fixes": list(entries)})
            fixes.cmd_settle()
            self.write("result.json", self.ANSWER | answer)
            fixes.cmd_apply()
        return json.loads((self.dir / "result.json").read_text())

    def test_the_fix_of_an_answer_is_checked_with_its_finding(self):
        """An answer's fix goes along with its finding and reply, other open findings beside it."""
        fails = {"finding": 1, "checked": "c", "works": False, "fix": "Lock both."}
        self.assertEqual(self.replied(11, fails), self.ANSWER | {"fix": "Lock both."})
        asked = json.loads((self.dir / "fixes.json").read_text())
        self.assertEqual(asked["findings"], [
            {"id": 1, "path": "a.cpp", "line": 7, "severity": "Minor", "title": "Race",
             "problem": "Two threads.", "message": False, "reply": "One case still fails.",
             "fix": "Lock it.", "check": True}])
        self.assertEqual(asked["earlier"],
                         [{"finding": "**Minor: Leak**\n\nNever freed.", "fix": "free it"}])

    def test_the_fix_of_an_answer_outside_a_thread_is_checked(self):
        """An answer in the conversation that is only a fix has that fix checked all the same."""
        works = {"finding": 1, "checked": "c", "works": True}
        self.assertEqual(self.replied(None, works, reply=""), self.ANSWER | {"reply": ""})
        asked = json.loads((self.dir / "fixes.json").read_text())
        self.assertEqual([(f["path"], f["problem"], f["check"]) for f in asked["findings"]],
                         [("conversation", "", True)])
        self.assertEqual(len(asked["earlier"]), 2)

    def test_an_answer_without_a_fix_asks_nothing(self):
        """An answer that suggests no change to the code goes out unchecked."""
        self.assertEqual(self.replied(11, fix=" "), self.ANSWER | {"fix": " "})
        self.assertFalse((self.dir / "fixes.json").exists())
        self.assertEqual(self.outputs(), {})

    def test_nothing_to_check_asks_nothing(self):
        """A review with no fix to check, no findings or no readable result starts no check."""
        for result in ({"findings": [finding("Minor", "small", title="Typo")]}, {"findings": []},
                       {"withheld": True}, None):
            with self.subTest(result=result):
                self.write("result.json", result)
                fixes.cmd_ask()
                self.assertEqual(self.outputs(), {})
                self.assertFalse((self.dir / "fixes.json").exists())

    def test_a_failed_fix_is_replaced_and_the_rest_stays(self):
        """Only the text of the fix that failed changes, and the next step when one is given."""
        works = {"finding": 4, "checked": "c", "works": True, "fix": "ignored"}
        fails = {"finding": 2, "checked": "c", "works": False, "fix": " new lock "}
        for more, step in (({}, self.REVIEW["next_step"]), ({"next_step": "Other."}, "Other.")):
            with self.subTest(more=more):
                result = self.answered(fails, works, **more)
                self.assertEqual([f["fix"] for f in result["findings"]],
                                 ["small", "new lock", "reword", "check"])
                expected = json.loads(json.dumps(self.REVIEW))
                expected["findings"][1]["fix"], expected["next_step"] = "new lock", step
                self.assertEqual(result, expected)
        self.assertEqual(self.outputs()["changed"], "true")

    def test_answers_that_change_nothing(self):
        """Fixes that work, a failure without a new text and an unasked finding leave all as is."""
        for entry in ({"finding": 2, "checked": "c", "works": True},
                      {"finding": 2, "checked": "c", "works": False},
                      {"finding": 2, "checked": "c", "works": False, "fix": "  "},
                      {"finding": 1, "checked": "c", "works": False, "fix": "new"}):
            with self.subTest(entry=entry):
                self.assertEqual(self.answered(entry, next_step="Other."), self.REVIEW)
                self.assertNotIn("changed", self.outputs())

    def test_an_unfinished_check_changes_nothing(self):
        """A check without an answer, or whose answer never arrived, leaves the review as it is."""
        self.write("result.json", self.REVIEW)
        fixes.cmd_ask()
        self.write("result.json", {"queued": True})
        fixes.cmd_settle()
        self.assertNotIn("changed", self.outputs())
        self.write("result.json", self.REVIEW)
        fixes.cmd_apply()
        self.assertEqual(json.loads((self.dir / "result.json").read_text()), self.REVIEW)

    def test_changes_for_another_result_are_left_out(self):
        """A changed fix for a finding the result doesn't have, or doesn't check, isn't put in."""
        for number in ("1", "9"):
            with self.subTest(number=number):
                self.write("result.json", self.REVIEW)
                self.write("changed-fixes.json", {"fixes": {number: "new"}, "next_step": "Other."})
                fixes.cmd_apply()
                self.assertEqual(json.loads((self.dir / "result.json").read_text()), self.REVIEW)


if __name__ == "__main__":
    unittest.main()
