"""Offline tests for the commits check comment, its posting rules and the summary refresh."""

import io
import json
import os
import tempfile
import unittest
import urllib.error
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
    rows = [review.bot_row(review.FORMATTING_CHECK if rule.startswith("format.") else "Commits",
                           rule, severities.get(rule, "warning"), f"{rule} found",
                           subject=f"`commit {n}`")
            for n, rule in enumerate(rules, 1)]
    patched = [{"sha": "1" * 40, "subject": "Commit 1", "patch": patch}] if patch else []
    return {"version": "23.1.3", "checked": 2, "base": "b" * 40, "commits": patched,
            "apply": patch, "rows": rows}


class TextTests(unittest.TestCase):
    """The commits check comment: commits and clang-format checked, then findings by severity."""

    def test_jenkins_note(self):
        """Where Jenkins' clang-format differs, a line before the footer says so."""
        note = ("Jenkins checks formatting with clang-format 11, which formats some lines in "
                "this pull request differently from clang-format 23.1.3.")
        for checked in (dict(facts(), jenkins=True),
                        dict(facts("format.head", patch=PATCH), jenkins=True)):
            text = commits.commits_text(checked, HEAD)
            self.assertIn(f"\n\n{note}\n\n<sub>Checked up to aaaaaaaaaaaa.", text)
        self.assertNotIn("Jenkins", commits.commits_text(facts("format.head", patch=PATCH), HEAD))

    def test_clean(self):
        """A clean or unchecked check says which and ends on the commit it checked."""
        self.assertEqual(commits.commits_text(facts(), HEAD),
                         "**Commits check** · 2 commits\n\nNo problems.\n\n"
                         "<sub>Checked up to aaaaaaaaaaaa.</sub>")
        self.assertEqual(commits.commits_text({"error": "x"}, HEAD),
                         "**Commits check** · not checked.\n\n"
                         "<sub>Checked up to aaaaaaaaaaaa.</sub>")

    def test_findings(self):
        """Commit findings by severity, then formatting as in the format check, divided if both."""
        both = commits.commits_text(facts("pr.commit-subject", "format.head", patch=PATCH), HEAD)
        self.assertTrue(both.startswith("**Commits check** · 2 commits\n\n"
                                        "- pr.commit-subject found\n\n---\n\n"
                                        "**Formatting:** format.head found\n\n"
                                        "<details><summary>clang-format changes</summary>"))
        self.assertTrue(both.endswith("</details>\n\n<sub>Checked up to aaaaaaaaaaaa.<br>"
                                      f"{review.CHECK_FEEDBACK_FOOTER}</sub>"))
        self.assertNotIn("Also worth fixing", both)
        alone = commits.commits_text(facts("format.head", patch=PATCH), HEAD)
        self.assertTrue(alone.startswith("**Commits check** · 2 commits\n\n"
                                         "**Formatting:** format.head found\n\n<details>"))
        self.assertNotIn("\n\n---\n\n", alone)
        mixed = commits.commits_text(facts("pr.commit-subject", "pr.merge-commit"), HEAD)
        self.assertIn("\n\n- pr.merge-commit found\n\nAlso worth fixing:\n"
                      "- pr.commit-subject found\n\n<sub>", mixed)
        folded = commits.commits_text(facts("format.commit", "format.commit"), HEAD)
        self.assertIn("\n\n**Formatting:**\n- format.commit found\n- format.commit found\n\n",
                      folded)

    def test_many_commits(self):
        """Past four, a kind lists three and folds the rest under a count, naming up to twenty."""
        many = facts(*["pr.commit-subject"] * 26, *["format.commit"] * 5, *["pr.merge-commit"] * 4)
        text = commits.commits_text(many, HEAD)
        self.assertEqual(text.count("- pr.merge-commit found"), 4)
        self.assertIn("\n\nAlso worth fixing:\n" + "- pr.commit-subject found\n" * 3
                      + "- <details><summary>23 more with no component prefix</summary>\n\n"
                        "  - `commit 4`\n", text)
        self.assertIn("  - `commit 23`\n  - and 3 more\n\n  </details>\n\n---", text)
        self.assertNotIn("`commit 24`", text)
        self.assertIn("- format.commit found\n- <details><summary>2 more not clang-formatted on "
                      "their own</summary>\n\n  - `commit 30`\n  - `commit 31`\n\n  </details>",
                      text)
        self.assertEqual(review.findings_mark(many),
                         review.findings_mark(dict(many, rows=many["rows"][::-1])))

    def test_asks_changes(self):
        """Any check but a clean pass asks for changes, read from the marker when it has one."""
        for checked, asks in ((facts(), False), (facts("pr.commit-subject"), True),
                              ({"error": "x"}, True)):
            body = f"{review.format_marker(HEAD, checked)}\n{commits.commits_text(checked, HEAD)}"
            self.assertEqual(review.asks_changes(body), asks, checked)
        subject = review.bot_row("Commits", "pr.commit-subject", "warning", "`x` `No problems.`")
        tricky = dict(facts(), rows=[subject])
        body = f"{review.format_marker(HEAD, tricky)}\n{commits.commits_text(tricky, HEAD)}"
        self.assertTrue(review.asks_changes(body))


