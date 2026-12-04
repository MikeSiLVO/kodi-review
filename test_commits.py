"""Offline tests for the commits check comment, its posting rules and the summary refresh."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import commits
import review

PATCH = ("diff --git a/a.cpp b/a.cpp\nindex 1..2 100644\n--- a/a.cpp\n+++ b/a.cpp\n"
         "@@ -1 +1,4 @@\n-int   g( int x ){return x;}\n+int g(int x)\n+{\n+  return x;\n+}\n")
HEAD = "a" * 40


def facts(*rules, patch=""):
    """Return format.json facts with one row per rule, and a patch when the head needs one."""
    severities = {"format.head": "error", "pr.merge-commit": "error"}
    rows = [review.bot_row("Commits", rule, severities.get(rule, "warning"), f"{rule} found")
            for rule in rules]
    patched = [{"sha": "1" * 40, "subject": "Commit 1", "patch": patch}] if patch else []
    return {"version": "23.1.3", "checked": 2, "commits": patched, "apply": patch, "rows": rows}


class TextTests(unittest.TestCase):
    """The commits check comment: commits and clang-format checked, then findings by severity."""

    def test_clean(self):
        """A clean or unchecked check says which and ends on the commit it checked."""
        self.assertEqual(commits.commits_text(facts(), HEAD),
                         "**Commits check** · 2 commits, clang-format 23.1.3\n\nNo problems.\n\n"
                         "<sub>Checked up to aaaaaaaaaaaa.</sub>")
        self.assertEqual(commits.commits_text({"error": "x"}, HEAD),
                         "**Commits check** · not checked.\n\n"
                         "<sub>Checked up to aaaaaaaaaaaa.</sub>")

    def test_findings(self):
        """Errors open before warnings, each kind named by its rule, the patch folded after."""
        text = commits.commits_text(facts("pr.commit-subject", "format.head", patch=PATCH), HEAD)
        self.assertIn("\n\n1 error and 1 warning.\n\n", text)
        self.assertLess(text.index("🔴"), text.index("🟡"))
        self.assertIn(review.COMMIT_RULES["format.head"], text)
        self.assertIn("- `format.head found`", text)
        self.assertLess(text.index("🟡"), text.index("<summary>clang-format changes</summary>"))
        self.assertTrue(text.endswith("<sub>Checked up to aaaaaaaaaaaa.</sub>"))
        self.assertTrue(review.asks_changes(text))
        self.assertFalse(review.asks_changes(commits.commits_text(facts(), HEAD)))


class PostTests(unittest.TestCase):
    """Posting the check: always on request; a push posts new problems, edits for same or a fix."""

    def post(self, checked, earlier_body=None, source=""):
        """Return the requests a post makes and whether it hid; one earlier comment or none."""
        earlier = [{"user": {"type": "Bot"}, "id": 1, "node_id": "N1",
                    "body": f"<!-- kodi-review format sha={'b' * 40} -->\n{earlier_body}"}]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(commits, "format_comments",
                                  return_value=earlier if earlier_body else []), \
                mock.patch.object(commits, "finished_summary", return_value=None), \
                mock.patch.object(commits, "hide_summaries") as hide, \
                mock.patch.object(commits, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": HEAD, "FORK_PR": "7",
                                             "SOURCE": source}):
            Path(tmp, "format.json").write_text(json.dumps(checked))
            commits.cmd_post()
        return ([(c.args[0], c.args[1], c.args[2]["body"]) for c in request.call_args_list],
                hide.called)

    def test_request(self):
        """A request gets its own comment tagged with the head, hiding the earlier ones."""
        [(method, _, body)], hidden = self.post(facts(), "x")
        self.assertEqual(method, "POST")
        self.assertTrue(body.startswith(f"<!-- kodi-review format sha={HEAD} -->\n"
                                        "**Commits check** · 2 commits"))
        self.assertTrue(hidden)

    def test_push(self):
        """A push posts a new set, edits for the same set or a fix, and is quiet otherwise."""
        clean = commits.commits_text(facts(), "b" * 40)
        asked = commits.commits_text(facts("pr.merge-commit"), "b" * 40)
        for checked, earlier in ((facts(), None), (facts(), clean), ({"error": "x"}, asked),
                                 ({}, asked)):
            self.assertEqual(self.post(checked, earlier, "push"), ([], False), (checked, earlier))
        for earlier in (None, clean, asked):
            [(method, path, body)], hidden = self.post(facts("format.head", patch=PATCH),
                                                       earlier, "push")
            self.assertEqual((method, path), ("POST", f"/repos/{review.REPO}/issues/7/comments"))
            self.assertIn("clang-format changes", body)
            self.assertEqual(hidden, earlier is not None)
        for checked, earlier in ((facts("pr.merge-commit"), asked), (facts(), asked)):
            [(method, path, body)], hidden = self.post(checked, earlier, "push")
            self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/1"))
            self.assertTrue(body.endswith("<sub>Checked up to aaaaaaaaaaaa.</sub>"))
            self.assertFalse(hidden)


class RefreshTests(unittest.TestCase):
    """Refreshing the newest finished summary while its commit is the head."""

    def refresh(self, checked, sha):
        """Return the requests a refresh makes on a summary of the commit."""
        summary = {"id": 5, "body": f"<!-- kodi-review sha={sha} -->\n### Ready to merge\n\n"
                                    "**Where it stands**\n- **Next:** A maintainer merges.\n"}
        with mock.patch.object(commits, "finished_summary", return_value=summary), \
                mock.patch.object(commits, "request") as request:
            commits.refresh_summary(checked, HEAD)
        return [(c.args[0], c.args[1], c.args[2]["body"]) for c in request.call_args_list]

    def test_head_summary(self):
        """The head's summary gets the line and wait; an older commit's or no check is left."""
        [(method, path, body)] = self.refresh(facts("pr.merge-commit"), HEAD)
        self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/5"))
        self.assertIn("### Ready to merge once the commits check passes\n", body)
        self.assertIn("- **Commits check:** 1 error, see the commits check comment\n"
                      "- **Next:** The author rebases to drop the merge commit. A maintainer "
                      "merges.\n", body)
        self.assertEqual(self.refresh(facts("pr.merge-commit"), "b" * 40), [])
        self.assertEqual(self.refresh({"error": "x"}, HEAD), [])


if __name__ == "__main__":
    unittest.main()