class PostTests(unittest.TestCase):
    """Posting the check: always on request; a push posts new problems, edits for same or a fix."""

    def post(self, checked, earlier_facts=None, source="", old="b" * 40, force=False):
        """Return the requests a post makes and whether it hid; one earlier comment or none."""
        earlier = [{"user": {"type": "Bot"}, "id": 1, "node_id": "N1",
                    "body": f"{review.format_marker(old, earlier_facts or {})}\n"
                            f"{commits.commits_text(earlier_facts or {}, old)}"}]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(commits, "format_comments",
                                  return_value=earlier if earlier_facts else []), \
                mock.patch.object(commits, "finished_summary", return_value=None), \
                mock.patch.object(commits, "hide_summaries") as hide, \
                mock.patch.object(commits, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": HEAD, "FORK_PR": "7",
                                             "SOURCE": source, "FORCE": "1" if force else ""}):
            Path(tmp, "format.json").write_text(json.dumps(checked))
            commits.cmd_post()
        return ([(c.args[0], c.args[1], c.args[2]["body"]) for c in request.call_args_list],
                hide.called)

    def test_request(self):
        """A request gets its own comment tagged with the head, hiding the earlier ones."""
        [(method, _, body)], hidden = self.post(facts(), facts())
        self.assertEqual(method, "POST")
        self.assertTrue(body.startswith(f"<!-- kodi-review format sha={HEAD} findings="))
        self.assertIn(" -->\n**Commits check** · 2 commits", body)
        self.assertTrue(hidden)

    def test_push(self):
        """A push posts a new set, edits for the same set or a fix, and is quiet otherwise."""
        clean, asked = facts(), facts("pr.merge-commit")
        for checked, earlier in ((facts(), None), (facts(), clean), ({"error": "x"}, asked),
                                 ({}, asked)):
            self.assertEqual(self.post(checked, earlier, "push"), ([], False), (checked, earlier))
        for earlier in (None, clean, asked):
            [(method, path, body)], hidden = self.post(facts("format.head", patch=PATCH),
                                                       earlier, "push")
            self.assertEqual((method, path), ("POST", f"/repos/{review.REPO}/issues/7/comments"))
            self.assertIn("clang-format changes", body)
            self.assertEqual(hidden, earlier is not None)
        for checked, earlier, end in (
                (facts("pr.merge-commit"), asked, f".<br>{review.CHECK_FEEDBACK_FOOTER}</sub>"),
                (facts(), asked, "<sub>Checked up to aaaaaaaaaaaa.</sub>")):
            [(method, path, body)], hidden = self.post(checked, earlier, "push")
            self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/1"))
            self.assertTrue(body.endswith(end))
            self.assertFalse(hidden)

    def test_recheck_of_the_same_head_leaves_its_comment(self):
        """A forced recheck finding what the head's comment already says edits nothing."""
        for found in (facts("pr.merge-commit"), facts("format.head", patch=PATCH)):
            self.assertEqual(self.post(found, found, "push", old=HEAD), ([], False))

    def test_sweep_posts_a_first_check_only_for_an_error(self):
        """A sweep's first check posts only for an error; after an earlier one, as a push would."""
        warned, asked = facts("pr.commit-subject"), facts("pr.merge-commit")
        with mock.patch.object(commits, "refresh_summary") as refresh:
            self.assertEqual(self.post(warned, None, "push", force=True), ([], False))
        refresh.assert_not_called()
        [(method, _, _)], hidden = self.post(asked, None, "push", force=True)
        self.assertEqual((method, hidden), ("POST", False))
        [(method, _, _)], hidden = self.post(warned, asked, "push", force=True)
        self.assertEqual((method, hidden), ("POST", True))

    def test_push_keeps_a_set_whose_commits_moved(self):
        """More commits, new shas or a patch at another place still edit the same comment."""
        def subject(sha):
            return review.bot_row("Commits", "pr.commit-subject", "warning",
                                  f"{sha * 12} 'Fix it' has no component prefix")
        moved = PATCH.replace("index 1..2", "index 3..4").replace("@@ -1 +1,4 @@",
                                                                   "@@ -9 +9,4 @@")
        earlier = dict(facts("format.head", patch=PATCH), rows=[subject("c")])
        later = dict(facts("format.head", patch=moved), rows=[subject("d")], checked=5)
        [(method, _, _)], hidden = self.post(later, earlier, "push")
        self.assertEqual((method, hidden), ("PATCH", False))
        changed = dict(later, apply=moved.replace("return x;", "return 0;"))
        self.assertNotEqual(changed["apply"], moved)
        [(method, _, _)], hidden = self.post(changed, earlier, "push")
        self.assertEqual((method, hidden), ("POST", True))


class RecordTests(unittest.TestCase):
    """Telling the relay's sweep that a head's commits are checked under the current rules."""

    def record(self, checked, replies):
        """Return the requests a record makes and its exit, each opening answered in turn."""
        opened = []

        def urlopen(ask, timeout):
            opened.append(ask)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(commits.urllib.request, "urlopen", side_effect=urlopen), \
                mock.patch.object(commits.time, "sleep"), \
                mock.patch.dict(os.environ, {
                    "HEAD_SHA": HEAD, "FORK_PR": "7", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "rt",
                    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://t.example/id?api-version=2.0"}), \
                mock.patch("builtins.print"):
            Path(tmp, "format.json").write_text(json.dumps(checked))
            try:
                commits.cmd_record()
            except SystemExit as stop:
                return opened, stop.code
        return opened, None

    def test_records_a_checked_head(self):
        """The relay gets the head and rules under an OIDC token addressed to it."""
        opened, code = self.record(facts(), [b'{"value": "jwt"}', b""])
        self.assertIsNone(code)
        token, report = opened
        self.assertEqual(token.full_url, "https://t.example/id?api-version=2.0"
                                         "&audience=https%3A%2F%2Fkodi-review.silvo.cc")
        self.assertEqual(token.get_header("Authorization"), "Bearer rt")
        self.assertEqual((report.full_url, report.get_method(), report.get_header("Authorization")),
                         ("https://kodi-review.silvo.cc/checked", "POST", "Bearer jwt"))
        self.assertEqual(json.loads(report.data), {"repo": commits.REPO, "pr": 7, "head": HEAD,
                                                   "rules": review.COMMITS_RULES})

    def test_unchecked_head_is_not_recorded(self):
        """A check that could not run tells the relay nothing."""
        self.assertEqual(self.record({"error": "x"}, []), ([], None))

    def test_retries_then_fails(self):
        """A refused report is tried again, and the job fails once the tries run out."""
        down = urllib.error.URLError("down")
        opened, code = self.record(facts(), [b'{"value": "a"}', down, b'{"value": "b"}', b""])
        self.assertEqual((len(opened), code), (4, None))
        opened, code = self.record(facts(), [b'{"value": "a"}', down] * commits.RECORD_TRIES)
        self.assertEqual(len(opened), 2 * commits.RECORD_TRIES)
        self.assertIn("did not record", str(code))


class RefreshTests(unittest.TestCase):
    """Refreshing the newest finished summary while its commit is the head."""

    def refresh(self, checked, sha, unchanged=False):
        """Return the requests a refresh makes on a summary of the commit."""
        summary = {"id": 5, "body": f"<!-- kodi-review sha={sha} -->\n### Ready to merge\n\n"
                                    "**Where it stands**\n- **Next:** A maintainer merges.\n"}
        with mock.patch.object(commits, "finished_summary", return_value=summary), \
                mock.patch.object(commits, "code_unchanged", return_value=unchanged), \
                mock.patch.object(commits, "request") as request:
            commits.refresh_summary(dict(checked, posted="#issuecomment-8"), HEAD)
        return [(c.args[0], c.args[1], c.args[2]["body"]) for c in request.call_args_list]

    def test_head_summary(self):
        """The head's summary gets the line and wait; an older commit's or no check is left."""
        [(method, path, body)] = self.refresh(facts("pr.merge-commit"), HEAD)
        self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/5"))
        self.assertIn("### Ready to merge once the commits check passes\n", body)
        self.assertIn("- **Commits check:** [1 error](#issuecomment-8)\n"
                      "- **Next:** The author rebases to drop the merge commit. A maintainer "
                      "merges.\n", body)
        self.assertEqual(self.refresh(facts("pr.merge-commit"), "b" * 40), [])
        self.assertEqual(self.refresh({"error": "x"}, HEAD), [])

    def test_older_summary_with_the_head_code(self):
        """A summary of an older commit with the head's code moves to the head and gets the line."""
        [(_, _, body)] = self.refresh(facts("pr.merge-commit"), "b" * 40, unchanged=True)
        self.assertTrue(body.startswith(f"<!-- kodi-review sha={HEAD} -->\n"
                                        "### Ready to merge once the commits check passes\n"))


if __name__ == "__main__":
    unittest.main()
