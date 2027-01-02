"""Offline tests for the review helpers: patch comparison, label rules, Where it stands block."""

import contextlib
import difflib
import http.client
import io
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from unittest import mock

import review

RESULT = {"summary": "Fixes the crash.", "verdict": "Ready to merge", "kodi22": "Yes, for 22.0",
          "kodi22_reason": "Piers has the same bug.", "next_step": "A team member merges it.",
          "findings": []}
OPENED = {"opened": "2026-01-05T12:00:00Z", "label": None, "proposed": None, "owner": False}
LONGER = "later 2026-12-26T08:13:00Z"
# older summaries, then without and with a finding
FOOTERS = ("\n<sub>Reviewed up to aaaaaaaaaaaa</sub>", "\n> <sub>Reviewed up to aaaaaaaaaaaa</sub>",
           f"{review.REPLY_HEADING}\n> <sub>{review.FEEDBACK_LINE}<br>"
           "Reviewed up to aaaaaaaaaaaa</sub>")
PATCH = ("diff --git a/a.cpp b/a.cpp\nindex 1..2 100644\n--- a/a.cpp\n+++ b/a.cpp\n"
         "@@ -1 +1,4 @@\n-int   g( int x ){return x;}\n+int g(int x)\n+{\n+  return x;\n+}\n")


def changed(name, patch, sha="0"):
    """Return a file entry shaped like the pull request files API gives it."""
    return {"filename": name, "patch": patch, "sha": sha}


def doubt_summary(when, *problems):
    """Return a posted summary comment with a Couldn't confirm fold."""
    listed = [{"problem": text, "severity": "Moderate", "open": "Unknown.", "settle": "Try it."}
              for text in problems]
    text = review.summary_text(dict(RESULT, doubts=listed), {}, "f" * 40, [], "")
    return {"id": when, "user": {"login": review.BOT_LOGIN, "type": "Bot"}, "created_at": when,
            "body": f"<!-- kodi-review sha={'f' * 40} -->\n{text}"}


def block(status):
    """Return the Where it stands lines of the rendered summary, list markers stripped."""
    text = review.summary_text(RESULT, status, "f" * 40, [], "")
    lines = text.split("**Where it stands**\n")[1].split("\n\n")[0].splitlines()
    return [line.removeprefix("- ") for line in lines]


class PatchTests(unittest.TestCase):
    """Backport changes compared with the master original."""

    def test_moved_hunk_is_same(self):
        """A hunk that only moved is the same, its new line numbers ignored."""
        ours = [changed("a.cpp", "@@ -10,3 +10,4 @@ void F()\n x\n+y\n z")]
        theirs = [changed("a.cpp", "@@ -52,3 +52,4 @@ void F()\n x\n+y\n z")]
        self.assertEqual(review.differing_files(ours, theirs), [])

    def test_other_context_is_same(self):
        """A file whose context lines differ is the same while its added and removed lines match."""
        ours = [changed("a.cpp", "@@ -10,3 +10,3 @@\n old\n-x\n+y\n z")]
        theirs = [changed("a.cpp", "@@ -12,3 +12,3 @@\n new\n-x\n+y\n w")]
        self.assertEqual(review.differing_files(ours, theirs), [])

    def test_changed_line_differs(self):
        """A file differs when an added line changed."""
        ours = [changed("a.cpp", "@@ -1,2 +1,3 @@\n x\n+y\n z")]
        theirs = [changed("a.cpp", "@@ -1,2 +1,3 @@\n x\n+w\n z")]
        self.assertEqual(review.differing_files(ours, theirs), ["a.cpp"])

    def test_file_on_one_side_differs(self):
        """A file only one of the two touches differs while the shared file matches."""
        ours = [changed("a.cpp", "@@ -1 +1 @@\n-x\n+y")]
        theirs = ours + [changed("b.h", "@@ -1 +1 @@\n-x\n+y")]
        self.assertEqual(review.differing_files(ours, theirs), ["b.h"])

    def test_omitted_patch_compares_blob(self):
        """Without a patch the file compares by its blob sha, differing only when that changes."""
        self.assertEqual(review.differing_files([changed("a.png", None, "1")],
                                                [changed("a.png", None, "1")]), [])
        self.assertEqual(review.differing_files([changed("a.png", None, "1")],
                                                [changed("a.png", None, "2")]), ["a.png"])


class ReferenceTests(unittest.TestCase):
    """Kodi pull requests a description names, and the Kodi 22 copies, always from xbmc/xbmc."""

    def test_releases_of_named_pull_requests(self):
        """Merged pull requests get their releases; issues and unmerged ones are left out."""
        refusals = []

        def reply(method, path, body=None, raw=False):
            """Answer as GitHub would for a merged PR, an open one and an issue."""
            number = path.rsplit("/", 1)[1]
            if number == "29647":
                refusals.append(urllib.error.HTTPError(path, 404, "Not Found", Message(), None))
                raise refusals[-1]
            return {"title": f"PR {number}", "merge_commit_sha": "c" * 40,
                    "merged_at": "2025-01-01T00:00:00Z" if number == "25630" else None}
        releases = {"kodi21": {"compare": {"status": "DIVERGED"}},
                    "kodi22": {"compare": {"status": "BEHIND"}}}
        pr = {"title": "Fix #29647", "body": "Since #25630 and xbmc/xbmc#26000, see "
              "https://github.com/xbmc/xbmc/pull/25630 too. Not #12 or a&#25631."}
        try:
            with mock.patch.object(review, "request", side_effect=reply) as request, \
                    mock.patch.object(review, "graphql", return_value={
                        "repository": releases, "search": {"nodes": []}}) as graphql:
                found = review.references(pr)
        finally:
            for err in refusals:
                err.close()
        self.assertEqual(found, [{"number": 25630, "title": "PR 25630", "kodi21": False,
                                  "kodi22": True}])
        self.assertEqual([c.args[1] for c in request.call_args_list],
                         ["/repos/xbmc/xbmc/pulls/29647", "/repos/xbmc/xbmc/pulls/25630",
                          "/repos/xbmc/xbmc/pulls/26000"])
        self.assertEqual([c.kwargs["q"] for c in graphql.call_args_list if "q" in c.kwargs],
                         ["repo:xbmc/xbmc is:pr is:merged base:Omega 25630"])

    def test_a_merged_backport_counts_for_its_branch(self):
        """A merged backport on a release branch counts; a mention or a failed search does not."""
        searches = []
        merged = {"title": "Apply the limit", "merge_commit_sha": "c" * 40,
                  "merged_at": "2025-01-01T00:00:00Z"}
        releases = {"kodi21": {"compare": {"status": "DIVERGED"}},
                    "kodi22": {"compare": {"status": "DIVERGED"}}}

        def reply(_query, **variables):
            """Answer the releases, and each branch search with a mention or a backport."""
            if "q" not in variables:
                return {"repository": releases}
            searches.append(variables["q"])
            text = (("Other fix", "Unlike #29798, this keeps it.") if "base:Omega" in searches[-1]
                    else ("[backport] Other title", "Backport of #29798"))
            return {"search": {"nodes": [{"number": 7, "title": text[0], "body": text[1],
                                          "state": "MERGED", "isDraft": False, "merged": True}]}}
        with mock.patch.object(review, "request", return_value=merged), \
                mock.patch.object(review, "UPSTREAM", "fork/xbmc"), \
                mock.patch.object(review, "graphql", side_effect=reply):
            found = review.references({"title": "Fix", "body": "Needs #29798"})
        self.assertEqual((found[0]["kodi21"], found[0]["kodi22"]), (False, True))
        self.assertTrue(all("repo:xbmc/xbmc " in query for query in searches))
        for items, has in (([{"title": "[backport] apply the limit ", "body": None}], True),
                           ([{"title": "Apply the limit to Omega", "body": ""}], False)):
            with mock.patch.object(review, "search", return_value=items):
                self.assertEqual(review.backported("29798", "Apply the limit", "Piers"), has)
        refused = urllib.error.HTTPError("/search", 403, "Forbidden", Message(), None)
        with mock.patch.object(review, "search", side_effect=refused):
            self.assertFalse(review.backported("29798", "Apply the limit", "Piers"))
        refused.close()

    def test_piers_copies_from_kodi(self):
        """A fork's pull request still gets its Kodi 22 copies from xbmc/xbmc."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "UPSTREAM", "fork/xbmc"), \
                mock.patch.object(review, "changed_files",
                                  return_value=[{"filename": "a.cpp", "status": "modified"}]), \
                mock.patch.object(review, "request", return_value=b"x") as request:
            review.cmd_piers()
        self.assertEqual(request.call_args.args[1], "/repos/xbmc/xbmc/contents/a.cpp?ref=Piers")

    def test_carried_commits_leave_the_diff(self):
        """Leading commits that make another open PR's whole change move full.diff past them."""
        cwd = os.getcwd()
        commit = ("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                  "commit", "-qm")

        def save(message, **files):
            for name, text in files.items():
                Path(name).write_text(text)
            review.git("add", "-A")
            review.git(*commit, message)
            return review.git("rev-parse", "HEAD").strip()

        def pr(number, head, commits, paths, draft=False, author="other"):
            return {"number": number, "headRefOid": head, "commits": {"totalCount": commits},
                    "isDraft": draft, "author": {"login": author},
                    "files": {"nodes": [{"path": p} for p in paths]}}

        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                review.git("init", "-q")
                root = save("root", **{"a.cpp": "1\n"})
                side = save("side", **{"c.cpp": "s\n"})
                review.git("checkout", "-q", root)
                save("main", **{"d.cpp": "m\n"})
                review.git(*commit[:-2], "merge", "-q", "--no-edit", side)
                base = review.git("rev-parse", "HEAD").strip()
                save("part one", **{"a.cpp": "1\n2\n"})
                other = save("part two", **{"b.cpp": "x\n"})
                moved = save("part two fixed", **{"b.cpp": "y\n"})
                review.git("checkout", "-q", base)
                squash = save("IGNORE: parts squashed", **{"a.cpp": "1\n2\n", "b.cpp": "x\n"})
                head = save("own part", **{"a.cpp": "1\n2\n3\n"})
                run = Path(tmp, "run")
                run.mkdir()
                both = ["a.cpp", "b.cpp"]
                for prs, reviewed, carried, mode in (
                        ([pr(30, other, 2, both)], "", True, "review"),
                        ([pr(30, other, 2, both)], "", False, "answer"),
                        ([pr(30, moved, 3, both)], other, True, "review"),
                        ([pr(30, moved, 3, both)], moved, False, "review"),
                        ([pr(30, other, 2, [*both, "gone.cpp"], author="me")], "", True, "review"),
                        ([pr(30, other, 2, [*both, "gone.cpp"])], "", False, "review"),
                        ([pr(30, other, 2, ["a.cpp", "x", "y"], author="me")], "", False, "review"),
                        ([pr(30, other, 2, both, draft=True)], "", False, "review"),
                        ([pr(30, other, 1, ["b.cpp"])], "", False, "review")):
                    full = review.git("diff", base, head)
                    (run / "full.diff").write_text(full)
                    (run / "pr.json").write_text(json.dumps(
                        {"number": 31, "author": "me",
                         "commits": ["IGNORE: parts squashed", "own part"]}))
                    with mock.patch.object(review, "RUN_DIR", run), \
                            mock.patch.object(review, "deepen"), \
                            mock.patch.object(review, "recent_open_prs", return_value=prs), \
                            mock.patch.object(review, "last_reviewed", return_value=reviewed), \
                            mock.patch.object(review, "request",
                                              return_value={"total_commits": 2}), \
                            mock.patch.dict(os.environ, {"HEAD_SHA": head, "REPLAY_SHA": "",
                                                         "MODE": mode}), \
                            mock.patch("builtins.print"):
                        review.cmd_carried()
                    facts = json.loads((run / "pr.json").read_text())
                    if carried:
                        self.assertEqual((run / "full.diff").read_text(),
                                         review.git("diff", squash, head))
                        self.assertEqual(facts["carried"], {"pr": 30, "commits": 1})
                        self.assertEqual(facts["commits"], ["own part"])
                    else:
                        self.assertEqual((run / "full.diff").read_text(), full)
                        self.assertNotIn("carried", facts)
            finally:
                os.chdir(cwd)

    def test_related_prs_share_files_or_the_author(self):
        """Open PRs sharing files or the author are listed closest first, with their diffs."""
        def pr(number, author, paths, draft=False, association="CONTRIBUTOR"):
            return {"number": number, "title": f"T{number}", "isDraft": draft,
                    "author": {"login": author}, "authorAssociation": association,
                    "files": {"nodes": [{"path": p} for p in paths]}}
        pages = [{"search": {"pageInfo": {"hasNextPage": True, "endCursor": "c"}, "nodes": [
            pr(7, "me", ["a.cpp"]), pr(8, "other", ["z.cpp"]),
            pr(9, "other", ["a.cpp", "b.h"], association="MEMBER"), None]}},
            {"search": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                pr(10, "me", ["z.cpp"], draft=True), pr(11, "me", ["b.h"]),
                pr(12, "merger", ["a.cpp"])]}}]
        files = {9: [{"filename": "a.cpp", "patch": "@@ -1 +1 @@\n-x\n+y"},
                     {"filename": "c.cpp", "patch": "@@ -1 +1 @@\n-p\n+q"}],
                 10: [{"filename": "z.cpp", "patch": "@@ -1 +1 @@\n-m\n+n"}],
                 11: [], 12: [], 7: []}
        diff = ("diff --git a/a.cpp b/a.cpp\n--- a/a.cpp\n+++ b/a.cpp\n"
                "diff --git a/b.h b/b.h\n--- a/b.h\n+++ b/b.h\n")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "graphql", side_effect=pages), \
                mock.patch.dict(os.environ, {"OPEN_PRS_FILE": str(Path(tmp) / "open.json")}), \
                mock.patch.object(review, "team_people", return_value={"merger"}), \
                mock.patch.object(review, "request",
                                  side_effect=lambda _m, path: files[int(path.split("/")[-2])]):
            (Path(tmp) / "pr.json").write_text(json.dumps(
                {"number": 7, "author": "me", "target": "master"}))
            (Path(tmp) / "full.diff").write_text(diff)
            review.cmd_related()
            listed = (Path(tmp) / "related.md").read_text().splitlines()[2:]
            diffs = {p.name: p.read_text() for p in (Path(tmp) / "related").iterdir()}
        self.assertEqual(listed, ["- #9 T9, by other (team); same files: a.cpp, b.h; "
                                  "1 other file in related/9-rest.diff",
                                  "- #11 T11, by me, same author; same files: b.h",
                                  "- #12 T12, by merger (team); same files: a.cpp",
                                  "- #10 T10, by me, same author, draft"])
        self.assertEqual(diffs, {
            "9.diff": review.file_diff("a.cpp", "@@ -1 +1 @@\n-x\n+y"),
            "9-rest.diff": review.file_diff("c.cpp", "@@ -1 +1 @@\n-p\n+q"),
            "10.diff": review.file_diff("z.cpp", "@@ -1 +1 @@\n-m\n+n")})

    def test_prs_the_last_review_named_are_listed_first_and_past_the_limit(self):
        """A PR the last review named is listed whatever it changes, and pushes no other out."""
        prs = [{"number": number, "title": "T", "isDraft": False, "author": {"login": author},
                "files": {"nodes": [{"path": path}]}}
               for number, author, path in ((108, "other", "z.cpp"), (109, "me", "a.cpp"),
                                            (110, "other", "a.cpp"), (111, "other", "z.cpp"))]
        said = ("Breaks with [PR 108](https://redirect.github.com/xbmc/xbmc/pull/108) and "
                "PR 110, not with 1110 or issue 111.")
        for text, limit, listed in ((said, 1, [110, 108, 109]), ("Fine.", 5, [109, 110]),
                                    (None, 1, [109])):
            with self.subTest(text), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "RELATED_LIMIT", limit), \
                    mock.patch.object(review, "team_people", return_value=set()), \
                    mock.patch.object(review, "recent_open_prs", return_value=prs):
                if text:
                    (Path(tmp) / "last-review.md").write_text(text)
                rows = review.related_prs(7, "me", {"a.cpp"}, review.prs_named_before())
                self.assertEqual([row["number"] for row in rows], listed)

    def test_the_open_pr_list_holds_the_other_prs_for_the_branch_or_master(self):
        """Each file of the other open PRs for the branch or master gets a line with its PR."""
        def pr(number, base, *paths):
            return {"number": number, "title": f"T{number}", "baseRefName": base,
                    "files": {"nodes": [{"path": p} for p in paths]}}
        prs = [pr(7, "master", "a.cpp"), pr(8, "master", "a.cpp", "b.h"), None,
               pr(9, "Piers", "a.cpp")]
        self.assertEqual(review.open_pr_lines(prs, 7, "master"), "#8 a.cpp | T8\n#8 b.h | T8\n")
        self.assertEqual(review.open_pr_lines(prs, 7, "Piers"),
                         "#8 a.cpp | T8\n#8 b.h | T8\n#9 a.cpp | T9\n")

    def test_a_related_diff_names_the_files_it_cuts(self):
        """Shared files come first, then small ones; one cut or without a patch stays named."""
        row = {"number": 9, "same": True, "shared": ["big.cpp", "gone.cpp", "small.cpp"]}
        files = [{"filename": "big.cpp", "patch": "b" * 30}, {"filename": "gone.cpp"},
                 {"filename": "own.cpp", "patch": "o"}, {"filename": "small.cpp", "patch": "s" * 5}]
        with mock.patch.object(review, "request", return_value=files), \
                mock.patch.object(review, "RELATED_DIFF_LIMIT", 20):
            text, rest, partial, _ = review.related_diff(row)
        sections, others = ({path: found[start:end].splitlines()[3:]
                             for start, end, path in review.diff_sections(found)}
                            for found in (text, rest))
        whole = ": the whole change is in related/9-rest.diff]"
        self.assertEqual(sections, {"gone.cpp": ["[not shown]"], "small.cpp": ["sssss"],
                                    "big.cpp": ["b" * 15, "[cut here" + whole],
                                    "own.cpp": ["[not shown" + whole]})
        self.assertEqual(others, {"big.cpp": ["b" * 30], "own.cpp": ["o"]})
        self.assertEqual(partial, ["gone.cpp", "big.cpp", "own.cpp"])
        listed = review.related_line({**row, "title": "T", "author": "me", "team": False,
                                      "draft": False}, partial)
        self.assertTrue(listed.endswith("; not shown in full: gone.cpp, big.cpp, own.cpp"))

    def test_a_related_file_too_large_for_the_list_is_read_from_the_whole_diff(self):
        """A file listed without its patch comes from the PR's diff, or stays marked without one."""
        row = {"number": 9, "same": False, "shared": ["big.cpp", "logo.png"]}
        files = [{"filename": "big.cpp", "changes": 2}, {"filename": "logo.png", "changes": 0},
                 {"filename": "other.cpp", "changes": 2}]
        diff = "".join(f"diff --git a/{name} b/{name}\nindex 1..2 100644\n--- a/{name}\n"
                       f"+++ b/{name}\n@@ -1 +1 @@\n-x\n+y\n" for name in ("big.cpp", "other.cpp"))
        patch = "@@ -1 +1 @@\n-x\n+y"
        whole = "[not shown: the whole change is in related/9-rest.diff]"
        other = review.file_diff("other.cpp", patch)
        error = urllib.error.HTTPError("u", 406, "Not Acceptable", Message(), None)
        for reply, limit, big, rest, partial in (
                (diff.encode(), 99, patch, other, ["logo.png"]),
                (diff.encode(), 0, whole, review.file_diff("big.cpp", patch) + f"\n{other}",
                 ["logo.png", "big.cpp"]),
                (error, 99, "[not shown]", review.file_diff("other.cpp", "[not shown]"),
                 ["big.cpp", "logo.png"])):
            with self.subTest(limit=limit, partial=partial), \
                    mock.patch.object(review, "request", side_effect=[files, reply]), \
                    mock.patch.object(review, "RELATED_DIFF_LIMIT", limit), \
                    mock.patch("builtins.print"):
                text, *found = review.related_diff(row)
                self.assertIn(review.file_diff("big.cpp", big), text)
                self.assertNotIn("other.cpp", text)
                self.assertEqual(found, [rest, partial, 1])
        error.close()

    def test_a_related_diff_of_a_full_page_says_files_may_be_missing(self):
        """A related PR that fills GitHub's page of 100 files is marked as maybe having more."""
        row = {"number": 9, "same": True, "shared": []}
        for count, expected in ((99, []), (100, ["any file past its first 100"])):
            files = [{"filename": f"{n}.cpp", "patch": "x"} for n in range(count)]
            with mock.patch.object(review, "request", return_value=files):
                self.assertEqual(review.related_diff(row)[2], expected)

    def test_what_a_related_diff_cuts_gets_a_file_of_its_own(self):
        """A related PR whose diff is cut has the whole changes saved beside it."""
        row = {"number": 9, "title": "T", "author": "other", "team": False, "same": False,
               "draft": False, "shared": ["a.cpp"]}
        for limit, names in ((20, ["9.diff"]), (2, ["9-rest.diff", "9.diff"])):
            with self.subTest(limit), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "RELATED_DIFF_LIMIT", limit), \
                    mock.patch.object(review, "related_prs", return_value=[row]), \
                    mock.patch.object(review, "recent_open_prs", return_value=[]), \
                    mock.patch.object(review, "request", return_value=[
                        {"filename": "a.cpp", "patch": "-x\n+y"}]):
                (Path(tmp) / "pr.json").write_text(json.dumps(
                    {"number": 7, "author": "me", "target": "master"}))
                (Path(tmp) / "full.diff").write_text("")
                review.cmd_related()
                saved = sorted((Path(tmp) / "related").iterdir())
                self.assertEqual([p.name for p in saved], names)
                self.assertTrue(saved[0].read_text().endswith("\n-x\n+y"))

    def test_a_related_diff_that_fails_to_load_is_marked(self):
        """A related PR whose files can't be fetched is listed with no file shown."""
        row = {"number": 9, "title": "T", "author": "other", "team": False, "same": False,
               "draft": False, "shared": ["a.cpp"]}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "related_prs", return_value=[row]), \
                mock.patch.object(review, "recent_open_prs", return_value=[]), \
                mock.patch.object(review, "request", side_effect=OSError):
            (Path(tmp) / "pr.json").write_text(json.dumps(
                {"number": 7, "author": "me", "target": "master"}))
            (Path(tmp) / "full.diff").write_text("")
            review.cmd_related()
            listed = (Path(tmp) / "related.md").read_text().splitlines()[-1]
            self.assertFalse((Path(tmp) / "related").exists())
        self.assertEqual(listed,
                         "- #9 T, by other; same files: a.cpp; not shown in full: every file")

    def test_a_master_change_is_merged_into_the_kodi22_copies(self):
        """A master change merges into Kodi 22 like a cherry-pick; a Piers one is not merged."""
        diff = ("diff --git a/x.cpp b/x.cpp\nindex 1111111..2222222 100644\n--- a/x.cpp\n"
                "+++ b/x.cpp\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n")
        modified = {"filename": "x.cpp", "status": "modified"}
        cwd = os.getcwd()
        for piers, base_ref, files, expected in (
                ("a\nb\nc\n", "master", [modified], ["Merges into Kodi 22 without conflicts"]),
                ("a\nbb\nc\n", "master", [modified], ["Conflicts when merged into Kodi 22: x.cpp"]),
                (None, "master", [modified],
                 ["Not in Kodi 22: x.cpp", "Conflicts when merged into Kodi 22: x.cpp"]),
                (None, "master", [{"filename": "x.cpp", "status": "renamed"}],
                 ["Not in Kodi 22: x.cpp", "Merge into Kodi 22 not checked: x.cpp"]),
                ("a\nbb\nc\n", "Piers", [modified], [])):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp) / "run"), \
                    mock.patch.dict(os.environ, {"BASE_REF": base_ref}), \
                    mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "piers_ref", return_value="Piers"):
                os.chdir(tmp)
                try:
                    Path("x.cpp").write_text("a\nB\nc\n")
                    review.RUN_DIR.mkdir()
                    (review.RUN_DIR / "full.diff").write_text(diff)
                    missed = urllib.error.HTTPError("/contents", 404, "Not Found", Message(), None)
                    answer = missed if piers is None else piers.encode()
                    with mock.patch.object(review, "request", side_effect=[answer]):
                        review.cmd_piers()
                    missed.close()
                    lines = (review.RUN_DIR / "piers.txt").read_text().splitlines()
                finally:
                    os.chdir(cwd)
            self.assertEqual(lines, expected)

    def test_replay_copies_kodi22_as_it_was(self):
        """A replay copies its base before Piers branched, else Piers as of the replayed head."""
        env = {"REPLAY_SHA": "h", "HEAD_SHA": "h", "BASE_SHA": "b"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(review, "request", return_value={"status": "ahead"}):
            self.assertEqual(review.piers_ref(), "b")
        head = {"commit": {"committer": {"date": "2026-10-11T19:11:05Z"}}}
        answers = [{"status": "diverged"}, head, [{"sha": "p"}]]
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(review, "request", side_effect=answers) as request:
            self.assertEqual(review.piers_ref(), "p")
        self.assertEqual(request.call_args.args[1], "/repos/xbmc/xbmc/commits?sha=Piers"
                         "&until=2026-10-11T19%3A11%3A05Z&per_page=1")


class LabelTests(unittest.TestCase):
    """The upstream mergeable rules."""

    def test_ready(self):
        """A milestone, a version label and an area label with nothing blocking are ready."""
        labels = ["v23 Q*", "Component: Video"]
        self.assertEqual(review.label_problems("Fix", labels, "Q* 23.0"), [])

    def test_infrastructure_counts_as_version(self):
        """An Infrastructure label counts as a version label, leaving no problem to report."""
        labels = ["Infrastructure", "Platform: Linux"]
        self.assertEqual(review.label_problems("Fix", labels, "Q* 23.0"), [])

    def test_missing_milestone_and_version(self):
        """No milestone and no version label are both reported."""
        self.assertEqual(review.label_problems("Fix", ["Component: Video"], None),
                         ["no milestone", "no version label"])

    def test_abandoned_milestone(self):
        """An Abandoned milestone does not count."""
        self.assertEqual(review.label_problems("Fix", ["v23 Q*", "Component: Video"], "Abandoned"),
                         ["milestone Abandoned"])

    def test_blocking_label_and_title_tag(self):
        """Only an exact blocking label blocks, in any case, and a title tag is reported."""
        labels = ["v23 Q*", "Component: Video", "WIP", "WIP: later", "jenkins: ignore"]
        self.assertEqual(review.label_problems("[wip] Fix", labels, "Q*"),
                         ["blocked by `WIP`", "blocked by `jenkins: ignore`", "[wip] in title"])

    def test_version_needs_metainfo(self):
        """A changed version.txt needs the Linux metainfo changed too; a removed one doesn't."""
        labels = ["v23 Q*", "Component: Video"]
        version = {"filename": "version.txt", "status": "modified"}
        metainfo = {"filename": "tools/Linux/kodi.metainfo.xml.in", "status": "modified"}
        self.assertEqual(review.label_problems("Bump", labels, "Q*", [version]),
                         ["version.txt changed without tools/Linux/kodi.metainfo.xml.in"])
        self.assertEqual(review.label_problems("Bump", labels, "Q*", [version, metainfo]), [])
        self.assertEqual(review.label_problems("Bump", labels, "Q*", [
            {"filename": "version.txt", "status": "removed"}]), [])

    def test_missing_area_label(self):
        """A missing Component or Platform label is reported."""
        self.assertEqual(review.label_problems("Fix", ["v23 Q*", "Type: Fix"], "Q* 23.0"),
                         ["no Component or Platform label"])

    def test_rule_checks_are_not_builds(self):
        """Label rules, CodeQL scans and CodeRabbit are not test builds; Jenkins is named."""
        skipped = ("rules", "Mergeable", "CodeRabbit", "CodeQL", "prune", "Analyze (c-cpp)")
        runs = {"check_runs": [{"name": name, "conclusion": "failure", "details_url": None}
                               for name in (*skipped, "WIN-64")]}
        statuses = {"statuses": [{"context": "default", "state": "pending", "target_url": "u"}]}
        with mock.patch.object(review, "request", side_effect=[runs, statuses]):
            self.assertEqual(review.build_status({"head": {"sha": "a"}}), {
                "head": "a", "count": 2, "failing": ["WIN-64"], "pending": ["Jenkins"],
                "unstarted": [], "links": {"Jenkins": "u"}})

    def test_jenkins_not_reported_is_unstarted(self):
        """Jenkins missing from the statuses is not started, with or without other checks."""
        runs = {"check_runs": [{"name": "Lint", "conclusion": "success", "details_url": None}]}
        for found in ({"check_runs": []}, runs):
            with mock.patch.object(review, "request", side_effect=[found, {"statuses": []}]), \
                    mock.patch.object(review, "changed_files", return_value=[]):
                self.assertEqual(review.build_status({"head": {"sha": "a"}})["unstarted"],
                                 ["Jenkins"])

    def test_changes_jenkins_never_builds(self):
        """Jenkins counts as not started unless it leaves out every file of the change."""
        skipped = ("addons/skin.estuary/xml/Home.xml", "docs/CODE_GUIDELINES.md", "README.md",
                   "system/shaders/a.glsl", "system/keymaps/keyboard.xml", "xbmc/.clang-format")
        for names, unstarted in ((skipped, []), ((*skipped, "xbmc/a.cpp"), ["Jenkins"]),
                                 (("system/python/a.py",), ["Jenkins"]), ((), ["Jenkins"])):
            files = [{"filename": name} for name in names]
            with mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "request",
                                      side_effect=[{"check_runs": []}, {"statuses": []}]):
                self.assertEqual(review.build_status({"head": {"sha": "a"}})["unstarted"],
                                 unstarted, names)

    def test_failing_jenkins_gets_causes(self):
        """A failing Jenkins status is read for causes against the pull request's files."""
        runs = {"check_runs": []}
        statuses = {"statuses": [{"context": "default", "state": "failure", "target_url": "u"}]}
        with mock.patch.object(review, "request", side_effect=[runs, statuses]), \
                mock.patch.object(review, "changed_files",
                                  return_value=[{"filename": "a.cpp"}]), \
                mock.patch.object(review, "failure_causes", return_value=["cause"]) as causes:
            self.assertEqual(review.build_status({"head": {"sha": "a"}})["causes"], ["cause"])
        causes.assert_called_once_with("u", {"a.cpp"})

    def test_jenkins_cancelled_in_its_queue_is_not_started(self):
        """A build cancelled before it started counts as not started, linked, and still waits."""
        statuses = {"statuses": [{"context": "default", "state": "failure", "target_url": "u"}]}
        with mock.patch.object(review, "request", side_effect=[{"check_runs": []}, statuses]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "failure_causes", return_value=None):
            status = review.build_status({"head": {"sha": "a"}})
        self.assertEqual(status, {"head": "a", "count": 1, "failing": [], "pending": [],
                                  "unstarted": ["Jenkins"], "links": {"Jenkins": "u"}})
        self.assertEqual(review.builds_line(status),
                         "**Test builds:** not started at [`a`](https://github.com/xbmc/xbmc/"
                         "commit/a), cancelled in the queue ([Jenkins](u))")
        self.assertTrue(review.builds_blocking(status))

    def test_review_builds_drop_excerpts(self):
        """The review's build status keeps each cause but not its log excerpt."""
        cause = {"platforms": [["OSX-64", "l"]], "text": "build error", "code": True,
                 "excerpt": "x.h:1: error"}
        builds = {"count": 1, "causes": [cause]}
        with mock.patch.object(review, "build_status", return_value=builds), \
                mock.patch.object(review, "upstream_comments", return_value=[]):
            self.assertEqual(review.review_builds({"number": 1}), {"count": 1, "causes": [
                {"platforms": [["OSX-64", "l"]], "text": "build error", "code": True}]})

    def test_review_builds_keep_a_named_cause(self):
        """A build Jenkins has deleted keeps the last summary's cause, another build gets none."""
        jobs = "https://jenkins.kodi.tv/job"
        spots = [["OSX-64", f"{jobs}/OSX-64/1/"], ["WIN-64", f"{jobs}/WIN-64/2/"]]
        body = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\n\n- "
                + review.builds_line({"failing": ["Jenkins"], "causes": [
                    {"platforms": spots[:1], "text": "`A.B` failed"}]}) + "\n")
        unnamed = {"platforms": spots, "text": "", "code": False, "excerpt": ""}
        summary = {"user": {"type": "Bot"}, "body": body}
        with mock.patch.object(review, "build_status", return_value={"causes": [unnamed]}), \
                mock.patch.object(review, "upstream_comments", return_value=[summary]):
            self.assertEqual(review.review_builds({"number": 1})["causes"], [
                {"platforms": spots[:1], "text": "`A.B` failed", "code": False},
                {"platforms": spots[1:], "text": "", "code": False}])

    def test_addon_repos_have_no_builds(self):
        """An add-on repo lists no test builds, without asking GitHub for its checks."""
        with mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                mock.patch.object(review, "request") as request:
            self.assertEqual(review.build_status({"head": {"sha": "a"}})["count"], 0)
        request.assert_not_called()


class RenderTests(unittest.TestCase):
    """The rendered summary comment."""

    def test_every_line(self):
        """Each fact gets its line, in order, before the reviewed line."""
        status = {"base": "master", "conflicts": True, "label_problems": ["no milestone"],
                  "reviews": [{"login": "a", "state": "APPROVED", "team": True},
                              {"login": "b", "state": "CHANGES_REQUESTED", "team": False,
                               "author_pushed_since": True, "author_commented_since": False}],
                  "builds": {"count": 2, "failing": ["Jenkins"], "pending": [],
                             "links": {"Jenkins": "https://jenkins.kodi.tv/job/1/"}},
                  "backport": {"backports": []}, "unavailable": []}
        self.assertEqual(block(status), [
            "**Reviews:** approved by a; changes requested by b, author pushed since",
            "**Test builds:** failing ([Jenkins](https://jenkins.kodi.tv/job/1/))",
            "**Conflicts:** yes, needs a rebase onto master",
            "**Labels:** missing milestone",
            "**Kodi 22 (Piers):** Yes, for 22.0. Piers has the same bug. Backport: none yet."])
        text = review.summary_text(RESULT, status, "f" * 40, [], "")
        self.assertTrue(text.startswith("### Ready to merge once the builds pass, it's rebased "
                                        "and the labels are right\n"
                                        "Fixes the crash.\n\n**Next:** A team member merges it."
                                        "\n\n---\n\n"))
        self.assertIn("**Where it stands**\n- **Reviews:**", text)
        self.assertTrue(text.endswith("\n\n> <sub>Reviewed up to ffffffffffff</sub>"))

    def test_verdict_line_counts(self):
        """The verdict line counts problems by severity, naming a lone one's severity alone."""
        result = dict(RESULT, verdict="Needs more work")
        self.assertEqual(review.verdict_line(dict(result, findings=[{"severity": "Moderate"}]), {}),
                         "Needs more work · 1 problem (Moderate)")
        findings = [{"severity": "Minor"}, {"severity": "Serious"}, {"severity": "Minor"}]
        self.assertEqual(review.verdict_line(dict(result, findings=findings), {}),
                         "Needs more work · 3 problems (1 Serious, 2 Minor)")

    def test_quiet_lines_skipped(self):
        """Reviews, conflicts and labels with nothing to say have their lines skipped."""
        status = {"base": "master", "conflicts": False, "label_problems": [], "reviews": [],
                  "builds": {"count": 1, "failing": [], "pending": []}, "backport": None}
        self.assertEqual(block(status), [
            "**Test builds:** passing",
            "**Kodi 22 (Piers):** Yes, for 22.0. Piers has the same bug."])

    def test_compatibility_line(self):
        """Raised version markers and the review's breaks open the list, one inline, more nested."""
        result = dict(RESULT, breaks=["Skins: ListItem.Foo removed"])
        self.assertEqual(review.status_lines({"compat": ["JSON-RPC clients: x"]}, result)[0],
                         "**Compatibility:**\n  - JSON-RPC clients: x\n"
                         "  - Skins: ListItem.Foo removed")
        self.assertEqual(review.status_lines({}, result)[0],
                         "**Compatibility:** Skins: ListItem.Foo removed")
        self.assertNotIn("Compatibility", "".join(review.status_lines({}, RESULT)))

    def test_raised_markers(self):
        """Raised skin, Python, binary and JSON-RPC versions are named, a break over its bump."""
        gui = ('@@ -1,3 +1,3 @@\n-<addon id="xbmc.gui" version="5.19.0" provider-name="Team">\n'
               '-  <backwards-compatibility abi="5.17.0"/>\n'
               '+<addon id="xbmc.gui" version="5.20.0" provider-name="Team">\n'
               '+  <backwards-compatibility abi="5.20.0"/>\n')
        pvr = ('-#define ADDON_INSTANCE_VERSION_PVR_MIN   "9.2.0"\n'
               '+#define ADDON_INSTANCE_VERSION_PVR_MIN   "9.3.0"\n'
               '-#define ADDON_INSTANCE_VERSION_GAME_MIN  "8.2.0"\n'
               '+#define ADDON_INSTANCE_VERSION_GAME_MIN  "8.1.0"\n'
               '-#define ADDON_INSTANCE_VERSION_PVR       "9.2.0"\n'
               '+#define ADDON_INSTANCE_VERSION_PVR       "9.3.0"\n')
        python = ('-<addon id="xbmc.python" version="3.1.3" provider-name="Team">\n'
                  '-  <backwards-compatibility abi="3.0.0"/>\n'
                  '+<addon id="xbmc.python" version="3.1.4" provider-name="Team">\n'
                  '+  <backwards-compatibility abi="3.1.0"/>\n')
        files = [{"filename": "addons/xbmc.gui/addon.xml", "patch": gui},
                 {"filename": "xbmc/addons/kodi-dev-kit/include/kodi/versions.h", "patch": pvr},
                 {"filename": "addons/xbmc.python/addon.xml", "patch": python},
                 {"filename": "xbmc/interfaces/json-rpc/schema/version.txt",
                  "patch": "-JSONRPC_VERSION 14.2.0\n+JSONRPC_VERSION 14.3.0\n"}]
        with mock.patch.object(review, "changed_files", return_value=files):
            self.assertEqual(review.compat_status({}), [
                "Skins: Skins that import `xbmc.gui` below 5.20.0 stop loading (the limit was "
                "5.17.0)",
                "Binary add-ons: Every `kodi.binary.instance.pvr` add-on needs a rebuild, the "
                "minimum goes from 9.2.0 to 9.3.0",
                "Python add-ons: Add-ons that import `xbmc.python` below 3.1.0 stop loading (the "
                "limit was 3.0.0)",
                "JSON-RPC clients: The version goes from 14.2.0 to 14.3.0."])
        bumps = [dict(files[0], patch=gui.replace('abi="5.20.0"', 'abi="5.17.0"')),
                 dict(files[1], patch='-#define ADDON_INSTANCE_VERSION_PVR       "9.2.1"\n'
                                      '+#define ADDON_INSTANCE_VERSION_PVR       "9.2.2"\n'
                                      '-#define ADDON_GLOBAL_VERSION_GUI         "5.15.2"\n'
                                      '+#define ADDON_GLOBAL_VERSION_GUI         "5.15.1"\n'),
                 dict(files[2], patch=python.replace('abi="3.1.0"', 'abi="3.0.0"'))]
        major = dict(files[3], patch="-JSONRPC_VERSION 14.2.0\n+JSONRPC_VERSION 15.0.0\n")
        with mock.patch.object(review, "changed_files", return_value=[*bumps, major]):
            *safe, broken = review.compat_status({})
        self.assertEqual(safe, [
            "Skins: `xbmc.gui` goes from 5.19.0 to 5.20.0. Existing skins still load.",
            "Binary add-ons: `kodi.binary.instance.pvr` goes from 9.2.1 to 9.2.2.",
            "Python add-ons: `xbmc.python` goes from 3.1.3 to 3.1.4. Existing add-ons still load."])
        self.assertEqual(
            broken, "JSON-RPC clients: The major version goes from 14 to 15 (14.2.0 to 15.0.0)")
        self.assertEqual(review.only_breaks([*safe, broken]), [broken])

    def test_label_suggestions(self):
        """Picked labels, then the review's within the choices once each, then what is missing."""
        def line(labels=(), problems=(), **status):
            status |= {"label_problems": problems, "label_choices": ["Wiki: Needed", breaking]}
            return review.labels_line(status, dict(RESULT, labels=labels))
        fix, video, breaking = "Type: Fix", "Component: Video", "Type: Breaking change"
        gone = [review.NO_MILESTONE, review.NO_VERSION]
        self.assertEqual(line(["Wiki: Needed", "Component: Made up", "Wiki: Needed"], gone[:1]),
                         "**Labels:** suggest `Wiki: Needed`; missing milestone")
        picks = {"type": [fix], "areas": [video]}
        self.assertEqual(line(["Wiki: Needed"], [*gone, review.NO_AREA, "[RFC] in title"],
                              picks=picks),
                         "**Labels:** [RFC] in title; suggest `Type: Fix`, `Component: Video`, "
                         "`Wiki: Needed`; missing milestone and version")
        self.assertEqual(line((), [*gone, review.NO_AREA], picks={"type": [fix], "areas": []}),
                         "**Labels:** suggest `Type: Fix`; "
                         "missing component, milestone and version")
        self.assertEqual(line([breaking], picks=picks), "**Labels:** suggest `Type: Fix`, "
                         "`Component: Video`, `Type: Breaking change`")
        self.assertEqual(line(), "")

    def test_the_labels_line_says_who_sets_them(self):
        """An author who can't set labels reads that a team member does, not about a blocker."""
        rfc, tier = "[RFC] in title", review.NO_TIER_LABEL
        for problems, suggested, expected in (
                ([review.NO_MILESTONE, tier], [], "missing milestone and tier. A team member sets "
                                                  "these."),
                ([], ["Type: Fix"], "suggest `Type: Fix`. A team member sets this."),
                ([rfc, tier], ["Type: Fix"], "[RFC] in title; suggest `Type: Fix`; missing tier. "
                                             "A team member sets these."),
                ([rfc], [], rfc), ([], [], "")):
            self.assertEqual(review.labels_text(problems, suggested, True), expected)
        status = {"label_problems": [tier], "labels_by_team": True}
        self.assertEqual(review.labels_line(status, RESULT),
                         "**Labels:** missing tier. A team member sets this.")
        self.assertEqual(review.labels_line(dict(status, boxed=True), RESULT), "")
        both = dict(status, label_problems=[review.NO_MILESTONE, tier], boxed=True)
        self.assertEqual(review.labels_line(both, RESULT),
                         "**Labels:** missing milestone. A team member sets this.")

    def test_a_missing_tier_is_asked_for_once(self):
        """The box takes the ask off the Labels and Tier lines; without one they keep it."""
        result = dict(RESULT, tier="C", tier_reason="It changes playback.")
        status = {"label_problems": [review.NO_TIER_LABEL], "labels_by_team": True, "tier": OPENED}
        plain = "\n".join(review.status_lines(status, result))
        self.assertIn(review.tiers.PROPOSE, plain)
        self.assertNotIn("Tier missing", plain)
        boxed = "\n".join(review.status_lines(dict(status, boxed=True), result))
        self.assertNotIn(review.tiers.PROPOSE, boxed)
        self.assertNotIn("**Labels:**", boxed)
        self.assertIn(review.tiers.missing_line("C", None, True), boxed)
        labeled = dict(status, boxed=True, label_problems=[], tier=dict(OPENED, label="C"))
        self.assertNotIn("Tier missing", "\n".join(review.status_lines(labeled, result)))

    def test_write_access_comes_from_the_team_file(self):
        """Someone the team job left out of its file lacks access; with no file nobody does."""
        with tempfile.TemporaryDirectory() as folder:
            found = Path(folder, "team.json")
            with mock.patch.dict(os.environ, {"TEAM_FILE": str(found)}):
                self.assertFalse(review.lacks_write("fan"))
                found.write_text('["lead"]')
                self.assertEqual([review.lacks_write(p) for p in ("lead", "fan")], [False, True])

    def test_a_backport_is_suggested_its_label(self):
        """A backport of a found master pull request lacks its label until either one is set."""
        for original, have, expected in (
                (30866, ["Type: Fix"], "**Labels:** suggest `Type: Backport`"),
                (30866, ["Type: Partial backport"], ""), (None, ["Type: Fix"], "")):
            status = {"backport": {"original": original}, "labels": have}
            self.assertEqual(review.labels_line(status, RESULT), expected)

    def test_tier_line(self):
        """The Tier line comes before Labels with what the tier needs; no tier gives no line."""
        result = dict(RESULT, tier="C", tier_reason="It changes playback.")
        approved = [{"login": "a", "state": "APPROVED"}, {"login": "b", "state": "APPROVED"}]
        status = {"tier": OPENED, "label_problems": ["no milestone"], "reviews": approved}
        text = review.summary_text(result, status, "f" * 40, [], "")
        self.assertIn("- **Tier:** C recommended. It changes playback.\n"
                      "  - Has the approval and time it needs.\n"
                      "- **Labels:** missing milestone\n- **Kodi 22 (Piers):**", text)
        for without in (dict(result, tier="none", tier_reason=""), RESULT):
            self.assertEqual(review.tier_line(without, status), ("", []))
        self.assertEqual(review.tier_line(result, {"tier": None}), ("", []))

    def test_a_tier_that_needs_a_design_asks_for_it_first(self):
        """A ready review names the design a set tier D needs as its first wait, first in Next."""
        result = dict(RESULT, tier="C", tier_reason="It changes playback.")
        ask = f"\n\n**Next:** {review.DESIGN_NEXT}A team member merges it.\n\n"
        for label, wait in (("D", "the design is agreed and it's approved"),
                            ("C", "it's approved")):
            text = review.summary_text(result, {"tier": dict(OPENED, label=label)}, "f" * 40, [],
                                       "")
            self.assertTrue(text.startswith(f"### Ready to merge once {wait}\n"), text)
            self.assertIs(ask in text, label == "D")

    def test_a_break_makes_it_the_top_tier(self):
        """A listed or labeled break outranks the picked tier, a safe version bump doesn't."""
        picked = dict(RESULT, tier="B", tier_reason="It is small.")
        self.assertEqual(review.recommended_tier(picked), ("B", "It is small."))
        for found in ({"breaks": ["Skins: x removed"]}, {"labels": [review.BREAKING_LABEL]}):
            self.assertEqual(review.recommended_tier(picked | found),
                             ("D", review.BREAKING_REASON))
        bump = picked | {"breaks": ["JSON-RPC clients: The version goes from 13.5.0 to 13.6.0."]}
        self.assertEqual(review.recommended_tier(bump), ("B", "It is small."))
        design = picked | {"tier": "D", "breaks": ["x"]}
        self.assertEqual(review.recommended_tier(design), ("D", "It is small."))

    def test_tier_status(self):
        """Tiers apply to master changes beyond design documents, with the author's ownership."""
        pr = {"base": {"ref": "master"}, "labels": [{"name": "Tier: C"}], "user": {"login": "Dev"},
              "body": "**Proposed tier:** B", "created_at": OPENED["opened"]}
        design = [{"filename": "docs/design/plan.md"}]
        code = design + [{"filename": "xbmc/pvr/a.cpp"}]
        for files, base, expected in (
                (code, "master", dict(OPENED, label="C", proposed="B", owner=True)),
                (code, "Piers", None), (design, "master", None)):
            with mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "policy_files", return_value=("/xbmc/pvr/ @dev", "")):
                self.assertEqual(review.tier_status(dict(pr, base={"ref": base})), expected)

    def test_policy_files(self):
        """Code owners are the current ones, the template that of the time given, asked for once."""
        reply = {"repository": {"owners": {"text": "* @a"}, "ref": {"target": {"history": {
            "nodes": [{"file": {"object": {"text": "## Description"}}}]}}}}}
        self.addCleanup(review.policy_files.cache_clear)
        with mock.patch.object(review, "graphql", return_value=reply) as graphql:
            for _ in range(2):
                self.assertEqual(review.policy_files(OPENED["opened"]),
                                 ("* @a", "## Description"))
        graphql.assert_called_once()
        self.assertEqual(graphql.call_args.kwargs["opened"], OPENED["opened"])

    def test_what_a_description_lacks(self):
        """CodeRabbit's notes fill no section; drafts, bots, Weblate, backports are never asked."""
        notes = ("<!-- This is an auto-generated comment: release notes by coderabbit.ai -->\n"
                 "## Summary by CodeRabbit\nText\n"
                 "<!-- end of auto-generated comment: release notes by coderabbit.ai -->")
        lacks = review.template.gaps("", "## Description")
        for body, change, expected in (
                (notes, {}, lacks), (None, {}, lacks), ("## Description\nText", {}, ""),
                (notes, {"base": {"ref": "Piers"}}, ""), (notes, {"draft": True}, ""),
                (notes, {"user": {"login": "weblate"}}, ""),
                (notes, {"user": {"login": "x[bot]", "type": "Bot"}}, "")):
            pr = {"base": {"ref": "master"}, "user": {"login": "dev"}, "body": body,
                  "created_at": OPENED["opened"], "draft": False} | change
            with mock.patch.object(review, "policy_files", return_value=("", "## Description")):
                self.assertEqual(review.template_status(pr), expected)

    def test_template_box(self):
        """What a description lacks is posted as a box on top, a line again to every edit."""
        text = "Missing from Kodi's template: 1 checklist line."
        plain = f"<!-- kodi-review sha={'f' * 40} -->\n" + review.with_layout(review.summary_text(
            RESULT, {"template": text, "label_problems": ["no milestone"]}, "f" * 40, [], ""))
        self.assertIn(f"missing milestone\n- **Template:** {text}\n- **Kodi 22 (Piers):**", plain)
        title = "### Ready to merge once the labels are right"
        self.assertIn(f"{title}\n", plain)
        box = f"{title}\n\n> [!IMPORTANT]\n> **Description incomplete.** {text}\n\n"
        waiting = review.with_waiting(plain, review.wait_text("draft"))
        for body, top in ((plain, box), (waiting, f"{box.partition('> [!IMP')[2]}<details>")):
            shown = review.posted_layout(body)
            self.assertIn(top, shown)
            self.assertNotIn("**Template:**", shown)
            self.assertEqual(shown.count(text), 1)
            self.assertEqual(review.plain_layout(shown), body)
        self.assertLess(shown.index("[!NOTE]"), shown.index("[!IMPORTANT]"))
        ask = review.tiers.missing_line("C", None, False)
        asked = ask.replace("**Tier missing:**", "**Tier missing.**")
        template = f"- **Template:** {text}\n"
        for lines, lacks in ((f"- {ask}\n{template}", f">\n> **Description incomplete.** {text}\n"),
                             (f"- {ask}\n", "")):
            for body in (plain, waiting):
                body = body.replace(template, lines)
                shown = review.posted_layout(body)
                self.assertIn(f"\n\n> [!IMPORTANT]\n> {asked}\n{lacks}\n", shown)
                self.assertEqual(shown.count("[!IMPORTANT]"), 1)
                self.assertEqual(review.plain_layout(shown), body)
        filled = review.summary_text(RESULT, {"template": ""}, "f" * 40, [], "")
        self.assertNotIn("Template", filled)
        self.assertEqual(review.posted_layout(filled), filled)

    def test_break_box(self):
        """A break is boxed in red under the verdict, then a safe bump in yellow, then the asks."""
        result = dict(RESULT, breaks=["Skins: ListItem.Foo removed"])
        text = "Missing from Kodi's template: 1 checklist line."
        safe = "Skins: `xbmc.gui` goes from 5.19.0 to 5.20.0. Existing skins still load."
        for compat, owners, told, tier in (
                ([], {"skin": ["jjd-uk"]}, False, True), ([safe], {}, False, True),
                (["JSON-RPC clients: x", safe], {"skin": ["jjd-uk"]}, True, True),
                ([], {}, True, False), ([safe], None, None, False)):
            contacts = None if owners is None else {"owners": owners, "told": told}
            status = {"compat": compat, "break_contacts": contacts,
                      "template": text if tier else "", "boxed": True,
                      "label_problems": [review.NO_TIER_LABEL] if tier else []}
            plain = f"<!-- kodi-review sha={'f' * 40} -->\n" + review.with_layout(
                review.summary_text(result, status, "f" * 40, [], ""))
            for body in (plain, review.with_waiting(plain, review.wait_text("draft"))):
                shown = review.posted_layout(body)
                bump = "[!WARNING]\n> **API change for skins:** `xbmc.gui` goes from 5.19.0 "
                order = ["[!CAUTION]\n> **Breaking change", "ListItem.Foo removed\n",
                         *([bump] if safe in compat else []),
                         *(["**Tier missing.**", "**Description incomplete.**"] if tier else []),
                         "**Where it stands**"]
                self.assertEqual(sorted(order, key=shown.index), order)
                self.assertEqual(shown.count("API change"), int(safe in compat))
                self.assertNotIn("Compatibility", shown)
                self.assertIs("The description doesn't call" in shown, told is False)
                self.assertIs(">\n> **Please contact:** jjd-uk (skins)\n" in shown, bool(owners))
                self.assertNotIn("- **Breaking change:**", shown)
                again = review.plain_layout(shown)
                self.assertEqual(review.posted_layout(again), shown)
                self.assertEqual(sorted(again.splitlines()), sorted(body.splitlines()))
        self.assertNotIn("Breaking change", "".join(review.status_lines(status, RESULT)))

    def test_bump_box_beside_failing_builds(self):
        """Raised versions and failing builds get a yellow box each, and both read back."""
        bumps = ["Skins: `xbmc.gui` goes from 5.19.0 to 5.20.0. Existing skins still load.",
                 "JSON-RPC clients: The version goes from 14.2.1 to 14.2.2."]
        for compat in (bumps, bumps[1:]):
            plain = f"<!-- kodi-review sha={'f' * 40} -->\n" + review.with_layout(
                review.summary_text(RESULT, {"compat": compat}, "f" * 40, [], ""))
            body = review.with_status_line(plain, review.BUILDS_LINE, review.AFTER_BUILDS,
                                           "**Test builds:** failing\n  - [TVOS](https://x/1/)")
            for text in (body, review.with_waiting(body, review.wait_text("draft"))):
                shown = review.posted_layout(text)
                order = ["[!WARNING]\n> **API change", "14.2.1 to 14.2.2.\n",
                         "[!WARNING]\n> **Test builds failing**"]
                self.assertEqual(sorted(order, key=shown.index), order)
                self.assertNotIn("[!CAUTION]", shown)
                self.assertEqual(review.plain_layout(shown), text)
                self.assertEqual(review.posted_layout(review.plain_layout(shown)), shown)

    def test_bumps_follow_the_files(self):
        """A refresh redoes the raised versions, one of older wording too, and keeps the breaks."""
        raised = "JSON-RPC clients: The version goes from 14.2.1 to 14.2.2."
        gone = "`xbmc.gui` goes from 5.19.0 to 5.20.0, existing skins still load"
        broken = "Skins: ListItem.Foo removed"
        plain = f"<!-- kodi-review sha={'f' * 40} -->\n" + review.with_layout(
            review.summary_text(RESULT, {}, "f" * 40, [], ""))

        def listing(*items):
            return review.with_status_line(plain, review.COMPAT_LINE, review.AFTER_COMPAT,
                                           review.compat_line(items))
        for before, marks, after in (([], [raised], [raised]), ([gone], [raised], [raised]),
                                     ([broken, gone], [], [broken]),
                                     ([broken], [raised], [broken, raised]), ([gone], [], [])):
            with mock.patch.object(review, "compat_status", return_value=marks):
                self.assertEqual(review.refreshed_bumps(listing(*before), {}), listing(*after))

    def test_who_hears_of_a_break(self):
        """The areas' owners, whether or not the description names it; none on backport or draft."""
        for change, told in (({}, False), ({"body": "A breaking change for skins."}, True),
                             ({"base": {"ref": "Piers"}}, None), ({"draft": True}, None)):
            pr = {"base": {"ref": "master"}, "user": {"login": "dev"}, "body": "Text",
                  "created_at": OPENED["opened"], "draft": False} | change
            with mock.patch.object(review, "policy_files",
                                   return_value=("/addons/skin.estuary/ @jjd-uk", "")):
                found = review.break_contacts(pr)
            owners = dict.fromkeys(review.tiers.AREA_FILES, []) | {"skin": ["jjd-uk"]}
            self.assertEqual(found, None if told is None else {"owners": owners, "told": told})

    def test_links_to_checks_are_posted_in_full(self):
        """A check's link has the pull request's address once posted, and is short for edits."""
        plain = (f"<!-- kodi-review sha={'f' * 40} -->\n### Ready to merge\n[This](#issuecomment)."
                 "\n\n**Where it stands**\n- **Add-on check:** [1 new hint](#issuecomment-5)\n")
        waiting = review.with_waiting(plain, review.wait_text("draft"))
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            for body in (plain, waiting):
                shown = review.posted_layout(body)
                self.assertIn("[1 new hint](https://github.com/xbmc/repo-scripts/pull/7"
                              "#issuecomment-5)", shown)
                self.assertIn("[This](#issuecomment)", shown)
                self.assertEqual(review.plain_layout(shown), body)
                self.assertEqual(review.posted_layout(review.plain_layout(shown)), shown)

    def test_a_missing_tier_label(self):
        """A change to master needs exactly one tier label; other branches need none."""
        files = [{"filename": "xbmc/a.cpp", "status": "modified"}]
        for base, tier, expected in (("master", [], [review.NO_TIER_LABEL]), ("Piers", [], []),
                                     ("master", ["Tier: B"], []),
                                     ("master", ["Tier: B", "Tier: C"], [review.TIER_LABELS])):
            pr = {"title": "Fix", "base": {"ref": base}, "milestone": {"title": "Q* 23.0"},
                  "labels": [{"name": n} for n in ["v23 Q*", "Component: Video", *tier]]}
            with mock.patch.object(review, "changed_files", return_value=files):
                self.assertEqual(review.rule_problems(pr), expected)
        self.assertEqual(review.labels_text([review.NO_MILESTONE, review.NO_TIER_LABEL], []),
                         "missing milestone and tier")

    def test_label_choices(self):
        """Only suggestable labels the pull request lacks are offered."""
        names = ["Component: Video", "Component: PVR", "Wiki: Needed", "v23 Q", "Type: Fix"]
        with mock.patch.object(review, "paged", return_value=[{"name": n} for n in names]):
            self.assertEqual(review.label_choices({"labels": [{"name": "Wiki: Needed"}]}), [])
            self.assertEqual(review.label_choices({"labels": []}), ["Wiki: Needed"])

    def test_unanswered_change_request(self):
        """A change request with no push or comment after it says so."""
        status = {"reviews": [{"login": "b", "state": "CHANGES_REQUESTED", "team": True,
                               "author_pushed_since": False, "author_commented_since": False}]}
        self.assertEqual(block(status)[0],
                         "**Reviews:** changes requested by b, no answer yet")

    def test_backport_original(self):
        """A Piers backport names its original, its state and any files that differ."""
        merged = {"original": 29502, "state": "merged", "differs": []}
        self.assertEqual(review.backport_text(merged), " Original PR 29502 merged, same changes.")
        open_ = {"original": 29589, "state": "draft", "differs": ["a.cpp", "b.h"]}
        self.assertEqual(review.backport_text(open_),
                         " Original PR 29589 not merged yet, changes differ in a.cpp, b.h.")
        self.assertEqual(review.backport_text({"original": None}),
                         " Original master PR not found.")

    def test_backport_many_files(self):
        """More than three differing files go in a fold behind their count, on the same line."""
        many = {"original": 31370, "state": "merged", "differs": ["a.cpp", "b.h", "c.cpp", "d.h"]}
        self.assertEqual(review.backport_text(many),
                         " Original PR 31370 merged, changes differ in 4 files. <details>"
                         "<summary>Show the files</summary><code>a.cpp</code><br><code>b.h</code>"
                         "<br><code>c.cpp</code><br><code>d.h</code></details>")

    def test_open_backport_line(self):
        """An open backport the search found names its PRs alone; otherwise the reason stays."""
        result = {"kodi22": "Backport already open",
                  "kodi22_reason": "A Kodi 22 backport is already open as PR 31021."}
        found = {"backports": [{"number": 31021, "state": "open"},
                               {"number": 31030, "state": "draft"}]}
        self.assertEqual(review.kodi22_line(result, found),
                         "**Kodi 22 (Piers):** Backport already open: PR 31021, PR 31030 (draft).")
        self.assertEqual(review.kodi22_line(result, {"backports": []}),
                         "**Kodi 22 (Piers):** Backport already open. A Kodi 22 backport is "
                         "already open as PR 31021. Backport: none yet.")
        later = {"kodi22": "Later, for 22.x", "kodi22_reason": "It changes the pool."}
        self.assertEqual(review.kodi22_line(later, found),
                         "**Kodi 22 (Piers):** Later, for 22.x. It changes the pool. "
                         "Backport: PR 31021 open, PR 31030 draft.")

    def test_master_line(self):
        """The bot's open findings on carried master PRs make one line, linked to one or the PR."""
        link = "https://redirect.github.com/xbmc/xbmc/pull/31207#discussion_r9"
        backport = {"original": 31066, "state": "merged", "masters": [
            {"number": 31066, "state": "merged", "open": [
                {"severity": "Minor", "link": "x"}, {"severity": "Moderate", "link": "y"}]},
            {"number": 31207, "state": "open", "open": [{"severity": "Minor", "link": link}]}]}
        self.assertEqual(review.master_line(backport),
                         "**Open on master:** 2 findings (1 Moderate, 1 Minor) on [PR 31066]"
                         "(https://redirect.github.com/xbmc/xbmc/pull/31066), which merged with "
                         f"them open; 1 Minor finding on [PR 31207]({link})")
        backport["masters"][1]["state"] = "merged"
        self.assertTrue(review.master_line(backport).endswith(", which merged with it open"))
        settled = {"original": 31066, "state": "merged",
                   "masters": [{"number": 31066, "state": "merged", "open": []}]}
        for quiet in (settled, {"original": None}, None):
            self.assertEqual(review.master_line(quiet), "")

    def test_a_merged_master_holds_a_backport_only_for_a_serious_finding(self):
        """A backport waits on any finding of a master PR, only a Serious one once merged."""
        wait = "the finding on PR 31215 is closed"
        cases = {("open", "Minor"): [wait], ("draft", "Moderate"): [wait],
                 ("closed", "Minor"): [wait], ("merged", "Minor"): [], ("merged", "Moderate"): [],
                 ("merged", "Serious"): [wait]}
        for (state, severity), waits in cases.items():
            with self.subTest(state=state, severity=severity):
                masters = [{"number": 31215, "state": state,
                            "open": [{"severity": severity, "link": "x"}]}]
                self.assertEqual(review.master_waits({"masters": masters}), waits)
        both = [{"severity": "Serious", "link": "x"}, {"severity": "Minor", "link": "y"}]
        self.assertEqual(review.master_waits({"masters": [
            {"number": 31215, "state": "merged", "open": both}]}), [wait])

    def test_masters_mark_lists_every_carried_master(self):
        """The hidden list names each carried master PR, findings or not, and is last."""
        backport = {"original": 31066, "state": "merged", "differs": [], "masters": [
            {"number": 31066, "state": "merged", "open": []},
            {"number": 31207, "state": "open", "open": [{"severity": "Minor", "link": "x"}]}]}
        text = review.summary_text(dict(RESULT, kodi22="Yes, for 22.0"), {"backport": backport},
                                   "f" * 40, [], "")
        self.assertTrue(text.endswith("</sub>\n\n<!-- kodi-review masters=31066,31207 -->"))
        self.assertIn("- **Open on master:** 1 Minor finding on [PR 31207](x)\n", text)
        self.assertEqual(review.masters_mark({"original": None}), "")

    def test_own_mark_counts_the_commits_a_review_read(self):
        """The own commits mark sits ahead of the masters mark, and its PR's wait follows it."""
        carried = {"commits": ["a", "b"], "carried": {"pr": 31402, "commits": 3}}
        mark = review.own_mark(carried)
        self.assertEqual(mark, "<!-- kodi-review carried=31402 own=2 -->")
        self.assertEqual(review.own_mark({"commits": ["a"]}) + review.own_mark({}), "")
        backport = {"original": 1, "state": "open", "differs": [],
                    "masters": [{"number": 1, "state": "open", "open": []}]}
        text = review.summary_text(RESULT, {"own": mark, "backport": backport}, "f" * 40, [], "")
        masters = "\n\n<!-- kodi-review masters=1 -->"
        text = review.unlinked(text)
        link = " and [PR {0}](https://redirect.github.com/xbmc/xbmc/pull/{0}) is merged\n"
        self.assertTrue(text.endswith(f"</sub>\n\n{mark}{masters}"))
        self.assertIn(link.format(31402), text)
        self.assertEqual(review.with_own_mark(text, ""),
                         text.replace(f"\n\n{mark}", "").replace(link.format(31402), "\n"))
        self.assertEqual(review.with_own_mark(review.with_own_mark(text, ""), mark), text)
        moved = review.with_own_mark(text, mark.replace("31402", "31403"))
        self.assertIn(link.format(31403), moved)
        self.assertNotIn("31402", moved)

    def test_the_summary_says_which_commits_were_left_out(self):
        """The sentence closes the summary's text and goes with the mark once none are left out."""
        one = "The first commit holds earlier work, up to {}, and isn't reviewed here."
        three = "The first 3 commits hold earlier work, up to {}, and aren't reviewed here."
        for count, summary, said in (
                (1, "Fine.", f" {one}"), (3, "Fine.", f" {three}"),
                (3, "Two problems:\n- One.\n- Two.", f"\n\n{three}"),
                (3, "1. One,\n   in two lines.", f"\n\n{three}"),
                (3, "- One.\n\nThe rest is fine.", f" {three}")):
            facts = {"commits": ["a"], "carried": {"pr": 31407, "commits": count}}
            status = {"own": review.own_mark(facts), "left_out": review.left_out_note(facts)}
            result = dict(RESULT, summary=summary)
            text = review.unlinked(review.summary_text(result, status, "f" * 40, [], ""))
            link = "[PR 31407](https://redirect.github.com/xbmc/xbmc/pull/31407)"
            self.assertIn(f"\n{summary}{said.format(link)}\n\n**Next:**", text)
            self.assertEqual(review.with_own_mark(text, status["own"]), text)
            self.assertEqual(review.with_own_mark(text, ""),
                             review.summary_text(result, {}, "f" * 40, [], ""))
        self.assertEqual(review.left_out_note({"commits": ["a"]}), "")

    def test_moved_own_mark_follows_the_commit_count(self):
        """A moved summary's own count drops with the pull request's commits and never grows."""
        body = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready\n\n"
                "<!-- kodi-review carried=7 own=3 -->")
        for was, now, own in ((5, 5, 3), (5, 6, 3), (5, 3, 1), (5, 1, 0)):
            totals = {"a" * 40: {"total_commits": was}, "b" * 40: {"total_commits": now}}
            with mock.patch.object(review, "compared", side_effect=totals.get):
                moved = review.moved_summary(body, "b" * 40)
            self.assertEqual(moved, body.replace("a" * 40, "b" * 40).replace("own=3", f"own={own}"))
        with mock.patch.object(review, "compared") as compared:
            self.assertEqual(review.moved_summary(body, "a" * 40), body)
            self.assertNotIn("own=", review.moved_summary(body, "b" * 40, ""))
        compared.assert_not_called()

    def test_left_commits_go_unread_once_their_pull_request_stops(self):
        """Commits left to another PR go unread when it closes unmerged, drafts or can't be read."""
        note = {"body": f"<!-- kodi-review sha={'a' * 40} -->\nThe review did not finish."}
        marked = {"body": f"<!-- kodi-review sha={'a' * 40} -->\n### Ready\n\n"
                          "<!-- kodi-review carried=7 own=3 -->"}
        for pr, unread in (({"state": "open", "merged": False, "draft": False}, False),
                           ({"state": "open", "merged": False, "draft": True}, True),
                           ({"state": "closed", "merged": False, "draft": False}, True),
                           ({"state": "closed", "merged": True, "draft": False}, False),
                           (OSError(), True)):
            with mock.patch.object(review, "request", side_effect=[pr]) as request:
                self.assertIs(review.left_unread([marked, note]), unread)
            self.assertEqual(request.call_args.args[1], f"/repos/{review.REPO}/pulls/7")
        with mock.patch.object(review, "request") as request:
            self.assertFalse(review.left_unread([note]))
        request.assert_not_called()
        for comments, printed in (([marked, note], ("a" * 40, "3")), ([note], ("a" * 40, "")),
                                  ([], ("", ""))):
            with mock.patch.object(review, "summary_comments", return_value=comments), \
                    mock.patch("builtins.print") as out:
                review.cmd_prev()
            self.assertEqual(out.call_args.args, printed)

    def test_nothing_new_needs_an_empty_diff_and_settled_messages(self):
        """An empty new.diff is nothing new, unless messages changed with a message finding open."""
        flagged = [{"id": "T1", "status": "open", "message": True}]
        for new, prior, changed, kept in (("", [], True, True), ("", flagged, False, True),
                                          ("", flagged, True, False), ("diff", [], False, False),
                                          (None, [], False, False)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "messages_changed", return_value=changed), \
                    mock.patch("builtins.print") as out:
                if new is not None:
                    Path(tmp, "new.diff").write_text(new)
                Path(tmp, "prior.json").write_text(json.dumps(prior))
                review.cmd_nothing_new()
            self.assertEqual(out.called, kept)

    def test_missing_status(self):
        """Without status facts only the model's Kodi 22 line and the unavailable note remain."""
        self.assertEqual(block({"unavailable": ["pull request"]}), [
            "**Kodi 22 (Piers):** Yes, for 22.0. Piers has the same bug.",
            "**Unavailable:** pull request"])


class FormatTests(unittest.TestCase):
    """The clang-format check and its place in the summary."""

    def facts(self, *patches, checked=1):
        """Return format.json facts with one patched commit per patch, applied as a whole."""
        commits = [{"sha": str(n) * 40, "subject": f"Commit {n}", "patch": patch}
                   for n, patch in enumerate(patches, 1)]
        rows = [review.bot_row("Formatting", "format.head", "error", "x")] if patches else []
        return {"version": "23.1.3", "checked": checked, "base": "b" * 40, "commits": commits,
                "apply": "\n".join(patches), "rows": rows}

    def test_apply_block(self):
        """A lone commit is amended, one of several gets a fixup, more get advice above folds."""
        single = review.apply_details(self.facts(PATCH))
        self.assertTrue(single.startswith("<details><summary>Apply it</summary>\n\nFrom the "
                                          "repository root:\n\n```bash\ngit apply --index <<'EOF'\n"
                                          "diff --git"))
        self.assertTrue(single.endswith("EOF\ngit commit --amend --no-edit\n"
                                        "git push --force-with-lease\n```\n\n</details>"))
        one = review.apply_details(self.facts(PATCH, checked=3))
        self.assertTrue(one.endswith(f"EOF\ngit commit --fixup={'1' * 40}\n"
                                     f"git rebase -i --autosquash {'1' * 40}~1\n"
                                     "git push --force-with-lease\n```\n\n</details>"))
        several = self.facts(PATCH, PATCH, checked=2)
        self.assertTrue(review.apply_details(several).endswith("EOF\n```\n\n</details>"))
        self.assertTrue(review.format_folds(several).startswith(f"{review.FOLD_IN}\n\n<details>"))
        self.assertNotIn(review.FOLD_IN, review.format_folds(self.facts(PATCH, checked=3)))
        self.assertNotIn("isn't shown", review.format_folds(several))
        huge = self.facts(PATCH * (review.FORMAT_CHAR_LIMIT // len(PATCH) + 1))
        self.assertEqual(review.apply_details(huge), "")
        self.assertTrue(review.format_folds(huge).startswith(
            "The full patch isn't shown here. Run `git clang-format bbbbbbbbbbbb` with "
            "clang-format 23.1.3 to make the same changes.\n\n<details>"))
        self.assertEqual(review.apply_details(self.facts("```\n")), "")
        self.assertEqual(review.apply_details({"commits": []}), "")

    def test_line(self):
        """The line says not checked or the counts, linked to a posted comment; a pass gets none."""
        self.assertIsNone(review.commits_line({}))
        self.assertEqual(review.commits_line({"error": "x"}), "**Commits check:** not checked")
        self.assertIsNone(review.commits_line(self.facts()))
        facts = self.facts(PATCH)
        facts["rows"] += [review.bot_row("Commits", "pr.commit-subject", "warning", "y")] * 2
        self.assertEqual(review.commits_line(facts),
                         "**Commits check:** 1 error and 2 warnings")
        self.assertEqual(review.commits_line(dict(facts, posted="#issuecomment-9")),
                         "**Commits check:** [1 error and 2 warnings](#issuecomment-9)")

    def test_spots(self):
        """Places and files are counted over every patched commit."""
        other = PATCH.replace("a.cpp", "b.cpp")
        self.assertEqual(review.format_spots(self.facts(PATCH, PATCH + other, checked=2)), (3, 2))

    def test_summary(self):
        """The line follows the test builds; findings and patch fold under it and open Next."""
        status = {"builds": {"count": 1, "failing": [], "pending": []},
                  "format": self.facts(PATCH)}
        self.assertEqual(block(status)[:2], ["**Test builds:** passing",
                                             "**Commits check:** 1 error"])
        text = review.summary_text(RESULT, status, "f" * 40, [], "")
        self.assertIn("\n\n**Next:** The formatting patch has to be applied. "
                      "A team member merges it.\n\n---\n\n", text)
        self.assertIn("1 error\n  <details><summary>Commits check findings</summary>\n\n"
                      "  - x\n\n  </details>\n\n"
                      "  <details><summary>clang-format changes</summary>\n\n"
                      "  ```diff\n  diff --git", text)
        self.assertIn("  </details>\n\n  <details><summary>Apply it</summary>", text)
        self.assertIn("  ```\n\n  </details>\n- **Kodi 22 (Piers):**", text)
        self.assertTrue(text.endswith("\n\n> <sub>Reviewed up to ffffffffffff</sub>"))

    def test_next_asks(self):
        """Next opens with each error's ask, found in both wordings; warnings alone close it."""
        merge = review.bot_row("Commits", "pr.merge-commit", "error", "m")
        fixup = review.bot_row("Commits", "pr.fixup-commit", "error", "f")
        copied = dict(review.bot_row("Commits", "pr.copied-commit", "error", "c"), count=9)
        cases = ((self.facts(PATCH), "The formatting patch has to be applied. "),
                 ({"rows": [merge, merge]},
                  "The merge commits have to be dropped with a rebase. "),
                 ({"rows": [dict(copied, count=1)]},
                  "The copied commit has to be dropped with a rebase. "),
                 ({"rows": [copied]}, "The copied commits have to be dropped with a rebase. "),
                 ({"rows": [copied, merge]},
                  "The merge and copied commits have to be dropped with a rebase. "),
                 ({"rows": [fixup]}, "The fixup commit has to be squashed. "),
                 ({"rows": [dict(fixup, count=3)]}, "The fixup commits have to be squashed. "),
                 (dict(self.facts(PATCH), rows=self.facts(PATCH)["rows"] + [merge]),
                  "The formatting patch has to be applied and the merge commit dropped with a "
                  "rebase. "),
                 (dict(self.facts(PATCH), rows=self.facts(PATCH)["rows"] + [merge, fixup, fixup]),
                  "The formatting patch has to be applied, the merge commit dropped with a rebase "
                  "and the fixup commits squashed. "),
                 ({"rows": [review.bot_row("Commits", "pr.commit-subject", "warning", "s")]},
                  ""))
        formatted = review.bot_row("Commits", "format.commit", "warning", "c")
        notes = (({"rows": [merge]}, ""),
                 ({"rows": [dict(formatted, count=2)]}, " The commits check's warnings, 2 commits "
                  "not clang-formatted on their own, are worth a look before merging."),
                 ({"rows": [formatted, cases[-1][0]["rows"][0]]}, " The commits check's warnings, "
                  "a commit not clang-formatted on its own and a subject with no component prefix, "
                  "are worth a look before merging."))
        for facts, note in notes:
            self.assertEqual(review.commits_warning_note(facts), note)
        for facts, opening in cases:
            self.assertEqual(review.commits_next(facts), opening)
        posted = ("The author applies the formatting patch. ",
                  "The author applies the formatting patch, rebases to drop the merge and copied "
                  "commits and squashes the fixup commit. ")
        for opening in [opening for _, opening in cases] + list(posted):
            line = f"- **Next:** {opening}"
            match = review.NEXT_LINE.match(f"{line}Rest")
            self.assertEqual(match and match.end(), len(line))

    def test_labels_and_cut(self):
        """Several commits are labeled, and lines past the size limit are counted, not shown."""
        with mock.patch.object(review, "FORMAT_CHAR_LIMIT", len(PATCH) + 10):
            text = review.format_details(self.facts(PATCH, PATCH, checked=2))
        self.assertIn(f"[`Commit 1`](https://redirect.github.com/{review.UPSTREAM}/pull//commits/"
                      f"{'1' * 40})\n\n```diff\n", text)
        self.assertNotIn("Commit 2", text)
        self.assertIn(f"\n\n{len(PATCH.splitlines())} more lines not shown.\n\n</details>", text)

    def test_unsplit_patch(self):
        """A head patch no commit is matched to is shown whole, without a commit label."""
        text = review.format_details(dict(self.facts(PATCH, checked=2), commits=[]))
        self.assertTrue(text.startswith("<details><summary>clang-format changes</summary>\n\n"
                                        "```diff\ndiff --git a/a.cpp"))

    def test_head_split(self):
        """A hunk the head lacks is cut and warned of; a head hunk no commit has stops the split."""
        other = PATCH.replace("a.cpp", "b.cpp")
        moved = PATCH.replace("@@ -1 +1,4 @@", "@@ -9 +9,4 @@")
        first = {"sha": "1" * 40, "subject": "One", "patch": PATCH + other}
        second = {"sha": "2" * 40, "subject": "Two", "patch": other}
        self.assertEqual(review.head_split([first], PATCH + other), ([first], []))
        self.assertEqual(review.head_split([first], moved), ([dict(first, patch=PATCH)], [first]))
        self.assertEqual(review.head_split([first, second], other),
                         ([dict(first, patch=other), second], [first]))
        self.assertIsNone(review.head_split([second], PATCH))
        self.assertIsNone(review.head_split([first], PATCH.replace("{\n+  return", "{\n+ return")))
        both = PATCH.replace("@@ -1 +1,4 @@\n", "@@ -1,2 +1,5 @@\n-int  h;\n+int h;\n")
        self.assertEqual(review.head_split([first], both), ([dict(first, patch=PATCH)], [first]))

    def test_fence_in_patch_not_shown(self):
        """A patch holding a code fence is counted as lines not shown."""
        text = review.format_details(self.facts(PATCH.replace("return x;", "``` x;")))
        self.assertIn(f"{len(PATCH.splitlines())} more lines not shown.", text)
        self.assertNotIn("```diff", text)

    def test_posted_check_stays_in_its_comment(self):
        """A summary points to the comment of the head that reports the same problems."""
        facts = self.facts(PATCH)
        comment = {"id": 3, "user": {"type": "Bot"}, "body": review.format_marker("a" * 40, facts)}
        with mock.patch.object(review, "format_comments", return_value=[comment]):
            self.assertEqual(review.posted_format(facts, "a" * 40)["posted"], "#issuecomment-3")
            self.assertNotIn("posted", review.posted_format(facts, "b" * 40))
        merge = dict(facts, rows=facts["rows"] + [
            review.bot_row("Commits", "pr.merge-commit", "error", "m")])
        others = [{"user": {"type": "Bot"}, "body": review.format_marker("a" * 40, f)}
                  for f in ({"error": "x"}, facts)]
        others.append({"user": {"type": "Bot"},
                       "body": f"<!-- kodi-review format sha={'a' * 40} -->\n**Formatting:** x"})
        with mock.patch.object(review, "format_comments", return_value=others):
            self.assertNotIn("posted", review.posted_format(merge, "a" * 40))
            self.assertEqual(review.checked_pulls(), {review.pull_mark("a" * 40, None)})
        with mock.patch.object(review, "format_comments", return_value=others[::2]):
            self.assertEqual(review.checked_pulls(), set())
        aimed = {"user": {"type": "Bot"},
                 "body": review.format_marker("a" * 40, dict(facts, target="Piers"))}
        with mock.patch.object(review, "format_comments", return_value=[aimed]):
            self.assertEqual(review.checked_pulls(), {review.pull_mark("a" * 40, "Piers")})
        lines = review.status_lines({"format": dict(facts, posted="#issuecomment-3")}, RESULT)
        self.assertEqual(lines[0], "**Commits check:** [1 error](#issuecomment-3)")

    def test_retarget_rechecks_commits(self):
        """A checked head is checked again once its pull request targets another branch."""
        facts = dict(self.facts(PATCH), target="master")
        comment = {"user": {"type": "Bot"}, "body": review.format_marker("a" * 40, facts)}
        pr = {"state": "open", "head": {"sha": "a" * 40}, "base": {"ref": "master"}}
        with mock.patch.object(review, "format_comments", return_value=[comment]), \
                mock.patch.object(review, "request", return_value=pr), \
                mock.patch.dict(os.environ, {"FORK_PR": "8", "FORCE": ""}):
            with self.assertRaises(SystemExit):
                review.check_format_recheck()
            pr["base"]["ref"] = "Piers"
            review.check_format_recheck()

    def test_refreshed_summary_line(self):
        """A check rewrites the summary's line, Next opening and wait, old Formatting form too."""
        old = ("<!-- kodi-review sha=" + "a" * 40 + " -->\n"
               "### Ready to merge once formatted and the builds pass\nText.\n\n---\n\n"
               "**Where it stands**\n- **Test builds:** pending (Jenkins)\n"
               "- **Formatting:** clang-format 23.1.5 would change 1 place in 1 file\n"
               "  <details><summary>clang-format changes</summary>\n\n  x\n\n  </details>\n"
               "- **Size:** small, 41 lines\n"
               "- **Next:** The author applies the formatting patch above. A maintainer merges.\n")
        clean = review.refreshed_commits(old, self.facts())
        self.assertIn("### Ready to merge once the builds pass\n", clean)
        self.assertIn("- **Test builds:** pending (Jenkins)\n"
                      "- **Size:** small, 41 lines\n- **Next:** A maintainer merges.\n", clean)
        merge = review.bot_row("Commits", "pr.merge-commit", "error", "m")
        failing = review.refreshed_commits(clean, {"rows": [merge], "posted": "#issuecomment-4"})
        self.assertIn("### Ready to merge once the commits check passes and the builds pass\n",
                      failing)
        self.assertIn("- **Test builds:** pending (Jenkins)\n"
                      "- **Commits check:** [1 error](#issuecomment-4)\n"
                      "- **Size:**", failing)
        self.assertIn("- **Next:** The merge commit has to be dropped with a rebase. A maintainer "
                      "merges.\n", failing)
        self.assertEqual(review.refreshed_commits(failing, self.facts()), clean)

    def test_refreshed_summary_with_next_above(self):
        """Next above the separator and its warning note are rewritten; a lone line goes last."""
        status = {"builds": {"count": 1, "failing": [], "pending": []}}
        clean = review.summary_text(RESULT, status, "f" * 40, [], "")
        merge = review.bot_row("Commits", "pr.merge-commit", "error", "m")
        failing = review.refreshed_commits(clean, {"rows": [merge]})
        self.assertIn("\n\n**Next:** The merge commit has to be dropped with a rebase. A team "
                      "member merges it.\n\n---\n\n", failing)
        self.assertEqual(review.refreshed_commits(failing, self.facts()), clean)
        subject = review.bot_row("Commits", "pr.commit-subject", "warning", "s")
        warned = review.refreshed_commits(clean, {"rows": [subject], "posted": "#issuecomment-5"})
        self.assertIn("A team member merges it. The commits check's [warning](#issuecomment-5), "
                      "a subject with no component prefix, is worth a look before merging.\n\n",
                      warned)
        self.assertNotIn("worth a look", review.refreshed_commits(warned, {"rows": [merge]}))
        self.assertEqual(review.refreshed_commits(warned, self.facts()), clean)
        posted = dict(status, format={"rows": [subject], "posted": "#issuecomment-5"})
        self.assertIn("merges it. The commits check's [warning](#issuecomment-5), a subject",
                      review.summary_text(RESULT, posted, "f" * 40, [], ""))
        last = review.with_status_line(clean, review.CONFLICTS_LINE, re.compile("(?!)"),
                                       "**Conflicts:** yes")
        self.assertIn("Piers has the same bug.\n- **Conflicts:** yes\n\n##\n\n> <sub>", last)

    def test_push_check_skips_a_checked_head(self):
        """A push's commits check skips a closed or draft PR, or a checked pull unless forced."""
        comment = {"user": {"type": "Bot"},
                   "body": review.format_marker("a" * 40, {"rows": [], "target": "master"})}
        for state, head, draft, force, skips, target in (
                ("open", "a", False, "", True, "master"),
                ("open", "a", False, "1", False, "master"),
                ("closed", "b", False, "1", True, "master"),
                ("open", "b", True, "1", True, "master"),
                ("open", "b", False, "", False, "master"),
                ("open", "a", False, "", False, "Piers")):
            pr = {"state": state, "head": {"sha": head * 40}, "draft": draft,
                  "base": {"ref": target}}
            with mock.patch.object(review, "request", return_value=pr), \
                    mock.patch.object(review, "format_comments", return_value=[comment]), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7", "MODE": "format",
                                                 "FORCE": force}), \
                    mock.patch("builtins.print"):
                if skips:
                    with self.assertRaises(SystemExit):
                        review.check_push()
                else:
                    review.check_push()

    def test_format_commit(self):
        """Exit 0 is clean, exit 1 with a diff is a patch, and anything else raises."""
        def ran(code, out="", err=""):
            return subprocess.CompletedProcess([], code, out, err)
        tools = {"GIT_CLANG_FORMAT": "gcf", "CLANG_FORMAT": "cf"}
        with mock.patch.dict(os.environ, tools), mock.patch.object(review.subprocess, "run") as run:
            run.return_value = ran(0, "no modified files to format\n")
            self.assertEqual(review.format_commit("p", "c"), "")
            run.return_value = ran(1, PATCH)
            with mock.patch.object(review, "sound_patch", return_value="cut") as sound:
                self.assertEqual(review.format_commit("p", "c"), "cut")
            sound.assert_called_once_with(PATCH, "p", "c")
            run.return_value = ran(2, err="fatal: bad revision")
            with self.assertRaisesRegex(RuntimeError, "bad revision"):
                review.format_commit("p", "c")
        self.assertEqual(run.call_args.args[0][:3], ["gcf", "--binary", "cf"])

    def test_changes_the_whole_file_rules_out(self):
        """A change the whole file skips goes, as does another one to unedited lines."""
        before = ["#if A", "  int a;", "#else", "  int  b;", "#endif", "struct S {", "  int c;",
                  "};", "", "int  d;", "", "", "", "", "", "  int  e;", "int f;"]
        limited = {4: "int  b;", 6: "  struct S", 10: "int d;", 16: "int e;"}
        whole = {2: "int a;", 6: "struct S", 10: "int d;", 16: "int e;"}

        def diff(text, context):
            after = [text.get(n, line) for n, line in enumerate(before, 1)]
            return "diff --git a/a.h b/a.h\n" + "\n".join(difflib.unified_diff(
                before, after, "a/a.h", "b/a.h", n=context, lineterm="")) + "\n"

        def git(*args, stdin=None):
            if args[:2] == ("diff", "-U0"):
                return diff({4: "x", 16: "x"} if args[2:4] == ("p", "c") else whole, 0)
            return stdin or "\n".join(before)
        with mock.patch.dict(os.environ, {"CLANG_FORMAT": "cf"}), \
                mock.patch.object(review, "git", side_effect=git), \
                mock.patch.object(review.subprocess, "run"):
            self.assertEqual(review.sound_patch(diff(limited, 3), "p", "c"),
                             diff({10: "int d;", 16: "int e;"}, 3))
            self.assertEqual(review.sound_patch(diff({4: "int  b;"}, 3), "p", "c"), "")
            sound = diff({10: "int d;"}, 3)
            self.assertIs(review.sound_patch(sound, "p", "c"), sound)

    def test_commits_come_from_the_pull_request_repository(self):
        """Commits come from the pull request's repository, never origin; a failed fetch reruns."""
        commits = [{"sha": "b" * 40, "parents": [{"sha": "a" * 40}], "commit": {"message": "Fix"}}]
        lost = subprocess.CalledProcessError(128, "git", stderr="connection reset")
        env = {"BASE_SHA": "a" * 40, "HEAD_SHA": "b" * 40, "BASE_REF": "Piers",
               "CLANG_FORMAT": "cf"}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "request", return_value={"commits": commits}), \
                mock.patch.object(review, "git", side_effect=[lost, ""]) as git, \
                mock.patch.object(review.time, "sleep"), \
                mock.patch.object(review, "use_base_configs"), \
                mock.patch.object(review, "format_commit", return_value=""), \
                mock.patch.object(review.subprocess, "run") as run, \
                mock.patch.dict(os.environ, env):
            run.return_value.stdout = "clang-format version 23.1.3"
            review.cmd_format()
            facts = json.loads(Path(tmp, "format.json").read_text())
        self.assertEqual(git.call_args.args[4], f"https://github.com/{review.UPSTREAM}.git")
        self.assertEqual(git.call_count, 2)
        self.assertEqual({k: v for k, v in facts.items() if k != "rows"},
                         {"version": "23.1.3", "checked": 1, "base": env["BASE_SHA"],
                          "target": "Piers", "commits": [], "apply": ""})
        self.assertEqual([r["rule"] for r in facts["rows"]], ["pr.commit-subject"])

    def test_later_commit_fixing_formatting(self):
        """A later fix warns beside a head split, not on a master copy; reverts skip formatting."""
        env = {"BASE_SHA": "a" * 40, "HEAD_SHA": "c" * 40, "CLANG_FORMAT": "cf"}
        other = PATCH.replace("a.cpp", "b.cpp")
        for whole, own, copied, undo, kept, rules in (
                ("", PATCH, False, "", 0, ["format.commit"]),
                ("", PATCH, True, "", 0, []),
                (PATCH, PATCH, False, "", 1, ["format.head"]),
                (PATCH, PATCH + other, False, "", 1, ["format.head", "format.commit"]),
                (other, PATCH, False, "", 0, ["format.head"]),
                (PATCH, PATCH, False, 'Revert "', 0, [])):
            commits = [{"sha": s * 40, "parents": [{"sha": p * 40}],
                        "commit": {"message": undo + m}}
                       for s, p, m in (("b", "a", "[A] Fix"), ("c", "b", "[A] Apply code style"))]

            def patch(parent, sha, whole=whole, own=own):
                return whole if parent == "a" * 40 and sha == "c" * 40 else \
                    own if sha == "b" * 40 else ""
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", return_value={"commits": commits}), \
                    mock.patch.object(review, "git"), \
                    mock.patch.object(review, "use_base_configs"), \
                    mock.patch.object(review, "format_commit", side_effect=patch), \
                    mock.patch.object(review, "copies_original", return_value=copied), \
                    mock.patch.object(review.subprocess, "run") as run, \
                    mock.patch.dict(os.environ, env):
                run.return_value.stdout = "clang-format version 23.1.3"
                review.cmd_format()
                facts = json.loads(Path(tmp, "format.json").read_text())
            self.assertEqual((len(facts["commits"]), facts["apply"]), (kept, "" if undo else whole))
            self.assertEqual([r["rule"] for r in facts["rows"]], rules)

    def test_commit_rules(self):
        """Merge and fixup commits are errors; a subject with no component prefix is a warning."""
        def commit(sha, message, parents=1, login="dev"):
            return {"sha": sha * 40, "parents": [{}] * parents, "commit": {"message": message},
                    "author": {"login": login}}
        commits = [commit("a", "[VideoPlayer] Fix\n\nbody"), commit("b", 'Revert "[GUI] X"'),
                   commit("c", "Fix capture formatting"), commit("d", "Merge branch 'x'", 2),
                   commit("e", "windowing/gbm: move the atomic commit"),
                   commit("f", "fixup! VAAPI: add hardware scaling"),
                   commit("1", "Update translation files", login="weblate"),
                   commit("2", "Bump action", login="dependabot[bot]"),
                   commit("3", "Fix: the thing"), commit("4", "fixup! Fix it"),
                   commit("5", 'Revert "Revert "[GUI] Fix""'), commit("6", 'Reapply "[GUI] Fix"'),
                   commit("7", "CFileItemList::Remove: replace loop"),
                   commit("7" * 2, "squash! [GUI] Fix"),
                   commit("8", "Game API v7.2.0: Allow setting game FPS"),
                   commit("9", "Don't spin a core when paused"), commit("0", ""),
                   commit("5" * 2, "@team `x` <b>](https://e) " + "y" * 200)]
        with mock.patch.dict(os.environ, {"UPSTREAM_PR": "7", "BASE_REF": "Piers"}):
            rows = review.commit_rows(commits, [], [], "", "23.1.3", lambda: False)
        linked = [re.findall(r"/pull/7/commits/(\w+)\)", r["message"])[0][:12] for r in rows]
        self.assertEqual([(r["rule"], r["severity"], sha)
                          for r, sha in zip(rows, linked, strict=True)],
                         [("pr.commit-subject", "warning", "c" * 12),
                          ("pr.merge-commit", "error", "d" * 12),
                          ("pr.fixup-commit", "error", "f" * 12),
                          ("pr.fixup-commit", "error", "4" * 12),
                          ("pr.fixup-commit", "error", "7" * 12),
                          ("pr.commit-subject", "warning", "9" * 12),
                          ("pr.commit-subject", "warning", "0" * 12),
                          ("pr.commit-subject", "warning", "5" * 12)])
        url = f"https://redirect.github.com/{review.UPSTREAM}/pull/7/commits/{'c' * 40}"
        self.assertEqual(rows[0]["message"], f"[`Fix capture formatting`]({url}) has no "
                                             "component prefix, such as [Component] or Component:")
        self.assertTrue(rows[1]["message"].endswith(
            f"is a merge commit; drop it with `git pull --rebase https://github.com/"
            f"{review.UPSTREAM}.git Piers` and a force push"))
        self.assertTrue(rows[2]["message"].endswith("is still to be squashed into the commit it "
                                                    "fixes, for example with `git rebase -i "
                                                    "--autosquash`"))
        self.assertTrue(rows[6]["message"].startswith("[`000000000000`](https://"))
        hostile = rows[7]["message"]
        self.assertTrue(hostile.startswith("[`@team 'x' <b>](https://e) yyy"))
        self.assertIn("y...`](https://", hostile)
        self.assertEqual(hostile.count("`"), 2)
        self.assertEqual(len(hostile.split("`")[1]), review.SUBJECT_SHOWN)
        messages = [r["message"] for r in rows]
        self.assertEqual([review.unlinked(m) for m in messages], messages)

    @staticmethod
    def authored(sha, name, subject, day=1):
        """Build a commit as GitHub's compare lists it, its login the author's name."""
        author = {"name": name, "email": f"{name}@x", "date": f"2026-12-0{day}T00:00:00Z"}
        return {"sha": sha * 40, "parents": [{"sha": "0" * 40}], "author": {"login": name},
                "commit": {"message": f"{subject}\n\nbody", "author": author}}

    def test_copied_commits(self):
        """Commits the target has too count as copies only with someone else's among them."""
        mine, theirs = self.authored("a", "me", "[A] Mine"), self.authored("b", "you", "[B] Theirs")
        merged = [self.authored("c", "me", "[A] Mine"), self.authored("d", "you", "[B] Theirs")]
        other = [self.authored(str(n % 10), "x", f"[X] {n}") for n in range(100)]
        cases = (([mine], [merged], [], 0),
                 ([mine, theirs], [merged], [mine, theirs], 1),
                 ([mine, theirs], [merged[1:]], [theirs], 1),
                 ([mine, theirs], [merged[:1]], [], 1),
                 ([theirs], [other, merged], [theirs], 2),
                 ([theirs], [other] * (review.TARGET_PAGES + 1), [], review.TARGET_PAGES),
                 ([theirs], [[self.authored("d", "you", "[B] Theirs", day=2)]], [], 1),
                 ([theirs], urllib.error.URLError("down"), [], 1))
        for commits, pages, expected, calls in cases:
            effect = pages if isinstance(pages, Exception) else [{"commits": p} for p in pages]
            with mock.patch.object(review, "request", side_effect=effect) as request, \
                    mock.patch("sys.stdout", new_callable=io.StringIO), \
                    mock.patch.dict(os.environ, {"HEAD_SHA": "f" * 40}):
                self.assertEqual(review.copied_commits(commits, "master", "me"), expected)
            self.assertEqual([c.args[1] for c in request.call_args_list],
                             [f"/repos/{review.UPSTREAM}/compare/{'f' * 40}...master"
                              f"?per_page=100&page={page}" for page in range(1, calls + 1)])

    def test_copies_share_one_row(self):
        """Copies get one error with their count and the rebase that drops them."""
        copies = [self.authored("a", "x", "[A] One"), self.authored("b", "y", "[B] Two")]
        with mock.patch.dict(os.environ, {"UPSTREAM_PR": "7"}):
            both, = review.copied_rows(copies, "Piers")
            one, = review.copied_rows(copies[1:], "master")
        url = f"https://redirect.github.com/{review.UPSTREAM}/pull/7/commits/"
        pull = f"`git pull --rebase https://github.com/{review.UPSTREAM}.git"
        self.assertEqual((both["message"], both["severity"], both["count"]),
                         (f"2 commits, such as [`[A] One`]({url}{'a' * 40}), are copies of commits "
                          f"already on Piers; drop them with {pull} Piers` and a force push",
                          "error", 2))
        self.assertEqual((one["message"], one["count"]),
                         (f"[`[B] Two`]({url}{'b' * 40}) is a copy of a commit already on master; "
                          f"drop it with {pull} master` and a force push", 1))
        self.assertEqual(review.unlinked(both["message"]), both["message"])
        self.assertEqual(review.copied_rows([], "master"), [])

    def test_copies_leave_only_own_commits_to_check(self):
        """Other rules skip copies, formatting waits for them; a job that looked won't again."""
        copy, own = self.authored("a", "x", "No prefix"), self.authored("b", "me", "Mine")
        env = {"BASE_SHA": "a" * 40, "HEAD_SHA": "b" * 40, "BASE_REF": "master",
               "PR_AUTHOR": "me", "CLANG_FORMAT": "cf", "UPSTREAM_PR": "7"}
        found = ["pr.copied-commit", "pr.commit-subject"]
        for looked, rules, calls in ((None, found, 2), (["a" * 40], found, 1),
                                     ([], ["pr.commit-subject"] * 2, 1)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", side_effect=[
                        {"commits": [copy, own]}, {"commits": [copy]}]) as ask, \
                    mock.patch.object(review, "git"), \
                    mock.patch.object(review, "use_base_configs"), \
                    mock.patch.object(review, "format_commit", return_value="") as formatted, \
                    mock.patch.object(review.subprocess, "run") as run, \
                    mock.patch.dict(os.environ, dict(env, COPIED_FILE=f"{tmp}/copied.json")):
                run.return_value.stdout = "clang-format version 23.1.3"
                if looked is not None:
                    Path(tmp, "copied.json").write_text(json.dumps(looked))
                review.cmd_format()
                facts = json.loads(Path(tmp, "format.json").read_text())
            self.assertEqual([r["rule"] for r in facts["rows"]], rules)
            self.assertEqual((ask.call_count, formatted.called), (calls, looked == []))

    def test_copies_hold_the_review(self):
        """Copies hold the review: a push gets one note per reviewed commit, an ask an answer."""
        facts = {"target": "master", "commits": ["m"] * 5}
        for source, copied, start in (("push", 2, "No review yet. 2 of the 5 commits here are "
                                       "copies of commits already on master. `git pull"),
                                      ("", 1, "No review yet. 1 of the 5 commits here is a copy of "
                                       "a commit already on master. `git pull")):
            with mock.patch.object(review, "load_facts", return_value=facts), \
                    mock.patch.object(sys, "argv", ["review.py", "copied", str(copied)]), \
                    mock.patch.object(review, "reviewed_sha", return_value=""), \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.object(review, "tell") as told, \
                    mock.patch.dict(os.environ, {"SOURCE": source}):
                review.cmd_copied()
            key, text = (said if source else told).call_args.args
            self.assertTrue(f"<!-- kodi-review refused {key} -->".startswith(review.COPIED_MARKER))
            self.assertTrue(text.startswith(start), text)
            self.assertFalse((told if source else said).called)

    def test_commits_sharing_a_subject_share_a_line(self):
        """Commits breaking one rule under one subject get one line naming each by short sha."""
        def commit(sha, message):
            return {"sha": sha * 40, "parents": [{}], "commit": {"message": message},
                    "author": {"login": "dev"}}

        def rows(shas):
            commits = [commit(shas[0], "fixup! [win10] Run"), commit(shas[1], "[win10] Run"),
                       commit(shas[2], "fixup! [win10] Run"),
                       commit(shas[3], "fixup! [win10] Stop"),
                       commit(shas[4], "fixup! [win10] Run")]
            with mock.patch.dict(os.environ, {"UPSTREAM_PR": "7"}):
                return review.commit_rows(commits, [], [], "", "23.1.3", lambda: False)
        found = rows("abcde")
        url = f"https://redirect.github.com/{review.UPSTREAM}/pull/7/commits/"
        self.assertEqual([(r["message"], r["count"]) for r in found], [
            (f"`fixup! [win10] Run` (3 commits: [{'a' * 12}]({url}{'a' * 40}), "
             f"[{'c' * 12}]({url}{'c' * 40}), [{'e' * 12}]({url}{'e' * 40})) are still to be "
             "squashed into the commit they fix, for example with `git rebase -i --autosquash`",
             3),
            (f"[`fixup! [win10] Stop`]({url}{'d' * 40}) is still to be squashed into the commit "
             "it fixes, for example with `git rebase -i --autosquash`", 1)])
        self.assertEqual(review.findings_mark({"rows": found}),
                         review.findings_mark({"rows": rows("56789")}))
        self.assertTrue(review.format_marker("f" * 40, {"rows": found}).endswith(
            " rules=pr.fixup-commit:error:4 -->"))
        self.assertEqual(review.commits_line({"rows": found}), "**Commits check:** 4 errors")
        self.assertEqual([review.unlinked(r["message"]) for r in found],
                         [r["message"] for r in found])
        self.assertEqual(review.commits_findings(found), (
            "**4 commits are still to be squashed into the 2 they fix**, for example with "
            "`git rebase -i --autosquash`:\n\n"
            f"- `[win10] Run`: [aaaaaaa]({url}{'a' * 40}), [ccccccc]({url}{'c' * 40}), "
            f"[eeeeeee]({url}{'e' * 40})\n- `[win10] Stop`: [ddddddd]({url}{'d' * 40})"))

    def test_fixups_are_listed_by_the_commit_they_fix(self):
        """Squashes and fixups join the commit they fix; a lone other commit links its subject."""
        def listed(*subjects):
            commits = [{"sha": f"{n:x}" * 40, "parents": [{}], "commit": {"message": subject},
                        "author": {"login": "dev"}} for n, subject in enumerate(subjects, 1)]
            with mock.patch.dict(os.environ, {"UPSTREAM_PR": "7"}):
                rows = review.commit_rows(commits, [], [], "", "23.1.3", lambda: False)
            return re.sub(r"\]\(\S+?/(\w)\w+\)", r"](\1)", review.commits_findings(rows))
        self.assertEqual(listed("fixup! [A] X", "squash! [A] X", "fixup! fixup! [A] X"), (
            "**3 commits are still to be squashed into the one they fix**, for example with "
            "`git rebase -i --autosquash`:\n\n- `[A] X`: [1111111](1), [2222222](2), [3333333](3)"))
        self.assertEqual(listed("Fix it", "Tidy", "Fix it"), (
            "**3 commits have no component prefix**, such as `[Component]` or `Component:`:\n\n"
            "- `Fix it`: [1111111](1), [3333333](3)\n- [`Tidy`](2)"))
        many = listed(*[f"fixup! [A] {n // 2}" for n in range(12)])
        self.assertIn("- <details><summary>3 more, with 6 commits</summary>\n\n  - `[A] 3`: ", many)

    def test_base_configs(self):
        """The base branch's clang-format files replace the pull request's, and added ones go."""
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                review.git("init", "-q")
                Path("lib").mkdir()
                Path(".clang-format").write_text("ColumnLimit: 100\n")
                Path("lib/.clang-format").write_text("DisableFormat: true\n")
                commit = ("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                          "commit", "-qm")
                review.git("add", "-A")
                review.git(*commit, "base")
                base = review.git("rev-parse", "HEAD").strip()
                Path(".clang-format").write_text("ColumnLimit: 200\n")
                Path("src").mkdir()
                Path("src/.clang-format").write_text("DisableFormat: true\n")
                review.git("add", "-A")
                review.git(*commit, "loosen")
                review.use_base_configs(base)
                self.assertEqual(Path(".clang-format").read_text(), "ColumnLimit: 100\n")
                self.assertTrue(Path("lib/.clang-format").exists())
                self.assertFalse(Path("src/.clang-format").exists())
            finally:
                os.chdir(cwd)

    def test_moved_parent(self):
        """Files a commit renames already sit at their new paths in the parent; edits differ."""
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                review.git("init", "-q")
                commit = ("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                          "commit", "-qm")
                body = "".join(f"int f{n}( int x ){{return x;}}\n" for n in range(20))
                Path("a.cpp").write_text(body)
                Path("b.cpp").write_text(body.replace("f", "g"))
                review.git("add", "-A")
                review.git(*commit, "base")
                base = review.git("rev-parse", "HEAD").strip()
                self.assertEqual(review.moved_parent(base, base), base)
                Path("lib").mkdir()
                review.git("mv", "a.cpp", "lib/a.cpp")
                review.git("mv", "b.cpp", "c.cpp")
                Path("c.cpp").write_text(body.replace("f", "g") + "int added( ){return 1;}\n")
                review.git("add", "-A")
                review.git(*commit, "move")
                head = review.git("rev-parse", "HEAD").strip()
                diff = review.git("diff", review.moved_parent(base, head), head)
                self.assertEqual(review.changed_lines(diff), ["int added( ){return 1;}"])
            finally:
                os.chdir(cwd)


VIDEO_KB = "\n".join((
    "---", "paths: xbmc/video/** xbmc/VideoDatabase*",
    "content: CVideoDatabase|int a", "summary: The video library.", "---",
    "- trap: Deleted ids come back. | check: ids held across a clean. | at: `xbmc/video/A.cpp:F`",
    ""))
THREADS_KB = "\n".join((
    "---", "paths: xbmc/threads/**", "content: CCriticalSection|std::mutex",
    "summary: Locks and threads.", "---",
    "- invariant: Never wait on the main thread holding a lock. | check: waits under a lock.", ""))
KB_DIFF = ("diff --git a/xbmc/video/Scan.cpp b/xbmc/video/Scan.cpp\n--- a/xbmc/video/Scan.cpp\n"
           "+++ b/xbmc/video/Scan.cpp\n@@ -1 +1 @@\n-int a;\n+std::mutex m;\n")


class KnowledgeTests(unittest.TestCase):
    """Picking the Kodi knowledge a review loads."""

    def files(self, tmp):
        """Write the two sample knowledge files and an index, then read them back."""
        root = Path(tmp)
        (root / "video").mkdir()
        (root / "video" / "library.md").write_text(VIDEO_KB)
        (root / "threads.md").write_text(THREADS_KB)
        (root / "INDEX.md").write_text("Kodi is a media center.\n")
        return review.knowledge_files(root)

    def test_headers(self):
        """Each file's header is read apart from its body; the index stays out of the routing."""
        with tempfile.TemporaryDirectory() as tmp:
            files = {f["name"]: f for f in self.files(tmp)}
        self.assertEqual(sorted(files), ["threads", "video/library"])
        video = files["video/library"]
        self.assertEqual(video["paths"], ["xbmc/video/**", "xbmc/VideoDatabase*"])
        self.assertEqual(video["content"], "CVideoDatabase|int a")
        self.assertTrue(video["body"].startswith("- trap: Deleted ids come back."))

    def test_real_headers_read_as_yaml(self):
        """Every real header stays plain YAML that GitHub and the routing read alike."""
        indicators = tuple("[]{}&*!|>'\"%@`#,?-")
        for path in sorted(review.KNOWLEDGE_DIR.rglob("*.md")):
            header = review.KNOWLEDGE_HEADER.match(path.read_text())
            for line in header[1].splitlines() if header else []:
                value = line.partition(": ")[2]
                with self.subTest(file=path.name, line=line[:40]):
                    self.assertNotIn(": ", value)
                    self.assertNotIn(" #", value)
                    self.assertFalse(value.endswith(":") or value.startswith(indicators))

    def test_matches(self):
        """A changed path and code in the changed lines each select a file; nothing else does."""
        with tempfile.TemporaryDirectory() as tmp:
            files = self.files(tmp)
        self.assertEqual(review.knowledge_matches(files, KB_DIFF), {
            "video/library": {"why": ["path", "code"], "hits": 3},
            "threads": {"why": ["code"], "hits": 1}})
        self.assertEqual(review.knowledge_matches(files, "diff --git a/b b/b\n"), {})
        self.assertEqual(review.knowledge_matches(files, ""), {})

    def test_limit_and_listing(self):
        """Stronger matches load first, and a file past the limit is listed with the rest."""
        with tempfile.TemporaryDirectory() as tmp:
            files = self.files(tmp)
        matches = {"threads": {"why": ["code"], "hits": 9},
                   "video/library": {"why": ["path", "code"], "hits": 2}}
        video = next(f for f in files if f["name"] == "video/library")
        listing = sum(len(f"- {f['name']}.md: {f['summary']}") + 1 for f in files)
        block = len(f"## video/library\n{video['summary']}\n\n{video['body']}")
        room = len("Kodi.") + listing + 200 + block + len("video/library") * 2 + 25
        with mock.patch.object(review, "KNOWLEDGE_LIMIT", room):
            text, loaded = review.knowledge_text(files, matches, "Kodi.")
        self.assertEqual(loaded, ["video/library"])
        self.assertIn("Loaded for this pull request: video/library (path, code).", text)
        self.assertIn("in .kodi-review-run/knowledge/:\n- threads.md: Locks and threads.", text)
        self.assertIn("## video/library\nThe video library.\n\n- trap: Deleted ids", text)

    def test_hits_break_ties(self):
        """Among matches of equal strength, the one more changed lines hit loads first."""
        with tempfile.TemporaryDirectory() as tmp:
            files = self.files(tmp)
        matches = {"video/library": {"why": ["path"], "hits": 2},
                   "threads": {"why": ["code"], "hits": 9}}
        self.assertEqual(review.knowledge_text(files, matches, "Kodi.")[1],
                         ["threads", "video/library"])

    def test_command(self):
        """The command writes the knowledge, copies every file, and names what it loaded."""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as kb:
            self.files(kb)
            run = Path(tmp)
            (run / "status.json").write_text(json.dumps({"labels": []}))
            (run / "full.diff").write_text(KB_DIFF)
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(review, "KNOWLEDGE_DIR", Path(kb)), \
                    mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(run / "page.md")}):
                review.cmd_knowledge()
            page = (run / "page.md").read_text()
            text = (run / "knowledge.md").read_text()
            status = json.loads((run / "status.json").read_text())
            copied = (run / "knowledge" / "threads.md").read_text()
        self.assertTrue(text.startswith("Kodi is a media center.\n\nLoaded for this pull request: "
                                        "video/library (path, code), threads (code)."))
        self.assertEqual(status["knowledge"], ["video/library", "threads"])
        self.assertEqual(page, "**Kodi context:** video/library, threads\n")
        self.assertTrue(copied.startswith("Locks and threads.\n\n- invariant:"))

    def test_version_tags(self):
        """Only lines for a later version drop; earlier ones, untagged ones or no version keep."""
        body = "\n".join(("- trap: all.", "- trap [22]: piers.", "- invariant [23+]: master."))
        self.assertEqual(review.for_version(body, 22), "- trap: all.\n- trap [22]: piers.")
        self.assertEqual(review.for_version(body, 23), body)
        self.assertEqual(review.for_version(body, None), body)

    def test_kodi_major(self):
        """The major version comes from version.txt, and is None without one."""
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                self.assertIsNone(review.kodi_major())
                Path("version.txt").write_text("APP_NAME Kodi\nVERSION_MAJOR 23\nVERSION_MINOR 0\n")
                self.assertEqual(review.kodi_major(), 23)
            finally:
                os.chdir(cwd)

    def test_footer(self):
        """With no finding the footer has no reply line; the knowledge loaded is never named."""
        text = review.summary_text(RESULT, {"knowledge": ["video/library", "threads"]}, "f" * 40,
                                   [], "")
        self.assertTrue(text.endswith("\n\n> <sub>Reviewed up to ffffffffffff</sub>"))
        self.assertNotIn(review.REPLY_LINE, text)

    def test_footer_says_where_to_reply(self):
        """Every repo gets the same footer; one more sentence covers a finding with no thread."""
        result = dict(RESULT, findings=[{"severity": "Minor"}])
        for repo, loose in (("xbmc/xbmc", []), ("xbmc/xbmc", ["`a.cpp:3`\nText."]),
                            ("xbmc/repo-plugins", [])):
            with mock.patch.object(review, "REPO", repo):
                text = review.summary_text(result, {}, "f" * 40, loose, "")
            extra = f"{review.NO_THREAD}<br>" if loose else ""
            self.assertTrue(text.endswith(
                f"\n\n##### {review.REPLY_LINE}\n\n##\n\n> <sub>{extra}{review.FEEDBACK_LINE}<br>"
                "Reviewed up to ffffffffffff</sub>"), (repo, loose))

    def test_a_tip_opens_the_footer(self):
        """Tip is one green paragraph between line and small lines; later status goes above both."""
        result = {k: v for k, v in RESULT.items() if not k.startswith("kodi22")}
        tip = {"title": "Half an emoji can crash Kodi.", "why": "Clean it:\n\n`a.encode()`."}
        plain = review.summary_text(result, {}, "f" * 40, [], "")
        text = review.unlinked(review.summary_text(dict(result, tip=tip), {}, "f" * 40, [], ""))
        footer = "\n\n> <sub>Reviewed up to ffffffffffff</sub>"
        box = "\n\n> [!TIP]\n> **Half an emoji can crash Kodi.** Clean it: `a.encode()`."
        self.assertTrue(plain.endswith(f"A team member merges it.\n\n##{footer}"))
        self.assertEqual(text, plain.replace(footer, box + footer))
        approved = review.refreshed_reviews(text, [{"login": "a", "state": "APPROVED",
                                                    "team": True}])
        self.assertIn(f"\n- **Reviews:** approved by a\n\n##{box}{footer}", approved)
        self.assertEqual(review.refreshed_reviews(approved, []), text)
        self.assertEqual(review.with_layout(review.with_layout(text)), review.with_layout(text))
        self.assertEqual(review.with_layout(text).count("\n##\n"), 1)

    def test_earlier_findings_line(self):
        """Earlier findings open Where it stands, stay out of the footer and survive a refresh."""
        result = {k: v for k, v in RESULT.items() if not k.startswith("kodi22")}
        text = review.summary_text(result, {}, "f" * 40, [], "", fixed=2, withdrawn=1,
                                   still_open=[{"severity": "Minor"}])
        line = "- **Earlier findings:** 2 fixed, 1 withdrawn, 1 still open\n"
        self.assertIn(f"\n\n---\n\n**Where it stands**\n{line}{review.REPLY_HEADING}\n##\n\n> "
                      "<sub>", text)
        approved = review.refreshed_reviews(text, [{"login": "a", "state": "APPROVED",
                                                    "team": True}])
        self.assertIn(f"**Where it stands**\n{line}- **Reviews:** approved by a\n"
                      f"{review.REPLY_HEADING}\n##\n\n> <sub>", approved)
        self.assertEqual(review.refreshed_reviews(approved, []), text)
        self.assertNotIn("Earlier findings", review.summary_text(result, {}, "f" * 40, [], ""))

    def test_set_aside(self):
        """Moderate set-asides fold under Next with reasons, five at most; none adds no fold."""
        aside = [{"title": f"Problem {n}.", "severity": "Moderate", "why": f"Reason {n}."}
                 for n in range(1, 7)]
        text = review.summary_text(dict(RESULT, set_aside=aside), {}, "f" * 40, [], "")
        self.assertIn(f"**Next:** A team member merges it.\n\n{review.OUTSIDE_LEAD}\n\n<details>"
                      "<summary>5 moderate</summary>\n\n- **Problem 1.** Reason 1.\n- "
                      "**Problem 2.** Reason 2.\n- **Problem 3.** Reason 3.\n- "
                      "**Problem 4.** Reason 4.\n- **Problem 5.** Reason 5.\n\n</details>\n\n---"
                      "\n\n", text)
        self.assertNotIn("Problem 6", text)
        self.assertNotIn("<details>", review.summary_text(dict(RESULT, set_aside=[]), {},
                                                          "f" * 40, [], ""))

    def test_doubts(self):
        """Doubts fold ahead of the set-asides, however many, a lone one without a number."""
        listed = [self.doubt(n) for n in range(1, 13)]
        aside = [{"title": "Glitch", "severity": "Moderate", "why": "Base b.cpp:9."}]
        text = review.summary_text(dict(RESULT, set_aside=aside, doubts=listed), {}, "f" * 40, [],
                                   "")
        self.assertIn(f"<details><summary>{review.DOUBTS_TITLE} (12)</summary>\n\n"
                      f"{review.DOUBTS_NOTE.format('1: ')}\n\n"
                      "1. **Case `1` fails.** If 1. Try 1.\n2. **Case `2` fails.** If 2. Try 2.\n",
                      text)
        self.assertIn("\n12. **Case `12` fails.** If 12. Try 12.\n\n</details>\n\n"
                      f"{review.OUTSIDE_LEAD}\n\n", text)
        self.assertTrue(text.startswith("### Ready to merge\n"))
        text = review.summary_text(dict(RESULT, doubts=listed[:1]), {}, "f" * 40, [], "")
        self.assertIn(f"{review.DOUBTS_TITLE} (1)</summary>\n\n{review.DOUBT_NOTE.format('')}\n\n"
                      "**Case `1` fails.** If 1. Try 1.\n\n</details>", text)
        self.assertEqual(review.summary_text(dict(RESULT, doubts=[]), {}, "f" * 40, [], ""),
                         review.summary_text(RESULT, {}, "f" * 40, [], ""))

    @staticmethod
    def doubt(number, severity="Moderate"):
        """A doubt whose title has Markdown in it."""
        return {"problem": f"Case `{number}` fails.", "severity": severity,
                "open": f"If\n{number}.", "settle": f"Try {number}."}

    def test_serious_doubts_show_their_title(self):
        """Each serious one gets its own fold ahead of the rest, numbered unless it is alone."""
        moderate, serious = self.doubt(8), [self.doubt(n, "Serious") for n in (5, 6)]
        folds = [f"<details><summary>{review.DOUBT_SERIOUS} Case {n} fails.</summary>\n\n"
                 f"If {n}. Try {n}.\n\n{review.DOUBT_NOTE.format(answer)}\n\n</details>"
                 for n, answer in ((5, "1: "), (6, "2: "), (5, ""))]
        rest = (f"<details><summary>{review.DOUBTS_TITLE} (1)</summary>\n\n"
                f"{review.DOUBT_NOTE.format('3: ')}\n\n3. **Case `8` fails.** If 8. Try 8.\n\n"
                "</details>")
        self.assertEqual(review.doubt_parts({"doubts": [moderate, *serious]}), [*folds[:2], rest])
        self.assertEqual(review.doubt_parts({"doubts": serious[:1]}), folds[2:])
        for doubts, lines in (([moderate, *serious], ["1. **Case 5 fails.** If 5. Try 5.",
                                                      "2. **Case 6 fails.** If 6. Try 6.",
                                                      "3. **Case `8` fails.** If 8. Try 8."]),
                              (serious[:1], ["**Case 5 fails.** If 5. Try 5."])):
            text = review.summary_text(dict(RESULT, doubts=doubts), {}, "f" * 40, [], "")
            said = {"user": {"login": review.BOT_LOGIN, "type": "Bot"}, "created_at": "2026",
                    "body": f"<!-- kodi-review sha={'f' * 40} -->\n{text}"}
            self.assertEqual(review.doubts_at([said], "2026"),
                             "\n".join([review.DOUBTS_THEN, *lines]))

    def test_addon_set_aside(self):
        """An add-on's set-asides fold as noticed along the way, with what the review checks."""
        aside = [{"title": "Wrong sort", "severity": "Minor", "why": "Listing a.py:3."}]
        with mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                mock.patch.dict(os.environ, {"FULL_ADDON": ""}):
            text = review.summary_text(dict(RESULT, set_aside=aside), {}, "f" * 40, [], "")
        self.assertIn(f"<details><summary>Also noticed (1)</summary>\n\n{review.ADDON_ASIDE_NOTE}"
                      "\n\n- **Wrong sort.** Listing a.py:3.\n\n</details>", text)
        self.assertTrue(text.startswith(f"### {review.ADDON_READY}\n"))

    def test_serious_addon_set_aside(self):
        """An add-on's serious set-asides fold too, first and marked; the heading says new."""
        aside = [{"title": f"Glitch {n}", "severity": "Minor", "why": f"a.py:{n}."}
                 for n in range(1, 6)] + [{"title": "Key in the log", "severity": "Serious",
                                           "why": "client.py:9."}]
        with mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                mock.patch.dict(os.environ, {"FULL_ADDON": ""}):
            text = review.summary_text(dict(RESULT, set_aside=aside), {}, "f" * 40, [], "")
        self.assertIn(f"Also noticed (5)</summary>\n\n{review.ADDON_ASIDE_NOTE}\n\n- **Serious, "
                      "already in the repo's copy: Key in the log.** client.py:9.\n- **Glitch 1.** "
                      "a.py:1.\n", text)
        self.assertNotIn("Glitch 5", text)
        self.assertNotIn(review.OUTSIDE_LEAD, text)
        self.assertTrue(text.startswith("### No new rule breaches or serious problems found\n"))

    def test_serious_set_aside(self):
        """Serious set-asides come first and uncapped, each a fold titled with its problem."""
        aside = [{"title": "Glitch", "severity": "Moderate", "why": "Base b.cpp:9."}] + [
            {"title": f"Crash {n}.", "severity": "Serious", "why": f"Base a.cpp:{n}."}
            for n in range(1, 7)]
        text = review.summary_text(dict(RESULT, set_aside=aside), {}, "f" * 40, [], "")
        self.assertIn(f"**Next:** A team member merges it.\n\n{review.OUTSIDE_LEAD}\n\n<details>"
                      "<summary><b>Serious:</b> Crash 1.</summary>\n\nBase a.cpp:1.\n\n</details>"
                      "\n\n<details><summary><b>Serious:</b> Crash 2.</summary>", text)
        self.assertIn("Crash 6.</summary>\n\nBase a.cpp:6.\n\n</details>\n\n<details><summary>1 "
                      "moderate</summary>\n\n- **Glitch.** Base b.cpp:9.\n\n</details>\n\n", text)
        self.assertTrue(text.startswith("### Ready to merge\n"))

    def test_a_serious_title_is_plain(self):
        """A serious title has no code marks, links or pings, in the posted text either."""
        fold = review.serious_fold({"title": "`a<b>` from #31308 stops @someone",
                                    "why": "See #7000."})
        line = "<summary><b>Serious:</b> a&lt;b> from PR 31308 stops @\u200bsomeone.</summary>"
        self.assertIn(line, fold)
        self.assertIn(line, review.unlinked(fold))
        self.assertIn("See [PR 7000](https://redirect.github.com/", review.unlinked(fold))

    def test_a_set_aside_with_an_open_fix_names_it(self):
        """A set-aside problem an open PR looks to fix names it, whatever its severity."""
        aside = [{"title": "Crash", "severity": "Serious", "why": "Base a.cpp:1.",
                  "open_pr": 31308},
                 {"title": "Glitch", "severity": "Moderate", "why": "Base b.cpp:9.",
                  "open_pr": 29920}]
        text = review.summary_text(dict(RESULT, set_aside=aside), {}, "f" * 40, [], "")
        self.assertIn("Crash.</summary>\n\nBase a.cpp:1. #31308 looks like it fixes this.\n", text)
        self.assertIn("- **Glitch.** Base b.cpp:9. #29920 looks like it fixes this.\n", text)
        link = "[PR 31308](https://redirect.github.com/xbmc/xbmc/pull/31308) looks like it fixes"
        self.assertIn(f"a.cpp:1. {link}", review.unlinked(text))
        old = review.unlinked(text).replace(link, f"Open {link}")
        self.assertEqual(review.with_layout(old), review.with_layout(review.unlinked(text)))

    def test_nothing_standing(self):
        """No Where it stands line drops its divider and heading; a line added later brings both."""
        result = {k: v for k, v in RESULT.items() if not k.startswith("kodi22")}
        result["findings"] = [{"severity": "Moderate"}]
        text = review.summary_text(result, {}, "f" * 40, [], "")
        self.assertNotIn("Where it stands", text)
        self.assertNotIn("---", text)
        self.assertIn(f"**Next:** A team member merges it.\n{review.REPLY_HEADING}\n##\n\n> <sub>",
                      text)
        approved = review.refreshed_reviews(text, [{"login": "a", "state": "APPROVED",
                                                    "team": True}])
        self.assertIn("merges it.\n\n---\n\n**Where it stands**\n- **Reviews:** approved by a\n"
                      f"{review.REPLY_HEADING}\n##\n\n> <sub>", approved)
        self.assertEqual(review.refreshed_reviews(approved, []), text)

    def test_tests_listing(self):
        """Test files that include a touched header are listed; others are not."""
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                review.git("init", "-q")
                Path("xbmc/video/test").mkdir(parents=True)
                Path("xbmc/video/test/TestScan.cpp").write_text('#include "video/Scan.h"\n')
                Path("xbmc/video/test/TestOther.cpp").write_text('#include "video/Other.h"\n')
                review.git("add", "-A")
                Path(".kodi-review-run").mkdir()
                Path(".kodi-review-run/full.diff").write_text(KB_DIFF)
                with mock.patch.object(review, "RUN_DIR", Path(".kodi-review-run")):
                    review.cmd_tests()
                listed = Path(".kodi-review-run/tests.txt").read_text()
            finally:
                os.chdir(cwd)
        self.assertEqual(listed, "xbmc/video/test/TestScan.cpp\n")


class SettledVerdictTests(unittest.TestCase):
    """The verdict corrected to agree with the findings and the status."""

    def settle(self, verdict, severities=(), status=None):
        """Settle a copy of RESULT rewritten for one test case."""
        result = dict(RESULT, verdict=verdict, findings=[{"severity": s} for s in severities])
        return review.settled_verdict(result, status or {})

    def test_ready_with_findings(self):
        """Ready to merge with Minor findings becomes small fixes, with worse ones more work."""
        self.assertEqual(self.settle("Ready to merge", ["Minor"]), "Merge after small fixes")
        self.assertEqual(self.settle("Ready to merge", ["Minor", "Moderate"]), "Needs more work")

    def test_small_fixes(self):
        """Small fixes stand with no findings; a worse finding raises them to more work."""
        self.assertEqual(self.settle("Merge after small fixes"), "Merge after small fixes")
        self.assertEqual(self.settle("Merge after small fixes", ["Minor", "Moderate"]),
                         "Needs more work")

    def test_ready_waits_on_commits_check_errors(self):
        """Ready to merge waits on a commits check error, named before failing builds."""
        error = {"rows": [review.bot_row("Commits", "pr.merge-commit", "error", "x")]}
        warning = {"rows": [review.bot_row("Commits", "pr.commit-subject", "warning", "x")]}
        self.assertEqual(self.settle("Ready to merge", status={"format": error}),
                         "Ready to merge once the commits check passes")
        self.assertEqual(self.settle("Ready to merge", status={
            "format": error, "builds": {"failing": ["Jenkins"]}}),
            "Ready to merge once the commits check passes and the builds pass")
        for facts in (warning, {"rows": []}):
            self.assertEqual(self.settle("Ready to merge", status={"format": facts}),
                             "Ready to merge")

    def test_ready_waits_on_builds(self):
        """Ready to merge waits on failing or pending builds; passing ones add nothing."""
        for unfinished in ({"failing": ["Jenkins"]}, {"failing": [], "pending": ["Jenkins"]}):
            self.assertEqual(self.settle("Ready to merge", status={"builds": unfinished}),
                             "Ready to merge once the builds pass")
        self.assertEqual(self.settle("Ready to merge", status={
            "builds": {"failing": [], "pending": []}}), "Ready to merge")

    def test_ready_waits_on_new_addon_errors(self):
        """Ready to merge waits on new add-on check errors, counted in a line without a comment."""
        self.assertEqual(self.settle("Ready to merge", status={"addon": {"errors": 2}}),
                         "Ready to merge once the add-on check passes")
        self.assertIn("**Add-on check:** 2 new errors",
                      review.status_lines({"addon": {"errors": 2}}, {}))
        for clean in ({"errors": 0}, {}):
            self.assertEqual(self.settle("Ready to merge", status={"addon": clean}),
                             "Ready to merge")
            self.assertEqual(review.status_lines({"addon": clean}, {}), [])

    def test_ready_waits_on_rules(self):
        """Ready to merge waits on broken rules or a lone missing tier label, not an area label."""
        self.assertEqual(self.settle("Ready to merge", status={
            "builds": {"pending": ["Jenkins"]}, "label_problems": ["no milestone"]}),
            "Ready to merge once the builds pass and the labels are right")
        rules, tier = "the labels are right", "a tier is set"
        for problems, wait in (([], tier), ([review.NO_MILESTONE], rules),
                               ([review.TIER_LABELS], rules)):
            problems = [review.NO_AREA, *(problems or [review.NO_TIER_LABEL])]
            self.assertEqual(self.settle("Ready to merge", status={"label_problems": problems}),
                             f"Ready to merge once {wait}")
        self.assertEqual(self.settle("Ready to merge", status={
            "label_problems": [review.NO_AREA]}), "Ready to merge")

    def test_ready_waits_on_the_tier(self):
        """Ready to merge waits on what the tier needs, a set tier ahead of the recommended one."""
        result = dict(RESULT, tier="C", tier_reason="It changes playback.")
        status = {"tier": OPENED, "label_problems": ["no milestone"]}
        self.assertEqual(review.settled_verdict(result, status),
                         "Ready to merge once the labels are right and it's approved")
        routine = {"tier": dict(OPENED, label="A")}
        self.assertEqual(review.settled_verdict(result, routine), "Ready to merge")

    def test_backport_waits_on_original(self):
        """Ready to merge waits on a Piers backport's master original being merged."""
        waiting = {"backport": {"original": 30866, "state": "open", "differs": []}}
        self.assertEqual(self.settle("Ready to merge", status=waiting),
                         "Ready to merge once PR 30866 is merged")
        merged = {"backport": {"original": 30866, "state": "merged", "differs": []}}
        self.assertEqual(self.settle("Ready to merge", status=merged), "Ready to merge")

    def test_backport_waits_on_findings_open_on_master(self):
        """Ready to merge waits on the bot's findings open on carried master PRs, before a merge."""
        one = [{"severity": "Minor", "link": "x"}]
        masters = [{"number": 30866, "state": "open", "open": one},
                   {"number": 30900, "state": "draft", "open": one * 2}]
        waiting = {"backport": {"original": 30866, "state": "open", "masters": masters[:1]}}
        self.assertEqual(self.settle("Ready to merge", status=waiting),
                         "Ready to merge once the finding on PR 30866 is closed and PR 30866 is "
                         "merged")
        both = {"backport": {"original": None, "masters": masters}}
        self.assertEqual(self.settle("Ready to merge", status=both),
                         "Ready to merge once the finding on PR 30866 is closed and the findings "
                         "on PR 30900 are closed")
        self.assertEqual(self.settle("Merge after small fixes", ["Minor"], status=both),
                         "Merge after small fixes")

    def test_other_verdicts_kept(self):
        """Verdicts that already agree with the facts are kept."""
        self.assertEqual(self.settle("Needs more work", ["Serious"]), "Needs more work")
        self.assertEqual(self.settle("Needs a team decision"), "Needs a team decision")
        self.assertEqual(self.settle("Needs a maintainer decision"), "Needs a maintainer decision")

    def test_addon_ready_names_what_was_checked(self):
        """An add-on's ready verdict names what the review looked for; waits follow a semicolon."""
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                mock.patch.dict(os.environ, {"FULL_ADDON": ""}):
            self.assertEqual(self.settle("Ready to merge"), review.ADDON_READY)
            self.assertEqual(self.settle("Ready to merge", status={"addon": {"errors": 1}}),
                             "No rule breaches or serious problems found; merge once the "
                             "add-on check passes")
            self.assertEqual(self.settle("Ready to merge", ["Minor"]), review.ADDON_READY)
            self.assertEqual(self.settle("Ready to merge", ["Minor", "Moderate"]),
                             "Needs more work")
            with mock.patch.dict(os.environ, {"FULL_ADDON": "1"}):
                self.assertEqual(self.settle("Ready to merge", status={"addon": {"errors": 1}}),
                                 "Ready to merge once the add-on check passes")
                self.assertEqual(self.settle("Ready to merge", ["Minor"]),
                                 "Merge after small fixes")

    def test_waits_keep_the_addon_lead(self):
        """Adding or dropping a wait keeps the add-on lead and its own join."""
        for ready in (review.ADDON_READY, review.ADDON_READY_NEW):
            lead = f"### {ready}"
            waiting = f"{lead}; merge once the commits check passes\nBody."
            self.assertEqual(review.with_waits(waiting, {review.COMMITS_WAIT: False}),
                             f"{lead}\nBody.")
            self.assertEqual(review.with_waits(f"{lead}\nBody.", {review.COMMITS_WAIT: True}),
                             waiting)


class QueuedReviewTests(unittest.TestCase):
    """A review the account's usage stopped, which the relay starts again."""

    def test_note_posted_once_then_moved_on(self):
        """The first stop posts the queued note; a later one edits its time on that note."""
        posted = []
        with mock.patch.object(review, "paged", side_effect=lambda _: posted), \
                mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps({"queued": True})}):
            review.cmd_post()
            method, path, body = request.call_args.args
            self.assertEqual((method, path), ("POST", "/repos/xbmc/xbmc/issues/7/comments"))
            self.assertRegex(body["body"], r"^<!-- kodi-review refused queued until="
                             r"\d{4}-\d\d-\d\dT\d\d:\d\d:00Z -->\nThe review is queued")
            posted.append({"id": 5, "user": {"type": "Bot"}, "body": body["body"]})
            review.cmd_post()
            method, path, _ = request.call_args.args
            self.assertEqual((method, path), ("PATCH", "/repos/xbmc/xbmc/issues/comments/5"))


class MergedTests(unittest.TestCase):
    """Reading the last push of a pull request merged before the bot got to it."""

    HEAD, OLD = "b" * 40, "a" * 40
    PENDING = review.pending_layout(review.with_waiting(
        f"<!-- kodi-review sha={OLD} -->\n### Merge after small fixes · 1 problem (Minor)\nA typo."
        "\n\n**Next:** The author fixes it.\n\n---\n\n**Where it stands**\n- **Tier:** B\n",
        review.wait_text("2026-12-25T02:01:24Z")))
    PR = {"merged": True, "merge_commit_sha": "c" * 40, "head": {"sha": HEAD}}

    def finding(self, severity, line=2):
        """Return a leak finding in a.cpp, in the diff unless told otherwise."""
        return {"path": "a.cpp", "line": line, "severity": severity, "title": f"{severity} leak",
                "problem": "It leaks.", "fix": "Free it."}

    def post(self, result):
        """Post a merged PR's result, keep if summaries were hidden; return the calls that write."""
        files = [{"filename": "a.cpp", "patch": "@@ -1,2 +1,3 @@\n x\n+y\n z"}]
        said = [{"id": 5, "node_id": "N5", "created_at": "", "body": self.PENDING,
                 "user": {"type": "Bot"}}]
        with mock.patch.object(review, "pull_comments", return_value=said), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "hide_summaries") as hide, \
                mock.patch.object(review, "request", return_value={}) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": self.HEAD, "FORK_PR": "7",
                                             "MERGED_ONTO": "d" * 40,
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        self.hidden = hide.called
        return [c.args for c in request.call_args_list if c.args[0] != "GET"]

    def test_a_clean_or_minor_last_push_only_edits_the_pending_summary(self):
        """No new comment goes up; the summary says it was read, its review still folded."""
        for findings in ([], [self.finding("Minor")]):
            (method, path, sent), = self.post(dict(RESULT, findings=findings))
            self.assertEqual((method, path),
                             ("PATCH", f"/repos/{review.REPO}/issues/comments/5"))
            opening = (f"<!-- kodi-review sha={self.HEAD} -->\n### Review done\nI read the last "
                       f"push (`{'b' * 12}`) and found nothing that needs a follow-up.\n\n"
                       "<details><summary>Last review")
            self.assertTrue(sent["body"].startswith(opening), sent["body"])
            self.assertIn("- **Tier:** B", sent["body"])

    def test_a_summary_with_nothing_open_stops_promising_a_review(self):
        """Its line on reviewing the new code before the merge goes, the text around it stays."""
        box = review.WAITING_LEAD + review.wait_text("2026-12-25T02:01:24Z")
        where = "---\n\n**Where it stands**\n- **Tier:** B\n"
        said = (f"<!-- kodi-review sha={self.OLD} -->\n### {review.UNREAD_VERDICT}{box}\n\n"
                f"<details><summary>{review.LAST_REVIEW}</summary>\n\n{review.SINCE_SUMMARY}\n\n"
                f"**Next:** {review.UNREAD_NEXT}\n\n</details>\n\n{where}")
        comment = {"id": 5, "created_at": "", "body": said, "user": {"type": "Bot"}}
        with mock.patch.object(review, "request") as request:
            review.note_read(review.summary_comments(said=[comment]), self.HEAD)
        body = request.call_args.args[2]["body"]
        self.assertTrue(body.endswith(
            f"{review.MERGED_CLEAN.format('b' * 12)}\n\n<details><summary>{review.LAST_REVIEW}"
            f"</summary>\n\n{review.SINCE_SUMMARY}\n\n</details>\n\n{where}"), body)

    def test_a_problem_in_the_last_push_is_posted_on_its_line_and_listed(self):
        """Serious and Moderate ones go up with one comment, one off the diff in it, Minor left."""
        found = [self.finding("Moderate"), self.finding("Serious", 90), self.finding("Minor")]
        reviewed, comment = self.post(dict(RESULT, findings=found))
        self.assertEqual([c["line"] for c in reviewed[2]["comments"]], [2])
        body = comment[2]["body"]
        self.assertIn("\n### Found after the merge · 2 problems (1 Serious, 1 Moderate)\n", body)
        self.assertIn("- **Moderate:** Moderate leak\n- **Serious:** Serious leak\n", body)
        self.assertIn("`a.cpp:90`\n**Serious: Serious leak**", body)
        self.assertNotIn("Minor", body)
        self.assertIn(review.MERGED_ANSWER, body)
        self.assertTrue(self.hidden)

    def test_an_unfinished_or_leaking_review_posts_nothing(self):
        """A queued or withheld review leaves no note, and one holding a credential exits."""
        for result in (dict(RESULT, queued=True), dict(RESULT, withheld=True)):
            self.assertEqual(self.post(result), [])
        leak = dict(self.finding("Serious"), problem="It logs ghp_" + "a" * 36)
        with self.assertRaises(SystemExit):
            self.post(dict(RESULT, findings=[leak]))

    def check(self, summaries, wait="", unchanged=False):
        """Run the push check on the merged pull request; return whether it runs, and the edits."""
        def answer(_method, path, _body=None, **_):
            return {"parents": [{"sha": "d" * 40}]} if "/commits/" in path else self.PR

        with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                mock.patch.object(review, "summary_comments", return_value=summaries), \
                mock.patch.object(review, "code_unchanged", return_value=unchanged), \
                mock.patch.object(review, "change_refusal", return_value=""), \
                mock.patch.object(review, "stop_builds") as builds, \
                mock.patch.object(review, "write_output") as output, \
                mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.dict(os.environ, {"SOURCE": "push", "MODE": "review", "FORK_PR": "7",
                                             "WAIT": wait}):
            try:
                review.cmd_trigger()
            except SystemExit as stop:
                self.assertEqual(stop.code, review.SKIP_EXIT)
            else:
                self.assertEqual(os.environ["MERGED_ONTO"], "d" * 40)
        builds.assert_not_called()
        return output.called, [c.args for c in request.call_args_list if c.args[0] == "PATCH"]

    def test_only_unread_code_of_a_merged_pull_request_is_reviewed(self):
        """A read head, kept code or a wait of the push before the merge starts no review."""
        said = [{"id": 5, "created_at": "", "body": self.PENDING}]
        read = [{"id": 5, "created_at": "", "body": self.PENDING.replace(self.OLD, self.HEAD)}]
        self.assertEqual(self.check(said), (True, []))
        self.assertEqual(self.check([]), (True, []))
        self.assertEqual(self.check(read), (False, []))
        self.assertEqual(self.check(said, wait="2026-12-25T02:01:24Z"), (False, []))
        runs, edits = self.check(said, unchanged=True)
        self.assertFalse(runs)
        self.assertIn(review.MERGED_CLEAN.format("b" * 12), edits[0][2]["body"])

    def test_a_merged_pull_request_is_compared_with_its_base_before_the_merge(self):
        """The base branch's last commit before the merge stands in for the branch."""
        review.compared.cache_clear()
        self.addCleanup(review.compared.cache_clear)
        with mock.patch.object(review, "request", return_value={}) as request, \
                mock.patch.dict(os.environ, {"MERGED_ONTO": "d" * 40}):
            review.compared(self.OLD)
        request.assert_called_once_with(
            "GET", f"/repos/{review.REPO}/compare/{'d' * 40}...{self.OLD}")


class ErroredReviewPostTests(unittest.TestCase):
    """A review post that errors, though GitHub may still have created the review."""

    HEAD = "b" * 40
    LATER = "2999-01-01T00:00:00Z"

    def post(self, error, reviews):
        """Post through cmd_post with the review post failing; return request mock, keep paged's."""
        def answer(method, path, body=None, **_):
            if method == "POST" and path.endswith("/reviews"):
                raise error

        finding = {"path": "a.cpp", "line": 2, "severity": "Minor", "title": "Typo",
                   "problem": "A typo.", "fix": "Fix it."}
        files = [{"filename": "a.cpp", "patch": "@@ -1,2 +1,3 @@\n x\n+y\n z"}]
        with mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "paged", return_value=reviews) as self.paged, \
                mock.patch.object(review.time, "sleep"), \
                mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": self.HEAD, "FORK_PR": "7", "RESULT":
                                             json.dumps(dict(RESULT, findings=[finding]))}):
            review.cmd_post()
        return request

    def test_landed_review_goes_on_to_the_summary(self):
        """A 502 or a lost connection on a review the bot finds on the head still gets a summary."""
        ours = {"user": {"login": review.BOT_LOGIN}, "commit_id": self.HEAD,
                "submitted_at": self.LATER}
        for error in (urllib.error.HTTPError("/reviews", 502, "Bad Gateway", Message(), None),
                      urllib.error.URLError("timed out")):
            method, path, body = self.post(error, [ours]).call_args.args
            self.assertEqual(method, "POST")
            self.assertTrue(path.endswith("/issues/7/comments"))
            self.assertTrue(body["body"].startswith(f"<!-- kodi-review sha={self.HEAD} -->"))

    def test_missing_review_fails(self):
        """Another bot's review, an older one or a deleted user's does not count as landed."""
        error = urllib.error.HTTPError("/reviews", 502, "Bad Gateway", Message(), None)
        others = [{"user": {"login": "coderabbitai[bot]"}, "commit_id": self.HEAD,
                   "submitted_at": self.LATER},
                  {"user": {"login": review.BOT_LOGIN}, "commit_id": self.HEAD,
                   "submitted_at": "2000-01-01T00:00:00Z"},
                  {"user": None, "commit_id": self.HEAD, "submitted_at": self.LATER}]
        with self.assertRaises(urllib.error.HTTPError):
            self.post(error, others)

    def test_client_error_fails_without_looking(self):
        """A 4xx answer fails the post at once, with no look for a landed review."""
        error = urllib.error.HTTPError("/reviews", 422, "Unprocessable", Message(), None)
        with self.assertRaises(urllib.error.HTTPError):
            self.post(error, [])
        self.paged.assert_not_called()


class FailedRunTests(unittest.TestCase):
    """Failed runs, which keep the recorded commit."""

    def post_failure(self, comment):
        """Post a failure through cmd_post with or without a summary comment, return the body."""
        with mock.patch.object(review, "summary_comments",
                               return_value=[comment] if comment else []), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7", "RESULT": ""}):
            review.cmd_post()
        return request.call_args.args[2]["body"]

    def test_keeps_reviewed_commit(self):
        """The marker keeps the commit the last finished review covered."""
        comment = {"id": 1, "body": f"<!-- kodi-review sha={'a' * 40} -->\nold"}
        body = self.post_failure(comment)
        self.assertTrue(body.startswith(f"<!-- kodi-review sha={'a' * 40} -->"))

    def test_first_failure_leaves_empty_marker(self):
        """A failed first run leaves an empty marker that still matches as no reviewed commit."""
        body = self.post_failure(None)
        self.assertTrue(body.startswith("<!-- kodi-review sha= -->"))
        self.assertIsNotNone(review.MARKER.match(body))
        self.assertEqual(review.reviewed_sha([{"id": 1, "body": body}]), "")


class SummaryTests(unittest.TestCase):
    """The summary comment posted at the end of the conversation."""

    def summary(self, cid, sha="a" * 40, kind="Bot"):
        """Return an issue comment shaped like a summary the bot posted."""
        return {"id": cid, "node_id": f"N{cid}", "user": {"type": kind},
                "body": f"<!-- kodi-review sha={sha} -->\ntext"}

    def test_newest_summary_wins(self):
        """The last reviewed commit comes from the newest summary; people's comments never count."""
        comments = [self.summary(1, "a" * 40), self.summary(2, "b" * 40),
                    self.summary(3, "c" * 40, "User")]
        with mock.patch.object(review, "paged", return_value=comments), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            self.assertEqual(review.reviewed_sha(), "b" * 40)

    def post(self, earlier, refuse=False):
        """Post a finished review's summary over earlier ones; return the REST and GraphQL calls."""
        def graphql(query, **variables):
            """Report the first summary hidden already, refusing every hide when asked to."""
            if query == review.SHOWN_QUERY:
                return {"nodes": [{"id": "N1", "isMinimized": True},
                                  {"id": "N2", "isMinimized": False}]}
            if refuse:
                raise RuntimeError("FORBIDDEN")
            return {}
        with mock.patch.object(review, "summary_comments", return_value=earlier), \
                mock.patch.object(review, "graphql", side_effect=graphql) as gql, \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                mock.patch("builtins.print"):
            review.post_summary("b" * 40, "new")
        return [c.args[:2] for c in request.call_args_list], [c.kwargs for c in gql.call_args_list]

    def test_new_summary_hides_shown_ones(self):
        """The new summary goes at the end and only the earlier ones still shown get hidden."""
        rest, graphql = self.post([self.summary(1), self.summary(2)])
        self.assertEqual(rest, [("POST", f"/repos/{review.REPO}/issues/7/comments")])
        self.assertEqual(graphql, [{"ids": ["N1", "N2"]}, {"id": "N2"}])

    def test_limit_notes_count_only_when_asked(self):
        """Limit and size notes come with the summaries only for hiding, never as a review."""
        note = {"id": 3, "node_id": "N3", "user": {"type": "Bot"},
                "body": f"{review.LIMIT_MARKER}until=x -->\nWaits."}
        size = {"id": 4, "node_id": "N4", "user": {"type": "Bot"},
                "body": f"{review.SIZE_MARKER}\nNo automatic review."}
        with mock.patch.object(review, "paged", return_value=[self.summary(1), note, size]), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            self.assertEqual([c["id"] for c in review.summary_comments()], [1])
            self.assertEqual([c["id"] for c in review.summary_comments(notes=True)], [1, 3, 4])

    def test_run_page_names_the_limit_that_held_a_review(self):
        """Only a push review right after a limit note or box says until when the limit held it."""
        until = "2026-12-17T14:27:00Z"
        note = {"id": 3, "node_id": "N3", "user": {"type": "Bot"},
                "body": f"{review.LIMIT_MARKER}until={until} -->"}
        boxed = {"body": review.with_waiting(
            f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
            review.LIMIT_WAIT.format(place="add-on", count=2, time="14:27", day="December 17",
                                     until=until))}
        line = "**Held by the daily review limit:** until 14:27 UTC on December 17"
        for source, notes, lines in (("push", [self.summary(1), note], [mock.call(line)]),
                                     ("push", [self.summary(1), boxed], [mock.call(line)]),
                                     ("push", [note, self.summary(2)], []), ("push", [], []),
                                     ("mention", [self.summary(1), note], [])):
            with mock.patch.dict(os.environ, {"SOURCE": source}), \
                    mock.patch.object(review, "page_line") as page:
                review.page_hold(notes)
            self.assertEqual(page.call_args_list, lines, (source, len(notes)))

    def test_refused_hide_deletes(self):
        """A summary GitHub refuses to hide is deleted instead."""
        rest, _ = self.post([self.summary(1), self.summary(2)], refuse=True)
        self.assertEqual(rest, [("POST", f"/repos/{review.REPO}/issues/7/comments"),
                                ("DELETE", f"/repos/{review.REPO}/issues/comments/2")])

    def test_failure_note_hides_nothing(self):
        """A note about a failed run leaves the last real summary shown."""
        with mock.patch.object(review, "summary_comments") as lookup, \
                mock.patch.object(review, "graphql") as graphql, \
                mock.patch.object(review, "request"), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            review.post_summary("a" * 40, review.WITHHELD, final=False)
        lookup.assert_not_called()
        graphql.assert_not_called()


class UnlinkedTests(unittest.TestCase):
    """Posted text that pings nobody and leaves no backlink on another pull request or issue."""

    @staticmethod
    def link(text, path):
        """Return the redirect link the bot posts for a pull request or issue."""
        return f"[{text}](https://redirect.github.com/{path})"

    def test_mention_outside_code(self):
        """A mention gets a zero-width space; code, emails and paths keep their @."""
        self.assertEqual(review.unlinked("Ask @fuzzard, not `@code`, a@b.com or x/@y"),
                         "Ask @\u200bfuzzard, not `@code`, a@b.com or x/@y")

    def test_upstream_links_and_refs(self):
        """Upstream links and owner/repo references become redirect links named PR or issue N."""
        text = ("See https://github.com/xbmc/xbmc/pull/29589/files, "
                "github.com/XBMC/xbmc/issues/7#issuecomment-12. and xbmc/xbmc#29502.")
        self.assertEqual(review.unlinked(text),
                         f"See {self.link('PR 29589', 'xbmc/xbmc/pull/29589')}, "
                         f"{self.link('issue 7', 'XBMC/xbmc/issues/7')}. and "
                         f"{self.link('PR 29502', 'xbmc/xbmc/pull/29502')}.")

    def test_other_repo_refs(self):
        """Links and references to any other repository name it in full."""
        text = "Like xbmc/repo-scripts#12 and https://github.com/Foo/bar/issues/3."
        self.assertEqual(review.unlinked(text),
                         f"Like {self.link('xbmc/repo-scripts PR 12', 'xbmc/repo-scripts/pull/12')}"
                         f" and {self.link('Foo/bar issue 3', 'Foo/bar/issues/3')}.")

    def test_bare_number(self):
        """A #N or PR N of 3+ digits links the upstream PR; short ones and entities stay."""
        self.assertEqual(review.unlinked("Since #24720, not #12 or &#123;"),
                         f"Since {self.link('PR 24720', 'xbmc/xbmc/pull/24720')}, "
                         "not #12 or &#123;")
        self.assertEqual(review.unlinked("Like PR #24720 and pr 24721"),
                         f"Like {self.link('PR 24720', 'xbmc/xbmc/pull/24720')} and "
                         f"{self.link('PR 24721', 'xbmc/xbmc/pull/24721')}")

    def test_linked_text_kept(self):
        """Text already linked stays as it is, and a bare redirect URL is not taken for a PR."""
        once = review.unlinked("PR 31034, then https://redirect.github.com/xbmc/xbmc/pull/5")
        self.assertEqual(review.unlinked(once), once)
        self.assertTrue(once.endswith(" https://redirect.github.com/xbmc/xbmc/pull/5"))

    def test_code_block_kept(self):
        """A fenced block keeps its mentions, numbers and tags."""
        text = "```\n@x #123 xbmc/xbmc#5 <vector>\n```"
        self.assertEqual(review.unlinked(text), text)

    def test_bare_tag_shown(self):
        """A tag or template argument outside code is escaped, once."""
        text = "Add <vector> for std::vector<std::string>, not `<map>` or a < b; close </label>."
        once = review.unlinked(text)
        self.assertEqual(once, "Add &lt;vector> for std::vector&lt;std::string>, not `<map>` "
                               "or a < b; close &lt;/label>.")
        self.assertEqual(review.unlinked(once), once)

    def test_own_tags_kept(self):
        """The tags of a posted summary, its marks and a URL in angle brackets stay."""
        text = ("<details open><summary><b>2</b> <code>x</code></summary>\n\n<dl><dd>\n\na<br>b\n\n"
                "</dd></dl>\n\n</details>\n<sub>See <https://kodi.tv></sub>"
                "<!-- kodi-review layout=3 -->")
        self.assertEqual(review.unlinked(text), text)

    def test_post_unlinks(self):
        """The summary and line comments are posted with mentions broken and numbers redirected."""
        finding = {"path": "a.cpp", "line": 2, "severity": "Minor", "title": "Typo",
                   "problem": "Ask @a.", "fix": "See #12345."}
        result = dict(RESULT, summary="Since xbmc/xbmc#24720.", findings=[finding])
        files = [{"filename": "a.cpp", "patch": "@@ -1,2 +1,3 @@\n x\n+y\n z"}]
        with mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        line_comment = request.call_args_list[0].args[2]["comments"][0]["body"]
        summary = request.call_args_list[1].args[2]["body"]
        self.assertIn("Ask @\u200ba.", line_comment)
        self.assertIn(f"See {self.link('PR 12345', 'xbmc/xbmc/pull/12345')}.", line_comment)
        self.assertIn(f"Since {self.link('PR 24720', 'xbmc/xbmc/pull/24720')}.", summary)

    def test_footer_names_model_and_effort(self):
        """The footer names the model and effort the run set, and leaves them out without them."""
        status = {"knowledge": []}
        with mock.patch.dict(os.environ, {"MODEL": "claude-opus-5-5", "EFFORT": "xhigh"}):
            text = review.summary_text(RESULT, status, "b" * 40, [], "")
        self.assertIn(f"Reviewed up to {'b' * 12} · Claude Opus 5.5 at xhigh effort</sub>", text)
        with mock.patch.dict(os.environ, {"MODEL": ""}):
            text = review.summary_text(RESULT, status, "b" * 40, [], "")
        self.assertIn(f"Reviewed up to {'b' * 12}</sub>", text)

    def test_finding_title(self):
        """A finding opens with its severity and title in bold, then the detail and the fix."""
        finding = {"severity": "Moderate", "title": "3D output breaks", "problem": "Both eyes.",
                   "fix": "Skip the cache."}
        self.assertEqual(review.finding_text(finding),
                         "**Moderate: 3D output breaks**\n\nBoth eyes.\n\n**Fix:** Skip the cache.")

    def test_a_finding_in_older_code_says_why_it_counts(self):
        """The reason ends a line under the title, with one full stop; an empty one adds no line."""
        finding = {"severity": "Minor", "title": "Back leaves the window", "problem": "It exits.",
                   "fix": "Stop there."}
        plain = review.finding_text(finding)
        self.assertEqual(review.finding_text(dict(finding, old_code=" ")), plain)
        told = review.finding_text(dict(finding, old_code="your description promises it. "))
        self.assertEqual(told, plain.replace(
            "\n\nIt exits.", "\n\n*This code was here before your pull request. It counts because "
                             "your description promises it.*\n\nIt exits."))
        self.assertTrue(review.PRIOR_SEVERITY.match(told))
        message = dict(finding, message=True)
        self.assertEqual(review.finding_text(dict(message, old_code="x")),
                         review.finding_text(message))


class DiscussionTests(unittest.TestCase):
    """The upstream conversation written for the reviewer."""

    def comment(self, cid, user, kind, when, body, path=None, reply_to=None, association="NONE"):
        """Return a comment shaped like the issue and review comments APIs give it."""
        return {"id": cid, "user": {"login": user, "type": kind}, "created_at": when,
                "body": body, "path": path, "line": 7 if path else None,
                "in_reply_to_id": reply_to, "author_association": association}

    def test_people_and_bot_claims(self):
        """Comments stay newest first; replies, claims, team comments and own findings marked."""
        comments = [
            self.comment(1, "bot", "Bot", "2026-01-01T00:00:00Z", "Throttle this.", "a.cpp"),
            self.comment(2, "dev", "User", "2026-01-02T00:00:00Z", "Not needed.", "a.cpp", 1),
            self.comment(3, "bot", "Bot", "2026-01-03T00:00:00Z", "Unanswered.", "b.cpp"),
            self.comment(4, "author", "User", "2026-01-04T00:00:00Z", "Intentional."),
            self.comment(5, review.BOT_LOGIN, "Bot", "2026-01-05T00:00:00Z", "**Minor: Ours**",
                         "c.cpp"),
            self.comment(6, "dev", "User", "2026-01-06T00:00:00Z", "Fixing.", "c.cpp", 5),
            self.comment(7, "lead", "User", "2026-01-07T00:00:00Z", "Make it opt-in.",
                         association="MEMBER"),
            self.comment(8, "merger", "User", "2026-01-08T00:00:00Z", "Bump the version."),
        ]
        claim, own, team = review.CLAIM_LABEL, review.OWN_LABEL, review.TEAM_LABEL
        self.assertEqual(review.discussion_text(comments, {"merger"}),
                         "Newest first. Each entry: login, date, and file:line for a line "
                         "comment or `review <state>` for a review's text (`review approved`), "
                         "with `thread resolved` when someone resolved its thread and `N later "
                         "commits` when N of the branch's commits are dated after it (a rebase "
                         "redates them all).\n\n"
                         f"merger{team}, 2026-01-08\nBump the version.\n\n"
                         f"lead{team}, 2026-01-07\nMake it opt-in.\n\n"
                         f"dev, 2026-01-06, c.cpp:7, replying to {review.BOT_LOGIN}\nFixing.\n\n"
                         f"{review.BOT_LOGIN}{own}, 2026-01-05, c.cpp:7\n**Minor: Ours**\n\n"
                         "author, 2026-01-04\nIntentional.\n\n"
                         f"bot{claim}, 2026-01-03, b.cpp:7\nUnanswered.\n\n"
                         "dev, 2026-01-02, a.cpp:7, replying to bot\nNot needed.\n\n"
                         f"bot{claim}, 2026-01-01, a.cpp:7\nThrottle this.\n")

    def test_replies_the_bot_answered_or_settled_are_left_out(self):
        """Under its findings only a reply it hasn't dealt with stays, with the finding above it."""
        bot, logged = review.BOT_LOGIN, f"{review.LOGGED_MARK}4 -->\nThanks."

        def day(n):
            return f"2026-01-{n:02}T00:00:00Z"
        settled = dict(self.comment(1, bot, "Bot", day(1), "**Withdrawn:** Wanted.\n\n**Minor: A**",
                                    "a.cpp"), updated_at=day(4))
        opened = self.comment(2, bot, "Bot", day(1), "**Minor: B**", "b.cpp")
        person = self.comment(3, "dev", "User", day(1), "Is this needed?", "c.cpp")
        for replies, kept in (
                ([(1, "dev", 3, "Wanted.")], []),
                ([(1, "dev", 5, "Still wrong.")], [10, 1]),
                ([(2, "dev", 3, "Not so."), (2, bot, 4, "It stands: x.")], []),
                ([(2, "dev", 3, "Not so."), (2, bot, 4, "It stands."), (2, "dev", 5, "No.")],
                 [12, 2]),
                ([(2, "dev", 3, "@kodi-review feedback No."), (2, bot, 4, logged)], [10, 2]),
                ([(2, "dev", 3, "Fixed in abc."), (2, bot, 4, review.NO_CHECK)], [10, 2]),
                ([(3, "dev", 3, "@kodi-review is it?"), (3, bot, 4, "Yes.")], [10])):
            comments = [settled, opened, person] + [
                self.comment(10 + i, user, "Bot" if user == bot else "User", day(when), body,
                             "a.cpp", top) for i, (top, user, when, body) in enumerate(replies)]
            picked = review.kept_comments(comments, {c["id"]: c for c in comments})
            self.assertEqual(sorted(picked), sorted([3, *kept]), replies)

    def test_comments_in_resolved_threads_are_marked(self):
        """A comment in a resolved thread says so, from threads fetched once for the job."""
        comments = [self.comment(1, "rabbit", "Bot", "2026-01-01T00:00:00Z", "Claim.", "a.cpp"),
                    self.comment(2, "dev", "User", "2026-01-02T00:00:00Z", "Open.", "b.cpp")]
        threads = [{"isResolved": True, "comments": {"nodes": [{"databaseId": 1}]}},
                   {"isResolved": False, "comments": {"nodes": [{"databaseId": 2}]}}]
        page = {"repository": {"pullRequest": {"reviewThreads": {
            "nodes": threads, "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"THREADS_FILE": f"{tmp}/threads.json",
                                             "FORK_PR": "7"}), \
                mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                mock.patch.object(review, "graphql", return_value=page) as graphql:
            self.assertEqual(review.review_threads(), threads)
            resolved = review.resolved_comments()
        self.assertEqual(graphql.call_count, 1)
        text = review.discussion_text(comments, resolved=resolved).split("\n\n", 1)[1]
        self.assertEqual(text, f"dev, 2026-01-02, b.cpp:7\nOpen.\n\n"
                               f"rabbit{review.CLAIM_LABEL}, 2026-01-01, a.cpp:7, "
                               "thread resolved\nClaim.\n")
        with mock.patch.object(review, "review_threads", side_effect=RuntimeError("x")):
            self.assertEqual(review.resolved_comments(), frozenset())

    def test_comments_count_the_commits_dated_after_them(self):
        """Each comment counts the pr.json commits dated after it; with none it shows no count."""
        comments = [self.comment(1, "dev", "User", "2026-01-01T09:00:00Z", "Old."),
                    self.comment(2, "lead", "User", "2026-01-03T09:00:00Z", "Newer."),
                    self.comment(3, "dev", "User", "2026-01-05T09:00:00Z", "Newest.")]
        dates = ["2026-01-02T09:00:00Z", "2026-01-04T09:00:00Z"]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "paged", side_effect=[comments, [], []]), \
                mock.patch.object(review, "team_people", return_value=set()), \
                mock.patch.object(review, "resolved_comments", return_value=frozenset()), \
                mock.patch.dict(os.environ, {"UPSTREAM_PR": "7"}):
            (Path(tmp) / "pr.json").write_text(json.dumps({"commit_dates": dates}))
            review.cmd_discussion()
            text = (Path(tmp) / "discussion.md").read_text().split("\n\n", 1)[1]
        self.assertEqual(text, "dev, 2026-01-05\nNewest.\n\nlead, 2026-01-03, 1 later commit\n"
                               "Newer.\n\ndev, 2026-01-01, 2 later commits\nOld.\n")

    def submitted(self, rid, user, kind, state, body, association="NONE"):
        """Return a review shaped like the pull request reviews API gives it."""
        return {"id": rid, "user": {"login": user, "type": kind}, "state": state, "body": body,
                "submitted_at": "2026-01-03T00:00:00Z", "author_association": association}

    def test_review_texts_join_the_discussion(self):
        """People's review texts show with their state; empty and bot review texts are left out."""
        comments = [self.comment(1, "dev", "User", "2026-01-01T00:00:00Z", "Lists it.", "a.cpp"),
                    self.comment(2, "author", "User", "2026-01-02T00:00:00Z", "Cosmetic.", "a.cpp",
                                 1)]
        reviews = [self.submitted(1, "lead", "User", "APPROVED", "Only cosmetic.", "MEMBER"),
                   self.submitted(3, "dev", "User", "COMMENTED", ""),
                   self.submitted(4, "rabbit", "Bot", "COMMENTED", "Actionable comments: 1")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "paged", side_effect=[[], comments, reviews]), \
                mock.patch.object(review, "team_people", return_value=set()), \
                mock.patch.object(review, "resolved_comments", return_value=frozenset()), \
                mock.patch.dict(os.environ, {"UPSTREAM_PR": "7"}):
            review.cmd_discussion()
            text = (Path(tmp) / "discussion.md").read_text().split("\n\n", 1)[1]
        self.assertEqual(text, f"lead{review.TEAM_LABEL}, 2026-01-03, review approved\n"
                               "Only cosmetic.\n\nauthor, 2026-01-02, a.cpp:7, replying to dev\n"
                               "Cosmetic.\n\ndev, 2026-01-01, a.cpp:7\nLists it.\n")

    def test_an_answer_carries_the_doubts_it_was_sent_under(self):
        """An answer or feedback shows the doubts listed then, numbered or not."""
        said = [self.comment(1, "dev", "User", "2026-01-02T00:00:00Z", "Question 1: yes."),
                self.comment(2, "dev", "User", "2026-01-04T00:00:00Z", "@kodi-review feedback no"),
                self.comment(3, "dev", "User", "2026-01-05T00:00:00Z", "Rebased.")]
        text = review.discussion_text([doubt_summary("2026-01-03T00:00:00Z", "New."), *said,
                                       doubt_summary("2026-01-01T00:00:00Z", "Old.", "Older.")])
        self.assertEqual(text.split("\n\n", 1)[1],
                         "dev, 2026-01-05\nRebased.\n\n"
                         f"dev, 2026-01-04\n@kodi-review feedback no\n{review.DOUBTS_THEN}\n"
                         "**New.** Unknown. Try it.\n\n"
                         f"dev, 2026-01-02\nQuestion 1: yes.\n{review.DOUBTS_THEN}\n"
                         "1. **Old.** Unknown. Try it.\n2. **Older.** Unknown. Try it.\n")

    def test_reviews_are_looked_up_once_a_job(self):
        """The status and discussion steps share one reviews lookup, kept for the job."""
        reviews = [self.submitted(1, "lead", "User", "APPROVED", "Fine.", "MEMBER")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"REVIEWS_FILE": f"{tmp}/reviews.json"}), \
                mock.patch.object(review, "paged", return_value=reviews) as paged:
            self.assertEqual([r["login"] for r in review.review_status({"number": 7})], ["lead"])
            self.assertEqual(review.upstream_reviews("7"), reviews)
        self.assertEqual(paged.call_count, 1)

    def test_bot_claims_are_trimmed_and_addressed_or_own_ones_dropped(self):
        """Another bot's claim loses its folded sections; addressed claims and the bot's own go."""
        folded = "**Minor**\n<details><summary>s</summary><details>x</details>y</details>\n\nClaim."
        comments = [
            self.comment(1, "rabbit", "Bot", "2026-01-01T00:00:00Z", folded, "a.cpp"),
            self.comment(2, "rabbit", "Bot", "2026-01-02T00:00:00Z",
                         "Old.\n\n✅ Addressed in commit abc", "a.cpp"),
            self.comment(3, review.BOT_LOGIN, "Bot", "2026-01-03T00:00:00Z", "**Minor: Ours**",
                         "a.cpp"),
            self.comment(4, "rabbit", "Bot", "2026-01-04T00:00:00Z",
                         "Old.\n\n✅ Confirmed as addressed by @dev", "a.cpp")]
        self.assertEqual(review.discussion_text(comments).split("\n\n", 1)[1],
                         f"rabbit{review.CLAIM_LABEL}, 2026-01-01, a.cpp:7\n**Minor**\n\nClaim.\n")

    def team_lookup(self, repo, writers):
        """Run the team job's lookup with these people holding write access; return who it names."""
        def page(path, more):
            return {"repository": {"pullRequest": {
                "author": {"login": "author"},
                "participants": {"nodes": [{"login": "lead"}, {"login": "dev"}, None,
                                           {"login": "jenkins4kodi"}]},
                "files": {"pageInfo": {"hasNextPage": more, "endCursor": "c"},
                          "nodes": [{"path": path}]}}}}

        def open_pr(number, login, path):
            return {"number": number, "title": "T", "isDraft": False, "author": {"login": login},
                    "files": {"nodes": [{"path": path}]}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "REPO", repo), \
                mock.patch.object(review, "graphql",
                                  side_effect=[page("a.cpp", True), page("b.h", False)]), \
                mock.patch.object(review, "recent_open_prs", return_value=[
                    open_pr(8, "related", "b.h"), open_pr(9, "elsewhere", "z.cpp")]), \
                mock.patch.object(review, "repo_access", side_effect=lambda login:
                                  "write" if login in writers else "read"), \
                mock.patch.dict(os.environ, {"UPSTREAM_PR": "7",
                                             "TEAM_FILE": str(Path(tmp) / "team.json")}):
            review.cmd_team()
            return review.team_people()

    def test_team_is_who_can_write_to_the_repo(self):
        """Writers on the PR or behind a related one are named, not others or the build login."""
        writers = ["lead", "related", "elsewhere", "jenkins4kodi"]
        self.assertEqual(self.team_lookup("xbmc/xbmc", writers), {"lead", "related"})
        self.assertEqual(self.team_lookup("xbmc/xbmc", ["author"]), {"author"})

    def test_team_on_an_addon_repo(self):
        """An add-on pull request names only the writers on it; it gets no related ones."""
        self.assertEqual(self.team_lookup("xbmc/repo-scripts", ["lead", "related"]), {"lead"})

    def test_no_team_file_marks_nobody(self):
        """Without the team job's file the lookup returns nobody instead of failing."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"TEAM_FILE": str(Path(tmp) / "team.json")}):
            self.assertEqual(review.team_people(), set())

    def test_open_prs_are_searched_once_a_run(self):
        """The open PR search is kept for the review job, which reads it instead of searching."""
        page = {"search": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                           "nodes": [{"number": 8}]}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "graphql", return_value=page) as graphql, \
                mock.patch.dict(os.environ, {"OPEN_PRS_FILE": str(Path(tmp) / "open.json")}):
            self.assertEqual(review.recent_open_prs(), [{"number": 8}])
            self.assertEqual(review.recent_open_prs(), [{"number": 8}])
        graphql.assert_called_once()

    def test_reviewers_who_can_write_are_team(self):
        """A reviewer keeping org membership private is team when they can write to the repo."""
        def approval(login, association):
            return {"user": {"login": login}, "state": "APPROVED",
                    "author_association": association, "submitted_at": "2026-01-01T00:00:00Z"}
        reviews = [approval("member", "MEMBER"), approval("writer", "CONTRIBUTOR"),
                   approval("dev", "CONTRIBUTOR")]
        with mock.patch.object(review, "paged", return_value=reviews), \
                mock.patch.object(review, "team_people", return_value={"writer"}):
            self.assertEqual([r["team"] for r in review.review_status({"number": 7})],
                             [True, False, False])
            marked = review.team_reviews({"number": 7})
        self.assertEqual([(r["login"], r["team"]) for r in marked],
                         [("member", True), ("writer", True), ("dev", False)])

    def test_cap(self):
        """Older comments past the size cap are left out, and the cut is marked."""
        comments = [self.comment(i, "dev", "User", f"2026-01-{i + 1:02}T00:00:00Z", "x" * 9000)
                    for i in range(5)]
        text = review.discussion_text(comments)
        self.assertEqual(text.count("dev, "), 2)
        self.assertTrue(text.endswith("Older comments are cut here.\n"))


class PriorTests(unittest.TestCase):
    """Earlier findings: which stay open, which are settled and which get marked fixed."""

    def thread(self, tid, logins, resolved=False, body="**Minor: Found**"):
        """Return a review thread shaped like the GraphQL reviewThreads nodes."""
        bots = {"kodi-review", "coderabbitai"}
        return {"id": tid, "isResolved": resolved, "path": "a.cpp", "line": 3,
                "comments": {"nodes": [
                    {"databaseId": 11, "body": body if login == "kodi-review" else f"by {login}",
                     "author": {"login": login, "__typename": "Bot" if login in bots else "User"}}
                    for login in logins]}}

    def test_earlier_findings(self):
        """The bot's findings come back with their status, replies or not; other threads do not."""
        threads = [self.thread("T1", ["kodi-review"]),
                   self.thread("T2", ["kodi-review"], resolved=True),
                   self.thread("T3", ["kodi-review", "MikeSiLVO"]),
                   self.thread("T4", ["someone"]),
                   self.thread("T5", ["coderabbitai"]),
                   self.thread("T6", ["kodi-review"],
                               body=review.fold_finding(review.FIXED_NOTE.format("a" * 12),
                                                        "**Minor: Found**\n\nDetail.")),
                   self.thread("T7", ["kodi-review"],
                               body=review.ACCEPTED_NOTE.format("dev", "Merging anyway.")
                               + "**Minor: Found**\n\nDetail.")]
        found = review.earlier_findings(threads)
        self.assertEqual([(f["id"], f["status"]) for f in found],
                         [("T1", "open"), ("T2", "resolved"), ("T3", "open"), ("T6", "fixed"),
                          ("T7", "accepted")])
        self.assertEqual({f["finding"] for f in found},
                         {"**Minor: Found**", "**Minor: Found**\n\nDetail."})
        self.assertEqual(found[0]["comment"], 11)

    def test_earlier_findings_carry_what_the_bot_answered(self):
        """A finding brings its thread up to the bot's last answer or its settling, and the note."""
        def reply(day, login, body, kind="User"):
            return {"databaseId": 12, "body": body, "createdAt": f"2026-01-0{day}T00:00:00Z",
                    "author": {"login": login, "__typename": kind}}
        logged = f"{review.LOGGED_MARK}5 -->\nThanks, logged."
        still = "NTSC still fails. " + "x" * 3000 + "\n\n**Fix:** Add NTSC."
        talk = [reply(1, "dev", "Fixed for 720p."), reply(2, "kodi-review", still, "Bot"),
                reply(3, "kodi-review", logged, "Bot"), reply(4, "dev", "Now NTSC too.")]
        opened, settled = self.thread("T1", ["kodi-review"]), self.thread(
            "T2", ["kodi-review"], body=review.fold_finding(
                review.FIXED_NOTE.format("abc"), "**Minor: Found**\n\nDetail."))
        settled["comments"]["nodes"][0]["lastEditedAt"] = "2026-01-05T00:00:00Z"
        opened["comments"]["nodes"] += talk
        settled["comments"]["nodes"] += [*talk, reply(6, "dev", "Is that so?")]
        found = review.earlier_findings([opened, settled])
        self.assertEqual([[(a["by"], a["text"]) for a in f["answers"]] for f in found],
                         [[("dev", "Fixed for 720p."), ("kodi-review", still)],
                          [("kodi-review", still), ("dev", "Now NTSC too.")]])
        self.assertNotIn("settled", found[0])
        self.assertEqual(found[1]["settled"], "Fixed in `abc`.")
        self.assertNotIn("at_head", found[1])

    def test_a_fix_checked_since_the_last_review_says_if_it_is_this_head(self):
        """Only a finding an answer found fixed since the last review says if it was at head."""
        fixed = self.thread("T1", ["kodi-review"], body=review.fold_finding(
            review.FIXED_NOTE.format("abc"), "**Minor: Found**\n\nDetail."))
        fixed["comments"]["nodes"][0]["lastEditedAt"] = "2026-01-05T00:00:00Z"
        for reviewed, head, flag in (("2026-01-04T00:00:00Z", "abc", True),
                                     ("2026-01-04T00:00:00Z", "def", False),
                                     ("2026-01-06T00:00:00Z", "abc", None), (None, "abc", None)):
            with mock.patch.dict(os.environ, {"HEAD_SHA": head}):
                found = review.earlier_findings([fixed], reviewed=reviewed)
            self.assertIs(found[0].get("at_head"), flag, (reviewed, head))

    def test_prior_fix(self):
        """A finding's problem and fix come whole, the fix without marks, or empty without one."""
        finding = {"severity": "Minor", "title": "T", "problem": "P.", "fix": "Do\n\nit.",
                   "message": True}
        text = review.finding_text(finding)
        for body in (text, review.fold_finding("**Fixed in `a`.**\n\n", text)):
            self.assertEqual(review.prior_fix(body), "Do\n\nit.")
        self.assertEqual(review.prior_fix("**Minor: T**\n\nP."), "")
        long = "x" * 3000
        self.assertEqual(review.prior_fix(f"**Minor: T**\n\nP.\n\n**Fix:** {long}"), long)
        self.assertEqual(review.prior_text(f"**Minor: T**\n\n{long}\n\n**Fix:** Do it."),
                         f"**Minor: T**\n\n{long}")

    def test_post_marks_listed_only(self):
        """Only listed fixed ids get the note and fold their detail; open ones still count."""
        result = dict(RESULT, fixed=["T1", "T9", "T1"])
        path = f"/repos/{review.REPO}/pulls/comments/11"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "load_prior", return_value=[
                    {"id": "T1", "comment": 11, "finding": "**Minor: A**"},
                    {"id": "T2", "comment": 12, "finding": "**Moderate:** B"}]), \
                mock.patch.object(review, "request",
                                  return_value={"body": "**Minor: A**\n\nWhy.\n\n**Fix:** F"}
                                  ) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        edits = [c.args for c in request.call_args_list if c.args[0] == "PATCH"]
        self.assertEqual(edits, [("PATCH", path, {"body": "**Fixed in `bbbbbbbbbbbb`.**\n\n"
                                                          "**Minor: A**\n\n<details><summary>"
                                                          "Details</summary>\n\nWhy.\n\n"
                                                          "**Fix:** F\n\n</details>"})])
        body = request.call_args.args[2]["body"]
        self.assertIn("- **Earlier findings:** 1 fixed, 1 still open\n", body)
        self.assertIn("### Needs more work · 1 problem (Moderate)", body)

    def test_post_withdraws_listed_findings_short_of_serious(self):
        """A withdrawn Minor gets its reason and leaves the count; a Serious one stays open."""
        result = dict(RESULT, withdrawn=[{"id": "T1", "reason": "The description wants it"},
                                         {"id": "T2", "reason": "Also wanted."},
                                         {"id": "T9", "reason": "Not listed."}])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "load_prior", return_value=[
                    {"id": "T1", "comment": 11, "finding": "**Minor: A**"},
                    {"id": "T2", "comment": 12, "finding": "**Serious: B**"}]), \
                mock.patch.object(review, "request",
                                  return_value={"body": "**Minor: A**\n\nWhy."}) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        edits = [c.args for c in request.call_args_list if c.args[0] == "PATCH"]
        self.assertEqual(edits, [("PATCH", f"/repos/{review.REPO}/pulls/comments/11", {
            "body": "**Withdrawn:** The description wants it.\n\n**Minor: A**\n\n<details>"
                    "<summary>Details</summary>\n\nWhy.\n\n</details>"})])
        body = request.call_args.args[2]["body"]
        self.assertIn("- **Earlier findings:** 1 withdrawn, 1 still open\n", body)
        self.assertIn("### Needs more work · 1 problem (Serious)", body)

    def test_a_serious_finding_is_withdrawn_only_on_older_code(self):
        """Of two Serious findings a review withdraws, only the one posted as on older code goes."""
        finding = {"severity": "Serious", "title": "A group's child is freed twice",
                   "problem": "It crashes.", "fix": "Check first."}
        texts = {"T1": dict(finding, old_code="your description says this prevents it"),
                 "T2": finding}
        prior = [{"id": tid, "finding": review.prior_text(review.finding_text(f))}
                 for tid, f in texts.items()]
        result = {"withdrawn": [{"id": tid, "reason": "No longer promised"} for tid in texts]}
        self.assertEqual(review.withdrawn_findings(prior, result, set(texts), []),
                         {"T1": "No longer promised."})

    def test_an_addon_serious_finding_hard_to_reach_is_withdrawn(self):
        """It takes an add-on repo and a reason that opens with the words for it."""
        prior = [{"id": "T1", "finding": "**Serious: A key with a curly quote stops the add-on**"}]
        reason = "This is hard to reach: it needs a key with a character the service never issues."
        for repo, why, gone in (("xbmc/repo-scripts", reason, {"T1": reason}),
                                ("xbmc/repo-scripts", "Nobody does this.", {}),
                                ("xbmc/xbmc", reason, {})):
            with self.subTest(repo=repo, why=why), mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "ADDON_REPOS", {"xbmc/repo-scripts"}):
                result = {"withdrawn": [{"id": "T1", "reason": why}]}
                self.assertEqual(review.withdrawn_findings(prior, result, {"T1"}, []), gone)

    def test_a_message_finding_is_marked_and_read_back(self):
        """A finding about a commit message carries a mark its thread reads back as a flag."""
        finding = {"severity": "Minor", "title": "Subject names the wrong function",
                   "problem": "It names HasTexture.", "fix": "Name Load.", "message": True}
        body = review.finding_text(finding)
        self.assertTrue(body.endswith(f"**Fix:** Name Load.\n\n{review.MESSAGE_MARK}"))
        found = review.earlier_findings([self.thread("T1", ["kodi-review"], body=body),
                                         self.thread("T2", ["kodi-review"])])
        self.assertEqual([f["message"] for f in found], [True, False])
        self.assertNotIn(review.MESSAGE_MARK, found[0]["finding"])
        self.assertTrue(review.flagged_message(found))
        self.assertFalse(review.flagged_message([dict(found[0], status="fixed"), found[1]]))

    def test_an_optional_fix_is_read_back(self):
        """A finding posted with an optional fix reads back as optional, folded or not."""
        finding = {"severity": "Minor", "title": "A namesake's details stay",
                   "problem": "The old biography is kept.", "fix": "Optional. It needs a column."}
        body = review.finding_text(finding)
        folded = review.fold_finding(review.FIXED_NOTE.format("a" * 12), body)
        plain = review.finding_text(dict(finding, fix="Clear it. Optional."))
        found = review.earlier_findings([self.thread("T1", ["kodi-review"], body=body),
                                         self.thread("T2", ["kodi-review"], body=folded),
                                         self.thread("T3", ["kodi-review"], body=plain)])
        self.assertEqual([f["optional"] for f in found], [True, True, False])
        self.assertNotIn("Optional", found[0]["finding"])

    def test_a_reworded_flagged_message_asks_for_a_message_check(self):
        """Kept code with reworded commits under an open message finding writes the check input."""
        flagged = [{"id": "T1", "status": "open", "message": True}]
        cases = [(flagged, True, ["Fix HasTexture"], True), (flagged, True, ["Fix Load"], False),
                 (flagged, False, ["Fix HasTexture"], False),
                 ([dict(flagged[0], message=False)], True, ["Fix HasTexture"], False)]
        for prior, kept, before, asks in cases:
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "code_unchanged", return_value=kept) as unchanged, \
                    mock.patch.object(review, "left_unread", return_value=False), \
                    mock.patch.object(review, "lists_unthreaded", return_value=False), \
                    mock.patch.object(review, "commit_messages",
                                      side_effect=[before, ["Fix Load"]]), \
                    mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40}), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                (Path(tmp) / "prior.json").write_text(json.dumps(prior))
                review.cmd_messages()
                written = Path(tmp, "messages.md")
                self.assertEqual(out.getvalue(), "low\n" if asks else "")
                self.assertEqual(written.exists(), asks)
                if asks:
                    self.assertEqual(written.read_text(),
                                     "# Commit messages at the last review, aaaaaaaaaaaa\n\n"
                                     "```text\nFix HasTexture\n```\n\n"
                                     "# Commit messages now, bbbbbbbbbbbb\n\n"
                                     "```text\nFix Load\n```\n")
                if not prior[0]["message"]:
                    unchanged.assert_not_called()

    def test_a_summary_with_findings_outside_open_threads_gets_a_full_recheck(self):
        """A finding off the changed lines, or closed and still there, needs more than messages."""
        finding = {"path": "a.cpp", "line": 9, "severity": "Serious", "title": "T",
                   "problem": "P.", "fix": "F."}
        loose = review.place_findings([finding], {})[1]
        for status, off, listed in (({}, [], False), ({}, loose, True),
                                    ({"standing": ["[T](u#discussion_r1)"]}, [], True)):
            body = review.summary_text(RESULT, status, "f" * 40, off, "")
            with mock.patch.object(review, "summary_comments", return_value=[{"body": body}]):
                self.assertIs(review.lists_unthreaded(), listed)
                with mock.patch.object(review, "load_prior", return_value=[
                            {"status": "open", "message": True}]), \
                        mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                        mock.patch.object(review, "code_unchanged", return_value=True), \
                        mock.patch.object(review, "left_unread", return_value=False), \
                        mock.patch.object(review, "commit_messages", return_value=[]) as read:
                    review.cmd_messages()
                self.assertIs(read.called, not listed)

    def test_a_kept_code_push_rewording_a_flagged_message_runs(self):
        """Kept code skips unless commits went unread, or reworded with a message finding open."""
        flagged = [{"id": "T1", "status": "open", "message": True}]
        for changed, prior, unread, runs in [
                (True, flagged, False, True), (True, [], False, False),
                (False, flagged, False, False), (False, [], True, True)]:
            with mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "code_unchanged", return_value=True), \
                    mock.patch.object(review, "left_unread", return_value=unread), \
                    mock.patch.object(review, "messages_changed", return_value=changed), \
                    mock.patch.object(review, "review_threads", return_value=[]) as threads, \
                    mock.patch.object(review, "earlier_findings", return_value=prior), \
                    mock.patch.object(review, "refresh_kept_code") as moved:
                if runs:
                    review.skip_kept_code()
                else:
                    with self.assertRaises(SystemExit):
                        review.skip_kept_code()
                self.assertEqual(moved.called, not runs)
                self.assertEqual(threads.called, changed and not unread)

    def test_a_message_check_names_no_model(self):
        """A message check's footer says it covered the messages; a re-review's names the model."""
        with mock.patch.dict(os.environ, {"MODEL": "claude-opus-5-5", "EFFORT": "xhigh"}):
            text = review.summary_text(RESULT, {}, "f" * 40, [], review.MESSAGES_SCOPE)
            full = review.summary_text(RESULT, {}, "f" * 40, [], review.CHANGES_SCOPE)
        self.assertIn("Reviewed up to ffffffffffff, commit messages only since the last review<",
                      text)
        self.assertIn(", changes since the last review only · Claude Opus 5.5 at xhigh effort<",
                      full)


class MarkFixedTests(unittest.TestCase):
    """Marking earlier findings fixed when GitHub refuses."""

    def test_refused_edit_not_counted(self):
        """A refused edit is logged, the step goes on, and the summary counts none as fixed."""
        def refuse(method, path, body=None, raw=False):
            """Refuse every request for a review comment."""
            if "/pulls/comments/" in path:
                raise urllib.error.URLError("forbidden")
        result = dict(RESULT, fixed=["T1"])
        with mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "load_prior", return_value=[
                    {"id": "T1", "comment": 11, "finding": "**Minor: A**"}]), \
                mock.patch.object(review, "request", side_effect=refuse) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}), \
                mock.patch("builtins.print"):
            review.cmd_post()
        self.assertNotIn("1 fixed", request.call_args.args[2]["body"])


class SettledMeanwhileTests(unittest.TestCase):
    """Earlier findings an answer settles between a review's start and its post."""

    PRIOR = [{"id": "T1", "comment": 11, "path": "a.cpp", "line": 2, "status": "open",
              "finding": "**Moderate: Leak**\n\nWhy."},
             {"id": "T2", "comment": 12, "path": "a.cpp", "line": 9, "status": "open",
              "finding": "**Minor: Typo**\n\nWhy."}]
    ACCEPTED = "**Accepted by dev:** Rare enough.\n\n**Moderate: Leak**\n\nWhy."
    WITHDRAWN = "**Withdrawn:** It is wanted.\n\n**Minor: Typo**"

    def thread(self, tid, body):
        """Build a review thread the bot's finding opens."""
        return {"id": tid, "isResolved": True, "comments": {"nodes": [
            {"author": {"login": "kodi-review", "__typename": "Bot"}, "body": body}]}}

    def post(self, threads, repo="xbmc/xbmc", unchanged=True, **changes):
        """Post a review whose threads look as given by then; return its requests and summary."""
        result = dict(RESULT, verdict="Needs more work", summary="Two are left.",
                      next_step="The author fixes both.", **changes)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "REPO", repo), \
                mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "load_prior", return_value=self.PRIOR), \
                mock.patch.object(review, "code_unchanged", return_value=unchanged), \
                mock.patch.object(review, "pr_threads", side_effect=[threads]), \
                mock.patch.object(review, "request",
                                  return_value={"body": "**Minor: Typo**"}) as request, \
                mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        return [c.args for c in request.call_args_list], request.call_args.args[2]["body"]

    def test_all_settled_makes_it_ready(self):
        """With nothing left the verdict turns ready and the written summary moves into a fold."""
        calls, body = self.post([self.thread("T1", self.ACCEPTED),
                                 self.thread("T2", self.WITHDRAWN)], fixed=["T2"])
        self.assertFalse([c for c in calls if c[0] == "PATCH"])
        link = "https://redirect.github.com/xbmc/xbmc/pull/7#discussion_r1"
        self.assertIn(f"### Ready to merge\n{review.SETTLED_SUMMARY}\n\n<details><summary>"
                      f"2 findings {review.CLOSED_MEANWHILE}</summary>\n\n"
                      f"- [Moderate: Leak]({link}1), accepted\n"
                      f"- [Minor: Typo]({link}2), withdrawn\n\n</details>\n\n<details><summary>"
                      f"{review.SETTLED_FOLD}</summary>\n\nTwo are left.\n\nNext: The author "
                      "fixes both.\n\n</details>", body)
        self.assertIn(f"**Next:** {review.SETTLED_NEXT}", body)
        self.assertNotIn("Earlier findings", body)

    def test_all_settled_with_a_newer_push_waits_for_its_review(self):
        """With nothing left but code pushed during the review, the verdict waits for that code."""
        _, body = self.post([self.thread("T1", self.ACCEPTED), self.thread("T2", self.WITHDRAWN)],
                            unchanged=False)
        self.assertIn(f"### {review.UNREAD_VERDICT}\n{review.SETTLED_SUMMARY}\n", body)
        self.assertIn(f"**Next:** {review.UNREAD_NEXT}", body)

    def test_a_fix_an_answer_found_in_the_same_code_is_this_reviews_to_judge(self):
        """A finding marked fixed at this head counts as the review says, never marked twice."""
        fixed = f"{review.FIXED_NOTE.format('b' * 12)}**Minor: Typo**"
        threads = [self.thread("T1", self.ACCEPTED), self.thread("T2", fixed)]
        _, body = self.post(threads)
        self.assertIn("### Merge after small fixes · 1 problem (Minor)\n", body)
        prior = [dict(self.PRIOR[1])]
        with mock.patch.object(review, "request", return_value={"body": fixed}) as request, \
                mock.patch.object(review, "queue_resolve"), \
                mock.patch.dict(os.environ, {"FORK_PR": "7", "CAN_RESOLVE": "true"}):
            self.assertEqual(review.mark_settled(prior, {"T2": ("**Fixed.**\n\n", "Fixed.")}),
                             ["T2"])
        self.assertEqual([c.args[0] for c in request.call_args_list], ["GET"])

    def test_one_left_sets_the_verdict(self):
        """The verdict and counts fit the finding left, under the summary as written."""
        _, body = self.post([self.thread("T1", self.ACCEPTED)])
        self.assertIn("### Merge after small fixes · 1 problem (Minor)\nTwo are left.", body)
        self.assertIn("- **Earlier findings:** 1 still open\n", body)
        self.assertIn(f"<details><summary>1 finding {review.CLOSED_MEANWHILE}</summary>\n\n"
                      "- [Moderate: Leak]", body)

    def test_failed_lookup_and_a_resolve_leave_the_counts(self):
        """A lookup GitHub refuses, or a thread only resolved, settles nothing."""
        for threads in (RuntimeError("no"), [self.thread("T1", "**Moderate: Leak**")]):
            _, body = self.post(threads)
            self.assertIn("### Needs more work · 2 problems (1 Moderate, 1 Minor)", body)
            self.assertNotIn(review.CLOSED_MEANWHILE, body)

    def test_addon_verdict_stays_until_all_is_settled(self):
        """An add-on's verdict and written summary stay until its last finding is settled."""
        check = {"id": 5, "user": {"type": "Bot"}, "body": f"<!-- kodi-review addon sha={'b' * 40}"
                 "@omega kdk=1 style=a -->\n**Add-on check** · `script.a` 1.0\n\n1 new hint."}
        withdrawn = self.thread("T2", self.WITHDRAWN)
        with mock.patch.object(review, "pull_comments", return_value=[check]):
            _, body = self.post([self.thread("T1", self.PRIOR[0]["finding"]), withdrawn],
                                repo="xbmc/repo-scripts")
            _, done = self.post([self.thread("T1", self.ACCEPTED), withdrawn],
                                repo="xbmc/repo-scripts")
        self.assertIn("- **Add-on check:** [1 new hint](https://github.com/xbmc/repo-scripts/pull/7"
                      "#issuecomment-5)\n", body)
        self.assertIn("### Needs more work · 1 problem (Moderate)\nTwo are left.", body)
        self.assertIn(f"### {review.ADDON_SETTLED}\n<details><summary>2 findings "
                      f"{review.CLOSED_MEANWHILE}</summary>", done)
        self.assertIn(f"{review.SETTLED_FOLD}</summary>\n\nTwo are left.\n\nNext: ", done)
        self.assertIn(f"**Next:** {review.SETTLED_NEXT}", done)


class SameLineTests(unittest.TestCase):
    """New findings at a line an earlier finding already has."""

    def post(self, prior):
        """Post a new Minor finding at line 2 over earlier ones; the lines and summary posted."""
        new = {"path": "a.cpp", "line": 2, "severity": "Minor", "title": "New",
               "problem": "Another problem.", "fix": "Fix."}
        result = dict(RESULT, verdict="Merge after small fixes", findings=[new])
        files = [{"filename": "a.cpp", "patch": "@@ -1,2 +1,3 @@\n x\n+y\n+z"}]
        with mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "load_prior", return_value=prior), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
        posted = request.call_args_list[0].args[2]["comments"]
        return [c["line"] for c in posted], request.call_args_list[1].args[2]["body"]

    def test_posted_whatever_the_earlier_status(self):
        """A new finding is posted at a settled finding's line, and only it counts."""
        for status in ("fixed", "withdrawn", "accepted", "resolved"):
            with self.subTest(status):
                lines, summary = self.post([{"id": "T1", "path": "a.cpp", "line": 2,
                                             "status": status, "finding": "**Moderate: Old**"}])
                self.assertEqual(lines, [2])
                self.assertIn("### Merge after small fixes · 1 problem (Minor)", summary)
                self.assertNotIn("still open", summary)

    def test_open_findings_counted_each(self):
        """Two open findings at one line both count, two threads with the same one count once."""
        old = {"path": "a.cpp", "line": 2, "finding": "**Serious: Old**\n\nText."}
        lines, summary = self.post([dict(old, id="T1"), dict(old, id="T2"),
                                    dict(old, id="T3", finding="**Moderate: Other**")])
        self.assertEqual(lines, [2])
        self.assertIn("### Needs more work · 3 problems (1 Serious, 1 Moderate, 1 Minor)", summary)
        self.assertIn("- **Earlier findings:** 2 still open\n", summary)


class UsageTests(unittest.TestCase):
    """The token report printed from the execution file."""

    def test_usage_lines(self):
        """Each call shows its target and result size, never the result; turns count calls."""
        messages = [
            {"type": "assistant", "message": {"id": "m1", "usage": {
                "cache_creation_input_tokens": 900, "cache_read_input_tokens": 8000}, "content": [
                {"type": "tool_use", "id": "u1", "name": "Read",
                 "input": {"file_path": "a.cpp", "offset": 10, "limit": 50}}]}},
            {"type": "assistant", "message": {"id": "m1", "content": [
                {"type": "tool_use", "id": "u2", "name": "Grep", "input": {"pattern": "Foo"}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "u1", "content": "secret body"},
                {"type": "tool_result", "tool_use_id": "u2", "content": [{"text": "x"}]}]}},
            {"type": "assistant", "message": {"id": "m2", "content": [
                {"type": "tool_use", "id": "u3", "name": "Glob", "input": {"pattern": "*.h"}}]}},
            {"type": "system", "message": "A notice."},
            {"type": "result", "usage": {"output_tokens": 5}, "num_turns": 2,
             "total_cost_usd": 0.1}]
        lines = review.usage_lines(messages)
        self.assertEqual(lines[0], "      11 chars  Read a.cpp 10+50")
        self.assertTrue(lines[1].endswith("chars  Grep Foo"))
        self.assertEqual(lines[2], "calls per turn 2 1")
        self.assertEqual(lines[3], "first turn cache wrote 900 read 8000")
        self.assertEqual(lines[4], 'tokens {"output_tokens": 5} turns 2 cost 0.1')
        self.assertNotIn("secret", "\n".join(lines))

    def test_thinking_text(self):
        """Thinking, replies, calls and limits keep their order; results, prompts, empties go."""
        limits = {"five_hour": {"utilization": 0.97, "status": "allowed"},
                  "seven_day": {"utilization": 0.1}, "other": {"utilization": None}}
        messages = [
            {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "text", "text": "the prompt"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "thinking", "thinking": "Is the lock held?\n", "signature": "c2ln"},
                {"type": "thinking", "thinking": "", "signature": "c2ln"},
                {"type": "tool_use", "id": "u1", "name": "Read",
                 "input": {"file_path": "a.cpp"}}]}},
            {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": limits}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "u1", "content": "file body"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "It is."}]}},
            {"type": "result", "num_turns": 2}]
        self.assertEqual(review.thinking_text(messages),
                         "Is the lock held?\n\n> Read a.cpp\n\n"
                         "Limits used: five_hour 97%, seven_day 10%\n\nReply: It is.")


class TrimTests(unittest.TestCase):
    """Inputs trimmed before the reviewer reads them."""

    def test_trimmed_body(self):
        """Template comments, unticked boxes and CodeRabbit notes go; text and ticked boxes stay."""
        body = ("Fixes a crash.\n<!--- describe it -->\n\n\n\n- [ ] **Clean up**\n"
                "- [x] **Bug fix**\n<!-- This is an auto-generated comment: release notes by "
                "coderabbit.ai -->\nSummary\n<!-- end of auto-generated comment: release notes by "
                "coderabbit.ai -->")
        self.assertEqual(review.trimmed_body(body), "Fixes a crash.\n\n- [x] **Bug fix**")

    def test_body_as_of(self):
        """A replay gets the newest description saved by its commit time, else the original."""
        edits = [{"editedAt": "2026-10-12T08:00:00Z", "diff": "Fixed the race too."},
                 {"editedAt": "2026-10-11T18:00:00Z", "diff": "First."},
                 {"editedAt": "2026-10-11T20:00:00Z", "diff": "Second."},
                 {"editedAt": "2026-10-11T21:00:00Z", "diff": None}]
        self.assertEqual(review.body_as_of(edits, "2026-10-11T23:00:00Z", "Now."), "Second.")
        self.assertEqual(review.body_as_of(edits, "2026-10-11T17:00:00Z", "Now."), "First.")
        self.assertEqual(review.body_as_of([], "2026-10-11T23:00:00Z", "Now."), "Now.")

    def test_last_commit(self):
        """pr.json dates each commit and the newest, or holds None for a span with none."""
        pr = {"number": 1, "title": "Fix", "body": "", "user": {"login": "a"},
              "base": {"ref": "master"}, "state": "open", "draft": False}
        env = {"UPSTREAM_PR": "1", "BASE_SHA": "b" * 40, "HEAD_SHA": "h" * 40}
        for dates, expected in ((["2026-12-06T13:49:26Z", "2026-07-27T10:00:00Z"], "2026-12-06"),
                                ([], None)):
            commits = [{"commit": {"message": "m", "committer": {"date": d}},
                        "author": {"login": "a"}} for d in dates]
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env), \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", side_effect=[pr, {"commits": commits}]):
                os.environ.pop("REPLAY_SHA", None)
                review.cmd_pr()
                facts = json.loads((Path(tmp) / "pr.json").read_text())
            self.assertEqual(facts["last_commit"], expected)
            self.assertEqual(facts["commit_dates"], dates)

    def test_copies_kept_for_the_job(self):
        """A review keeps the shas of copies; a replay, an answer or an add-on doesn't look."""
        pr = {"number": 1, "title": "Fix", "body": "", "user": {"login": "a"},
              "base": {"ref": "master"}, "state": "open", "draft": False}
        copy = FormatTests.authored("c", "x", "[X] Theirs")
        copy["commit"]["committer"] = {"date": "2026-12-06T00:00:00Z"}
        env = {"UPSTREAM_PR": "1", "BASE_SHA": "b" * 40, "HEAD_SHA": "h" * 40, "MODE": "review",
               "ADDON_FOLDER": "", "REPLAY_SHA": ""}
        edits = {"data": {"repository": {"pullRequest": {"userContentEdits": {"nodes": []}}}}}
        for extra, replies, kept in (({}, [pr, {"commits": [copy]}, {"commits": [copy]}], True),
                                     ({"MODE": "answer"}, [pr, {"commits": [copy]}], False),
                                     ({"ADDON_FOLDER": "a"}, [pr, {"commits": [copy]}], False),
                                     ({"REPLAY_SHA": "h"}, [pr, copy, edits, {"commits": [copy]}],
                                      False)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, dict(env, COPIED_FILE=f"{tmp}/copied", **extra)), \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", side_effect=replies) as request:
                review.cmd_pr()
                found = Path(tmp, "copied")
                self.assertEqual(found.exists(), kept)
                self.assertTrue(not kept or json.loads(found.read_text()) == ["c" * 40])
            self.assertEqual(request.call_count, len(replies))

    def test_prior_finding_text(self):
        """An earlier finding keeps its title and problem, not its fix or folding."""
        body = "**Serious: Breaks**\n\nLong detail.\n\n**Fix:** Change it."
        folded = review.fold_finding(review.WITHDRAWN_NOTE.format("Wrong."), body)
        threads = [{"id": tid, "isResolved": False, "path": "a.cpp", "line": 2,
                    "comments": {"nodes": [{"author": {"login": "kodi-review",
                                                       "__typename": "Bot"}, "body": text}]}}
                   for tid, text in (("T1", body), ("T2", folded))]
        self.assertEqual([f["finding"] for f in review.earlier_findings(threads)],
                         ["**Serious: Breaks**\n\nLong detail."] * 2)


class TriggerTests(unittest.TestCase):
    """Deciding whether a comment may start a run, and whether it asks for a review or answer."""

    def run_trigger(self, comment, access: str | None = "write", asker="issue/5", mode="review",
                    posted=(), skins=(), source="mention", build="kdk=1 style=a", thread=None,
                    told=(), addons=(), base="omega", force=False, files=(), summaries=(),
                    full=False, inline=(), notes=(), labels=()):
        """Run trigger on fake replies, saving output; return requests and exit code or skip."""
        calls, refusals = [], []

        def reply(method, path, body=None, raw=False):
            """Reply like GitHub for the comment, the commenter's access and the bot's comments."""
            calls.append((method, path))
            if comment is None:
                refusals.append(urllib.error.HTTPError(path, 404, "Not Found", Message(), None))
                raise refusals[-1]
            if "/pulls/7/files" in path:
                return list(files)
            if path.endswith("/pulls/7"):
                return {"head": {"sha": "a" * 40}, "base": {"ref": base}, "commits": 3,
                        "number": 7, "user": {"login": "me"},
                        "labels": [{"name": name} for name in labels]}
            if path.endswith("/issues/7"):
                return thread or {"state": "open", "pull_request": {}}
            if "/pulls/7/comments" in path:
                return [*inline, dict(comment, id=5)] if source == "reply" else list(inline)
            if "/issues/7/comments" in path and told:
                return [{"user": {"type": "Bot"}, "body": f"<!-- kodi-review refused {key} -->"}
                        for key in told]
            if "/issues/7/comments" in path:
                bot = {"user": {"type": "Bot"}, "html_url": "https://github.com/o/r/pull/7#c"}
                return ([dict(bot, body=review.format_marker(sha, {"rows": [], "target": base}))
                         for sha in posted]
                        + [dict(bot, body=f"<!-- kodi-review skin sha={sha}@omega kdk=1 "
                                          "style=a -->") for sha in skins]
                        + [dict(bot, body=f"<!-- kodi-review addon sha={sha}@omega kdk=1 "
                                          "style=a -->") for sha in addons]
                        + [dict(bot, body=f"<!-- kodi-review sha={sha} -->", created_at=when)
                           for sha, when in summaries]
                        + [dict(bot, body=note) for note in notes])
            if path.endswith("/permission"):
                if access is None:
                    refusals.append(urllib.error.HTTPError(path, 404, "Not Found", Message(), None))
                    raise refusals[-1]
                return {"permission": access}
            if method == "GET":
                return comment
            return None
        review.changed_files.cache_clear()
        with mock.patch.object(review, "request", side_effect=reply), \
                mock.patch.object(review, "skin_build", return_value=build), \
                mock.patch.object(review, "addon_build", return_value=build), \
                mock.patch.object(review, "review_comes_soon", return_value=False), \
                mock.patch.dict(os.environ, {"COMMENT": asker, "FORK_PR": "7", "MODE": mode,
                                             "SOURCE": source, "FORCE": "1" if force else "",
                                             "FULL_ADDON": "1" if full else ""}), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as printed:
            try:
                review.cmd_trigger()
            except SystemExit as stop:
                if stop.code == review.SKIP_EXIT:
                    return calls, f"skipped: {printed.getvalue().strip()}"
                return calls, stop.code
            finally:
                self.printed = printed.getvalue()
                for refusal in refusals:
                    refusal.close()
        return calls, None

    def comment(self, body="@kodi-review review", url="https://api.github.com/repos/o/r/issues/7"):
        """Return a comment by a person on pull request 7."""
        return {"body": body, "issue_url": url, "user": {"login": "dev"}}

    def test_writer_mention_starts_and_is_acknowledged(self):
        """A writer's mention on this pull request starts and is acknowledged with a reaction."""
        calls, code = self.run_trigger(self.comment())
        self.assertIsNone(code)
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/comments/5/reactions"))

    def test_the_eyes_are_named_for_the_job_that_removes_them(self):
        """The eyes' path goes to the job's output; eyes GitHub refused leave it empty."""
        refused = urllib.error.HTTPError("u", 403, "Forbidden", Message(), None)
        self.addCleanup(refused.close)
        for kind, reply, wanted in (
                ("review", {"id": 9}, "eyes=pulls/comments/5/reactions/9\n"),
                ("issue", {"id": 9}, "eyes=issues/comments/5/reactions/9\n"),
                ("review", refused, "")):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "request", side_effect=[reply]), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                output = Path(tmp) / "output"
                output.touch()
                with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}):
                    review.mark_read({"kind": kind, "comment": "5"})
                self.assertEqual(output.read_text(), wanted)

    def test_review_ask_answered_by_a_later_summary_of_the_head_is_refused(self):
        """A review ask a later summary of the head answers gets its link; others run."""
        asked = dict(self.comment(), created_at="2026-12-17T14:50:00Z")
        calls, code = self.run_trigger(asked, summaries=[("a" * 40, "2026-12-17T14:55:00Z")])
        self.assertIn("is already posted: https://github.com/o/r/pull/7#c", str(code))
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/7/comments"))
        for summaries, force in (([("a" * 40, "2026-12-17T14:40:00Z")], False),
                                 ([("b" * 40, "2026-12-17T14:55:00Z")], False),
                                 ([("a" * 40, "2026-12-17T14:55:00Z")], True)):
            calls, code = self.run_trigger(asked, summaries=summaries, force=force)
            self.assertIsNone(code, summaries)
            self.assertEqual(calls[-1],
                             ("POST", f"/repos/{review.REPO}/issues/comments/5/reactions"))

    def test_a_core_review_ask_needs_new_code_and_another_asker_than_the_author(self):
        """Off draft anyone gets a first or failed review, reviewers new code; add-ons any ask."""
        old, head, title = "b" * 40, "a" * 40, "\n### Ready to merge\nFine."
        nothing, author = "No new code since my review of", "its author can't ask"
        for repo, asker, sha, text, same, draft, refusal in (
                ("xbmc/xbmc", "dev", old, title, False, False, None),
                ("xbmc/xbmc", "dev", old, title, True, False, nothing),
                ("xbmc/xbmc", "dev", head, title, False, False, nothing),
                ("xbmc/xbmc", "dev", head, "\nThe review did not finish.", False, False, None),
                ("xbmc/xbmc", "dev", old, title, False, True, None),
                ("xbmc/xbmc", "me", old, title, False, False, author),
                ("xbmc/xbmc", "me", old, "\nThe review did not finish.", False, False, None),
                ("xbmc/xbmc", "me", "", "", False, False, None),
                ("xbmc/xbmc", "me", "", "", False, True, review.DRAFT_STATE),
                ("xbmc/repo-scripts", "me", head, title, True, False, None)):
            said = [{"body": f"<!-- kodi-review sha={sha} -->{text}", "html_url": "https://u/c",
                     "created_at": "2026-12-17T14:40:00Z"}] if text else []
            pr = {"head": {"sha": head}, "user": {"login": "me"}, "draft": draft}
            ask = {"user": {"login": asker}, "created_at": "2026-12-17T14:50:00Z"}
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "summary_comments", return_value=said), \
                    mock.patch.object(review, "request", return_value=pr), \
                    mock.patch.object(review, "code_unchanged", return_value=same), \
                    mock.patch.object(review, "refuse", side_effect=SystemExit) as refuse, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                    contextlib.suppress(SystemExit):
                review.refuse_reviewed(ask, pr)
            case = (repo, asker, sha[:1], same, draft)
            self.assertEqual(refuse.called, refusal is not None, case)
            if refusal:
                self.assertIn(refusal, refuse.call_args.args[1], case)

    def test_an_addon_on_no_release_branch_gets_no_review(self):
        """Any review ask there is refused by naming the branch; other repos and asks aren't."""
        for repo, body, base, refused in (
                ("xbmc/repo-scripts", "@kodi-review", "master", True),
                ("xbmc/repo-scripts", "@kodi-review full", "leia", True),
                ("xbmc/repo-scripts", "@kodi-review", "omega", False),
                ("xbmc/repo-scripts", "@kodi-review why?", "master", False),
                ("xbmc/xbmc", "@kodi-review", "master", False)):
            mode = "answer" if "why" in body else "review"
            with mock.patch.object(review, "REPO", repo):
                calls, code = self.run_trigger(self.comment(body), base=base, mode=mode,
                                               full="full" in body)
            self.assertEqual(f"this one targets `{base}`" in str(code), refused, (repo, body, base))
            self.assertEqual(code is None, not refused, (repo, body, base))
            posted = ("POST", f"/repos/{repo}/issues/7/comments") in calls
            self.assertEqual(posted, refused, (repo, body, base))

    def test_review_ask_is_held_by_the_daily_limit(self):
        """In an auto review repo the daily limit holds a review ask; force skips it."""
        now = datetime.now(timezone.utc)
        asked = dict(self.comment(), created_at=f"{now:%Y-%m-%dT%H:%M:%SZ}")
        busy = [("b" * 40, f"{now - timedelta(hours=h):%Y-%m-%dT%H:%M:%SZ}")
                for h in range(1, review.ASK_LIMIT + 1)]
        for repo, summaries, force, held in (("xbmc/xbmc", busy, False, True),
                                             ("xbmc/xbmc", busy[1:], False, False),
                                             ("xbmc/xbmc", busy, True, False),
                                             ("o/r", busy, False, False)):
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "say_once") as said:
                code = self.run_trigger(asked, summaries=summaries, force=force)[1]
            self.assertEqual(said.called, held, (repo, len(summaries), force))
            if held:
                key, note = said.call_args.args
                self.assertTrue(key.startswith("limit until="), key)
                self.assertIn("I'll review the latest changes after", note)
                self.assertIn("reviews in the last day; the next waits until", str(code))
            else:
                self.assertIsNone(code, (repo, len(summaries), force))

    def test_a_held_ask_names_the_wait_its_new_code_has(self):
        """With a push waiting the ask is told its time and leaves the wait alone, else noted."""
        now = datetime.now(timezone.utc).isoformat()
        plain = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine."
        waits = review.wait_text("3 12 2026-12-25T02:01:24Z", asks=False)
        for box, said in ((waits, "I'll review the new code on my own after 02:01 UTC on "
                                  "December 25."),
                          (review.wait_text("draft"), "This is a draft. I'll review the new code "
                                                      "once it's marked ready."),
                          (review.wait_text("true"), None)):
            summaries = [{"created_at": now, "body": review.with_waiting(plain, box)}]
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "summary_comments",
                                      return_value=summaries * review.ASK_LIMIT), \
                    mock.patch.object(review, "say_once") as noted, \
                    mock.patch.object(review, "refuse", side_effect=SystemExit) as refused, \
                    self.assertRaises(SystemExit):
                review.hold_asked_review()
            key, text = refused.call_args.args
            self.assertEqual(noted.called, said is None)
            self.assertEqual(key.startswith("asks limit until="), said is not None)
            if said:
                self.assertEqual(text, "This pull request has had its 3 reviews for the day. "
                                       + said)

    def test_large_pull_request_is_refused(self):
        """Review or question over the size limit is refused; docs, Markdown and PO don't count."""
        large = [{"filename": "xbmc/a.cpp", "additions": review.SIZE_LIMIT, "deletions": 1}]
        with mock.patch.object(review, "recent_open_prs", return_value=[]):
            for mode, body in (("review", "@kodi-review review"), ("answer", "@kodi-review why?")):
                calls, code = self.run_trigger(self.comment(body), mode=mode, files=large)
                self.assertEqual(code, "skipped: This pull request changes 20,001 lines, over my "
                                       "limit of 20,000 for one run. Docs, Markdown and "
                                       "translations don't count.")
                self.assertIn(("POST", f"/repos/{review.REPO}/issues/7/comments"), calls)
        left_out = [{"filename": name, "additions": review.SIZE_LIMIT, "deletions": 0}
                    for name in ("docs/api.json", "README.md", "po/de.po")]
        self.assertEqual(self.run_trigger(self.comment(), files=left_out)[1], None)

    def test_large_change_that_may_carry_another_waits_for_its_own_lines(self):
        """A review or question over the limit goes on when another PR's files all sit in it."""
        large = [{"filename": "xbmc/a.cpp", "additions": review.SIZE_LIMIT, "deletions": 1}]
        for path, mode, body, stops in (("xbmc/a.cpp", "review", "@kodi-review", False),
                                        ("xbmc/b.cpp", "review", "@kodi-review", True),
                                        ("xbmc/a.cpp", "answer", "@kodi-review why?", False),
                                        ("xbmc/b.cpp", "answer", "@kodi-review why?", True)):
            other = {"number": 6, "headRefOid": "c" * 40, "commits": {"totalCount": 1},
                     "author": None, "files": {"nodes": [{"path": path}]}}
            with mock.patch.object(review, "recent_open_prs", return_value=[other]):
                code = self.run_trigger(self.comment(body), mode=mode, files=large)[1]
            self.assertEqual("over my limit" in str(code), stops, (path, mode))

    def test_reply_to_a_finding_passes_the_size_limit(self):
        """A reply under the bot's finding runs whatever the size, one under a person's doesn't."""
        for login, stops in ((review.BOT_LOGIN, False), ("dev", True)):
            above = {"user": {"login": login}, "body": "**Minor: Leak**"}
            with mock.patch.object(review, "change_refusal", return_value="Too large."), \
                    mock.patch.object(review, "fetch_comment", return_value=above), \
                    mock.patch.object(review, "refuse") as refused:
                review.check_limits({"in_reply_to_id": 4}, "answer")
            self.assertEqual(refused.called, stops, login)

    def test_own_commits_over_the_limit_get_the_size_note(self):
        """Lines left after the carried commits count; over the limit a push or an ask is told."""
        diff = "diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n@@ -1 +1,{1} @@\n" + "+x\n" * 3
        text = diff.format("a.cpp", 3) + diff.format("docs/a.md", 3)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as printed:
            (Path(tmp) / "full.diff").write_text(text)
            review.cmd_oversize()
            self.assertEqual(printed.getvalue(), "")
            with mock.patch.object(review, "SIZE_LIMIT", 2):
                review.cmd_oversize()
            self.assertEqual(printed.getvalue(), "3\n")
        for source, carried, start in (("push", {"pr": 6, "commits": 1}, "No automatic review. "
                                        "This pull request's own commits change 20,001 lines"),
                                       ("", None, "This pull request changes 20,001 lines")):
            with mock.patch.object(review, "load_facts", return_value={"carried": carried}), \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.object(review, "tell") as told, \
                    mock.patch.object(sys, "argv", ["review.py", "too-large", "20001"]), \
                    mock.patch.dict(os.environ, {"SOURCE": source}):
                review.cmd_too_large()
            key, text = (said if source else told).call_args.args
            self.assertEqual(key, "size")
            self.assertTrue(text.startswith(start), text)
            self.assertFalse((told if source else said).called)

    def test_anything_but_review_is_a_question(self):
        """Only a comment opening with the mention and review or nothing asks for a review."""
        for body, mode in (("@kodi-review: Review again", "review"),
                           ("@kodi-review reviewed this?", "answer"),
                           ("Hey @kodi-review, is the lock needed?", "answer"),
                           ("@kodi-review", "review"),
                           ("@kodi-review!", "review"),
                           ("> Quoted.\n\n@kodi-review", "review"),
                           ("Thanks @kodi-review", "answer"),
                           ("cc @kodi-review", "answer"),
                           ("Thanks @kodi-review format", "answer")):
            other = "answer" if mode == "review" else "review"
            self.assertIsNone(self.run_trigger(self.comment(body=body), mode=mode)[1], body)
            calls, code = self.run_trigger(self.comment(body=body), mode=other)
            self.assertTrue(code, body)
            self.assertNotIn("POST", [method for method, _ in calls])

    def test_commits_alone_asks_for_the_commits_check(self):
        """Commit or commits alone asks for the commits check; more, or format, is a question."""
        for body, mode in (("@kodi-review commits", "format"),
                           ("@kodi-review: Commit.", "format"),
                           ("@kodi-review commits look odd", "answer"),
                           ("@kodi-review format", "answer"),
                           ("@kodi-review clang-format", "answer")):
            self.assertIsNone(self.run_trigger(self.comment(body=body), mode=mode)[1], body)

    def test_feedback_reads_as_the_relay_reads_it(self):
        """Feedback opening a line is the command below no other one; mid-line it asks."""
        for body, asked in (("@kodi-review feedback the keys are public", "feedback"),
                            ("@kodi-review feedback\nthe keys are public", "feedback"),
                            ("Fixed.\r\n\r\n@kodi-review feedback question 1: no", "feedback"),
                            ("Thanks @kodi-review.\n@kodi-review: feedback wrong", "feedback"),
                            ("Fixed.\n\n@kodi-review commits", "answer"),
                            ("Fixed.\n\n@kodi-review", "answer"),
                            ("@kodi-review thanks!\n@kodi-review feedback wrong", "feedback"),
                            ("@kodi-review review\n@kodi-review feedback wrong", "review"),
                            ("Why?\n> @kodi-review feedback x\n`@kodi-review feedback` "
                             "@kodi-review", "answer"),
                            ("About this, @kodi-review feedback wrong", "answer")):
            said = review.spoken(body)
            self.assertEqual(review.asked_command(said, review.BOT_MENTION.search(said)), asked,
                             body)

    def test_feedback_text_starts_at_the_command_the_asker_wrote(self):
        """A command in code, a quote or an HTML comment above the asker's own is passed over."""
        old = "@kodi-review feedback old"
        for above in (f"```\n{old}\n```\n", f"> {old}\n\n", f"<!--\n{old}\n-->\n",
                      f"<!-- {old} --> ", f"See `{old}`.\r\n\r\n", "Fixed.\n"):
            body = f"{above}@kodi-review feedback: question 1: no.\n\n```\nlog\n```\n"
            self.assertEqual(review.command_text(body), "question 1: no.\n\n```\nlog\n```", above)
        self.assertEqual(review.command_text("@kodi-review feedback\n> Is it?\nNo"), "> Is it?\nNo")
        self.assertEqual(review.command_text("@kodi-review feedback."), "")

    def test_anyone_may_ask_for_help_and_gets_no_reaction(self):
        """Help alone after the mention asks for the command list, from anyone, with no 👀."""
        for body in ("@kodi-review help", "@kodi-review: Help?"):
            calls, code = self.run_trigger(self.comment(body=body), access="none", mode="help")
            self.assertIsNone(code, body)
            self.assertNotIn("POST", [method for method, _ in calls])
            self.assertFalse(any(path.endswith("/permission") for _, path in calls))
        self.assertTrue(self.run_trigger(self.comment(body="@kodi-review help me"),
                                         mode="help")[1])

    def test_help_is_posted_where_it_was_asked(self):
        """The command list replies in a line comment's thread, or in the conversation."""
        body = review.HELP_FILE.read_text().strip()
        for asker, path in (("review/5", f"/repos/{review.REPO}/pulls/7/comments/5/replies"),
                            ("issue/5", f"/repos/{review.REPO}/issues/7/comments")):
            with mock.patch.object(review, "request") as req, \
                    mock.patch.dict(os.environ, {"COMMENT": asker, "FORK_PR": "7"}):
                review.cmd_help()
            self.assertEqual([c.args for c in req.call_args_list], [("POST", path, {"body": body})])

    def test_skin_repos_get_their_own_command_list(self):
        """On a skin repository help lists only what runs there, with the skin asks linked."""
        body = review.SKIN_HELP_FILE.read_text().strip()
        self.assertNotIn("format", body)
        self.assertIn("#skin-check)", body)
        with mock.patch.object(review, "REPO", "xbmc/repo-skins"), \
                mock.patch.object(review, "request") as req, \
                mock.patch.dict(os.environ, {"COMMENT": "issue/5", "FORK_PR": "497"}):
            review.cmd_help()
        self.assertEqual(req.call_args.args,
                         ("POST", "/repos/xbmc/repo-skins/issues/497/comments", {"body": body}))

    def test_anyone_may_ask_for_formatting_once_per_head(self):
        """A commits request needs no write access, and is refused once the head has its check."""
        calls, code = self.run_trigger(self.comment(body="@kodi-review commits"), access="none",
                                       mode="format", posted=["b" * 40])
        self.assertIsNone(code)
        self.assertFalse(any(path.endswith("/permission") for _, path in calls))
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/comments/5/reactions"))
        calls, code = self.run_trigger(self.comment(body="@kodi-review commits"), access="none",
                                       mode="format", posted=["a" * 40])
        self.assertIn("already posted: https://github.com/o/r/pull/7#c", str(code))
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/7/comments"))

    def test_anyone_may_ask_where_the_review_stands(self):
        """Status alone asks where the review stands, from anyone, with no 👀; not in skin repos."""
        for body in ("@kodi-review status", "@kodi-review: Status?"):
            calls, code = self.run_trigger(self.comment(body=body), access="none", mode="status")
            self.assertIsNone(code, body)
            self.assertNotIn("POST", [method for method, _ in calls])
            self.assertFalse(any(path.endswith("/permission") for _, path in calls))
        self.assertTrue(self.run_trigger(self.comment(body="@kodi-review status of the lock"),
                                         mode="status")[1])
        with mock.patch.object(review, "REPO", "xbmc/repo-skins"):
            code = self.run_trigger(self.comment(body="@kodi-review status"), mode="refuse")[1]
        self.assertEqual(code, 0)

    def test_anyone_may_ask_for_the_skin_check_once_per_head(self):
        """A skin ask needs no write access, and is refused once the head has its skin check."""
        ask = self.comment(body="@kodi-review skin")
        calls, code = self.run_trigger(ask, access="none", mode="skin", skins=["b" * 40])
        self.assertIsNone(code)
        self.assertFalse(any(path.endswith("/permission") for _, path in calls))
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/comments/5/reactions"))
        calls, code = self.run_trigger(ask, access="none", mode="skin", skins=["a" * 40])
        self.assertIn("Already checked at `aaaaaaaaaaaa`", str(code))
        link = self.comment(body="@kodi-review skin https://github.com/o/skin.x/tree/v1")
        calls, code = self.run_trigger(link, access="none", mode="skin", source="issue")
        self.assertIsNone(code)
        self.assertFalse(any(path.endswith("/pulls/7") for _, path in calls))

    def test_new_kdk_or_skin_check_lets_a_head_be_checked_again(self):
        """A head already checked runs again once the kdk or skin.py in the marker differs."""
        ask = self.comment(body="@kodi-review skin")
        for build in ("kdk=2 style=a", "kdk=1 style=b"):
            code = self.run_trigger(ask, access="none", mode="skin", skins=["a" * 40],
                                    build=build)[1]
            self.assertIsNone(code, build)

    def test_skin_again_needs_write_access_and_skips_nothing(self):
        """Again on the asking line, before or after a link, rechecks a head for writers only."""
        for body in ("@kodi-review skin again", "@kodi-review skin again https://x.org/s.zip",
                     "@kodi-review skin https://x.org/s.zip again"):
            ask = self.comment(body=body)
            calls, code = self.run_trigger(ask, mode="skin", skins=["a" * 40])
            self.assertIsNone(code, body)
            self.assertFalse(any(path.endswith("/pulls/7") for _, path in calls))
            calls, code = self.run_trigger(ask, access="none", mode="skin", skins=["a" * 40])
            self.assertIn("needs write access", str(code))
        later = self.comment(body="@kodi-review skin\nI'll ask again after the fix.")
        calls, code = self.run_trigger(later, access="none", mode="skin", skins=["a" * 40])
        self.assertIn("Already checked", str(code))

    def test_asks_again(self):
        """Only again on the line of the first mention the comment says counts."""
        cases = {"@kodi-review skin again": True,
                 "@kodi-review skin https://github.com/o/r AGAIN": True,
                 "@kodi-review skin\nagain": False,
                 "> @kodi-review skin again\n\n@kodi-review skin": False,
                 "@kodi-review skin `again`": False,
                 "@kodi-review skin against it": False}
        for body, expected in cases.items():
            self.assertEqual(review.asks_again(body), expected, body)

    def test_skin_build_names_the_vendored_kdk(self):
        """The build names the vendored wheel's kdk version and a short hash of skin.py."""
        wheel = next((Path(review.__file__).parent / "vendor" / "kdk").glob("kdk-*.whl"))
        self.assertRegex(review.skin_build(),
                         rf"^kdk={re.escape(wheel.name.split('-')[1])} style=[0-9a-f]{{12}}$")

    def test_skin_repos_take_only_the_skin_check_and_help(self):
        """On a skin repository a review or commits ask is refused and told why, even a writer's."""
        with mock.patch.object(review, "REPO", "xbmc/repo-skins"):
            for body, mode in (("@kodi-review", "review"), ("@kodi-review commits", "format")):
                calls, code = self.run_trigger(self.comment(body=body), mode=mode)
                self.assertIn("Only `@kodi-review skin`", str(code))
                self.assertEqual(calls[-1], ("POST", "/repos/xbmc/repo-skins/issues/7/comments"))
            for body, mode in (("@kodi-review skin", "skin"), ("@kodi-review help", "help")):
                self.assertIsNone(self.run_trigger(self.comment(body=body), mode=mode)[1], body)

    def test_script_repos_refuse_the_commits_and_skin_checks(self):
        """Repo-scripts refuses commits and skin asks, and a non-writer's review or question."""
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"):
            for body, mode in (("@kodi-review commits", "format"), ("@kodi-review skin", "skin")):
                calls, code = self.run_trigger(self.comment(body=body), mode=mode)
                self.assertIn("don't run on this repository", str(code))
                self.assertEqual(calls[-1], ("POST", "/repos/xbmc/repo-scripts/issues/7/comments"))
            for body, mode in (("@kodi-review", "review"), ("@kodi-review addon", "addon"),
                               ("@kodi-review what does this do?", "answer"),
                               ("@kodi-review help", "help")):
                self.assertIsNone(self.run_trigger(self.comment(body=body), mode=mode)[1], body)
            for body, mode, said in (("@kodi-review", "review", "Reviews need write access"),
                                     ("@kodi-review why?", "answer", "Questions need write")):
                code = self.run_trigger(self.comment(body=body), access="read", mode=mode)[1]
                self.assertIn(said, str(code))

    def test_anyone_may_ask_for_the_addon_check_once_per_head(self):
        """Addon ask needs no write access, stops at a checked head and base; again needs write."""
        ask = self.comment(body="@kodi-review addon")
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"):
            calls, code = self.run_trigger(ask, access="none", mode="addon", addons=["b" * 40])
            self.assertIsNone(code)
            self.assertFalse(any(path.endswith("/permission") for _, path in calls))
            code = self.run_trigger(ask, access="none", mode="addon", addons=["a" * 40])[1]
            self.assertIn("Already checked at `aaaaaaaaaaaa`", str(code))
            self.assertIsNone(self.run_trigger(ask, access="none", mode="addon", addons=["a" * 40],
                                               base="piers")[1])
            again = self.comment(body="@kodi-review addon again")
            self.assertIsNone(self.run_trigger(again, mode="addon", addons=["a" * 40])[1])
            code = self.run_trigger(again, access="none", mode="addon", addons=["a" * 40])[1]
            self.assertIn("`addon again` needs write access", str(code))

    def test_addon_ask_elsewhere_is_refused(self):
        """An addon ask outside the add-on repos, refused by the relay, is told where it runs."""
        with mock.patch.object(review, "tell") as tell:
            code = self.run_trigger(self.comment(body="@kodi-review addon"), mode="refuse")[1]
        self.assertEqual(code, 0)
        self.assertEqual(tell.call_args.args,
                         ("addon-repo",
                          "The add-on check runs on repo-scripts and repo-plugins pull requests."))

    def test_full_ask_runs_as_a_full_review_for_writers_on_addon_repos(self):
        """Full ask runs as a full review, needs write access, is refused off add-on repos."""
        ask = self.comment(body="@kodi-review full")
        with mock.patch.object(review, "REPO", "xbmc/repo-plugins"):
            self.assertIsNone(self.run_trigger(ask, full=True)[1])
            self.assertIn("not review", str(self.run_trigger(ask)[1]))
            self.assertIn("not review", str(self.run_trigger(self.comment(body="@kodi-review"),
                                                             full=True)[1]))
            code = self.run_trigger(ask, access="read", full=True)[1]
            self.assertIn("Reviews need write access", str(code))
        with mock.patch.object(review, "tell") as tell:
            self.assertEqual(self.run_trigger(ask, mode="refuse")[1], 0)
        self.assertEqual(tell.call_args.args[0], "full-repo")

    def test_addon_repos_get_their_own_command_list(self):
        """On the add-on repos help lists only what runs there, the addon ask linked."""
        body = review.ADDON_HELP_FILE.read_text().strip()
        self.assertNotIn("`@kodi-review skin", body)
        self.assertIn("#add-on-check)", body)
        for repo in ("xbmc/repo-scripts", "xbmc/repo-plugins"):
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "request") as req, \
                    mock.patch.dict(os.environ, {"COMMENT": "issue/5", "FORK_PR": "2963"}):
                review.cmd_help()
            self.assertEqual(req.call_args.args,
                             ("POST", f"/repos/{repo}/issues/2963/comments", {"body": body}))

    def test_line_comment_is_read_from_pulls(self):
        """A line comment is read from the pull request comments and passes."""
        comment = {"body": "@KODI-REVIEW why?", "user": {"login": "dev"},
                   "pull_request_url": "https://api.github.com/repos/o/r/pulls/7"}
        calls, code = self.run_trigger(comment, asker="review/6", mode="answer")
        self.assertIsNone(code)
        self.assertEqual(calls[0], ("GET", f"/repos/{review.REPO}/pulls/comments/6"))

    def test_refused(self):
        """No mention, a quoted or code one, another PR or a bad id is refused in silence."""
        cases = [(self.comment(body="thanks @kodi-reviewer"), "issue/5"),
                 (self.comment(body="> @kodi-review review\n\nAgreed."), "issue/5"),
                 (self.comment(body="Type `@kodi-review review`."), "issue/5"),
                 (self.comment(body="```\n@kodi-review\n```"), "issue/5"),
                 (self.comment(url="https://api.github.com/repos/o/r/issues/17"), "issue/5"),
                 (self.comment(), "issue/5; rm")]
        for comment, asker in cases:
            calls, code = self.run_trigger(comment, asker=asker)
            self.assertTrue(code, asker)
            self.assertNotIn("POST", [method for method, _ in calls])

    def test_low_access_is_told_why_once(self):
        """A review or question without write access gets the reason once, then a 😕 reaction."""
        for access, asked, words in ((None, "@kodi-review", "Reviews need"),
                                     ("read", "@kodi-review why?", "Questions need")):
            calls, code = self.run_trigger(self.comment(body=asked), access,
                                           mode="review" if asked == "@kodi-review" else "answer")
            self.assertIn(f"{words} write access", str(code))
            self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/7/comments"))
        calls, code = self.run_trigger(self.comment(), "read", told=["access review"])
        self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/comments/5/reactions"))

    def test_forced_run_takes_the_ask_without_write_access(self):
        """A forced hand dispatch runs a reader's review or addon again ask and reacts with 👀."""
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"):
            for body, mode in (("@kodi-review", "review"), ("@kodi-review addon again", "addon")):
                calls, code = self.run_trigger(self.comment(body=body), access="read", mode=mode,
                                               addons=["a" * 40], force=True)
                self.assertIsNone(code, body)
                self.assertFalse(any(path.endswith("/permission") for _, path in calls))
                self.assertEqual(calls[-1],
                                 ("POST", "/repos/xbmc/repo-scripts/issues/comments/5/reactions"))

    def test_the_owner_asks_without_write_access_or_a_daily_limit(self):
        """The bot's owner gets a review, an answer or a reply read anywhere; a namesake doesn't."""
        now = datetime.now(timezone.utc)
        asked = f"{now:%Y-%m-%dT%H:%M:%SZ}"
        busy = [("a" * 40, f"{now - timedelta(hours=h):%Y-%m-%dT%H:%M:%SZ}")
                for h in range(1, review.RECHECK_LIMIT + 1)]
        under = {"pull_request_url": "https://api.github.com/repos/o/r/pulls/7",
                 "in_reply_to_id": 4}
        finding = {"id": 4, "body": "**Minor: A**", "user": {"login": review.BOT_LOGIN}}
        said = [finding, *(dict(finding, id=n, body="It stands.", in_reply_to_id=4)
                           for n in range(10, 10 + review.AUTHOR_ANSWERS))]
        for repo in ("xbmc/xbmc", "xbmc/repo-scripts"):
            for body, mode, asker, source in (("@kodi-review", "review", "issue/5", "mention"),
                                              ("@kodi-review why?", "answer", "issue/5", "mention"),
                                              ("It can't happen.", "answer", "review/5", "reply")):
                for number, runs in ((42, True), (43, False)):
                    ask = dict(self.comment(body=body), created_at=asked,
                               user={"login": "me", "id": number}, **under)
                    with mock.patch.object(review, "REPO", repo), \
                            mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER_ID": "42"}):
                        code = self.run_trigger(ask, "read", asker=asker, mode=mode, source=source,
                                                summaries=busy, inline=said)[1]
                    self.assertEqual(code is None, runs, (repo, body, number, code))

    def test_the_owners_ask_a_later_summary_answers_is_refused(self):
        """An owner's ask that waited behind a review of the same head doesn't start another."""
        ask = dict(self.comment(), created_at="2026-12-17T14:50:00Z",
                   user={"login": "me", "id": 42})
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER_ID": "42"}):
            code = self.run_trigger(ask, summaries=[("a" * 40, "2026-12-17T14:55:00Z")])[1]
        self.assertIn("is already posted", str(code))

    def test_low_access_reply_under_a_finding_is_not_told(self):
        """A reply without a mention ends in silence from anyone but a writer or the author."""
        reply = {"body": "Fixed.", "pull_request_url": "https://api.github.com/repos/o/r/pulls/7",
                 "user": {"login": "dev"}, "in_reply_to_id": 4}
        finding = {"id": 4, "body": "**Minor: A**", "user": {"login": review.BOT_LOGIN}}
        calls, code = self.run_trigger(reply, "read", asker="review/5", mode="answer",
                                       source="reply", inline=[finding])
        self.assertIn("that needs write access", str(code))
        self.assertNotIn("POST", [method for method, _ in calls])

    def test_an_author_without_access_is_answered_under_an_open_finding(self):
        """An author's reply under an open finding runs up to the limit, unless a label stops it."""
        bot = {"login": review.BOT_LOGIN, "type": "Bot"}
        finding = {"id": 4, "user": bot, "body": "**Minor: A**"}
        fixed = dict(finding, body="**Fixed in `abc`.**\n\n**Minor: A**")
        said = [{"id": n, "in_reply_to_id": 4, "user": bot, "body": "It stands."}
                for n in range(10, 10 + review.AUTHOR_ANSWERS)]
        logged = dict(said[0], id=20, body=f"{review.LOGGED_MARK}12 -->\nThanks.")
        failed = dict(said[0], id=21, body=review.NO_CHECK)
        head, older = ([(sha * 40, "2026-12-17T14:55:00Z")] for sha in "ab")
        for login, summaries, inline, runs in (("me", head, [finding], True),
                                               ("me", head, [finding, *said[1:], logged], True),
                                               ("me", head, [finding, *said[1:], failed], True),
                                               ("me", head, [finding, *said], False),
                                               ("me", older, [finding], True),
                                               ("me", older, [finding, *said], False),
                                               ("me", head, [fixed], False),
                                               ("dev", head, [finding], False)):
            reply = {"body": "It predates this.", "in_reply_to_id": 4, "user": {"login": login},
                     "pull_request_url": "https://api.github.com/repos/o/r/pulls/7"}
            for source, body in (("reply", reply["body"]), ("mention", "@kodi-review why?")):
                with mock.patch.object(review, "answered_finding", return_value=finding):
                    code = self.run_trigger(dict(reply, body=body), "read", asker="review/5",
                                            mode="answer", source=source, summaries=summaries,
                                            inline=inline)[1]
                self.assertEqual(code is None, runs, (login, summaries, len(inline), source))
        with mock.patch.object(review, "answered_finding", return_value=finding):
            code = self.run_trigger(dict(reply, body="@kodi-review why?", user={"login": "me"}),
                                    "read", asker="review/5", mode="answer", summaries=head,
                                    inline=[finding], labels=["Don't merge"])[1]
        self.assertIn("Questions need write access", str(code))

    def test_a_refused_question_names_the_waiting_review(self):
        """A refused question says the review is queued only while a note shows it waiting."""
        until = datetime.now(timezone.utc) - timedelta(minutes=5)
        note = f"{review.QUEUED_MARKER}until={until:%Y-%m-%dT%H:%M:%SZ} -->\nQueued."
        for notes, told in (([note], True), ([], False)):
            code = self.run_trigger(self.comment(body="@kodi-review how long?"), "read",
                                    mode="answer", notes=notes)[1]
            self.assertIn("Questions need write access", str(code))
            self.assertEqual(review.QUEUED_NOTE in str(code), told)

    def test_relay_refusals_pass_once_told_why(self):
        """A relay refusal passes once told: closed, not a pull request, or no write access."""
        cases = (({"state": "closed", "pull_request": {}}, "write", "This is closed"),
                 ({"state": "open"}, "write", "I only run on pull requests"),
                 ({"state": "open", "pull_request": {}}, "none", "Reviews need write access"))
        for thread, access, reason in cases:
            calls, code = self.run_trigger(self.comment(), access, mode="refuse", thread=thread)
            self.assertEqual(code, 0)
            self.assertIn(reason, self.printed)
            self.assertEqual(calls[-1], ("POST", f"/repos/{review.REPO}/issues/7/comments"))

    def test_relay_refusal_with_nothing_to_refuse_fails(self):
        """A relay refusal fails, telling no one, when the trigger finds nothing to refuse."""
        calls, code = self.run_trigger(self.comment(), mode="refuse")
        self.assertIn("finds nothing to refuse", str(code))
        self.assertNotIn("POST", [method for method, _ in calls])

    def test_relay_refusal_not_told_fails(self):
        """A relay refusal whose reason could not be posted fails the run."""
        with mock.patch.object(review, "tell", side_effect=urllib.error.URLError("down")):
            _, code = self.run_trigger(self.comment(), mode="refuse",
                                       thread={"state": "closed", "pull_request": {}})
        self.assertIn("Could not tell the asker", str(code))
        self.assertIn("This is closed", str(code))

    def test_tell_quotes_the_ask_or_replies_in_its_thread(self):
        """The reason replies inline, or in the conversation under the ask's unlinked first line."""
        ask = {"body": "@kodi-review review @someone\nmore", "user": {"login": "dev"}}
        for asker, path in (("issue/5", f"/repos/{review.REPO}/issues/7/comments"),
                            ("review/5", f"/repos/{review.REPO}/pulls/7/comments/5/replies")):
            with mock.patch.object(review, "request", return_value=[]) as req, \
                    mock.patch.object(review, "fetch_comment", return_value=ask), \
                    mock.patch.dict(os.environ, {"COMMENT": asker, "FORK_PR": "7"}):
                review.tell("access review", "Reviews need write access.")
            method, posted, body = req.call_args.args
            self.assertEqual((method, posted), ("POST", path))
            self.assertTrue(body["body"].startswith("<!-- kodi-review refused access review -->"))
            self.assertTrue(body["body"].endswith("Reviews need write access."))
            self.assertNotIn("@someone", body["body"])

    def test_first_words_skip_the_quote_a_comment_opens_with(self):
        """The quoted ask is the asker's first own line, not the lines they quote above it."""
        for body, words in (("> <!-- kodi-review refused queued until=x -->\n> Queued.\n\n"
                             "ok, how long?\nThanks", "ok, how long?"),
                            ("@kodi-review why?\n> quoted", "@kodi-review why?"), ("", "")):
            self.assertEqual(review.first_words(body), words)

    def test_deleted_comment(self):
        """A deleted comment ends the run with a message, not a traceback."""
        calls, code = self.run_trigger(None)
        self.assertEqual(code, "skipped: The comment that asked for this run has been deleted.")
        self.assertEqual(calls, [("GET", f"/repos/{review.REPO}/issues/comments/5")])


class StateTests(unittest.TestCase):
    """Telling an asker where the review stands."""

    def state(self, *comments, eyes=False, draft=False, head="a", repo="xbmc/xbmc", ask=""):
        """Run the command over comment bodies with times; return the told key and text."""
        posted = [{"user": {"type": "Bot"}, "body": body, "created_at": when}
                  for body, when in comments]
        up = [{"user": {"login": review.BOT_LOGIN}}] if eyes else []
        with mock.patch.object(review, "paged",
                               side_effect=lambda path: up if "reactions" in path else posted), \
                mock.patch.object(review, "request", return_value={
                    "head": {"sha": head * 40}, "draft": draft}), \
                mock.patch.object(review, "code_unchanged", return_value=False), \
                mock.patch.object(review, "needs_ask", return_value=ask), \
                mock.patch.object(review, "REPO", repo), \
                mock.patch.object(review, "tell") as told, \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            review.cmd_state()
        return told.call_args.args

    def note(self, kind, hours):
        """Return a limit or queued note due that many hours from now, posted long ago."""
        due = datetime.now(timezone.utc) + timedelta(hours=hours)
        return (f"<!-- kodi-review refused {kind} until={due:%Y-%m-%dT%H:%M:%SZ} -->\nNote.",
                "2026-12-01T00:00:00Z")

    def test_a_running_or_waiting_review_is_named_without_a_time_it_can_miss(self):
        """Only the daily limit gives a time; a queued review never does."""
        done = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
                "2026-12-02T00:00:00Z")
        self.assertEqual(self.state(done, eyes=True),
                         ("status running aaaaaaaaaaaa", review.RUNNING_STATE))
        self.assertEqual(self.state(done, self.note("queued", -1)),
                         ("status queued aaaaaaaaaaaa", review.QUEUED_NOTE))
        self.assertNotRegex(review.QUEUED_NOTE, r"\d|hour|day")
        note = self.note("limit", 5)
        box = review.LIMIT_WAIT.format(place="pull request", count="3 reviews", time="14:52",
                                       day="December 25",
                                       until=review.LIMIT_UNTIL.findall(note[0])[0])
        for comments in ((done, note), ((review.with_waiting(done[0], box), done[1]),)):
            key, text = self.state(*comments)
            self.assertTrue(key.startswith("status limit 2"), key)
            self.assertRegex(text, r"^This pull request has had its 3 reviews for the day\. The "
                                   r"next one starts after \d\d:\d\d UTC on \w+ \d+\.$")
        self.assertIn("This add-on has had its 2 re-reviews",
                      self.state(self.note("limit", 5), repo="xbmc/repo-scripts")[1])
        self.assertEqual(self.state(self.note("limit", -1))[1], review.QUEUED_NOTE)

    def test_a_first_review_held_for_its_authors_other_addons_repeats_its_note(self):
        """The note is the answer while it holds; a review someone asked for meanwhile ends it."""
        note, at = self.note("limit", 30)
        text = review.SUBMIT_NOTE.format(time="18:46", day="January 2", others="PR 1")
        held = (note.replace("Note.", text), at)
        self.assertEqual(self.state(held, repo="xbmc/repo-scripts")[1], text)
        done = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
                "2026-12-02T00:00:00Z")
        key, _ = self.state(held, done, repo="xbmc/repo-scripts")
        self.assertEqual(key, "status reviewed aaaaaaaaaaaa")

    def test_an_old_or_answered_note_no_longer_waits(self):
        """A note due before the last review, or long past every restart, waits no more."""
        now = datetime.now(timezone.utc)
        done = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
                f"{now:%Y-%m-%dT%H:%M:%SZ}")
        reviewed = ("status reviewed aaaaaaaaaaaa",
                    review.REVIEWED_STATE.format("a" * 12) + review.NEXT_PUSH_STATE)
        self.assertEqual(self.state(self.note("queued", -1), done), reviewed)
        self.assertEqual(self.state(self.note("queued", -7)),
                         ("status unreviewed none", review.UNREVIEWED_STATE))

    def test_with_nothing_waiting_it_says_how_far_the_review_reached(self):
        """A held push repeats its note; else the last reviewed commit or the draft is named."""
        done = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
                "2026-12-02T00:00:00Z")
        held = (f"{review.HELD_MARKER}sha=abc -->\nNo automatic review.", "2026-12-03T00:00:00Z")
        self.assertEqual(self.state(done, held, head="b")[1], "No automatic review.")
        self.assertEqual(self.state(held, done, head="b")[1],
                         review.BEHIND_STATE.format("a" * 12))
        said = review.wait_text(LONGER)
        boxed = (review.with_waiting(done[0], said), done[1])
        self.assertEqual(self.state(boxed, head="b"),
                         ("status waiting aaaaaaaaaaaa", review.WAITING_STATE.format(
                             "a" * 12, said.removeprefix(review.PUSH_LEAD))))
        self.assertEqual(self.state(done, draft=True)[1], review.REVIEWED_STATE.format("a" * 12))
        self.assertEqual(self.state(done, head="b", draft=True)[1], review.DRAFT_STATE)

    def test_a_review_only_an_ask_starts_is_never_promised(self):
        """Such a pull request's note or box is repeated, a draft's too; no push is said to help."""
        done = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.",
                "2026-12-02T00:00:00Z")
        note = (f"{review.UNASKED_MARKER}\nNo automatic review. {review.UNASKED_LARGE}",
                "2026-12-01T00:00:00Z")
        self.assertEqual(self.state(note),
                         ("status held none", f"No automatic review. {review.UNASKED_LARGE}"))
        text = f"{review.UNASKED_LARGE} {review.UNASKED_MARK}"
        boxed = (review.with_waiting(done[0], f"{review.PUSH_LEAD}{text}"), done[1])
        for draft in (False, True):
            self.assertEqual(self.state(boxed, head="b", draft=draft)[1],
                             review.WAITING_STATE.format("a" * 12, text))
        self.assertEqual(self.state(done, ask="Large.")[1], review.REVIEWED_STATE.format("a" * 12))


class AnswerTests(unittest.TestCase):
    """Preparing a question and posting its answer."""

    def setUp(self):
        """Run each test in an empty directory."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, cwd)

    def line_comment(self, cid, login, body, kind="User", reply_to=None):
        """Return a review comment shaped like the REST pulls comments."""
        return {"id": cid, "in_reply_to_id": reply_to, "body": body, "path": "a.cpp", "line": 4,
                "created_at": f"2026-10-07T10:00:{cid:02d}Z",
                "user": {"login": login, "type": kind}}

    def test_question_in_finding_thread(self):
        """A question in the bot's open finding thread names that finding and carries the thread."""
        finding = self.line_comment(1, "kodi-review[bot]", "**Minor: Leak**\n\nDetail.", "Bot")
        asked = self.line_comment(3, "dev", "@kodi-review is this intended?", reply_to=1)
        other = self.line_comment(2, "author", "It is freed later.", reply_to=1)
        with mock.patch.object(review, "request", return_value=asked), \
                mock.patch.object(review, "paged", return_value=[asked, finding, other]), \
                mock.patch.dict(os.environ, {"COMMENT": "review/3", "FORK_PR": "7"}):
            review.cmd_question()
        self.assertEqual(self.saved_question(), {
            "kind": "review", "comment": 3, "finding": 1, "asker": "dev", "team": True,
            "quote": "@kodi-review is this intended?", "left": None})
        text = Path(".kodi-review-run/question.md").read_text()
        self.assertIn("Its first comment is your finding", text)
        self.assertNotIn("# Reply 1", text)
        self.assertLess(text.index("**Minor: Leak**"), text.index("It is freed later."))

    def saved_question(self):
        """Return the data saved for the run's only question."""
        [saved] = json.loads(Path(".kodi-review-run/question.json").read_text())
        return saved

    def test_replies_in_several_threads_are_numbered_and_one_thread_is_one_question(self):
        """Each thread's replies make one numbered question; its newest reply gets the answer."""
        bot = "kodi-review[bot]"
        said = [self.line_comment(1, bot, "**Minor: Leak**\n\nDetail.", "Bot"),
                self.line_comment(2, bot, "**Moderate: Race**\n\nDetail.", "Bot"),
                self.line_comment(5, "dev", "The race is real.", reply_to=2),
                self.line_comment(3, "x", "Hm.\n# Reply 2\n\nReply from dev:", reply_to=1),
                self.line_comment(4, "dev", "Freed in the caller.", reply_to=1),
                self.line_comment(6, "dev", "And in the destructor.", reply_to=1)]
        env = {"COMMENT": "review/4 review/5 review/6 review/7", "FORK_PR": "7",
               "SOURCE": "reply", "HEAD_SHA": "b" * 40}
        with mock.patch.object(review, "paged", return_value=said) as paged, \
                mock.patch.object(review, "review_due", return_value=True) as due, \
                mock.patch.dict(os.environ, env):
            review.cmd_question()
        self.assertEqual((paged.call_count, due.call_count), (1, 1))
        saved = json.loads(Path(".kodi-review-run/question.json").read_text())
        self.assertEqual([(s["comment"], s["finding"]) for s in saved], [(6, 1), (5, 2)])
        first, second = Path(".kodi-review-run/question.md").read_text().split("\n# Reply 2\n")
        self.assertIn("Hm.\n> # Reply 2\n", first)
        self.assertTrue(first.startswith("# Reply 1\n\nReply from dev, not mentioning you:\n\n"
                                         "Freed in the caller.\n\nAnd in the destructor.\n\n"))
        self.assertNotIn("Race", first)
        self.assertNotIn("Leak", second)

    def test_the_answer_task_wraps_the_schema_only_for_several_questions(self):
        """One question keeps the answer's own schema; several get a numbered list of it."""
        plain = json.loads(Path(review.__file__).with_name("answer.json").read_text())
        Path(".kodi-review-run").mkdir()
        for count in (1, 3):
            Path(".kodi-review-run/question.json").write_text(json.dumps([{}] * count))
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                review.cmd_answer_task()
            lines = dict(line.split("=", 1) for line in out.getvalue().splitlines())
            schema = json.loads(lines["schema"])
            self.assertEqual(lines["turns"], str(200 * count))
            if count == 1:
                self.assertEqual(schema, plain)
                self.assertEqual(lines["task"], "Answer the question in question.md about")
                continue
            listed = schema["properties"]["answers"]
            self.assertEqual((listed["minItems"], listed["maxItems"]), (count, count))
            one = listed["items"]
            self.assertEqual(one["required"], ["question", *plain["required"]])
            self.assertEqual({k: v for k, v in one["properties"].items() if k != "question"},
                             plain["properties"])
            self.assertIn("each of the 3 replies", lines["task"])

    def test_an_author_is_told_how_many_answers_are_left(self):
        """An author's last three answers say how many are left unless one settles the finding."""
        bot = "kodi-review[bot]"
        finding = self.line_comment(1, bot, "**Minor: Leak**\n\nDetail.", "Bot")
        asked = self.line_comment(30, "me", "It predates this.", reply_to=1)
        logged = self.line_comment(20, bot, f"{review.LOGGED_MARK}12 -->\nThanks.", "Bot", 1)
        env = {"COMMENT": "review/30", "FORK_PR": "7", "SOURCE": "reply",
               "GITHUB_REPOSITORY_OWNER_ID": "5"}
        for given, team, asker, left in ((0, (), 9, 4), (2, (), 9, 2), (3, (), 9, 1),
                                         (4, (), 9, 0), (4, ("me",), 9, None), (4, (), 5, None)):
            said = [self.line_comment(n, bot, "It stands.", "Bot", 1) for n in range(2, 2 + given)]
            asked["user"]["id"] = asker
            with mock.patch.object(review, "paged",
                                   return_value=[finding, *said, logged, asked]), \
                    mock.patch.object(review, "load_facts", return_value={"author": "me"}), \
                    mock.patch.object(review, "team_people", return_value=set(team)), \
                    mock.patch.object(review, "review_due", return_value=False), \
                    mock.patch.dict(os.environ, env):
                review.cmd_question()
            saved = self.saved_question()
            self.assertEqual(saved["left"], left)
            text = Path(".kodi-review-run/question.md").read_text()
            self.assertEqual(review.LAST_ANSWER in text, left == 0)
            shutil.rmtree(".kodi-review-run")
            note = review.left_note(saved)
            self.assertEqual(bool(note), left in (0, 1, 2))
            for result, line in (({"reply": "It stands."}, note),
                                 ({"reply": "One more place has it.", "fixed": True}, "")):
                body = self.run_reply(saved, result, "true")[0][0][2]["body"]
                self.assertEqual(body, result["reply"] + line)
                shutil.rmtree(".kodi-review-run")

    def test_finding_thread_says_when_newer_code_awaits_review(self):
        """A finding thread notes code pushed since the last review only while it is unreviewed."""
        finding = self.line_comment(1, "kodi-review[bot]", "**Minor: Leak**\n\nDetail.", "Bot")
        asked = self.line_comment(2, "dev", "Fixed in abc.", reply_to=1)
        for sha, unchanged, due in (("a" * 40, False, True), ("a" * 40, True, False),
                                    ("", False, False)):
            with mock.patch.object(review, "request", return_value=asked), \
                    mock.patch.object(review, "paged", return_value=[asked, finding]), \
                    mock.patch.object(review, "reviewed_sha", return_value=sha), \
                    mock.patch.object(review, "code_unchanged", return_value=unchanged), \
                    mock.patch.dict(os.environ, {"COMMENT": "review/2", "FORK_PR": "7"}):
                review.cmd_question()
            text = Path(".kodi-review-run/question.md").read_text()
            self.assertEqual(review.REVIEW_DUE in text, due)

    def test_reply_to_a_settled_finding_names_its_status_and_settles_nothing(self):
        """A settled finding's thread names how it was settled and leaves nothing to settle."""
        asked = self.line_comment(2, "dev", "Agreed, reworded.", reply_to=1)
        for note, status in ((review.FIXED_NOTE.format("abc"), "fixed"),
                             (review.WITHDRAWN_NOTE.format("Freed later."), "withdrawn"),
                             (review.ACCEPTED_NOTE.format("dev", "Merging."), "accepted")):
            finding = self.line_comment(1, "kodi-review[bot]", f"{note}**Minor: Leak**", "Bot")
            with mock.patch.object(review, "request", return_value=asked), \
                    mock.patch.object(review, "paged", return_value=[asked, finding]), \
                    mock.patch.dict(os.environ, {"COMMENT": "review/2", "FORK_PR": "7"}):
                review.cmd_question()
            self.assertIsNone(self.saved_question()["finding"])
            self.assertIn(f"already settled as {status}, {review.SETTLES_NOTHING}",
                          Path(".kodi-review-run/question.md").read_text())

    def test_question_in_conversation_has_no_finding(self):
        """A question in the main conversation can settle nothing."""
        asked = {"id": 9, "body": "@kodi-review summarize it", "user": {"login": "dev"}}
        with mock.patch.object(review, "request", return_value=asked), \
                mock.patch.dict(os.environ, {"COMMENT": "issue/9", "FORK_PR": "7"}):
            review.cmd_question()
        self.assertIsNone(self.saved_question()["finding"])
        self.assertIn(f"{review.SETTLES_NOTHING} When it is about a finding, a claimed fix "
                      "included, say in reply ",
                      Path(".kodi-review-run/question.md").read_text())

    def run_reply(self, asked, result, can_resolve="false"):
        """Run the reply command for a saved question or list; return the requests and exit code."""
        Path(".kodi-review-run").mkdir()
        Path(".kodi-review-run/question.json").write_text(
            json.dumps(asked if isinstance(asked, list) else [asked]))
        code = None
        env = {"FORK_PR": "7", "RESULT": json.dumps(result), "CAN_RESOLVE": can_resolve}
        with mock.patch.object(review, "request",
                               return_value={"body": "**Minor: Leak**\n\nDetail."}) as request, \
                mock.patch.dict(os.environ, env):
            try:
                review.cmd_reply()
            except SystemExit as stop:
                code = stop.code
        return [c.args for c in request.call_args_list], code

    def test_an_answer_to_a_deleted_reply_ends_quietly(self):
        """A reply deleted during the run gets no answer or thumb, and only a leak fails the run."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        for result, status, ends in (({"reply": "It stands."}, 404, None),
                                     ({"acknowledge": True}, 404, None),
                                     ({"reply": "x", "withheld": True}, 404, 1),
                                     ({"reply": "It stands."}, 403, "error")):
            with self.subTest(result=result, status=status):
                Path(".kodi-review-run").mkdir()
                Path(".kodi-review-run/question.json").write_text(json.dumps([asked]))
                gone = urllib.error.HTTPError("u", status, "", Message(), None)
                end = None
                with mock.patch.object(review, "request", side_effect=gone) as request, \
                        mock.patch.dict(os.environ, {"FORK_PR": "7", "SOURCE": "reply",
                                                     "RESULT": json.dumps(result)}):
                    try:
                        review.cmd_reply()
                    except SystemExit as stop:
                        end = stop.code
                    except urllib.error.HTTPError:
                        end = "error"
                self.assertEqual((end, request.call_count), (ends, 1))
                shutil.rmtree(".kodi-review-run")

    def test_several_answers_are_posted_each_in_its_own_thread(self):
        """Answers go by number, not order, each to its thread; one left out is told there."""
        asks = [{"kind": "review", "comment": c, "finding": f, "asker": "dev", "quote": "q"}
                for c, f in ((4, 1), (5, 2), (6, 3))]
        answers = [{"question": 2, "reply": "", "fixed": True},
                   {"question": 1, "reply": "It stands."}, {"question": 9, "reply": "Stray."}]
        with mock.patch.dict(os.environ, {"SOURCE": "reply", "HEAD_SHA": "b" * 40}):
            calls, code = self.run_reply(asks, {"answers": answers}, "true")
        path = f"/repos/{review.REPO}/pulls"
        self.assertIsNone(code)
        self.assertEqual([c[:2] for c in calls], [
            ("POST", f"{path}/7/comments/4/replies"), ("GET", f"{path}/comments/2"),
            ("PATCH", f"{path}/comments/2"), ("POST", f"{path}/7/comments/6/replies")])
        self.assertEqual((calls[0][2], calls[3][2]),
                         ({"body": "It stands."}, {"body": review.NO_CHECK}))
        self.assertEqual(json.loads(Path(".kodi-review-run/resolve.json").read_text()), [2])

    def test_several_answers_survive_one_that_fails_to_post(self):
        """One answer GitHub refuses leaves the others posted; only all refused fail the run."""
        asks = [{"kind": "review", "comment": c, "finding": 1, "asker": "dev"} for c in (4, 5)]
        result = {"answers": [{"question": n, "reply": "It stands."} for n in (1, 2)]}
        error = urllib.error.HTTPError("u", 502, "", Message(), None)
        self.addCleanup(error.close)
        Path(".kodi-review-run").mkdir()
        Path(".kodi-review-run/question.json").write_text(json.dumps(asks))
        for replies, fails in (([error, None], False), ([None, error], False),
                               ([error, error], True)):
            with mock.patch.object(review, "request", side_effect=replies) as request, \
                    mock.patch("sys.stdout", new_callable=io.StringIO), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7", "SOURCE": "reply",
                                                 "RESULT": json.dumps(result)}):
                if fails:
                    self.assertRaises(urllib.error.HTTPError, review.cmd_reply)
                else:
                    review.cmd_reply()
            self.assertEqual(request.call_count, 2)

    def test_a_leak_among_several_answers_fails_the_run(self):
        """A leaking answer is withheld alone, the rest post; a withheld result withholds all."""
        asks = [{"kind": "review", "comment": c, "finding": 1, "asker": "dev"} for c in (4, 5)]
        leak = {"answers": [{"question": 1, "reply": "ghp_" + "a" * 36},
                            {"question": 2, "reply": "It stands."}]}
        for result, bodies in ((leak, [review.WITHHELD, "It stands."]),
                               ({"withheld": True}, [review.WITHHELD] * 2)):
            calls, code = self.run_reply(asks, result)
            self.assertEqual(([c[2]["body"] for c in calls], code), (bodies, 1))
            shutil.rmtree(".kodi-review-run")

    def test_thread_reply_and_withdraw(self):
        """A conceded finding is answered in its thread and withdrawn, its detail folded."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "quote": "q"}
        calls, code = self.run_reply(asked, {"reply": "Agreed, @dev frees it.",
                                             "withdraw": "Freed later."})
        repo = review.REPO
        self.assertIsNone(code)
        body = f"Agreed, @\u200bdev frees it.\n\n{review.RESOLVE_NOTE}"
        self.assertEqual(calls[0], ("POST", f"/repos/{repo}/pulls/7/comments/3/replies",
                                    {"body": body}))
        self.assertEqual(calls[-1], ("PATCH", f"/repos/{repo}/pulls/comments/1",
                                     {"body": "**Withdrawn:** Freed later.\n\n**Minor: Leak**"
                                              "\n\n<details><summary>Details</summary>\n\n"
                                              "Detail.\n\n</details>"}))

    def test_a_fix_that_holds_closes_the_finding(self):
        """A checked fix folds the finding under the commit read, words posted only if needed."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        fixed = {"reply": "", "withdraw": "", "accept": "", "fixed": True, "acknowledge": False}
        repo, name = review.REPO, "b" * 12
        reply = f"/repos/{repo}/pulls/7/comments/3/replies"
        bare = {"body": review.SETTLED_REPLIES["fixed"].format(name)}
        cases = [("true", "", []), ("true", "It is cached.", [(reply, {"body": "It is cached."})]),
                 ("false", "", [(f"/repos/{repo}/pulls/comments/3/reactions", {"content": "+1"}),
                                (reply, bare)])]
        for can, text, posts in cases:
            with self.subTest(can=can, text=text), \
                    mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "SOURCE": "reply"}):
                calls, _ = self.run_reply(asked, fixed | {"reply": text}, can)
                self.assertEqual([c[1:] for c in calls if c[0] == "POST"], posts)
                self.assertEqual(calls[-1][:2], ("PATCH", f"/repos/{repo}/pulls/comments/1"))
                self.assertTrue(calls[-1][2]["body"].startswith(
                    f"**Fixed in `{name}`.**\n\n**Minor: Leak**\n\n<details>"))
                self.assertEqual(json.loads(Path(".kodi-review-run/resolve.json").read_text()), [1])
                shutil.rmtree(".kodi-review-run")

    def test_a_fix_that_fails_leaves_the_finding_open(self):
        """An answer that names what still goes wrong goes out with its fix; no finding changes."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        still = {"withdraw": "", "accept": "", "fixed": False, "acknowledge": False}
        for reply, fix, body in (
                ("NTSC still fails.", "", "NTSC still fails."),
                ("NTSC still fails.", "Check the rate.\n",
                 "NTSC still fails.\n\n**Fix:** Check the rate."),
                ("", "Check the rate.", "**Fix:** Check the rate.")):
            with self.subTest(reply=reply, fix=fix):
                calls, _ = self.run_reply(asked, still | {"reply": reply, "fix": fix})
                self.assertEqual(calls, [
                    ("POST", f"/repos/{review.REPO}/pulls/7/comments/3/replies", {"body": body})])
                shutil.rmtree(".kodi-review-run")

    def test_settled_finding_queues_its_thread(self):
        """With a token that may resolve, the reply drops the close note and queues the thread."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "quote": "q"}
        calls, _ = self.run_reply(asked, {"reply": "Agreed.", "withdraw": "Freed later."}, "true")
        self.assertEqual(calls[0][2], {"body": "Agreed."})
        self.assertEqual(json.loads(Path(".kodi-review-run/resolve.json").read_text()), [1])

    def test_accepted_finding_names_the_asker(self):
        """An accepted finding keeps its text under a note naming who accepted it."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        calls, _ = self.run_reply(asked, {"reply": "Recorded. The test still fails locally.",
                                          "withdraw": "", "accept": "Merging with the failure."})
        self.assertEqual(calls[-1], ("PATCH", f"/repos/{review.REPO}/pulls/comments/1",
                                     {"body": "**Accepted by dev:** Merging with the failure."
                                              "\n\n**Minor: Leak**\n\nDetail."}))

    def test_acceptance_posts_only_the_fixed_reply(self):
        """An acceptance gets a thumbs-up and the fixed reply, never the model's own words."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        repo = review.REPO
        thumbs = ("POST", f"/repos/{repo}/pulls/comments/3/reactions", {"content": "+1"})
        fixed = ("POST", f"/repos/{repo}/pulls/7/comments/3/replies",
                 {"body": review.ACCEPTED_REPLY})
        for reply in ("Recorded. The test still fails locally.", ""):
            with self.subTest(reply=reply), mock.patch.dict(os.environ, {"SOURCE": "reply"}):
                calls, _ = self.run_reply(asked, {"reply": reply, "withdraw": "",
                                                  "accept": "Merging with the failure."})
                self.assertEqual(calls[:2], [thumbs, fixed])
                self.assertEqual(calls[-1][0], "PATCH")
                shutil.rmtree(".kodi-review-run")

    def test_acceptance_with_resolving_posts_no_text(self):
        """With a token that may resolve, an acceptance only settles and queues its thread."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "asker": "dev", "quote": "q"}
        calls, _ = self.run_reply(asked, {"reply": "", "withdraw": "", "accept": "Merging."},
                                  "true")
        self.assertEqual([c[0] for c in calls], ["GET", "PATCH"])
        self.assertEqual(json.loads(Path(".kodi-review-run/resolve.json").read_text()), [1])

    def test_withdrawal_with_nothing_else_to_answer(self):
        """A bare withdrawal posts nothing if the bot resolves, else a thumbs-up and fixed text."""
        asked = {"kind": "review", "comment": 3, "finding": 1, "quote": "q"}
        repo = review.REPO
        thumbs = ("POST", f"/repos/{repo}/pulls/comments/3/reactions", {"content": "+1"})
        text = ("POST", f"/repos/{repo}/pulls/7/comments/3/replies",
                {"body": review.WITHDRAWN_REPLY.format("Freed later.")})
        for can, posts in (("true", []), ("false", [thumbs, text])):
            with self.subTest(can=can):
                calls, _ = self.run_reply(asked, {"reply": "", "withdraw": "Freed later."}, can)
                self.assertEqual([c for c in calls if c[0] == "POST"], posts)
                self.assertEqual(calls[-1][0], "PATCH")
                shutil.rmtree(".kodi-review-run")

    def test_an_author_without_access_is_named_and_accepts_nothing(self):
        """The question names an author without write access, whose acceptance is dropped."""
        finding = self.line_comment(1, "kodi-review[bot]", "**Minor: Leak**", "Bot")
        asked = self.line_comment(2, "dev", "Merging anyway.", reply_to=1)
        Path(".kodi-review-run").mkdir()
        Path(".kodi-review-run/pr.json").write_text('{"author": "dev"}')
        for team, trusted in ((set(), False), ({"dev"}, True)):
            with mock.patch.object(review, "request", return_value=asked), \
                    mock.patch.object(review, "paged", return_value=[asked, finding]), \
                    mock.patch.object(review, "team_people", return_value=team), \
                    mock.patch.dict(os.environ, {"COMMENT": "review/2", "FORK_PR": "7"}):
                review.cmd_question()
            self.assertEqual("author without write access"
                             in Path(".kodi-review-run/question.md").read_text(), not trusted)
            saved = self.saved_question()
            self.assertEqual(saved["team"], trusted)
        shutil.rmtree(".kodi-review-run")
        calls, _ = self.run_reply(dict(saved, team=False), {"reply": "The team decides that.",
                                                            "accept": "Merging anyway."})
        self.assertEqual([c[0] for c in calls], ["POST"])
        self.assertEqual(calls[0][2], {"body": "The team decides that."})

    def test_acceptance_without_a_finding_is_a_plain_reply(self):
        """An acceptance asked in the conversation, with no finding, posts the reply as written."""
        calls, _ = self.run_reply({"kind": "issue", "comment": 9, "finding": None, "quote": ""},
                                  {"reply": "Noted.", "withdraw": "", "accept": "Merging."})
        self.assertEqual(calls, [("POST", f"/repos/{review.REPO}/issues/7/comments",
                                  {"body": "Noted."})])

    def test_conversation_reply_quotes_the_question(self):
        """An answer in the main conversation quotes the question, and withdraws nothing."""
        calls, _ = self.run_reply({"kind": "issue", "comment": 9, "finding": None,
                                   "quote": "@kodi-review summarize it"},
                                  {"reply": "The lock is the problem.", "withdraw": "Wrong."})
        self.assertEqual(calls, [("POST", f"/repos/{review.REPO}/issues/7/comments",
                                  {"body": "> @\u200bkodi-review summarize it\n\n"
                                           "The lock is the problem."})])

    def test_withheld_answer(self):
        """A result the review job withheld becomes the withheld note and fails the step."""
        calls, code = self.run_reply({"kind": "issue", "comment": 9, "finding": 1, "quote": ""},
                                     {"withheld": True})
        self.assertEqual(calls, [("POST", f"/repos/{review.REPO}/issues/7/comments",
                                  {"body": review.WITHHELD})])
        self.assertEqual(code, 1)

    def test_failed_or_leaking_answer(self):
        """No answer says so; an answer carrying a credential is withheld and fails the step."""
        asked = {"kind": "issue", "comment": 9, "finding": None, "quote": ""}
        calls, code = self.run_reply(asked, None)
        self.assertEqual(calls[0][2]["body"], review.NO_ANSWER)
        self.assertIsNone(code)
        Path(".kodi-review-run/question.json").unlink()
        Path(".kodi-review-run").rmdir()
        calls, code = self.run_reply(asked, {"reply": "ghp_" + "a" * 36, "withdraw": ""})
        self.assertEqual(calls[0][2]["body"], review.WITHHELD)
        self.assertEqual(code, 1)


class KeepTests(unittest.TestCase):
    """The result kept for the post job."""

    def keep(self, messages):
        """Run the keep command on an execution file and return the result.json it writes."""
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, ".kodi-review-run")
            execution = Path(tmp, "execution.json")
            if messages is not None:
                execution.write_text(json.dumps(messages))
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
                review.cmd_keep()
            return (run / "result.json").read_text()

    def test_out_of_usage_queues(self):
        """A run the account's usage ended at any turn is kept as queued; other stops are not."""
        reply = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "You've hit your 5-hour limit · resets 6:10pm (UTC)"}]}}
        stop = {"type": "result", "subtype": "success", "is_error": True, "num_turns": 1}
        self.assertEqual(json.loads(self.keep([reply, stop])), {"queued": True})
        plain = {**reply, "message": {"role": "assistant", "content": [
            {"type": "text", "text": "The usage of this limit field is wrong."}]}}
        late = {**stop, "num_turns": 33}
        self.assertEqual(json.loads(self.keep([plain, reply, late])), {"queued": True})
        self.assertEqual(self.keep([reply, {**stop, "is_error": False}]), "")
        self.assertEqual(self.keep([plain, stop]), "")
        self.assertEqual(self.keep([reply, plain, late]), "")

    def test_only_a_listed_open_pr_is_kept(self):
        """A set-aside keeps the open PR it names only when the open PR list holds it."""
        def aside(**extra):
            return {"title": "T", "severity": "Serious", "why": "W", **extra}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)):
            for listed, kept in (("#31308 a.cpp | Fix #9 and #313\n", [31308, None, None]),
                                 (None, [None, None, None])):
                if listed:
                    (Path(tmp) / review.OPEN_PRS_LIST).write_text(listed)
                else:
                    (Path(tmp) / review.OPEN_PRS_LIST).unlink()
                items = [aside(open_pr=31308), aside(open_pr=313), aside()]
                review.drop_unlisted_fixes(items)
                self.assertEqual([i.get("open_pr") for i in items], kept)

    def test_a_message_check_keeps_the_open_pr_of_the_last_review(self):
        """A run that only checks messages has no open PR list and passes the number on."""
        aside = {"title": "T", "severity": "Serious", "why": "W", "open_pr": 31308}
        reply = [{"type": "result", "structured_output": dict(RESULT, set_aside=[aside])}]
        for only, kept in ((True, 31308), (False, None)):
            with mock.patch.object(review, "messages_only", return_value=only):
                result = json.loads(self.keep(reply))
            self.assertEqual(result["set_aside"][0].get("open_pr"), kept)

    def test_result_kept(self):
        """The last result message's structured output is kept as JSON."""
        kept = self.keep([{"type": "assistant"}, {"type": "result", "structured_output": RESULT}])
        self.assertEqual(json.loads(kept), RESULT)

    def test_credential_never_kept(self):
        """A result holding a credential is replaced by the withheld marker before it is saved."""
        leak = dict(RESULT, summary="Token ghp_" + "a" * 36)
        kept = self.keep([{"type": "result", "structured_output": leak}])
        self.assertEqual(json.loads(kept), {"withheld": True})
        self.assertNotIn("ghp_", kept)

    def test_no_result(self):
        """A run that never finished keeps an empty result."""
        self.assertEqual(self.keep(None), "")
        self.assertEqual(self.keep([{"type": "result"}]), "")

    def test_withheld_result_posts_only_the_note(self):
        """The post command posts the withheld note and fails; render prints it."""
        withheld = json.dumps({"withheld": True})
        with mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": withheld}), \
                self.assertRaises(SystemExit) as stop:
            review.cmd_post()
        self.assertEqual(stop.exception.code, 1)
        self.assertTrue(request.call_args.args[2]["body"].endswith(review.WITHHELD))
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp, "result.json")
            result.write_text(withheld)
            with mock.patch.object(sys, "argv", ["review.py", "render", str(Path(tmp, "s")),
                                                 str(result)]), \
                    mock.patch("builtins.print") as printed:
                review.cmd_render()
        printed.assert_called_once_with(review.WITHHELD)


class PreloadTests(unittest.TestCase):
    """Prepared files carried in the prompt."""

    @staticmethod
    def preload(files):
        """Run the preload over these prepared files and return the text and its mark."""
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, ".kodi-review-run")
            run.mkdir()
            for name, text in files.items():
                (run / name).write_text(text)
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch("builtins.print") as printed:
                review.cmd_preload()
        text = printed.call_args.args[0]
        mark = re.search(r"<<<\S+ ([0-9a-f]{16})>>>", text)
        assert mark
        return text, mark[1]

    @staticmethod
    def diff(files, lines):
        """Build a diff with one section per file, each adding this many lines."""
        return "".join(f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n"
                       f"@@ -1 +1,{lines} @@\n" + "+line\n" * lines for name in files)

    def test_small_files_load_whole(self):
        """Small files load whole between this run's markers; blank ones are skipped."""
        text, mark = self.preload({"pr.json": '{"title": "Fix"}\n', "discussion.md": "\n",
                                   "full.diff": self.diff(["a.cpp"], 3)})
        self.assertIn(f'<<<pr.json {mark}>>>\n{{"title": "Fix"}}\n<<<end {mark}>>>', text)
        self.assertIn(f"<<<full.diff {mark}>>>", text)
        self.assertNotIn("discussion.md", text)
        self.assertIn("Loaded whole below, so do not read them again: pr.json, full.diff.", text)
        self.assertNotIn("Not loaded", text)

    def test_knowledge_left_out(self):
        """knowledge.md stays out of the preload, since the system prompt carries it."""
        text, _ = self.preload({"pr.json": "{}\n", "knowledge.md": "- trap: x\n"})
        self.assertNotIn("knowledge.md", text)

    def test_description_kept_over_larger_context(self):
        """A large description and the diff under review load whole before bulkier context."""
        text, mark = self.preload({
            "pr.json": "p" * 35_000, "new.diff": self.diff(["a.cpp"], 2_000),
            "touches.txt": "t\n" * 18_000, "discussion.md": "d\n" * 15_000,
            "full.diff": self.diff(["a.cpp", "b.cpp"], 3_000)})
        self.assertIn(f"<<<pr.json {mark}>>>", text)
        self.assertIn(f"<<<new.diff {mark}>>>", text)
        self.assertIn(f"<<<touches.txt {mark}>>>", text)
        self.assertNotIn(f"<<<full.diff {mark}>>>", text)
        self.assertLessEqual(len(json.dumps(text)), review.PRELOAD_JSON_LIMIT)

    def test_diff_under_review_before_later_context(self):
        """A diff under review too large to fit whole takes the room before lower context."""
        names = [f"xbmc/f{n}.cpp" for n in range(40)]
        text, mark = self.preload({"pr.json": "{}\n", "full.diff": self.diff(names, 1_000),
                                   "touches.txt": "t\n" * 5_000})
        self.assertIn("<<<full.diff lines 1-", text)
        self.assertNotIn(f"<<<touches.txt {mark}>>>", text)
        self.assertIn("Not loaded: touches.txt.", text)

    def test_lines_counted_at_newlines_only(self):
        """A form feed inside a line leaves the loaded count matching the file's newline lines."""
        text, mark = self.preload({"discussion.md": "a\fb\n" * 40_000})
        shown = re.search(rf"<<<discussion\.md lines 1-(\d+) {mark}>>>\n(.*?)\n<<<end {mark}>>>",
                          text, re.S)
        assert shown
        self.assertEqual(shown[2].count("\n") + 1, int(shown[1]))

    def test_diff_start_loaded_with_the_rest_listed(self):
        """A diff over the room loads its start and lists the rest of each file with line ranges."""
        names = [f"xbmc/f{n}.cpp" for n in range(40)]
        diff = self.diff(names, 1_000)
        text, mark = self.preload({"pr.json": "{}\n", "full.diff": diff})
        shown = re.search(rf"<<<full\.diff lines 1-(\d+) {mark}>>>\n(.*?)\n<<<end {mark}>>>",
                          text, re.S)
        assert shown
        count = int(shown[1])
        self.assertEqual(shown[2], "\n".join(diff.split("\n")[:count]))
        rest = text.split(f"<<<full.diff sections not loaded {mark}>>>\n", 1)[1]
        first, end = names[count // 1_004], (count // 1_004 + 1) * 1_004
        self.assertTrue(rest.startswith(f"{first}: lines {count + 1}-{end}\n"))
        self.assertIn(f"{names[-1]}: lines {40 * 1_004 - 1_003}-{40 * 1_004}", rest)
        self.assertIn(f"Loaded only in part below: full.diff up to line {count}.", text)
        self.assertIn("Read the rest of each of these to its end", text)
        self.assertLess(review.PRELOAD_JSON_LIMIT - len(json.dumps(text)), 3_000)
        self.assertLessEqual(len(json.dumps(text)), review.PRELOAD_JSON_LIMIT)

    def test_context_diff_not_read_whole(self):
        """Beside a re-review's new.diff, the rest of full.diff is read only where needed."""
        names = [f"xbmc/f{n}.cpp" for n in range(40)]
        text, mark = self.preload({"new.diff": self.diff(names[:1], 5),
                                   "full.diff": self.diff(names, 1_000)})
        self.assertIn(f"<<<new.diff {mark}>>>", text)
        self.assertIn(f"<<<full.diff sections not loaded {mark}>>>", text)
        self.assertNotIn("Read the rest of each", text)
        self.assertIn("From the rest of these, read what you need: full.diff.", text)

    def test_answer_reads_what_the_question_needs(self):
        """An answer run is never told to read a file to its end."""
        names = [f"xbmc/f{n}.cpp" for n in range(40)]
        text, _ = self.preload({"question.md": "Why?\n", "full.diff": self.diff(names, 1_000),
                                "discussion.md": "d\n" * 5_000})
        self.assertNotIn("Read the rest of each", text)
        self.assertIn("From the rest of these, read what you need: full.diff, discussion.md.",
                      text)

    def test_file_with_no_room_named(self):
        """A file nothing of which fits is named as not loaded, a diff with no sections listed."""
        text, mark = self.preload({"pr.json": "p" * 107_920, "tests.txt": "x.cpp\n" * 1_000,
                                   "full.diff": self.diff(["a.cpp"], 1_000)})
        self.assertIn(f"<<<pr.json {mark}>>>", text)
        self.assertNotIn("<<<tests.txt", text)
        self.assertIn("Not loaded: full.diff, tests.txt.", text)
        self.assertNotIn("sections left out", text)

    def test_private_file_only_named(self):
        """A private file's text stays out of the preload, which names it for a Read."""
        text, _ = self.preload({"pr.json": "{}\n", "dropped.json": '[{"id": "d1"}]\n'})
        self.assertNotIn('"d1"', text)
        self.assertIn("Not loaded: dropped.json.", text)
        self.assertIn("continuing wherever a Read stops short: dropped.json.", text)

    def test_nothing_to_load(self):
        """Without prepared files nothing is printed."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch("builtins.print") as printed:
            review.cmd_preload()
        printed.assert_not_called()


class RebaseTests(unittest.TestCase):
    """new.diff for a head rebased or pushed after its last review, in a temporary repository."""

    LINES = "".join(f"line {n}\n" for n in range(1, 41))

    def setUp(self):
        """Enter an empty repository beside an empty run folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.run_dir, repo = Path(tmp.name, "run"), Path(tmp.name, "repo")
        self.run_dir.mkdir()
        repo.mkdir()
        os.chdir(repo)
        review.git("init", "-q")

    def save(self, parent, files, day=1):
        """Commit these files on a commit, else on HEAD, authored on this day; return its sha."""
        if parent:
            review.git("checkout", "-q", parent)
        for name, text in files.items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text)
        review.git("add", "-A")
        review.git("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                   "commit", "-qm", "c", f"--date=2026-01-{day:02}T00:00:00Z")
        return review.git("rev-parse", "HEAD").strip()

    def edited(self, **lines):
        """The numbered lines with some replaced, each named by its number after an n."""
        rows = self.LINES.splitlines(keepends=True)
        for key, text in lines.items():
            rows[int(key[1:]) - 1] = text
        return "".join(rows)

    def rebased(self, was, now, full=None, folder="", facts=None, own=""):
        """Run the rebased command on two base and head pairs; new.diff's text, or None."""
        (self.run_dir / "pr.json").write_text(json.dumps(facts or {"commits": ["c"]}))
        for name, text in (("full.diff", full), ("new.diff", None)):
            (self.run_dir / name).unlink(missing_ok=True)
            if text is not None:
                (self.run_dir / name).write_text(text)
        env = {"BASE_SHA": now[0], "HEAD_SHA": now[1], "ADDON_FOLDER": folder}
        commits = int(review.git("rev-list", "--count", f"{was[0]}..{was[1]}"))
        with mock.patch.object(review, "RUN_DIR", self.run_dir), \
                mock.patch.object(review, "deepen"), \
                mock.patch.object(review, "last_change", return_value=(was, commits)), \
                mock.patch.object(sys, "argv", ["review.py", "rebased", was[1], own]), \
                mock.patch.dict(os.environ, env), mock.patch("builtins.print"):
            review.cmd_rebased()
        new = self.run_dir / "new.diff"
        return new.read_text() if new.exists() else None

    def test_clean_rebase_shows_the_author_edits_only(self):
        """A clean rebase leaves out master's edits, and on an add-on repo every other folder."""
        base = self.save(None, {"x/a.cpp": self.LINES, "y/b.cpp": self.LINES})
        prev = self.save(base, {"x/a.cpp": self.edited(n5="mine\n"), "y/b.cpp": "mine\n"})
        master = self.save(base, {"x/a.cpp": self.edited(n30="master\n")})
        same = self.save(master, {"x/a.cpp": self.edited(n5="mine\n", n30="master\n"),
                                  "y/b.cpp": "mine\n"})
        self.assertEqual(self.rebased((base, prev), (master, same)), "")
        head = self.save(same, {"x/a.cpp": self.edited(n5="fixed\n", n30="master\n"),
                                "y/b.cpp": "fixed\n"})
        self.assertEqual(self.rebased((base, prev), (master, head)), review.git("diff", same, head))
        self.assertEqual(self.rebased((base, prev), (master, head), folder="x"),
                         review.git("diff", same, head, "--", "x"))

    def test_conflicted_rebase_shows_clear_files_by_their_edits(self):
        """After a conflict a file shows the author's edits, and both sides of its own conflict."""
        names = ("clash.cpp", "edited.cpp", "gone.cpp", "same.cpp")
        base = self.save(None, dict.fromkeys(names, self.LINES))
        mine = self.edited(n5="mine\n", n20="mine\n")
        prev = self.save(base, dict.fromkeys(names, mine))
        theirs = self.edited(n5="master\n")
        master = self.save(base, {"clash.cpp": theirs, "gone.cpp": theirs,
                                  "same.cpp": self.edited(n30="master\n"),
                                  "edited.cpp": self.edited(n30="master\n")})
        both = self.edited(n5="mine\n", n20="mine\n", n30="master\n")
        head = self.save(master, {"clash.cpp": self.edited(n5="both\n", n20="mine\n"),
                                  "same.cpp": both, "edited.cpp": both.replace("line 25", "new")})
        full = review.git("diff", master, head)
        new = self.rebased((base, prev), (master, head), full)
        assert new is not None
        self.assertEqual(review.SECTION.findall(new), ["edited.cpp", "clash.cpp", "gone.cpp"])
        sides = [f"<<<<<<< {master}", "master", "=======", "mine", f">>>>>>> {prev}"]
        self.assertEqual(review.changed_lines(new), [
            "line 25", "new", *sides, "both",
            sides[0], *sides[2:], "mine", "line 20"])
        self.assertEqual(self.rebased((base, prev), (master, head)), new)

    def test_conflict_in_a_file_with_an_odd_name_shows(self):
        """A conflicted file whose name has a space or an accent shows both sides like any other."""
        names = ("a b.cpp", "c.cpp", "\u00e9.cpp")
        base = self.save(None, dict.fromkeys(names, self.LINES))
        prev = self.save(base, dict.fromkeys(names, self.edited(n5="mine\n")))
        master = self.save(base, dict.fromkeys(names, self.edited(n5="master\n")))
        head = self.save(master, dict.fromkeys(names, self.edited(n5="both\n")))
        new = self.rebased((base, prev), (master, head), review.git("diff", master, head)) or ""
        self.assertEqual({path for *_, path in review.diff_sections(new)}, set(names))
        self.assertEqual(new.count("\n+both"), len(names))

    def test_conflict_with_a_deleted_file_takes_the_file_whole(self):
        """A file master deleted and the author kept has no conflict markers and comes whole."""
        base = self.save(None, {"a.cpp": self.LINES, "b.cpp": self.LINES})
        prev = self.save(base, {"a.cpp": self.edited(n5="mine\n")})
        review.git("checkout", "-q", base)
        Path("a.cpp").unlink()
        master = self.save(None, {})
        head = self.save(master, {"a.cpp": self.edited(n5="mine\n")})
        self.assertEqual(self.rebased((base, prev), (master, head)),
                         review.git("diff", master, head))

    def test_wide_conflicted_rebase_keeps_the_full_review(self):
        """A conflicted rebase whose result is itself wide writes no new.diff."""
        base = self.save(None, {"a.cpp": self.LINES})
        prev = self.save(base, {"a.cpp": self.edited(n5="mine\n")})
        master = self.save(base, {"a.cpp": self.edited(n5="master\n")})
        head = self.save(master, {"a.cpp": self.edited(n5="both\n")})
        with mock.patch.object(review, "PART_FROM", 1):
            self.assertIsNone(self.rebased((base, prev), (master, head)))
        self.assertIsNotNone(self.rebased((base, prev), (master, head)))

    def over_carried(self, own, day=2, part="part\n"):
        """Rebase an own commit over a changed carried one; own.cpp's whole diff and new.diff."""
        base = self.save(None, dict.fromkeys(("part.cpp", "own.cpp", "same.cpp"), self.LINES))
        carried = self.save(base, {"part.cpp": self.edited(n5="part\n"),
                                   "own.cpp": self.edited(n10="part\n")})
        prev = self.save(carried, {"own.cpp": self.edited(n10="part\n", n20="own\n"),
                                   "same.cpp": "own\n"}, day=2)
        master = self.save(base, {"part.cpp": self.edited(n5="master\n")})
        moved = self.save(master, {"part.cpp": self.edited(n5="both\n"),
                                   "own.cpp": self.edited(n10="part\n", n21=part)}, day=9)
        head = self.save(moved, {"own.cpp": self.edited(n10="part\n", n21=part, n20=own),
                                 "same.cpp": "own\n"}, day=day)
        facts = {"commits": ["c"], "carried": {"pr": 1, "commits": 1}}
        full = review.git("diff", moved, head)
        new = self.rebased((base, prev), (master, head), full, facts=facts)
        return review.git("diff", moved, head, "--", "own.cpp"), new or ""

    def test_changed_carried_commit_leaves_own_ones_reviewed(self):
        """When only the carried commit changed new.diff is empty, else it holds the own edit."""
        self.assertEqual(self.over_carried("own\n", part="line 21\n")[1], "")
        new = self.over_carried("fixed\n", part="line 21\n")[1]
        self.assertEqual(review.SECTION.findall(new), ["own.cpp"])
        self.assertEqual(review.changed_lines(new), ["own", "fixed"])

    def test_conflict_with_a_carried_commit_shows_both_sides(self):
        """An own file in conflict with the changed carried commit shows both sides, and only it."""
        new = self.over_carried("own\n")[1]
        self.assertEqual(review.SECTION.findall(new), ["own.cpp"])
        lines = review.changed_lines(new)
        self.assertEqual([line[:7] for line in lines if line[:7] in ("<<<<<<<", "=======",
                                                                     ">>>>>>>")],
                         ["<<<<<<<", "=======", ">>>>>>>"])
        self.assertIn("line 21", lines)

    def test_unmatched_own_commit_compares_the_whole_change(self):
        """An own commit with no match compares the whole change, leaving out the carried edits."""
        whole, new = self.over_carried("fixed\n", day=3)
        self.assertEqual(new, whole)

    def test_dropped_own_commit_shows_as_removed(self):
        """Dropping the first own commit over a carried one shows its lines as removed."""
        base = self.save(None, dict.fromkeys(("part.cpp", "a.cpp", "b.cpp"), self.LINES))
        carried = self.save(base, {"part.cpp": "part\n"})
        prev = self.save(self.save(carried, {"a.cpp": "own\n"}, day=2), {"b.cpp": "own\n"}, day=3)
        moved = self.save(base, {"part.cpp": "part\n"}, day=9)
        head = self.save(moved, {"b.cpp": "own\n"}, day=3)
        facts = {"commits": ["c"], "carried": {"pr": 1, "commits": 1}}
        new = self.rebased((base, prev), (base, head), facts=facts) or ""
        self.assertEqual(review.SECTION.findall(new), ["a.cpp"])

    def test_own_commits_stay_reviewed_when_the_other_pr_gains_one(self):
        """The first own commit is not new when the PR below it has one more commit than before."""
        base = self.save(None, dict.fromkeys(("part.cpp", "a.cpp", "b.cpp"), self.LINES))
        carried = self.save(base, {"part.cpp": "part\n"})
        prev = self.save(self.save(carried, {"a.cpp": "own\n"}, day=2), {"b.cpp": "own\n"}, day=3)
        moved = self.save(self.save(base, {"part.cpp": "part\n"}), {"part.cpp": "fix\n"}, day=9)
        head = self.save(self.save(moved, {"a.cpp": "own\n"}, day=2), {"b.cpp": "own\n"}, day=3)
        facts = {"commits": ["c", "c"], "carried": {"pr": 1, "commits": 2}}
        self.assertEqual(self.rebased((base, prev), (base, head), facts=facts, own="2"), "")

    def test_commits_left_out_last_time_show_once_they_are_own(self):
        """Commits the last review left to another PR show when own now, not once in the base."""
        base = self.save(None, dict.fromkeys(("one.cpp", "two.cpp", "own.cpp"), self.LINES))
        one = self.save(base, {"one.cpp": "part\n"})
        two = self.save(one, {"two.cpp": "part\n"}, day=2)
        prev = self.save(two, {"own.cpp": "own\n"}, day=3)
        master = self.save(base, {"other.cpp": "master\n"})
        heads = [self.save(master, {"one.cpp": "part\n"})]
        heads.append(self.save(heads[0], {"two.cpp": "part\n"}, day=2))
        head = self.save(heads[1], {"own.cpp": "own\n"}, day=3)
        still = {"commits": ["c", "c"], "carried": {"pr": 1, "commits": 1}}
        for facts, own, shown in ((None, "", []), (None, "1", ["one.cpp", "two.cpp"]),
                                  (None, "0", ["one.cpp", "own.cpp", "two.cpp"]),
                                  (still, "1", ["two.cpp"]), (still, "2", [])):
            new = self.rebased((base, prev), (master, head), facts=facts, own=own) or ""
            self.assertEqual(review.SECTION.findall(new), shown)
        merged = self.save(two, {"other.cpp": "master\n"})
        onto = self.save(merged, {"own.cpp": "own\n"}, day=3)
        self.assertEqual(self.rebased((two, prev), (merged, onto), own="1"), "")
        with mock.patch.object(review, "CARRIED_COMMITS", 2):
            self.assertIsNone(self.rebased((base, prev), (master, head), own="1"))

    def held(self, was, now, **given):
        """Whether the rebased command holds the push, with every change wide and no spare room."""
        with mock.patch.object(review, "PART_FROM", 1), \
                mock.patch.object(review, "RUNAWAY_ROOM", 0):
            try:
                self.rebased(was, now, **given)
            except SystemExit as stop:
                self.assertEqual(stop.code, review.SKIP_EXIT)
                return True
        return False

    def test_wide_review_of_a_small_edit_is_held(self):
        """A conflict that leaves a wide change to read again holds a push of a few edits."""
        base = self.save(None, {"a.cpp": self.LINES})
        prev = self.save(base, {"a.cpp": self.edited(n5="mine\n"), "new.cpp": self.LINES})
        master = self.save(base, {"a.cpp": self.edited(n5="master\n")})
        head = self.save(master, {"a.cpp": self.edited(n5="both\n"), "new.cpp": self.LINES})
        self.assertTrue(self.held((base, prev), (master, head)))
        rewritten = self.save(head, {"new.cpp": self.LINES.replace("line", "row")})
        self.assertFalse(self.held((base, prev), (master, rewritten)))

    def test_unread_last_review_holds_only_a_wide_change(self):
        """When the last review can't be compared a wide change is held, a narrow one read whole."""
        base = self.save(None, {"a.cpp": self.LINES})
        head = self.save(base, {"a.cpp": self.edited(n5="mine\n", n9="mine\n")})
        for error in (urllib.error.URLError("down"), KeyError("merge_base_commit"),
                      http.client.IncompleteRead(b""),
                      subprocess.CalledProcessError(128, "git")):
            with mock.patch.object(review, "merged_onto", side_effect=error):
                self.assertTrue(self.held((base, head), (base, head)))
                self.assertIsNone(self.rebased((base, head), (base, head)))

    def test_commits_left_to_another_pr_are_held_until_it_closes(self):
        """Commits last left to a PR still covering them hold a push; else they are new code."""
        base = self.save(None, {"a.cpp": self.LINES})
        left = self.save(base, {"part.cpp": self.LINES})
        prev = self.save(left, {"a.cpp": self.edited(n5="own\n")}, day=2)
        for unread in (False, True):
            with mock.patch.object(review, "left_unread", return_value=unread):
                self.assertIs(self.held((base, prev), (base, prev), own="1"), not unread)

    def test_edits_outsizing_the_change_leave_the_full_review(self):
        """Code dropped from a now small change is not listed, the full review reads less."""
        base = self.save(None, {"a.cpp": self.LINES})
        prev = self.save(base, {"big.cpp": self.LINES * 10})
        review.git("checkout", "-q", base)
        head = self.save(None, {"a.cpp": self.edited(n5="mine\n")})
        self.assertIsNone(self.rebased((base, prev), (base, head)))
        with mock.patch.object(review, "RUNAWAY_ROOM", 1_000):
            self.assertIsNotNone(self.rebased((base, prev), (base, head)))

    def test_last_change_retries_its_fetch(self):
        """The fetch of the reviewed commit and both bases is tried again until the pauses end."""
        found = {"merge_base_commit": {"sha": "m"}, "total_commits": 4}
        gone = subprocess.CalledProcessError(128, "git", stderr="early EOF")
        env = {"BASE_REF": "master", "BASE_SHA": "b", "ADDON_FOLDER": "script.x"}
        tries = len(review.READ_RETRY_PAUSES) + 1
        for replies, count in (([gone, ""], 2), ([gone] * tries, tries)):
            with mock.patch.object(review, "request", return_value=found), \
                    mock.patch.object(review, "git", side_effect=replies) as git, \
                    mock.patch.object(review.time, "sleep") as slept, \
                    mock.patch.dict(os.environ, env), \
                    mock.patch("sys.stderr", new_callable=io.StringIO):
                if count == tries:
                    self.assertRaises(subprocess.CalledProcessError, review.last_change, "p")
                else:
                    self.assertEqual(review.last_change("p"), (("m", "p"), 4))
            self.assertEqual((git.call_count, slept.call_count), (count, count - 1))
            self.assertEqual(git.call_args.args, (
                "fetch", "-q", "--no-tags", "--depth=1", "--filter=blob:none", "origin",
                "p", "m", "b"))

    def test_own_commits_kept_over_a_changed_carried_one_give_their_mark(self):
        """The mark comes back when only the carried commit changed, not on an own edit or error."""
        base = self.save(None, dict.fromkeys(("part.cpp", "own.cpp"), self.LINES))
        prev = self.save(self.save(base, {"part.cpp": "part\n"}), {"own.cpp": "own\n"}, day=2)
        moved = self.save(base, {"part.cpp": "fixed\n"}, day=9)
        kept = self.save(moved, {"own.cpp": "own\n"}, day=2)
        edited = self.save(moved, {"own.cpp": "edited\n"}, day=2)
        objects, mark = Path(".git/objects").resolve(), "<!-- kodi-review carried=30 own=1 -->"
        part = {"number": 30, "headRefOid": moved, "commits": {"totalCount": 1},
                "author": {"login": "me"}, "files": {"nodes": [{"path": "part.cpp"}]}}

        def fetch(*_args):
            Path(".git/objects/info/alternates").write_text(f"{objects}\n")

        for head, prs, failed, wanted in (
                (kept, [part], None, mark), (edited, [part], None, ""), (kept, [], None, ""),
                (kept, [part], LookupError("unclear"), "")):
            answers = [{"number": 31, "commits": 2, "user": {"login": "me"},
                        "head": {"sha": head}, "base": {"ref": "master"}},
                       {"merge_base_commit": {"sha": base},
                        "commits": [{"commit": {"message": "c"}}] * 2}]
            files = [{"filename": "part.cpp"}, {"filename": "own.cpp"}]
            with mock.patch.object(review, "request", side_effect=answers), \
                    mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "recent_open_prs", return_value=prs), \
                    mock.patch.object(review, "fetch", fetch), \
                    mock.patch.object(review, "last_change", side_effect=failed,
                                      return_value=((base, prev), 2)), \
                    mock.patch.dict(os.environ, {"FORK_PR": "31", "MODE": "review"}), \
                    mock.patch("builtins.print"):
                self.assertEqual(review.unchanged_own_mark(prev, None), wanted)
            self.assertEqual(Path.cwd(), objects.parent.parent)

    def test_held_note_names_the_reviewed_commit(self):
        """The note for a held push carries the held marker and names the reviewed commit."""
        with mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                mock.patch.object(review, "say_once") as said:
            review.cmd_held()
        key, text = said.call_args.args
        self.assertTrue(f"<!-- kodi-review refused {key} -->".startswith(review.HELD_MARKER))
        self.assertIn(f"`{'a' * 12}`", text)

    def test_merge_among_the_commits_gives_no_stamps(self):
        """A merge among the counted commits gives no stamps; a commit above it alone gives one."""
        base = self.save(None, {"a.cpp": "1\n"})
        side = self.save(base, {"b.cpp": "1\n"})
        self.save(base, {"c.cpp": "1\n"})
        review.git("-c", "user.email=t@t", "-c", "user.name=t", "merge", "-q", "--no-edit", side)
        head = self.save(None, {"d.cpp": "1\n"}, day=2)
        self.assertEqual([sha for sha, _ in review.authored(head, 1)], [head])
        self.assertEqual(review.authored(head, 2), [])


class PartTests(unittest.TestCase):
    """A wide full review split into part runs and one run over the whole change."""

    @staticmethod
    def section(name, hunks, lines):
        """Build one file's diff section with this many hunks, each adding this many lines."""
        return (f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n"
                + "".join(f"@@ -{n} +{n},{lines} @@ f{n}()\n" + "+x\n" * lines
                          for n in range(1, hunks + 1)))

    def test_narrow_diff_has_no_parts(self):
        """A diff at or under the threshold, leaving out docs and PO, stays one run."""
        diff = (self.section("xbmc/a.cpp", 1, review.PART_FROM)
                + self.section("docs/manual.md", 1, 5_000)
                + self.section("addons/x/strings.po", 1, 5_000))
        self.assertEqual(review.diff_parts(diff), [])

    def test_addon_diff_split_from_its_own_size(self):
        """An add-on's diff stays one run at its own, higher threshold and splits past it."""
        diff = self.section("script.x/lib/a.py", 10, review.ADDON_PART_FROM // 10)
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"):
            self.assertEqual(review.diff_parts(diff), [])
            diff += self.section("script.x/b.py", 1, 1)
            self.assertGreater(len(review.diff_parts(diff)), 1)

    def test_new_file_split_inside_its_hunk(self):
        """A wide new file splits after a closing brace into hunks numbered on from each other."""
        lines = ["+}\n" if n % 10 == 0 else "+x\n" for n in range(1, 3_001)]
        diff = ("diff --git a/xbmc/new.cpp b/xbmc/new.cpp\nnew file mode 100644\n"
                "--- /dev/null\n+++ b/xbmc/new.cpp\n@@ -0,0 +1,3000 @@\n" + "".join(lines))
        parts = review.diff_parts(diff)
        self.assertEqual(len(parts), 2)
        heads = [re.search(r"^@@ -0,0 \+(\d+),(\d+) @@\n", part, re.M) for part in parts]
        assert heads[0] and heads[1]
        self.assertEqual([(int(h[1]), int(h[2])) for h in heads if h], [(1, 1_500), (1_501, 1_500)])
        for part in parts:
            self.assertTrue(part.startswith("diff --git a/xbmc/new.cpp b/xbmc/new.cpp\n"))
            self.assertTrue(part.endswith("+}\n"))
        self.assertEqual([line for part in parts for line in part.splitlines(keepends=True)
                          if line in ("+}\n", "+x\n")], lines)

    def test_small_part_joins_the_next(self):
        """A part under half the size takes the next piece instead of running nearly empty."""
        diff = self.section("xbmc/a.cpp", 1, 3) + self.section("xbmc/b.cpp", 1, 1_500) \
            + self.section("xbmc/c.cpp", 1, 1_500)
        self.assertEqual([len(review.changed_lines(p)) for p in review.diff_parts(diff)],
                         [1_503, 1_500])

    def test_small_last_part_joins_the_one_before(self):
        """A small last part joins the part before it when both fit in one part's size."""
        diff = self.section("xbmc/a.cpp", 1, 1_200) + self.section("xbmc/b.cpp", 1, 1_200) \
            + self.section("xbmc/c.cpp", 1, 1_100) + self.section("xbmc/d.cpp", 1, 300)
        self.assertEqual([len(review.changed_lines(p)) for p in review.diff_parts(diff)],
                         [1_200, 1_200, 1_400])

    def test_hunk_cut_keeps_both_sides_numbered(self):
        """A cut hunk's pieces carry the old and new line numbers each side has reached."""
        body = "".join(f" c{n}\n-o{n}\n+n{n}\n+}}\n" for n in range(1, 401))
        pieces = review.hunk_pieces(f"@@ -10,800 +20,1200 @@ f()\n{body}", 500)
        self.assertEqual([p.split("\n", 1)[0] for p in pieces],
                         ["@@ -10,334 +20,501 @@ f()", "@@ -344,334 +521,501 @@",
                          "@@ -678,132 +1022,198 @@"])
        self.assertEqual("".join(p.split("\n", 1)[1] for p in pieces), body)

    def test_wide_diff_split_in_order(self):
        """A wide diff splits by file into at most the cap, in order, leaving out docs and PO."""
        names = [f"xbmc/f{n:02}.cpp" for n in range(30)]
        diff = "".join(self.section(name, 1, 300) for name in names)
        diff += self.section("docs/a.md", 1, 50)
        parts = review.diff_parts(diff)
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(len(parts), review.PART_MAX)
        self.assertEqual("".join(parts), diff.split("diff --git a/docs", 1)[0])
        for part in parts:
            self.assertLessEqual(len(review.changed_lines(part)), 1_500)

    def test_large_file_split_at_hunks(self):
        """A file over a part's size splits between hunks, each piece keeping the file header."""
        diff = self.section("xbmc/big.cpp", 12, 300)
        parts = review.diff_parts(diff)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertTrue(part.startswith("diff --git a/xbmc/big.cpp b/xbmc/big.cpp\n"
                                            "--- a/xbmc/big.cpp\n+++ b/xbmc/big.cpp\n@@ "))
        self.assertEqual(sum(part.count("@@ -") for part in parts), 12)

    def test_parts_written_for_a_full_review_only(self):
        """Parts go to parts/ with their names printed; a re-review prints none."""
        diff = "".join(self.section(f"xbmc/f{n}.cpp", 1, 1_000) for n in range(4))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(review, "RUN_DIR", Path(tmp)):
            (Path(tmp) / "full.diff").write_text(diff)
            with mock.patch("builtins.print") as printed:
                review.cmd_parts()
            names = json.loads(printed.call_args.args[0])
            self.assertEqual(names, [str(n) for n in range(1, len(names) + 1)])
            self.assertTrue((Path(tmp) / "parts" / f"{names[-1]}.diff").exists())
            (Path(tmp) / "new.diff").write_text("")
            with mock.patch("builtins.print") as printed:
                review.cmd_parts()
            printed.assert_not_called()

    def test_part_schema_has_the_fields_part_runs_return(self):
        """A part run's schema holds exactly the fields PART.md tells it to return."""
        bot = Path(review.__file__).parent
        asked = re.search(r"Return only (.+?);", (bot / "PART.md").read_text(), re.S)
        text = (bot / ".github" / "workflows" / "review-part.yml").read_text()
        kept = re.search(r"\.items\.properties\.message\)\),\s*([\w, ]+)\} \| with_entries", text)
        assert asked and kept
        self.assertEqual({"findings", *kept[1].split(", ")},
                         set(re.findall(r"`(\w+)`", asked[1])))

    def test_part_run_scoped(self):
        """A part run gets its diff as scope.diff, with knowledge and touches built from it."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "write_knowledge") as knowledge, \
                mock.patch.object(review, "write_touches") as touches, \
                mock.patch.object(sys, "argv", ["review.py", "part", "2"]):
            (Path(tmp) / "parts").mkdir()
            (Path(tmp) / "parts" / "1.diff").write_text("one")
            (Path(tmp) / "parts" / "2.diff").write_text("two")
            review.cmd_part()
            self.assertEqual((Path(tmp) / "scope.diff").read_text(), "two")
            self.assertFalse((Path(tmp) / "parts").exists())
        knowledge.assert_called_once_with("two")
        touches.assert_called_once_with("two")

    def test_addon_part_keeps_its_prepared_knowledge(self):
        """An add-on's part run keeps the prepared knowledge.md and gets no touches.txt."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                mock.patch.object(sys, "argv", ["review.py", "part", "1"]):
            (Path(tmp) / "parts").mkdir()
            (Path(tmp) / "parts" / "1.diff").write_text(self.section("plugin.x/a.py", 1, 1))
            (Path(tmp) / "knowledge.md").write_text("add-on facts")
            review.cmd_part()
            self.assertEqual((Path(tmp) / "knowledge.md").read_text(), "add-on facts")
            self.assertEqual({path.name for path in Path(tmp).iterdir()},
                             {"knowledge.md", "scope.diff"})

    def test_whole_run_gets_the_parts_results(self):
        """The whole run's parts.json lists each part's files and findings, or marks it missing."""
        finding = {"path": "xbmc/a.cpp", "line": 3, "severity": "Minor", "title": "t",
                   "problem": "p", "fix": "f"}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(sys, "argv", ["review.py", "part", "whole"]):
            run = Path(tmp)
            (run / "parts").mkdir()
            (run / "results").mkdir()
            for number in (1, 2, 10):
                (run / "parts" / f"{number}.diff").write_text(self.section(f"f{number}.cpp", 1, 1))
            (run / "results" / "part-1.json").write_text(json.dumps({"findings": [finding]}))
            (run / "results" / "part-2.json").write_text("")
            (run / "results" / "part-10.json").write_text(json.dumps({"withheld": True}))
            review.cmd_part()
            parts = json.loads((run / "parts.json").read_text())
            self.assertFalse((run / "results").exists())
            self.assertFalse((run / "parts").exists())
            self.assertEqual((run / "missing" / "2.diff").read_text(),
                             self.section("f2.cpp", 1, 1))
        self.assertEqual(parts["parts"], [{"part": 1, "files": ["f1.cpp"],
                                           "findings": [finding], "set_aside": [],
                                           "doubts": []}])
        self.assertEqual(parts["missing"], [
            {"part": 2, "files": ["f2.cpp"], "diff": "missing/2.diff"},
            {"part": 10, "files": ["f10.cpp"], "diff": "missing/10.diff"}])

    @staticmethod
    def finding(line, severity, title, *replaces):
        """Build a finding in a.cpp that replaces the ones at the given lines of that file."""
        places = [{"path": "a.cpp", "line": number} for number in replaces]
        return {"path": "a.cpp", "line": line, "severity": severity, "title": title,
                **({"replaces": places} if places else {})}

    @staticmethod
    def merged(parts, own):
        """Merge each part's findings with the whole run's and return the result."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(review, "RUN_DIR", Path(tmp)):
            (Path(tmp) / "parts.json").write_text(json.dumps(
                {"parts": [{"part": n, "findings": part} for n, part in enumerate(parts, 1)]}))
            (Path(tmp) / "result.json").write_text(
                json.dumps({"verdict": "Needs more work", "findings": own}))
            review.cmd_merge()
            return json.loads((Path(tmp) / "result.json").read_text())

    def test_merge_keeps_the_gravest_at_a_line(self):
        """Parts' findings join the whole run's; at a shared line the gravest one is kept."""
        result = self.merged(
            [[self.finding(3, "Minor", "part minor"), self.finding(9, "Moderate", "part only")]],
            [self.finding(3, "Serious", "whole serious"), self.finding(5, "Minor", "own")])
        self.assertEqual([f["title"] for f in result["findings"]],
                         ["part only", "whole serious", "own"])
        self.assertEqual(result["verdict"], "Needs more work")

    def test_merge_keeps_every_finding_a_run_has_at_one_line(self):
        """Two problems a run has at a line both stay, unless an earlier run's is as grave."""
        own = [self.finding(2, "Serious", "key in log"), self.finding(2, "Serious", "token in log")]
        for part, kept in (("Moderate", ["key in log", "token in log"]), ("Serious", ["part"])):
            result = self.merged([[self.finding(2, part, "part")]], own)
            self.assertEqual([f["title"] for f in result["findings"]], kept)

    def test_merge_posts_one_fault_of_several_parts_once(self):
        """A whole-run finding takes the place of the part findings it names, its own line too."""
        result = self.merged(
            [[self.finding(116, "Serious", "part one"), self.finding(7, "Minor", "other")],
             [self.finding(131, "Serious", "part two")]],
            [self.finding(131, "Serious", "both", 116, 131, 999)])
        self.assertEqual([f["title"] for f in result["findings"]], ["other", "both"])
        self.assertNotIn("replaces", result["findings"][1])

    def test_merge_keeps_a_graver_part_finding(self):
        """A finding replaces no graver one; of two that name a place the graver one counts."""
        parts = [[self.finding(3, "Serious", "crash"), self.finding(8, "Moderate", "stall")]]
        own = [self.finding(20, "Minor", "small", 3, 8), self.finding(30, "Moderate", "mid", 3, 8)]
        self.assertEqual([f["title"] for f in self.merged(parts, own)["findings"]],
                         ["crash", "small", "mid"])

    def test_only_the_whole_run_may_replace(self):
        """Only the whole run's schema and instructions have the field that replaces findings."""
        bot = Path(review.__file__).parent
        text = (bot / ".github" / "workflows" / "review-part.yml").read_text()
        self.assertIn("(.replaces = {", text.split("= whole ]; then\n", 1)[1].split("else\n")[0])
        for name in ("WHOLE.md", "ADDON_WHOLE.md"):
            self.assertIn("`replaces`", (bot / name).read_text())
        for name in ("PART.md", "ADDON_PART.md", "schema.json"):
            self.assertNotIn("replaces`", (bot / name).read_text())

    def test_merge_leaves_an_unusable_result(self):
        """A withheld or empty whole result stays as it is."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(review, "RUN_DIR", Path(tmp)):
            (Path(tmp) / "parts.json").write_text(json.dumps({"parts": [], "missing": []}))
            for text in ("", json.dumps({"withheld": True})):
                (Path(tmp) / "result.json").write_text(text)
                review.cmd_merge()
                self.assertEqual((Path(tmp) / "result.json").read_text(), text)


class LedgerTests(unittest.TestCase):
    """Dropped candidates kept encrypted for the next review and never in the public result."""

    KEY = {"LEDGER_KEY": "test key"}
    DROPPED = [{"id": "", "place": "a.cpp:3", "problem": "p", "reason": "disproved",
                "proof": "a.cpp:9 checks it"}]

    def sealed(self, items):
        """Return ledger bytes sealing the given candidates under the test key."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY), \
                mock.patch.object(review, "RUN_DIR", Path(tmp)):
            review.seal(items)
            return (Path(tmp) / review.LEDGER).read_bytes()

    def test_keep_moves_dropped_into_the_ledger(self):
        """The result loses its dropped list, which goes to the encrypted ledger only."""
        output = dict(RESULT, dropped=self.DROPPED)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY):
            run, execution = Path(tmp, "run"), Path(tmp, "execution.json")
            execution.write_text(json.dumps([{"type": "result", "structured_output": output}]))
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
                review.cmd_keep()
            self.assertEqual(json.loads((run / "result.json").read_text()), RESULT)
            ledger = (run / review.LEDGER).read_bytes()
            self.assertNotIn(b"a.cpp:9", ledger)
            self.assertEqual(review.unseal(ledger), self.DROPPED)

    def test_keep_seals_the_last_usage_reading_for_the_relay(self):
        """The last usage reading with a reset time goes to the relay, sealed and never printed."""
        def event(**week):
            return {"type": "rate_limit_event",
                    "rate_limit_info": {"unifiedWindows": {"seven_day": week}}}
        seen = [event(utilization=0.41, resetsAt=1800), event(utilization=0.42, resetsAt=1800)]
        for events, sent in ((seen, [{"used": 0.42, "reset": 1800}]),
                             ([*seen, event(utilization=0.43)], [{"used": 0.42, "reset": 1800}]),
                             ([event(utilization=0.43), "x"], None)):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY), \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "tell_relay") as told, \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                execution, sealed = Path(tmp, "execution.json"), Path(tmp, review.READING)
                execution.write_text(json.dumps(events))
                with mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
                    review.cmd_keep()
                self.assertEqual(sealed.exists(), sent is not None)
                if sent:
                    self.assertNotIn(b"0.42", sealed.read_bytes())
                    review.cmd_reading()
                self.assertEqual([c.args for c in told.call_args_list],
                                 [("usage", reading) for reading in sent or []])
                self.assertEqual(out.getvalue(), "")

    def test_keep_adds_back_recalled_entries_the_run_left_out(self):
        """A recalled entry the result does not return under its id stays in the ledger."""
        answered = dict(self.DROPPED[0], id="d1", reason="unreachable")
        missed = dict(self.DROPPED[0], id="d2", place="b.cpp:4")
        output = dict(RESULT, dropped=[answered] + self.DROPPED)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY):
            run, execution = Path(tmp, "run"), Path(tmp, "execution.json")
            run.mkdir()
            (run / "dropped.json").write_text(json.dumps([dict(answered, reason="unproven"),
                                                          missed]))
            execution.write_text(json.dumps([{"type": "result", "structured_output": output}]))
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
                review.cmd_keep()
            self.assertEqual(review.unseal((run / review.LEDGER).read_bytes()),
                             [answered] + self.DROPPED + [missed])

    def list_run(self, rows, recalled=()):
        """Return a run folder holding a candidate list with these rows, and recalled entries."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run = Path(folder.name)
        (run / review.CANDIDATES).write_text("".join(f"{row}\n" for row in [*rows, "LIST-END"]))
        if recalled:
            (run / "dropped.json").write_text(json.dumps(recalled))
        return run

    def list_check(self, run, **result):
        """Return what the hook refuses the result with, or None when it lets it through."""
        with mock.patch.object(review, "RUN_DIR", run), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"tool_input": result}))), \
                mock.patch("builtins.print") as printed:
            review.cmd_list_check()
        if not printed.called:
            return None
        answer = json.loads(printed.call_args[0][0])["hookSpecificOutput"]
        self.assertEqual(answer["permissionDecision"], "deny")
        return answer["permissionDecisionReason"]

    def test_keep_builds_the_ledger_from_the_candidate_list(self):
        """Dropped and open candidates and unanswered recalls are kept, shown ones are not."""
        recalled = [dict(self.DROPPED[0], id=f"d{n}", place=f"old.cpp:{n}") for n in (1, 2, 3)]
        run = self.list_run(["1\topen\ta.cpp:1\tphoto lost", "1\treported\ta.cpp:9\tshown",
                             "2\topen\tb.cpp:2\tother callers?",
                             "2\tdisproved\tc.cpp:9\tall end it",
                             "3\topen\tb.cpp:7\tnever read", "d1\tdisproved\told.cpp:4\tchecked",
                             "d2\treported\told.cpp:8\tcrashes"], recalled)
        execution = run / "execution.json"
        execution.write_text(json.dumps([{"type": "result", "structured_output": RESULT}]))
        with mock.patch.dict(os.environ, self.KEY), mock.patch.object(review, "RUN_DIR", run), \
                mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
            review.cmd_keep()
            kept = review.unseal((run / review.LEDGER).read_bytes())
        self.assertEqual(json.loads((run / "result.json").read_text()), RESULT)
        self.assertEqual(kept, [
            {"id": "", "place": "b.cpp:2", "problem": "other callers?", "reason": "disproved",
             "proof": "c.cpp:9: all end it"},
            {"id": "", "place": "b.cpp:7", "problem": "never read", "reason": "unproven",
             "proof": review.LEFT_OPEN},
            {"id": "d1", "place": "old.cpp:1", "problem": "p", "reason": "disproved",
             "proof": "old.cpp:4: checked"},
            recalled[2]])

    def test_queued_run_with_a_list_keeps_no_ledger(self):
        """A run that ended without a review gives no ledger entries, even with a list."""
        run = self.list_run(["1\topen\ta.cpp:1\tphoto lost"])
        with mock.patch.object(review, "RUN_DIR", run):
            self.assertIsNone(review.ledger_entries({"queued": True}))

    def test_unsettled_list_is_refused_once(self):
        """The first result is refused with the numbers to settle, the second goes through."""
        run = self.list_run(["1\topen\ta.cpp:1\tphoto lost",
                             "2\topen\tb.cpp:2\tq", "2\twanted\t-\tso",
                             "3\topen\tb.cpp:3\tq", "3\tdisproved\t-\tcannot happen",
                             "4\topen\tb.cpp:4\tq", "4\tunreachable\txbmc/\tno `Reset(` caller",
                             "5\topen\tb.cpp:5\tq", "5\tpredates\t-\tCMakeLists.txt:12 has it"],
                            [dict(self.DROPPED[0], id="d1", reason="unproven"),
                             dict(self.DROPPED[0], id="d2", reason="disproved")])
        said = self.list_check(run) or ""
        self.assertIn(" Still open: 1. No row for: d1. No code named for: 3. ", said)
        self.assertIsNone(self.list_check(run))

    def test_wanted_needs_a_quote_of_the_pull_request(self):
        """An older comment is asked about; the description, cut or wrapped, and new lines pass."""
        rows = [f"{n}\topen\ta.cpp:{n}\tq" for n in range(1, 7)]
        run = self.list_run([*rows, '1\twanted\ta.cpp:9\tcomment: "so that we can move back"',
                             '2\twanted\t-\tdescription: "Back leaves the window"',
                             '3\twanted\t-\tdescription: "Note ... leaves"; more',
                             '4\twanted\ta.cpp:4\tcomment: “keeps the old folder”',
                             "5\twanted\t-\tthe description says so",
                             '6\twanted\t-\tdescription: "Note ... never written"'])
        (run / "pr.json").write_text(json.dumps({"body": "Note that `Back` leaves\nthe window."}))
        (run / "full.diff").write_text("+++ b/a.cpp\n-// so that we can move back\n"
                                       "+  // keeps the old\n+  // folder\n")
        said = self.list_check(run) or ""
        self.assertIn(f" Wanted without its words: 1, 5, 6. {review.OLD_COMMENT} ", said)
        self.assertIsNone(self.list_check(run))

    def test_unreachable_needs_more_than_a_search_of_one_skin(self):
        """A search of one skin is asked about; a code line or a case inside that skin passes."""
        rows = [f"{n}\topen\ta.cpp:{n}\tq" for n in range(1, 5)]
        run = self.list_run([*rows, "5\topen\taddons/skin.estuary/xml/Home.xml:7\tq",
                             "1\tunreachable\taddons/skin.estuary/xml\tno `<group` that wide",
                             "2\tunreachable\taddons/skin.estuary/xml\tb.cpp:9 clamps the width",
                             "3\tunreachable\t.\tno `Reset(` caller",
                             "4\tunreachable\tb.cpp:4\tclamped there",
                             "5\tunreachable\taddons/skin.estuary\tno other include"])
        said = self.list_check(run) or ""
        self.assertIn(f" Unreachable from one skin: 1. {review.ONE_SKIN} ", said)
        self.assertIsNone(self.list_check(run))

    def test_settled_list_and_a_run_without_one_pass(self):
        """A settled list is not asked about, and neither is a run that keeps none."""
        run = self.list_run(["1\topen\ta.cpp:1\tq", "1\tdisproved\ta.cpp:9\tchecked there"])
        self.assertIsNone(self.list_check(run))
        (run / review.CANDIDATES).unlink()
        self.assertIsNone(self.list_check(run))

    def test_missing_tier_is_asked_about_where_one_applies(self):
        """A result without a tier is refused once, on its own or beside an open candidate."""
        for rows, tier, facts, asked in (
                (["1\taside\ta.cpp:1\tq"], "none", {"label": None}, 1),
                (["1\topen\ta.cpp:1\tq"], "none", {"label": None}, 2),
                (["1\taside\ta.cpp:1\tq"], "none", None, 0),
                (["1\taside\ta.cpp:1\tq"], "B", {"label": None}, 0)):
            with self.subTest(rows=rows, tier=tier, facts=facts):
                run = self.list_run(rows)
                (run / "status.json").write_text(json.dumps({"tier": facts}))
                said = self.list_check(run, tier=tier) or ""
                self.assertEqual(said.count("This is asked once."), asked)
                self.assertEqual(review.TIER_ASK in said, bool(asked))
                self.assertIsNone(self.list_check(run, tier=tier))

    def test_a_message_check_is_not_asked_for_a_tier(self):
        """A run without the code in front of it can't judge a tier the last review left out."""
        run = self.list_run([])
        (run / review.CANDIDATES).unlink()
        (run / "status.json").write_text(json.dumps({"tier": {"label": None}}))
        (run / "messages.md").write_text("m")
        self.assertIsNone(self.list_check(run, tier="none"))

    def test_empty_list_is_asked_about(self):
        """A list without rows is asked about once."""
        run = self.list_run([])
        self.assertIn(review.NO_ROWS, self.list_check(run) or "")
        self.assertIsNone(self.list_check(run))

    def test_list_states_match_the_schema_and_the_instructions(self):
        """Drop states are ledger reasons; LIST.md names every state and its example passes."""
        bot = Path(review.__file__).parent
        reasons = json.loads((bot / "schema.json").read_text())["properties"]["dropped"]
        self.assertLessEqual(set(review.DROP_STATES),
                             set(reasons["items"]["properties"]["reason"]["enum"]))
        text = (bot / "LIST.md").read_text()
        for state in review.SHOWN_STATES + review.DROP_STATES:
            self.assertIn(f"`{state}`", text)
        rows = [line for line in text.splitlines() if re.match(r"\d\t", line)]
        run = self.list_run(rows)
        self.assertEqual(len(rows), 4)
        self.assertIsNone(self.list_check(run))

    def instructions(self, kind, target="master", files=()):
        """Return the instructions of one kind of run on this target branch with these files."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(sys, "argv", ["review.py", "instructions", kind]), \
                mock.patch("builtins.print") as printed:
            for name, text in {"pr.json": json.dumps({"target": target}), **dict(files)}.items():
                (Path(tmp) / name).write_text(text)
            review.cmd_instructions()
        return printed.call_args.args[0]

    def test_a_run_gets_only_the_sections_it_can_use(self):
        """Each kind of run has its sections in order; a first review has no re-review one."""
        begin = ["role", "inputs", "kodi"]
        decide = ["decide", "finding", "beside_findings", "writing"]
        for kind, names in (
                ("review", [*begin, "find", "candidate_list", "example", *decide, "result"]),
                ("part", [*begin, "find", *decide, "part"]),
                ("whole", [*begin, "find", *decide, "result", "whole"]),
                ("answer", [*begin, "rereview", *decide, "answer"])):
            with self.subTest(kind=kind):
                text = self.instructions(kind)
                self.assertEqual(re.findall(r"(?m)^<(\w+)>$", text), names)
                self.assertEqual(sorted(re.findall(r"(?m)^</(\w+)>$", text)), sorted(names))

    def test_rereview_and_backport_sections_follow_the_inputs(self):
        """A re-review and a pull request to Piers add their sections before the search starts."""
        for files, there in (({"prior.json": "[]"}, False), ({"prior.json": '[{"id": "a"}]'}, True),
                             ({"last-review.md": "### Ready"}, True), ({"new.diff": ""}, True)):
            with self.subTest(files=files):
                self.assertEqual("<rereview>" in self.instructions("review", files=files), there)
        text = self.instructions("review", "Piers", {"new.diff": ""})
        order = [text.index(f"\n<{name}>\n") for name in ("kodi", "rereview", "backport", "find")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("<backport>", self.instructions("review"))

    def addon_sections(self, kind, files=(), full=""):
        """Return the names of an add-on run's sections in order, after checking each is closed."""
        with mock.patch.dict(os.environ, {"ADDON_FOLDER": "script.a", "FULL_ADDON": full}):
            text = self.instructions(kind, "piers", files)
        names = re.findall(r"(?m)^<(\w+)>$", text)
        self.assertEqual(sorted(re.findall(r"(?m)^</(\w+)>$", text)), sorted(names))
        return names

    def test_addon_run_gets_only_the_sections_it_can_use(self):
        """An add-on run has its sections in order, re-review and check ones only when needed."""
        begin, find = ["role", "inputs"], ["find", "addon_rules"]
        decide = ["decide", "finding", "beside_findings", "writing"]
        for kind, names in (
                ("review", [*begin, *find, "scope", *decide, "result"]),
                ("part", [*begin, *find, "scope", *decide, "part"]),
                ("whole", [*begin, *find, "scope", *decide, "result", "whole"]),
                ("answer", [*begin, "rereview", *find, *decide, "answer"])):
            with self.subTest(kind=kind):
                self.assertEqual(self.addon_sections(kind), names)
                self.assertEqual(self.addon_sections(kind, full="1"), names)
        self.assertIn("rereview", self.addon_sections("review", {"new.diff": ""}))
        for files, there in (({"addon-check.json": '{"errors": 0}'}, False),
                             ({"addon-check.json": '{"errors": 2}'}, True),
                             ({"feedback.md": "# Feedback 3"}, True)):
            with self.subTest(files=files):
                self.assertEqual("checks" in self.addon_sections("whole", files), there)
                self.assertNotIn("checks", self.addon_sections("part", files))

    def test_task_follows_the_prepared_files(self):
        """The review prompts put the prepared files first and the task last."""
        folder = Path(review.__file__).parent / ".github" / "workflows"
        for name in ("review.yml", "review-part.yml"):
            text = (folder / name).read_text()
            self.assertLess(text.index("steps.prep.outputs.preload"),
                            text.index("${{ steps.prep.outputs.task }} pull request"))

    def test_no_key_no_ledger(self):
        """Without the key the dropped list is still kept out of the result, and nowhere else."""
        output = dict(RESULT, dropped=self.DROPPED)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LEDGER_KEY": ""}):
            run, execution = Path(tmp, "run"), Path(tmp, "execution.json")
            execution.write_text(json.dumps([{"type": "result", "structured_output": output}]))
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(sys, "argv", ["review.py", "keep", str(execution)]):
                review.cmd_keep()
            self.assertNotIn("dropped", json.loads((run / "result.json").read_text()))
            self.assertFalse((run / review.LEDGER).exists())

    def test_wrong_key_reads_nothing(self):
        """A ledger sealed under another key, or garbage, unseals to an empty list."""
        ledger = self.sealed(self.DROPPED)
        with mock.patch.dict(os.environ, {"LEDGER_KEY": "other"}):
            self.assertEqual(review.unseal(ledger), [])
        with mock.patch.dict(os.environ, self.KEY):
            self.assertEqual(review.unseal(b"not a ledger"), [])

    def test_merge_adds_the_parts_ledgers(self):
        """The whole run's ledger ends up with its own entries and every part's."""
        part = [dict(self.DROPPED[0], place="b.cpp:1")]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY):
            run, parts = Path(tmp, "run"), Path(tmp, "ledgers")
            run.mkdir()
            parts.mkdir()
            (run / review.LEDGER).write_bytes(self.sealed(self.DROPPED))
            (parts / "ledger-2.enc").write_bytes(self.sealed(part))
            with mock.patch.object(review, "RUN_DIR", run), \
                    mock.patch.object(sys, "argv", ["review.py", "merge", str(parts)]):
                review.cmd_merge()
            self.assertEqual(review.unseal((run / review.LEDGER).read_bytes()),
                             self.DROPPED + part)

    def test_recall_numbers_entries_and_keeps_a_copy_for_the_whole_run(self):
        """Recall writes dropped.json with fresh ids; the whole run reads the copy it kept."""
        ledger = self.sealed(self.DROPPED * 2)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, self.KEY), \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "fetch_ledger", return_value=ledger), \
                mock.patch("builtins.print"):
            with mock.patch.object(sys, "argv", ["review.py", "recall"]):
                review.cmd_recall()
            first = (Path(tmp) / "dropped.json").read_text()
            (Path(tmp) / "dropped.json").unlink()
            with mock.patch.object(sys, "argv", ["review.py", "recall", "kept"]):
                review.cmd_recall()
            self.assertEqual((Path(tmp) / "dropped.json").read_text(), first)
        self.assertEqual([entry["id"] for entry in json.loads(first)], ["d1", "d2"])

    def test_fetch_takes_the_newest_live_ledger(self):
        """An expired ledger is skipped and the newest remaining one is downloaded."""
        artifacts = {"artifacts": [
            {"id": 1, "created_at": "2026-12-01T00:00:00Z", "expired": False},
            {"id": 3, "created_at": "2026-12-09T00:00:00Z", "expired": True},
            {"id": 2, "created_at": "2026-12-05T00:00:00Z", "expired": False}]}
        archive = io.BytesIO()
        with review.zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr(review.LEDGER, b"sealed")
        done = subprocess.CompletedProcess([], 0, stdout=archive.getvalue())
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/bot", "FORK_PR": "7"}), \
                mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                mock.patch.object(review, "request", return_value=artifacts) as listed, \
                mock.patch.object(review.subprocess, "run", return_value=done) as run:
            self.assertEqual(review.fetch_ledger(), b"sealed")
        self.assertIn("name=ledger-xbmc-xbmc-7", listed.call_args.args[1])
        self.assertEqual(run.call_args.args[0][-1], "repos/o/bot/actions/artifacts/2/zip")

    def test_libs_follow_the_calls_in_the_diff(self):
        """Libraries come for API names, Kodi or build files, DVD ones as a pair, DRM for GBM."""
        depends = "diff --git a/tools/depends/target"
        cases = {f"{depends}/libbluray/005-audio.patch b/x\n": (["LIBBLURAY"], 0),
                 f"{depends}/libnfs/Makefile b/x\n": (["LIBNFS"], 0),
                 f"{depends}/ffmpeg/FFMPEG-VERSION b/x\n": (["FFMPEG"], 0),
                 f"{depends}/libass/Makefile b/x\n": ([], 0),
                 "+  avcodec_send_packet(ctx, pkt);\n": (["FFMPEG"], 0),
                 "+  if (hints.profile == AV_PROFILE_AAC_HE)\n": (["FFMPEG"], 0),
                 "+  picture.color_space = AVCOL_SPC_BT709;\n": (["FFMPEG"], 0),
                 "+  av_dict_set(&opts, key, value, 0);\n": (["FFMPEG"], 0),
                 "+  bd_get_event(m_bd, &m_event);\n": (["LIBBLURAY"], 0),
                 "   case BD_EVENT_POPUP:\n": (["LIBBLURAY"], 0),
                 "diff --git a/xbmc/cores/VideoPlayer/DVDInputStreams/DVDInputStreamBluray.h b/x\n":
                     (["LIBBLURAY"], 0),
                 "+  nfs_pread(ctx, fh, buf, size, 0);\n": (["LIBNFS"], 0),
                 "diff --git a/xbmc/filesystem/NFSFile.cpp b/x\n": (["LIBNFS"], 0),
                 "+  avcodec_open2(c); nfs_close(ctx, fh);\n": (["FFMPEG", "LIBNFS"], 0),
                 "+  m_dll.dvdnav_still_skip(m_dvdnav);\n": (["LIBDVDNAV", "LIBDVDREAD"], 0),
                 f"{depends}/libdvdread/Makefile b/x\n": (["LIBDVDNAV", "LIBDVDREAD"], 0),
                 "diff --git a/xbmc/cores/VideoPlayer/DVDInputStreams/DllDvdNav.h b/x\n":
                     (["LIBDVDNAV", "LIBDVDREAD"], 0),
                 "diff --git a/xbmc/cores/DllLoader/exports/wrapper.c b/x\n":
                     (["LIBDVDNAV", "LIBDVDREAD"], 0),
                 "diff --git a/xbmc/windowing/gbm/DRMAtomic.cpp b/x\n": ([], 1),
                 "+  if (m_type == BLURAY_PLAYLIST) nfs = GetNfs();\n": ([], 0)}
        for diff, (libs, linux) in cases.items():
            with self.subTest(diff=diff), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.dict(os.environ, {"BASE_SHA": "b" * 40}), \
                    mock.patch.object(review.lookup, "source", return_value="") as got, \
                    mock.patch.object(review, "fetch_linux") as got_linux, \
                    mock.patch("builtins.print"):
                (Path(tmp) / "full.diff").write_text(diff)
                review.cmd_libs()
                self.assertEqual((Path(tmp) / ".kodi-ref").read_text(), "b" * 40)
                self.assertEqual([call.args[0].upper() for call in got.call_args_list], libs)
                self.assertEqual(got_linux.call_count, linux)


class TouchesTests(unittest.TestCase):
    """The state and functions a change touches, with their uses, listed before the review."""

    DIFF = ("diff --git a/xbmc/A.cpp b/xbmc/A.cpp\n--- a/xbmc/A.cpp\n+++ b/xbmc/A.cpp\n"
            "@@ -10,3 +10,4 @@ bool CA::Load(int x)\n x\n+y\n"
            "@@ -40,2 +41,4 @@ TEST_F(ATest, Load)\n+void CA::Reset()\n+{\n"
            "diff --git a/README.md b/README.md\n--- a/README.md\n+++ b/README.md\n"
            "@@ -1,1 +1,2 @@ void Docs()\n+text\n")

    STATE_DIFF = ("diff --git a/xbmc/A.cpp b/xbmc/A.cpp\n--- a/xbmc/A.cpp\n+++ b/xbmc/A.cpp\n"
                  "@@ -3,3 +3,5 @@ void CA::Stop()\n x\n-  m_open = true;\n"
                  "+  case GUI_MSG_PLAYBACK_ERROR:\n+    item->SetProperty(\"unplayable\", true);\n"
                  "+    tag.m_strTitle = name; info.total = 0;\n"
                  "+  Get(CSettings::SETTING_LOOKANDFEEL_SKIN);\n y\n")

    def in_repo(self, files, run):
        """Run a callable inside a throwaway git repo of sample files, returning its result."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).parent.mkdir(parents=True, exist_ok=True)
                Path(tmp, name).write_text(text)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            here = os.getcwd()
            os.chdir(tmp)
            try:
                return run()
            finally:
                os.chdir(here)

    def test_functions_come_from_hunks_and_definitions(self):
        """Functions come from hunk headers and qualified definitions, not macros or other files."""
        self.assertEqual(review.changed_functions(self.DIFF), ["Load", "Reset"])

    def test_too_many_uses_become_a_count(self):
        """A function used too often gets a count, and the list stops at its budget."""
        found = {"Load": ["a.cpp:1:  Load(1);"], "Reset": ["x"] * (review.CALLER_LIMIT + 1)}
        with mock.patch.object(review, "uses", side_effect=found.get):
            self.assertEqual(review.function_lines(self.DIFF, 1000),
                             ["Load:", "a.cpp:1: Load(1);", "",
                              f"Reset: {review.CALLER_LIMIT + 1} uses, too many to list", ""])
            self.assertEqual(review.function_lines(self.DIFF, 10), ["More functions not listed."])

    def test_uses_searches_tracked_sources_by_whole_word(self):
        """Only tracked source files count, and a longer name does not match."""
        found = self.in_repo({"a.cpp": "Load(1);\nLoader x;\n", "b.md": "Load\n"},
                             lambda: review.uses("Load"))
        self.assertEqual(found, ["a.cpp:1:Load(1);"])

    def test_added_lines(self):
        """Only added lines are counted, on the new side's numbering."""
        self.assertEqual(review.added_lines(self.STATE_DIFF), {"xbmc/A.cpp": {4, 5, 6, 7}})

    def test_touched_state(self):
        """Members, fields, message ids, settings and property keys come from changed lines."""
        self.assertEqual(review.touched_state(self.STATE_DIFF),
                         [("m_open", "member"), ("m_strTitle", "member"), ("total", "field"),
                          ("GUI_MSG_PLAYBACK_ERROR", "message"),
                          ("SETTING_LOOKANDFEEL_SKIN", "setting"), ("unplayable", "property")])

    def test_site_roles(self):
        """Each line is read as a write, read, send, handle, define, declare or comment."""
        cases = [("member", "m_a", "a.cpp", "  m_a = 1;", "write"),
                 ("member", "m_a", "a.cpp", "  if (m_a == 1)", "read"),
                 ("member", "m_a", "a.cpp", "  m_a.push_back(x);", "write"),
                 ("member", "m_a", "a.cpp", "  m_a->SetFileName(\"\");", "write"),
                 ("member", "m_a", "a.cpp", "    m_a(nullptr),", "write"),
                 ("member", "m_a", "a.cpp", "  std::swap(m_a, m_b);", "write"),
                 ("member", "m_a", "a.cpp", "  Fill(&m_a);", "write"),
                 ("member", "m_a", "a.cpp", "  return m_a;", "read"),
                 ("member", "m_a", "a.h", "  bool m_a = false;", "declare"),
                 ("member", "m_a", "a.cpp", "  // m_a stays set", "comment"),
                 ("message", "GUI_MSG_X", "a.cpp", "  case GUI_MSG_X:", "handle"),
                 ("message", "GUI_MSG_X", "a.cpp", "  CGUIMessage msg(GUI_MSG_X, 0, 0);", "send"),
                 ("message", "GUI_MSG_X", "a.h", "constexpr int GUI_MSG_X = 4;", "define"),
                 ("setting", "SETTING_X", "a.cpp", "  s->SetBool(CSettings::SETTING_X, true);",
                  "write"),
                 ("setting", "SETTING_X", "a.cpp", "  s->GetBool(CSettings::SETTING_X)", "read"),
                 ("setting", "SETTING_X", "s.xml", '<setting id="a.b" type="boolean">', "define"),
                 ("property", "k", "x.xml", "<visible>Window.Property(k)</visible>", "read")]
        for kind, name, path, text, role in cases:
            self.assertEqual(review.site_role(kind, name, path, text), role, text)

    def test_state_text_lists_writes_first_and_counts_long_reads(self):
        """Writes come before reads, added lines are marked, and a long list keeps only writes."""
        sites = ["a.cpp:9:  if (m_a)", "a.cpp:4:  m_a = 1;", "a.h:2:  bool m_a;"]
        self.assertEqual(review.state_text("m_a", "member", sites, {"a.cpp": {4}}),
                         "m_a (member): 1 write, 1 read\n"
                         "  write  + a.cpp:4: m_a = 1;\n"
                         "  read     a.cpp:9: if (m_a)")
        reads = [f"a.cpp:{n}:  x = m_a;" for n in range(10, 10 + review.STATE_SITE_LIMIT)]
        self.assertEqual(review.state_text("m_a", "member", ["a.cpp:4:  m_a = 1;", *reads], {}),
                         f"m_a (member): 1 write, {review.STATE_SITE_LIMIT} reads in 1 file, "
                         "reads not listed\n  write    a.cpp:4: m_a = 1;")

    def test_member_sites_stay_with_the_class(self):
        """A member's sites are its class's files, its header's includers and outside accesses."""
        files = {"xbmc/A.h": "class CA { bool m_open; };\n",
                 "xbmc/A.cpp": '#include "A.h"\nvoid CA::Stop() { m_open = false; }\n',
                 "xbmc/Sub.cpp": '#include "xbmc/A.h"\nvoid CSub::Go() { if (m_open) {} }\n',
                 "xbmc/Other.cpp": "void COther::Go() { m_open = 1; a->m_open = 2; }\n"}
        found = self.in_repo(files, lambda: review.member_sites("m_open", ["xbmc/A.cpp"]))
        self.assertEqual(found, ["xbmc/A.cpp:2:void CA::Stop() { m_open = false; }",
                                 "xbmc/A.h:1:class CA { bool m_open; };",
                                 "xbmc/Other.cpp:1:void COther::Go() "
                                 "{ m_open = 1; a->m_open = 2; }",
                                 "xbmc/Sub.cpp:2:void CSub::Go() { if (m_open) {} }"])

    def test_command_writes_state_then_functions(self):
        """The command lists the state section before the functions, within one file."""
        files = {"xbmc/A.cpp": "void CA::Stop()\n{\n  m_flag = true;\n  if (m_flag) {}\n}\n"}
        diff = ("diff --git a/xbmc/A.cpp b/xbmc/A.cpp\n--- a/xbmc/A.cpp\n+++ b/xbmc/A.cpp\n"
                "@@ -2,3 +2,4 @@ void CA::Stop()\n {\n+  m_flag = true;\n   if (m_flag) {}\n }\n")

        def run():
            """Run the command on the diff and return what it wrote."""
            Path(".kodi-review-run").mkdir()
            Path(".kodi-review-run/full.diff").write_text(diff)
            review.cmd_touches()
            return Path(".kodi-review-run/touches.txt").read_text()
        text = self.in_repo(files, run)
        self.assertEqual(text, f"{review.TOUCHES_HEAD}\n\n"
                               "m_flag (member): 1 write, 1 read\n"
                               "  write  + xbmc/A.cpp:3: m_flag = true;\n"
                               "  read     xbmc/A.cpp:4: if (m_flag) {}\n\n"
                               f"{review.FUNCTIONS_HEAD}\n"
                               "Stop:\nxbmc/A.cpp:1:void CA::Stop()\n")


class TargetTests(unittest.TestCase):
    """What the target branch changed in a pull request's files after the branch left it."""

    def target(self, renamed="", behind=None, mode="review"):
        """Run the command against a sample upstream repo and return target.diff, "" without one."""
        return self.written(renamed, behind, mode).get("target.diff", "")

    def written(self, renamed="", behind=None, mode="review"):
        """Run the command against a sample upstream repo and return each file it writes."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "upstream")

            def git(*args):
                """Run git in the sample upstream repo and return its output."""
                return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c",
                                       "user.email=t@t", *args], check=True, capture_output=True,
                                      text=True).stdout.strip()

            def commit(subject, **files):
                """Commit the whole tree after writing the named C++ files."""
                for name, text in files.items():
                    (repo / f"{name}.cpp").write_text(text)
                git("add", ".")
                git("commit", "-q", "-m", subject)
            subprocess.run(["git", "init", "-q", "-b", "master", str(repo)], check=True)
            commit("start", a="1\n", b="1\n", old="1\n")
            git("branch", "side")
            commit("base", c="1\n")
            base = git("rev-parse", "HEAD")
            commit("Change a (#5)", a="2\n")
            git("checkout", "-q", "side")
            commit("on the side", b="2\n")
            git("checkout", "-q", "master")
            git("merge", "-q", "--no-ff", "-m", "Merge pull request #6", "side")
            for name in ("strings.po", "README.md"):
                (repo / name).write_text("text\n")
            commit("Change old", old="2\n")
            count = git("rev-list", "--count", f"{base}..master")
            run_dir = Path(tmp, "run")
            run_dir.mkdir()
            (run_dir / "full.diff").write_text(
                f"diff --git a/a.cpp b/a.cpp\n{renamed}@@ -1 +1 @@\n-1\n+3\n"
                "diff --git a/b.cpp b/b.cpp\n@@ -1 +1 @@\n-1\n+3\n")
            given = {path.name for path in run_dir.iterdir()}
            env = {"BASE_SHA": base, "BASE_REF": "master", "GIT_CONFIG_COUNT": "1", "MODE": mode,
                   "BEHIND": count if behind is None else behind,
                   "GIT_CONFIG_KEY_0": f"url.file://{repo}.insteadOf",
                   "GIT_CONFIG_VALUE_0": f"https://github.com/{review.UPSTREAM}.git"}
            with mock.patch.dict(os.environ, env), mock.patch.object(review, "RUN_DIR", run_dir):
                review.cmd_target()
            return {str(path.relative_to(run_dir)): path.read_text() for path in run_dir.rglob("*")
                    if path.is_file() and path.name not in given}

    def test_commits_and_changes_to_the_pull_requests_files(self):
        """Only the target branch's commits and changes to the pull request's files are listed."""
        text = self.target()
        head, *listed = text.split("\n\n")[0].splitlines()
        self.assertTrue(head.startswith("# Commits on master since the merge base"), head)
        self.assertEqual([re.sub(r"^[0-9a-f]+ \S+ ", "", line) for line in listed],
                         ["Merge pull request #6", "b.cpp", "Change a (#5)", "a.cpp"])
        self.assertEqual([path for _, _, path in review.diff_sections(text)], ["a.cpp", "b.cpp"])
        self.assertEqual(text.count("\n-1\n+2"), 2)

    def test_a_renamed_files_old_path_counts(self):
        """The target branch's change to a file the pull request renames is found."""
        self.assertIn("Change old\nold.cpp", self.target("rename from old.cpp\n"))

    def test_nothing_for_a_branch_that_is_not_behind(self):
        """A branch with every commit of the target branch fetches and writes nothing."""
        with mock.patch.object(review, "fetch_target") as fetched:
            self.assertEqual(self.written(behind="0"), {})
        fetched.assert_not_called()

    def test_changes_to_other_files_get_a_diff_each(self):
        """Every commit is listed, and each changed file but translations and docs has a diff."""
        files = self.written()
        self.assertEqual([re.sub(r"^[0-9a-f]+ \S+ ", "", line)
                          for line in files["landed.txt"].splitlines()],
                         ["Change old", "old.cpp", "Merge pull request #6", "b.cpp",
                          "Change a (#5)", "a.cpp"])
        self.assertEqual({name for name in files if name.startswith("landed/")},
                         {f"landed/{name}.cpp.diff" for name in ("a", "b", "old")})
        self.assertTrue(files["landed/old.cpp.diff"].startswith("diff --git a/old.cpp b/old.cpp"))
        self.assertIn("\n-1\n+2\n", files["landed/old.cpp.diff"])

    def test_a_search_of_the_tree_skips_the_landed_diffs(self):
        """The folder of diffs is ignored unless a search names it."""
        self.assertEqual(self.written()[".ignore"], "landed/\n")

    def test_an_answer_gets_the_landed_diffs_alone(self):
        """An answer run writes the landed diffs and no target.diff."""
        files = self.written(mode="answer")
        self.assertNotIn("target.diff", files)
        self.assertIn("landed/a.cpp.diff", files)

    def test_a_long_diff_is_cut_with_small_files_first(self):
        """The files over the limit are cut or left out, and each says so."""
        diff = "".join(review.file_diff(f"{name}.cpp", f"@@ -1 +1 @@\n+{name * size}") + "\n"
                       for name, size in (("z", 900), ("a", 5), ("m", 300)))
        with mock.patch.dict(os.environ, {"BASE_REF": "Piers"}), \
                mock.patch.object(review, "TARGET_DIFF_LIMIT", 200):
            text = review.target_text("\nabc 2026-01-01 S\n\na.cpp\n", diff)
        self.assertTrue(text.startswith("# Commits on Piers since"))
        sections = {path: text[start:end].rstrip() for start, end, path
                    in review.diff_sections(text)}
        self.assertEqual(list(sections), ["a.cpp", "m.cpp", "z.cpp"])
        self.assertTrue(sections["a.cpp"].endswith("+aaaaa"))
        self.assertTrue(sections["m.cpp"].endswith("m\n[cut here]"))
        self.assertTrue(sections["z.cpp"].endswith("[not shown]"))


class RenderCommandTests(unittest.TestCase):
    """Rendering a review without posting it."""

    def render(self, status, result):
        """Run the render command on the given files and return what it printed."""
        with mock.patch.object(sys, "argv", ["review.py", "render", status, result]), \
                mock.patch("builtins.print") as printed:
            review.cmd_render()
        return printed.call_args.args[0]

    def test_unfinished_review(self):
        """A missing or empty result renders as an unfinished review."""
        self.assertEqual(self.render("/nonexistent/status.json", "/nonexistent/result.json"),
                         "The review did not finish.")
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp, "result.json")
            empty.write_text("")
            self.assertEqual(self.render(str(Path(tmp, "status.json")), str(empty)),
                             "The review did not finish.")

    def test_without_status(self):
        """A blind replay has no status file and still renders its findings."""
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp, "result.json")
            finding = {"path": "a.cpp", "line": 2, "severity": "Minor", "title": "Typo",
                       "problem": "Misspelled.", "fix": "Spell it."}
            result.write_text(json.dumps(dict(RESULT, verdict="Needs more work",
                                              findings=[finding])))
            text = self.render(str(Path(tmp, "status.json")), str(result))
        self.assertTrue(text.startswith("### Needs more work · 1 problem (Minor)"))
        self.assertIn("**Minor: Typo**", text)


class WithheldTests(unittest.TestCase):
    """Review output that looks like it carries a credential."""

    def test_credential_is_withheld(self):
        """Only the withheld note is posted, under the old commit, and the command exits with 1."""
        result = dict(RESULT, summary="Found ghp_" + "a" * 36 + " in the log.")
        comment = {"id": 1, "body": f"<!-- kodi-review sha={'a' * 40} -->\nold"}
        with mock.patch.object(review, "summary_comments", return_value=[comment]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "request") as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "RESULT": json.dumps(result)}), \
                self.assertRaises(SystemExit) as stop:
            review.cmd_post()
        self.assertEqual(stop.exception.code, 1)
        request.assert_called_once()
        self.assertEqual(request.call_args.args[2]["body"],
                         f"<!-- kodi-review sha={'a' * 40} -->\n{review.WITHHELD}")

    def test_patterns(self):
        """Anthropic keys, GitHub tokens and fine-grained PATs match; look-alikes do not."""
        for text in ("sk-ant-api03-x", "gho_" + "A1" * 10, "ghs_1234567_eyJhbGciOiJSUzI1NiJ9.e30.x",
                     "github_pat_11ABC"):
            self.assertRegex(text, review.CREDENTIAL)
        for text in ("ghp_short", "sk-other", "github pat"):
            self.assertNotRegex(text, review.CREDENTIAL)


if __name__ == "__main__":
    unittest.main()


class FollowUpTests(unittest.TestCase):
    """Runs started by a push after open findings or by a reply in a finding's thread."""

    def thread(self, *logins, tid="T1"):
        """Return a thread whose first comment is an open finding of the bot."""
        return {"id": tid, "isResolved": False, "path": "a.cpp", "line": 3,
                "comments": {"nodes": [
                    {"databaseId": 11, "body": "**Minor: Found**",
                     "author": {"login": login,
                                "__typename": "Bot" if login == "kodi-review" else "User"}}
                    for login in logins]}}

    def setUp(self):
        """Let every push change the PR's own commits, and its review start without an ask."""
        patcher = mock.patch.object(review, "unchanged_own_mark", return_value="")
        self.own_mark = patcher.start()
        self.addCleanup(patcher.stop)
        self.needs_ask, self.stop_builds = review.needs_ask, review.stop_builds
        ask = mock.patch.object(review, "needs_ask", return_value="")
        self.ask = ask.start()
        self.addCleanup(ask.stop)
        pull = {"number": 7, "user": {"login": "me"}, "labels": []}
        for patch in (mock.patch.object(review, "request", return_value=pull),
                      mock.patch.object(review, "stop_builds"),
                      mock.patch.dict(os.environ, {"FORK_PR": "7"})):
            patch.start()
            self.addCleanup(patch.stop)

    def assert_skips_push(self):
        """Assert the trigger skips the push with the code the workflow cancels the run on."""
        with self.assertRaises(SystemExit) as stop:
            review.cmd_trigger()
        self.assertEqual(stop.exception.code, review.SKIP_EXIT)

    def test_findings_note_a_reply(self):
        """A finding records whether a person replied under it."""
        found = review.earlier_findings([self.thread("kodi-review"),
                                         self.thread("kodi-review", "dev", tid="T2")])
        self.assertEqual([f["replied"] for f in found], [False, True])

    def test_settled_finding_with_a_reply_gets_one(self):
        """Settling replies only where a person replied and the bot can't resolve the thread."""
        prior = [{"id": "T1", "comment": 11, "replied": True},
                 {"id": "T2", "comment": 12, "replied": False}]
        notes = {tid: ("**Fixed in `b`.**\n\n", "Fixed in `b`.") for tid in ("T1", "T2")}
        reply = [("POST", f"/repos/{review.REPO}/pulls/7/comments/11/replies",
                  {"body": f"Fixed in `b`. {review.RESOLVE_NOTE}"})]
        for can, expected in (("false", reply), ("true", [])):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", return_value={"body": "**Minor: A**"}) \
                    as req, mock.patch.dict(os.environ, {"FORK_PR": "7", "CAN_RESOLVE": can}):
                self.assertEqual(review.mark_settled(prior, notes), ["T1", "T2"])
                queued = json.loads((Path(tmp) / "resolve.json").read_text())
            posts = [c.args for c in req.call_args_list if c.args[0] == "POST"]
            self.assertEqual(posts, expected)
            self.assertEqual(queued, [11, 12])

    def test_resolve_only_own_settled_queued_threads(self):
        """A queued thread the bot settled resolves if open; its last reply gets a thumbs-up."""
        def comment(number, login, body="by a person"):
            kind = "Bot" if login in ("kodi-review", "coderabbitai") else "User"
            return {"databaseId": number, "body": body,
                    "author": {"login": login, "__typename": kind}}

        def thread(tid, number, login="kodi-review", body="**Fixed in `b`.**\n\n**Minor: A**",
                   resolved=False, replies=()):
            return {"id": tid, "isResolved": resolved,
                    "comments": {"nodes": [comment(number, login, body), *replies]}}
        replies = [comment(11, "dev"), comment(12, "kodi-review"), comment(13, "author")]
        threads = [thread("T1", 1, replies=replies), thread("T2", 2),
                   thread("T3", 3, resolved=True, replies=[comment(31, "author")]),
                   thread("T4", 4, login="coderabbitai"),
                   thread("T5", 5, body="**Minor: A**"), thread("T6", 6, login="dev"),
                   thread("T7", 7)]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "review_threads", return_value=threads), \
                mock.patch.object(review, "request") as req, \
                mock.patch.object(review, "graphql") as gql:
            (Path(tmp) / "resolve.json").write_text(json.dumps([1, 3, 4, 5, 6, 7]))
            review.cmd_resolve()
        self.assertEqual([c.kwargs["id"] for c in gql.call_args_list], ["T1", "T7"])
        self.assertEqual([c.args for c in req.call_args_list],
                         [("POST", f"/repos/{review.REPO}/pulls/comments/{number}/reactions",
                           {"content": "+1"}) for number in (13, 31)])

    def test_push_recheck_needs_an_open_finding_and_room(self):
        """A push reviews first or with an open finding, below the daily limit, within size."""
        busy = [{"created_at": datetime.now(timezone.utc).isoformat(),
                 "body": ""}] * review.RECHECK_LIMIT
        found, large, once = [self.thread("kodi-review")], review.SIZE_LIMIT + 1, busy[:1]
        cases = [([], once, 0, True), (found, busy, 0, True), (found, once, large, True),
                 ([], [], large, True), (found, once, review.SIZE_LIMIT, False), ([], [], 0, False),
                 (found, busy[1:], 0, False)]
        for threads, summaries, lines, stops in cases:
            with mock.patch.object(review, "review_threads", return_value=threads), \
                    mock.patch.object(review, "summary_comments", return_value=summaries), \
                    mock.patch.object(review, "change_refusal",
                                      return_value=review.size_refusal(lines)), \
                    mock.patch.object(review, "code_unchanged", return_value=False), \
                    mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.dict(os.environ, {"SOURCE": "push"}):
                if stops:
                    self.assert_skips_push()
                else:
                    review.cmd_trigger()
            self.assertEqual(said.called, stops and (lines == large or summaries != once))

    def reason_to_ask(self, lines=9, label="WIP", access="read", repo="xbmc/xbmc", listed=False):
        """Return why a review of such a pull request needs an ask, or an empty string."""
        files = [{"filename": "a.cpp", "additions": lines, "deletions": 0},
                 {"filename": "docs/a.md", "additions": 9000, "deletions": 0}]
        pull = {"user": {"login": "me", "id": 5}, "labels": [{"name": label}]}
        with mock.patch.object(review, "REPO", repo), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "repo_access", return_value=access):
            return self.needs_ask(pull, listed)

    def test_a_large_or_stopped_outside_pull_request_needs_an_ask(self):
        """Outside Kodi PRs do when large or labeled Don't merge; a listed author's always do."""
        most, stop = review.UNASKED_LINES, "Don't merge"
        stopped = review.UNASKED_LABEL.format(label=stop)
        cases: list[tuple[dict, str]] = [
            ({}, ""), ({"lines": most}, ""), ({"lines": most + 1}, review.UNASKED_LARGE),
            ({"lines": most + 1, "access": "write"}, ""),
            ({"lines": most + 1, "repo": "xbmc/repo-scripts"}, ""),
            ({"lines": review.SIZE_LIMIT + 1}, ""),
            ({"label": stop}, stopped), ({"label": "Don't Merge"}, "Merge, so"),
            ({"label": stop, "lines": most + 1, "listed": True}, stopped),
            ({"label": stop, "access": "admin"}, ""),
            ({"label": stop, "repo": "xbmc/repo-scripts"}, ""),
            ({"listed": True, "lines": most + 1}, review.UNASKED_LISTED),
            ({"listed": True, "repo": "xbmc/repo-scripts"}, review.UNASKED_LISTED),
            ({"label": review.UNBUILT_LABEL}, ""),
            ({"label": review.UNBUILT_LABEL, "lines": most + 1},
             f"{review.UNASKED_LARGE} {review.UNBUILT_TEXT}")]
        for given, reason in cases:
            found = self.reason_to_ask(**given)
            self.assertTrue(reason in found if reason else not found, (given, found))
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY_OWNER_ID": "5"}):
            self.assertEqual(self.reason_to_ask(label=stop, lines=most + 1), "")

    def labels_set(self, lines, labels=(), access="read", repo="xbmc/xbmc", events=()):
        """Return the label names a push of such a pull request sets, and what the PR has then."""
        pull = {"number": 7, "user": {"login": "me", "id": 5},
                "labels": [{"name": name} for name in labels]}
        sent = []

        def answer(method, path, body=None):
            sent.append((method, path, body))
            return [{"name": name} for name in (*labels, *body["labels"])] if body else list(events)

        files = [{"filename": "a.cpp", "additions": lines, "deletions": 0},
                 {"filename": "docs/a.md", "additions": 9000, "deletions": 0}]
        with mock.patch.object(review, "REPO", repo), \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "repo_access", return_value=access), \
                mock.patch.object(review, "request", side_effect=answer):
            self.stop_builds(pull)
        return ([body["labels"] for method, _, body in sent if method == "POST"],
                [label["name"] for label in pull["labels"]])

    def test_jenkins_skips_a_large_outside_pull_request(self):
        """The label is set once on Kodi, past the size limit too; taken off, it stays off."""
        most, name = review.UNASKED_LINES, review.UNBUILT_LABEL
        event = {"event": "labeled", "label": {"name": name}}
        others = [{"event": "closed"}, {"event": "labeled", "label": {"name": "WIP"}},
                  {"event": "unlabeled", "label": {"name": name}}]
        self.assertEqual(self.labels_set(most + 1, ["WIP"], events=others),
                         ([[name]], ["WIP", name]))
        self.assertEqual(self.labels_set(review.SIZE_LIMIT + 1), ([[name]], [name]))
        for kept, had in ((self.labels_set(most), []), (self.labels_set(most + 1, [name]), [name]),
                          (self.labels_set(most + 1, events=[event]), []),
                          (self.labels_set(most + 1, access="write"), []),
                          (self.labels_set(most + 1, repo="xbmc/repo-scripts"), [])):
            self.assertEqual(kept, ([], had))

    def test_a_push_nobody_asked_a_review_of_says_so_once(self):
        """The summary's box or a note says it, on a draft too; a review asked for still runs."""
        body = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine."
        done = [{"created_at": "2026-12-01T00:00:00Z", "body": body}]
        box = f"{review.PUSH_LEAD}Large. {review.UNASKED_MARK}"
        note = mock.call("unasked", "No automatic review. Large.")
        self.ask.return_value = "Large."
        for wait, summaries, held, shown, said, runs in (
                ("", done, None, [mock.call(done, box)], [], False),
                ("draft", done, None, [mock.call(done, box)], [], False),
                (LONGER, [], None, [], [note], False),
                ("", done, ("queued", "Queued."), [], [], True),
                ("unasked", done, ("queued", "Queued."), [], [], False)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "summary_comments", return_value=summaries), \
                    mock.patch.object(review, "code_unchanged", return_value=False), \
                    mock.patch.object(review, "change_refusal", return_value=""), \
                    mock.patch.object(review, "waiting_state", return_value=held), \
                    mock.patch.object(review, "show_wait") as show, \
                    mock.patch.object(review, "say_once") as once, \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "WAIT": wait}):
                if runs:
                    review.cmd_trigger()
                else:
                    self.assert_skips_push()
            self.assertEqual((show.call_args_list, once.call_args_list), (shown, said), wait)
            self.assertEqual(self.ask.call_args.args[1], wait == "unasked")

    def test_a_box_that_needs_an_ask_names_no_wait_for_a_refused_ask(self):
        """An ask past the day's limit is told of a push's wait, never of one only an ask ends."""
        body = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.\n"
        for text, named in ((review.wait_text(LONGER), True),
                            (f"{review.PUSH_LEAD}Large. {review.UNASKED_MARK}", False)):
            boxed = [{"body": review.with_waiting(body, text)}]
            self.assertEqual(bool(review.push_wait(boxed)), named)

    def test_a_label_stops_answers_to_an_outside_author_and_says_so_once(self):
        """The author gets no answer; a note tells them unless the summary's box already does."""
        pull = {"user": {"login": "me"}, "labels": [{"name": "Don't merge"}]}
        self.ask.return_value = "Labeled."
        plain = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.\n"
        boxed = review.with_waiting(plain, f"{review.PUSH_LEAD}Labeled. {review.UNASKED_MARK}")
        for login, access, body, stopped, notes in (("me", "read", plain, True, 1),
                                                    ("me", "read", boxed, True, 0),
                                                    ("me", "write", plain, False, 0),
                                                    ("dev", "read", plain, False, 0)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "repo_access", return_value=access), \
                    mock.patch.object(review, "summary_comments", return_value=[{"body": body}]), \
                    mock.patch.object(review, "say_once") as said:
                self.assertEqual(review.author_stopped(pull, login), stopped)
            self.assertEqual(said.call_args_list, [mock.call(
                "unasked", "No automatic review. Labeled.")] * notes)

    def test_pushed_code_only_an_ask_reviews_leaves_a_claimed_fix_to_the_answer(self):
        """A review follows a push on its own unless the pull request needs an ask."""
        for due, ask, follows in ((True, "", True), (True, "Large.", False), (False, "", False)):
            self.ask.return_value = ask
            with mock.patch.object(review, "review_due", return_value=due):
                self.assertEqual(review.review_follows({}), follows)

    def test_limit_note_names_when_a_review_frees_up(self):
        """At limit a push names the resume step after oldest counted review turns a day old."""
        now = datetime.now(timezone.utc)
        summaries = [{"created_at": (now - timedelta(hours=h)).isoformat(), "body": ""}
                     for h in (30, 23, 1)]
        room = review.room_at(summaries)
        assert room is not None
        self.assertTrue(timedelta(0) <= room - (now + timedelta(hours=1)) < review.RESUME_STEP)
        self.assertEqual((room.second, room.microsecond), (0, 0))
        self.assertIsNone(review.room_at(summaries[2:]))
        found = [self.thread("kodi-review")]
        with mock.patch.object(review, "review_threads", return_value=found), \
                mock.patch.object(review, "summary_comments", return_value=summaries), \
                mock.patch.object(review, "change_refusal", return_value=""), \
                mock.patch.object(review, "code_unchanged", return_value=False), \
                mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                mock.patch.object(review, "say_once") as said, \
                mock.patch.dict(os.environ, {"SOURCE": "push"}):
            self.assert_skips_push()
        key, text = said.call_args.args
        self.assertEqual(key, f"limit until={room:%Y-%m-%dT%H:%M:%SZ}")
        self.assertIn(f" a day on this pull request. I'll review the latest changes after "
                      f"{room:%H:%M} UTC on {room:%B} {room.day}.", text)

    def test_at_the_limit_the_summary_says_when_or_a_note_without_one(self):
        """A draft's push shows its box; a ready one the limit's, or a note if no review ended."""
        now = datetime.now(timezone.utc)
        old = f"<!-- kodi-review sha={'a' * 40} -->\n"
        done = [{"created_at": now.isoformat(), "body": f"{old}### Ready to merge\nFine."}]
        broken = [{"created_at": now.isoformat(), "body": f"{old}It did not finish."}]
        room = review.room_at(done * review.RECHECK_LIMIT)
        assert room
        limit = ("**Daily limit reached.** This pull request has had its "
                 f"{review.RECHECK_LIMIT} reviews for the day. I'll review the new code after "
                 f"{room:%H:%M} UTC on {room:%B} {room.day}. <!-- kodi-review limit "
                 f"until={room:%Y-%m-%dT%H:%M:%SZ} -->")
        for wait, once, box in (("draft", done, review.wait_text("draft", asks=False)),
                                ("", done, limit), ("", broken, "")):
            full = once * review.RECHECK_LIMIT
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "pushes_wait_longer", return_value=False), \
                    mock.patch.object(review, "summary_comments", return_value=full), \
                    mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "code_unchanged", return_value=False), \
                    mock.patch.object(review, "show_wait") as shown, \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "WAIT": wait}):
                self.assert_skips_push()
            checks = () if wait else ([],)
            self.assertEqual(shown.call_args_list, [mock.call(full, box, *checks)] if box else [])
            self.assertEqual(said.called, not box)

    def test_auto_repo_push_rechecks_new_code_without_open_findings(self):
        """New code gets a recheck whatever the day had, on a wait later; kept code a refresh."""
        once = [{"created_at": datetime.now(timezone.utc).isoformat(), "body": ""}] * 5
        for unchanged, wait in ((False, ""), (True, ""), (False, LONGER), (True, LONGER)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "review_threads", return_value=[]), \
                    mock.patch.object(review, "summary_comments", return_value=once), \
                    mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                    mock.patch.object(review, "code_unchanged", return_value=unchanged), \
                    mock.patch.object(review, "change_refusal", return_value=""), \
                    mock.patch.object(review, "refresh_kept_code") as refresh, \
                    mock.patch.object(review, "show_wait") as shown, \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "WAIT": wait}):
                if unchanged or wait:
                    self.assert_skips_push()
                else:
                    review.cmd_trigger()
            self.assertEqual(shown.call_args_list,
                             [mock.call(once, review.wait_text(wait, asks=False))]
                             if wait and not unchanged else [])
            self.assertEqual(refresh.call_args_list, [mock.call("a" * 40)] if unchanged else [])

    def test_a_push_of_only_carried_commits_moves_the_summary_and_never_waits(self):
        """Unchanged own commits skip every wait, unless a reworded message is to be checked."""
        now = datetime.now(timezone.utc).isoformat()
        once = [{"created_at": now, "body": f"<!-- kodi-review sha={'a' * 40} -->\nDone"}]
        self.own_mark.return_value = "mark"
        for wait, summaries, due in ((LONGER, once, False), ("draft", once, False),
                                     (LONGER, once, True)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "summary_comments", return_value=summaries), \
                    mock.patch.object(review, "code_unchanged", return_value=False), \
                    mock.patch.object(review, "messages_due", return_value=due), \
                    mock.patch.object(review, "change_refusal", return_value=""), \
                    mock.patch.object(review, "refresh_kept_code") as refresh, \
                    mock.patch.object(review, "show_wait") as shown, \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "WAIT": wait}):
                self.assert_skips_push()
            self.assertEqual(refresh.call_args_list, [] if due else [mock.call("a" * 40, "mark")])
            self.assertEqual(shown.called, due)
            said.assert_not_called()

    def test_a_waiting_summary_folds_its_review_and_unfolds_unchanged(self):
        """Pending keeps count, status lines and outside problems; the review returns as posted."""
        old = f"<!-- kodi-review sha={'a' * 40} -->\n"
        # reads like a status line
        moderate = review.closed_fold("Couldn't confirm (1)", "- **Next, then stop:** is it kept?")
        serious = review.closed_fold(f"{review.DOUBT_SERIOUS} It may stop.", "If so.")
        fold = f"{serious}\n\n{moderate}"
        outside = f"\n\n{review.OUTSIDE_LEAD}\n\n{review.closed_fold('1 moderate', '- **Old.**')}"
        builds = "- **Test builds:** pending (Jenkins)\n"
        stands = "- **Reviews:** approved by dev\n{}- **Labels:** missing tier\n"
        for footer, (verdict, count, line, status), aside in itertools.product(FOOTERS, (
                ("Ready to merge once the builds pass", "", builds, stands),
                ("Needs more work", " · 2 problems (1 Serious, 1 Minor)", builds, "{}"),
                ("Merge after small fixes", " · 1 problem (Minor)", "", stands),
                (review.UNREAD_VERDICT, "", "", "{}")), ("", outside)):
            footer += "\n\n<!-- kodi-review layout=1 -->"
            text = f"It leaks.\n\n**Next:** The author frees it.\n\n{fold}{aside}"
            head = review.STANDING_HEAD if line or status != "{}" else ""
            plain = f"{old}### {verdict}{count}\n{text}\n{head}{status.format(line)}{footer}"
            boxed = review.with_waiting(plain, review.wait_text("draft"))
            shown = review.pending_layout(boxed)
            top, _, below = shown.partition("</details>\n\n</details>")
            self.assertTrue(top.startswith(f"{old}### Review pending{count}\n\n> [!NOTE]\n> "
                                           f"{review.wait_text('draft')}\n\n<details><summary>"
                                           "Last review"), top)
            self.assertEqual(f"Last review: {verdict}</summary>\n\nIt leaks." in top,
                             verdict != review.UNREAD_VERDICT)
            self.assertIn(line, below)
            self.assertNotIn(review.OUTSIDE_LEAD, top)
            self.assertTrue(below.startswith(f"\n{aside[1:]}"), below)
            self.assertEqual("**Labels:**" in below, status != "{}")
            self.assertTrue(below.endswith(footer), below)
            self.assertEqual(review.plain_layout(shown), boxed)
            self.assertEqual(review.pending_layout(plain), plain)
            self.assertEqual(review.plain_layout(plain), plain)
            said = [{"user": {"type": "Bot"}, "body": shown, "id": 1}]
            self.assertEqual(review.summary_comments(said=said)[0]["body"], boxed)

    def test_failing_builds_sit_in_a_yellow_box_that_turns_back_into_their_line(self):
        """One cause joins the box's sentence, more go in a list; a wait or not, it reads back."""
        commit = f" at [`{'b' * 7}`](https://github.com/xbmc/xbmc/commit/{'b' * 40})"
        cause = "[Linux](https://j/2), [Mac](https://j/3): `a.cpp`: no member. Rerun it"
        for where, causes, box in (
                (f"{commit} ([Jenkins](https://j/1), Build)", [cause], f". {cause}\n"),
                (" ([Jenkins](https://j/1))", [cause, "[TVOS](https://j/4)"],
                 f"\n> - {cause}\n> - [TVOS](https://j/4)\n"),
                (commit, [], "\n")):
            line = "".join([f"- **Test builds:** failing{where}\n",
                            *(f"  - {text}\n" for text in causes)])
            plain = (f"<!-- kodi-review sha={'a' * 40} -->\n### Needs more work\nIt leaks.\n"
                     f"{review.STANDING_HEAD}- **Reviews:** approved by dev\n{line}"
                     f"- **Labels:** missing tier\n{FOOTERS[0]}")
            for body in (plain, review.with_waiting(plain, review.wait_text("draft"))):
                shown = review.posted_layout(body)
                self.assertIn(f"\n\n> [!WARNING]\n> **Test builds failing**{where}{box}\n", shown)
                self.assertNotIn("**Test builds:**", shown)
                self.assertEqual(review.plain_layout(shown), body)

    def test_a_held_push_starts_its_builds_line_over(self):
        """A new commit's builds are pending or not started; a reviewed one keeps its line."""
        old, new = "a" * 40, "b" * 40
        plain = (f"<!-- kodi-review sha={old} -->\n### Needs more work\nIt leaks.\n"
                 f"{review.STANDING_HEAD}- **Test builds:** {{}}\n{FOOTERS[0]}")
        said = f" at [`{new[:7]}`](https://github.com/xbmc/xbmc/commit/{new}) (Jenkins)"
        for state, head, expected in (("passing", new, f"pending{said}"),
                                      ("not started (Jenkins)", new, f"not started{said}"),
                                      ("passing", old, "passing")):
            with mock.patch.object(review, "request", return_value={"head": {"sha": head}}), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                waiting = review.with_waiting(plain.format(state), review.wait_text("draft"))
                self.assertIn(f"- **Test builds:** {expected}\n", review.with_new_builds(waiting))
        with mock.patch.object(review, "request") as request:
            review.with_new_builds(plain.format("passing"))
            request.assert_not_called()

    def test_a_held_push_shows_its_wait_under_the_verdict_once(self):
        """The wait sits in a box between verdict and text; the same wait again edits nothing."""
        plain = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine.\n"
        ask = f" {review.START_NOW}"
        by = ("I'll review it on my own once no push has come for two hours, by 02:01 UTC on "
              "December 25 at the latest." + ask)
        self.assertIn("A reviewer (not the author) with write access", by)
        box = ("\n### Ready to merge\n\n> [!NOTE]\n> **New code since the last review.** "
               f"{by}\n\nFine.")
        shown = plain.replace("\n### Ready to merge\nFine.", box)
        late = shown.replace(by, "I'll review it on my own by 08:13 UTC on December 26 at the "
                                 "latest." + ask)
        draft = shown.replace(by, review.DRAFT_STATE + ask)
        for body, wait, expected in ((plain, "2026-12-25T02:01:24Z", shown), (plain, LONGER, late),
                                     (shown, LONGER, late), (plain, "true", None),
                                     (shown, "draft", draft), (draft, "", plain),
                                     (shown, "2026-12-25T02:01:24Z", None)):
            read_earlier = [{"id": 1, "body": plain.replace("Fine.", "Old.")}]
            with mock.patch.object(review, "request", return_value={"body": body}) as request, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.show_wait(read_earlier, review.wait_text(wait))
            edits = [c.args[2]["body"] for c in request.call_args_list if c.args[0] == "PATCH"]
            self.assertEqual(edits, [expected] if expected else [], (body, wait))
        limit = review.LIMIT_WAIT.format(place="pull request", count=2, time="14:52",
                                         day="December 25", until="2026-12-25T14:52:00Z")
        full = review.with_waiting(shown, limit)
        self.assertEqual(full, shown.replace(f"{review.PUSH_LEAD}{by}", limit))
        self.assertEqual(review.with_waiting(full, review.wait_text("draft")), draft)
        self.assertEqual(review.with_waiting(full, ""), plain)
        self.assertEqual(review.with_waiting(shown, ""), plain)
        self.assertEqual(review.moved_summary(shown, "b" * 40), plain.replace("a" * 40, "b" * 40))
        with mock.patch.object(review, "request") as request:
            review.show_wait([], "later")
        request.assert_not_called()

    def test_a_wait_names_the_reviews_that_made_it_longer(self):
        """A wait the count lengthens names its re-reviews, and hours or, at the last, its end."""
        by = "by 02:01 UTC on December 25 at the latest."
        quiet = "I'll review it on my own once no push has come for {} hours, " + by
        for wait, said in (("2026-12-25T02:01:24Z", quiet.format("two")),
                           ("2 4 2026-12-25T02:01:24Z",
                            "I've done 2 re-reviews here in the last day, so "
                            + quiet.format("four")),
                           ("3 8 2026-12-25T02:01:24Z",
                            "I've done 3 re-reviews here in the last day, so "
                            + quiet.format("eight")),
                           ("4 12 2026-12-25T02:01:24Z",
                            "I've done 4 re-reviews here in the last day, so I'll review it on my "
                            "own after 02:01 UTC on December 25."),
                           ("later 2026-12-25T02:01:24Z", f"I'll review it on my own {by}")):
            self.assertEqual(review.wait_text(wait, asks=False), review.PUSH_LEAD + said)
            self.assertEqual(review.wait_text(wait),
                             f"{review.PUSH_LEAD}{said} {review.START_NOW}")
        self.assertEqual([review.wait_text(wait) for wait in ("", "true")], ["", ""])

    def test_a_waiting_push_offers_an_ask_only_while_the_day_has_room(self):
        """The box leaves out who can start the review once the day has had its reviews."""
        now = datetime.now(timezone.utc).isoformat()
        done = {"created_at": now, "body": f"<!-- kodi-review sha={'a' * 40} -->\n### Fine\nOK."}
        for count, asks in ((review.ASK_LIMIT - 1, True), (review.ASK_LIMIT, False)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "show_wait") as shown, \
                    self.assertRaises(SystemExit):
                review.skip_held([done] * count, LONGER)
            self.assertEqual(review.START_NOW in shown.call_args.args[1], asks, count)

    def test_a_push_keeps_the_box_of_a_wait_set_before_it(self):
        """A push on a review already held to a time edits nothing; another wait shows its box."""
        now = datetime.now(timezone.utc).isoformat()
        limit = review.LIMIT_WAIT.format(place="pull request", count=2, time="14:52",
                                         day="December 25", until="2026-12-25T14:52:00Z")
        body = f"<!-- kodi-review sha={'a' * 40} -->\n### Fine\n\n> [!NOTE]\n> {limit}\n\nOK."
        for wait, edits in (("true", 0), (LONGER, 1)):
            with mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                    mock.patch.object(review, "request", return_value={"body": body}) as request, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                    self.assertRaises(SystemExit):
                review.skip_held([{"id": 1, "created_at": now, "body": body}], wait)
            sent = [c.args[0] for c in request.call_args_list]
            self.assertEqual(sent.count("PATCH"), edits, wait)

    def test_code_unchanged_ignores_a_rebase_only(self):
        """Same edits at new line numbers count as unchanged; an edit, error or no commit do not."""
        def patch(start, line):
            return {"filename": "a.cpp", "status": "modified",
                    "patch": f"@@ -{start},2 +{start},2 @@ void A()\n ctx\n-old\n+{line}"}
        before = [patch(10, "new"), {"filename": "b.png", "status": "added", "sha": "b1"}]
        cases = [([patch(40, "new"), before[1]], True), ([patch(10, "other"), before[1]], False),
                 ([patch(10, "new"), {**before[1], "sha": "b2"}], False)]
        for now, same in cases:
            review.compared.cache_clear()
            with mock.patch.object(review, "request",
                                   side_effect=[{"base": {"ref": "master"}}, {"files": before}]), \
                    mock.patch.object(review, "changed_files", return_value=now), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                self.assertEqual(review.code_unchanged("a" * 40), same)
        gone = urllib.error.HTTPError("u", 404, "Not Found", Message(), None)
        pr = {"base": {"ref": "master"}}
        review.compared.cache_clear()
        with mock.patch.object(review, "request", side_effect=[pr, gone]), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            self.assertFalse(review.code_unchanged("a" * 40))
        self.assertFalse(review.code_unchanged(""))
        many = [{"filename": f"f{i}", "status": "added", "sha": "x"}
                for i in range(review.COMPARE_FILE_LIMIT)]
        review.compared.cache_clear()
        with mock.patch.object(review, "request",
                               side_effect=[{"base": {"ref": "master"}}, {"files": many}]), \
                mock.patch.object(review, "changed_files", return_value=many), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            self.assertFalse(review.code_unchanged("a" * 40))

    def test_a_large_addon_is_unchanged_by_its_folder(self):
        """Past the compare limit an add-on's folder decides; another add-on's update doesn't."""
        def tree(**folders):
            return {"tree": [{"path": path, "sha": sha} for path, sha in folders.items()]}
        many = [{"filename": f"mine/{i}", "status": "added"}
                for i in range(review.COMPARE_FILE_LIMIT)]
        for now, same in ((tree(mine="1", other="3"), True), (tree(mine="2", other="2"), False)):
            review.compared.cache_clear()
            replies = [{"base": {"ref": "omega"}}, {"files": many}, tree(mine="1", other="2"), now]
            with mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                    mock.patch.object(review, "request", side_effect=replies) as request, \
                    mock.patch.object(review, "changed_files", return_value=many), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                self.assertEqual(review.code_unchanged("a" * 40), same)
            self.assertEqual([c.args[1].split("/trees/")[1] for c in request.call_args_list[2:]],
                             ["a" * 40, "refs/pull/7/head"])

    def test_last_review_is_the_newest_finished_summary(self):
        """The newest finished summary goes to last-review.md without its marks, else no file."""
        def summary(text):
            return {"user": {"type": "Bot"}, "body": f"<!-- kodi-review sha={'a' * 40} -->\n{text}"}
        done = summary(f"### Ready to merge{review.WAITING_LEAD}{review.PUSH_LEAD}Soon.\n\n"
                       "No problems found.\n\n<!-- kodi-review carried=7 own=3 -->\n\n"
                       "<!-- kodi-review masters=1 -->")
        unfinished = summary("The review did not finish, so nothing was posted. Re-run it.")
        for summaries, expected in (([summary("### Needs more work · 1 problem"), done, unfinished],
                                     "### Ready to merge\nNo problems found.\n"),
                                    ([unfinished], None)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "summary_comments", return_value=summaries):
                review.cmd_last_review()
                path = Path(tmp) / "last-review.md"
                self.assertEqual(path.read_text() if path.exists() else None, expected)

    def test_last_review_leaves_out_what_the_post_adds(self):
        """Advice and backport facts, new at each post, stay out; the bot's own words are kept."""
        for reason, facts in (("Same bug.", " Backport: none yet."),
                              ("Same bug.", " Backport: [PR 5](https://a.b/5) open."),
                              ("Same fix.", " Original [PR 5](https://a.b/5) not merged yet."),
                              ("Same fix.", " Original master PR not found."),
                              ("The Backport already open is enough.", "")):
            own = "- **Kodi 22 (Piers):** Yes, for 22.0. " + reason
            aside = "**Outside this pull request:** Crash. Base a.cpp:1."
            body = (f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\n{aside} "
                    f"{review.OUTSIDE_ADVICE}\n\n{own}{facts}\n- **Labels:** none")
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "summary_comments", return_value=[{"body": body}]):
                review.cmd_last_review()
                self.assertEqual((Path(tmp) / "last-review.md").read_text(),
                                 f"### Ready to merge\n{aside}\n\n{own}\n- **Labels:** none\n")

    def test_last_review_leaves_out_the_commits_warning(self):
        """The commits check's warning, new at each post, is cut from the Next line."""
        row = review.bot_row("Commits", "pr.commit-subject", "warning", "s")
        warning = review.commits_warning_note({"rows": [row], "posted": "#issuecomment-5"})
        text = "### Ready to merge\nFine.\n\n**Next:** A maintainer reviews this.{}\n\nMore."
        body = f"<!-- kodi-review sha={'a' * 40} -->\n" + text.format(warning)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "summary_comments", return_value=[{"body": body}]):
            review.cmd_last_review()
            self.assertEqual((Path(tmp) / "last-review.md").read_text(), text.format("") + "\n")

    def test_size_note_posts_once(self):
        """An over-limit push or opening says why once; a later run finds the note, stays quiet."""
        note = {"user": {"type": "Bot"}, "body": "<!-- kodi-review refused size -->\nx"}
        for comments, posts in (([], [mock.call("POST", f"/repos/{review.REPO}/issues/7/comments", {
                "body": "<!-- kodi-review refused size -->\nNo automatic review. Too big."})]),
                                ([note], [])):
            with mock.patch.object(review, "paged", return_value=comments), \
                    mock.patch.object(review, "request") as req, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.say_once("size", "No automatic review. Too big.")
            self.assertEqual(req.call_args_list, posts)

    def test_push_rechecks_skins_once_checked(self):
        """A push rechecks the skins when there is a skin check and the newest is not current."""
        def check(verdict, sha="b" * 40, build="kdk=1 style=a", branch="omega"):
            """Return a skin check comment with the given verdict line."""
            return {"body": f"<!-- kodi-review skin sha={sha}@{branch} {build} -->\n"
                            f"**Skin check** · x\n\n{verdict}\n"}
        cases = [([], True),
                 ([check("2 new errors and 3 new warnings.")], False),
                 ([check("No new problems. 3 already there before 1.0.")], False),
                 ([check("5 new warnings.")], False),
                 ([check("2 new errors.", sha="a" * 40)], True),
                 ([check("2 new errors.", sha="a" * 40, build="kdk=0 style=a")], False),
                 ([check("2 new errors.", sha="a" * 40, branch="master")], False),
                 ([check("2 new errors."), check("No new problems.", sha="a" * 40)], True)]
        head = {"head": {"sha": "a" * 40}, "base": {"ref": "omega"}}
        for checks, stops in cases:
            with mock.patch.object(review, "skin_comments", return_value=checks), \
                    mock.patch.object(review, "skin_build", return_value="kdk=1 style=a"), \
                    mock.patch.object(review, "request", return_value=head), \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "MODE": "skin",
                                                 "FORK_PR": "7"}):
                if stops:
                    self.assert_skips_push()
                else:
                    review.cmd_trigger()

    def test_skin_repo_push_checks_without_an_earlier_check(self):
        """A skin repo push or opening checks with no skin check yet and stops on a current one."""
        current = {"body": f"<!-- kodi-review skin sha={'a' * 40}@omega kdk=1 style=a -->\nx"}
        head = {"head": {"sha": "a" * 40}, "base": {"ref": "omega"}}
        for checks, stops in [([], False), ([current], True)]:
            with mock.patch.object(review, "REPO", "xbmc/repo-skins"), \
                    mock.patch.object(review, "skin_comments", return_value=checks), \
                    mock.patch.object(review, "skin_build", return_value="kdk=1 style=a"), \
                    mock.patch.object(review, "request", return_value=head), \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "MODE": "skin",
                                                 "FORK_PR": "7"}):
                if stops:
                    self.assert_skips_push()
                else:
                    review.cmd_trigger()

    def test_push_or_retarget_rechecks_the_addon_unless_current(self):
        """A push or base change rechecks the add-on unless its check names this head and base."""
        def check(mark):
            """Return an add-on check comment marked with the given head and base."""
            return {"body": f"<!-- kodi-review addon sha={mark} kdk=1 style=a -->\nx"}
        head = {"head": {"sha": "a" * 40}, "base": {"ref": "omega"}}
        for checks, stops in [([], False), ([check("a" * 40 + "@omega")], True),
                              ([check("a" * 40 + "@master")], False),
                              ([check("b" * 40 + "@omega")], False)]:
            with mock.patch.object(review, "addon_comments", return_value=checks), \
                    mock.patch.object(review, "addon_build", return_value="kdk=1 style=a"), \
                    mock.patch.object(review, "request", return_value=head), \
                    mock.patch.dict(os.environ, {"SOURCE": "push", "MODE": "addon",
                                                 "FORK_PR": "7"}):
                if stops:
                    self.assert_skips_push()
                else:
                    review.cmd_trigger()

    def test_reply_needs_a_finding_above_it_and_is_acknowledged(self):
        """A writer's reply to the bot's finding, settled or not, starts a run and gets 👀."""
        reply = {"id": 6, "body": "Agreed.", "in_reply_to_id": 4, "user": {"login": "dev"}}
        env = {"COMMENT": "review/6", "FORK_PR": "7", "MODE": "answer", "SOURCE": "reply"}
        bot, fixed = "kodi-review[bot]", "**Fixed in `abc`.**\n\n**Minor: A**"
        for login, body, starts in [(bot, "**Minor: A**", True), (bot, fixed, True),
                                    (bot, "Noted.", False), ("dev", "**Minor: A**", False)]:
            parent = {"id": 4, "user": {"login": login}, "body": body}
            calls = []

            def fake(method, path, body=None, raw=False, parent=parent, calls=calls):
                """Reply like GitHub for the PR's line comments and the writer's access."""
                if method == "POST":
                    calls.append((path, body))
                if path.endswith("/permission"):
                    return {"permission": "write"}
                if path.endswith("/pulls/7"):
                    return {"user": {"login": "me"}, "labels": []}
                return [parent, reply] if "/pulls/7/comments" in path else None
            with mock.patch.object(review, "request", side_effect=fake), \
                    mock.patch.dict(os.environ, env):
                if starts:
                    review.cmd_trigger()
                else:
                    self.assertRaises(SystemExit, review.cmd_trigger)
            eyes = (f"/repos/{review.REPO}/pulls/comments/6/reactions", {"content": "eyes"})
            self.assertEqual(calls, [eyes] if starts else [], (login, body))

    def test_of_several_replies_only_those_left_to_answer_go_on(self):
        """Replies a review checks, that mention the bot or are gone leave the rest to the run."""
        bot = {"login": "kodi-review[bot]"}
        said = [{"id": n, "user": bot, "body": "**Minor: A**"} for n in (1, 2, 3, 4)] + [
            {"id": 10 + n, "in_reply_to_id": n, "user": {"login": "dev"}, "body": body}
            for n, body in ((1, "Fixed in 4b00da3b30."), (2, "It can't be null."),
                            (3, "@kodi-review why?"), (4, "Not on Windows."))]
        env = {"COMMENT": "review/11 review/12 review/13 review/14 review/15", "FORK_PR": "7",
               "MODE": "answer", "SOURCE": "reply", "GITHUB_OUTPUT": "output"}
        replies = [{"user": {"login": "me"}, "labels": []}, {"id": 21}, {"id": 41}]
        with mock.patch.object(review, "paged", return_value=said) as paged, \
                mock.patch.object(review, "review_comes_soon", return_value=True) as soon, \
                mock.patch.object(review, "repo_access", return_value="write") as access, \
                mock.patch.object(review, "mark_seen") as seen, \
                mock.patch.object(review, "request", side_effect=replies), \
                mock.patch("sys.stdout", new_callable=io.StringIO), \
                tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, env | {"GITHUB_OUTPUT": f"{tmp}/output"}):
            review.cmd_trigger()
            output = Path(tmp, "output").read_text()
        self.assertEqual(output, "eyes=pulls/comments/12/reactions/21 "
                                 "pulls/comments/14/reactions/41\ncomment=review/12 review/14\n")
        self.assertEqual([m.call_count for m in (paged, soon, access, seen)], [1] * 4)
        self.assertEqual(seen.call_args.args[0]["id"], 11)

    def test_a_fix_reply_waits_for_the_review_of_its_push(self):
        """A bare fix claim on an open finding gets a thumbs-up and no run while a review is due."""
        opened, settled = "**Minor: A**", "**Fixed in `abc`.**\n\n**Minor: A**"
        fixed, mixed = "Fixed in 4b00da3b30.", "Fixed. I've left the second case as it is."
        cases = [(fixed, opened, True, True), (fixed, opened, False, False),
                 (fixed, settled, True, False), (mixed, opened, True, False),
                 ("Not changing this.", opened, True, False)]
        for body, finding, due, skips in cases:
            with mock.patch.object(review, "react") as react:
                self.assertEqual(bool(self.why_left(body, finding, False, due)), skips, body)
            self.assertEqual([c.args for c in react.call_args_list],
                             [({"kind": "review", "comment": 6}, "+1")] if skips else [])

    def why_left(self, body, finding, soon, due):
        """Return why a writer's reply under a finding gets no answer, with a review soon or due."""
        reply = {"id": 6, "in_reply_to_id": 4, "body": body, "user": {"login": "dev"}}
        parent = {"id": 4, "body": finding, "user": {"login": review.BOT_LOGIN}}
        return review.left_alone(reply, {4: parent, 6: reply}, lambda _: False, lambda _: soon,
                                 lambda: due, lambda _: "write")

    def test_a_claimed_fix_is_marked_seen_when_a_review_comes_soon(self):
        """A claimed fix gets eyes and a note under its finding's title, once; a dispute runs."""
        opened, seen = "**Minor: A**\n\nB.", f"**Minor: A**{review.SEEN_BOX}\n\nB."
        fixed = "Fixed in 4b00da3b30, with a test."
        for body, finding, soon, edits in ((fixed, opened, True, 1), (fixed, seen, True, 0),
                                           (fixed, opened, False, None),
                                           ("I'd rather keep it.", opened, True, None)):
            with mock.patch.object(review, "request", return_value={"id": 1}) as request:
                why = self.why_left(body, finding, soon, False)
            self.assertEqual(bool(why), edits is not None, body)
            if edits is None:
                request.assert_not_called()
                continue
            base = f"/repos/{review.REPO}/pulls/comments"
            self.assertEqual([c.args for c in request.call_args_list],
                             [("POST", f"{base}/6/reactions", {"content": "eyes"}),
                              ("PATCH", f"{base}/4", {"body": seen})][:1 + edits])

    def test_the_relay_hears_of_the_authors_reply_on_a_core_pull_request(self):
        """The author's reply on a core PR asks if a review is due, unless it needs an ask."""
        pull = {"number": 7, "user": {"login": "me"}}
        for repo, login, ask, claimed, told_of in (("xbmc/xbmc", "me", "", True, True),
                                                   ("xbmc/xbmc", "me", "", False, True),
                                                   ("xbmc/xbmc", "me", "Large.", True, False),
                                                   ("xbmc/xbmc", "dev", "", True, False),
                                                   ("xbmc/repo-scripts", "me", "", True, False)):
            self.ask.return_value = ask
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "review_threads", return_value=[]), \
                    mock.patch.object(review, "all_claimed", return_value=claimed), \
                    mock.patch.object(review, "tell_relay", return_value="Soon") as told:
                self.assertEqual(review.review_comes_soon(pull, login), told_of)
                self.assertEqual([c.args for c in told.call_args_list],
                                 [("replied", {"repo": repo, "pr": 7, "claimed": claimed})]
                                 if told_of else [])
                told.return_value = "Later"
                self.assertFalse(review.review_comes_soon(pull, login))

    def test_the_waiting_review_starts_once_every_open_finding_has_a_claimed_fix(self):
        """The relay is asked only on a core pull request with a fix claimed on each finding."""
        for repo, claimed, told_of in (("xbmc/xbmc", True, True), ("xbmc/xbmc", False, False),
                                       ("xbmc/repo-scripts", True, False)):
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "request",
                                      return_value={"number": 7, "user": {"login": "me"}}), \
                    mock.patch.object(review, "review_threads", return_value=[]), \
                    mock.patch.object(review, "all_claimed", return_value=claimed), \
                    mock.patch.object(review, "tell_relay") as told, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_start_claimed()
            self.assertEqual([c.args for c in told.call_args_list],
                             [("replied", {"repo": repo, "pr": 7, "claimed": True})]
                             if told_of else [], (repo, claimed))

    def test_every_open_finding_needs_a_claimed_fix_and_an_edit_of_its_file(self):
        """A reply claiming no fix, no reply at all or an unedited file starts no review early."""
        def thread(*replies, path="a.cpp", mark="", **changes):
            said = [("kodi-review", "Bot", f"**Minor: Found**{mark}"),
                    *(("me", "User", text) for text in replies)]
            nodes = [{"databaseId": 11, "body": body,
                      "author": {"login": login, "__typename": kind}} for login, kind, body in said]
            return {"id": "T1", "isResolved": False, "path": path, "line": 3,
                    "comments": {"nodes": nodes}} | changes
        fixed, silent = thread("Fixed in 4b00da3b30."), thread()
        message = thread("Reworded.", path="b.cpp", mark=f"\n\n{review.MESSAGE_MARK}")
        for threads, edited, says in (
                ([fixed], {"a.cpp"}, True), ([fixed], {"c.cpp"}, False), ([fixed], set(), False),
                ([thread("Bot wrong, me right.")], {"a.cpp"}, False), ([], {"a.cpp"}, False),
                ([fixed, thread("ok")], {"a.cpp"}, False), ([fixed, silent], {"a.cpp"}, False),
                ([fixed, thread(isResolved=True)], {"a.cpp"}, True),
                ([thread("Fixed.", "Tested on Linux too.")], {"a.cpp"}, True),
                ([fixed, message], {"a.cpp"}, True)):
            with mock.patch.object(review, "edited_files", return_value=edited):
                self.assertEqual(review.all_claimed(threads, "me"), says, (threads, edited))

    def test_an_edited_file_differs_from_the_commit_last_reviewed(self):
        """A file edited, added or dropped since the review counts; nothing does when unsure."""
        def patches(**files):
            return [{"filename": f"{name}.cpp", "status": "modified", "patch": f"@@ -1 +1 @@\n+{x}"}
                    for name, x in files.items()]
        was, now = patches(a=1, b=1, c=1), patches(a=2, b=1, d=1)
        for sha, before, edited in (("a" * 40, was, {"a.cpp", "c.cpp", "d.cpp"}),
                                    ("a" * 40, was * review.COMPARE_FILE_LIMIT, set()),
                                    ("", was, set())):
            with mock.patch.object(review, "reviewed_sha", return_value=sha), \
                    mock.patch.object(review, "compared", return_value={"files": before}), \
                    mock.patch.object(review, "changed_files", return_value=now):
                self.assertEqual(review.edited_files(), edited)
        with mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                mock.patch.object(review, "compared", side_effect=urllib.error.URLError("down")):
            self.assertEqual(review.edited_files(), set())

    def test_a_reply_that_says_what_was_fixed_is_left_to_the_review(self):
        """A claimed fix counts, however long; a question, a dispute or a part left doesn't."""
        for body in ("Fixed in 4b00da3b30: `Work()` now checks every item with `CanMarkWatched()`.",
                     "agreed, change pushed.", "Right, that came with my last change. Fixed as you "
                     "suggest, with a test.", "Changed as you suggest."):
            self.assertTrue(review.says_fixed(body), body)
        for body in ("Fixed, is that enough?", "I'll leave this one.", "Not changed. The title is "
                     "matched with string 427.", "Fixed the first. I'd rather keep the second.",
                     "That is meant, and the description says so now.", "> Fixed.\n\nNo.", ""):
            self.assertFalse(review.says_fixed(body), body)

    def test_the_authors_replies_since_the_bots_last_word_await_an_answer(self):
        """An open finding lists the author's unanswered replies; a failed check answers none."""
        for logins, waits in ((["me"], [11]), (["me", "me"], [11, 11]), (["me", "kodi-review"], []),
                              (["me", "kodi-review", "me"], [11]), (["dev"], []), ([], [])):
            found = review.earlier_findings([self.thread("kodi-review", *logins)], "me")
            self.assertEqual(found[0].get("unanswered", []), waits, logins)
        for body in (review.NO_CHECK, review.NO_ANSWER):
            failed = self.thread("kodi-review", "me", "kodi-review")
            failed["comments"]["nodes"][2]["body"] = body
            found = review.earlier_findings([failed], "me")
            self.assertEqual((found[0]["unanswered"], found[0].get("answers")), ([11], None), body)

    def test_a_finding_still_open_answers_its_author_and_loses_the_seen_note(self):
        """Each open finding awaiting an answer gets one, with the review's reason if it has one."""
        waiting = {"status": "open", "unanswered": [6]}
        prior = [dict(waiting, id="T1", comment=1), dict(waiting, id="T2", comment=2),
                 dict(waiting, id="T3", comment=3), {"id": "T4", "comment": 4, "status": "open"}]
        result = {"stands": [{"id": "T1", "reason": "a seek past the end still hangs."}]}
        with mock.patch.dict(os.environ, {"HEAD_SHA": "a" * 40, "FORK_PR": "7"}):
            replies = review.open_replies(prior, result, ["T3"])
            here = review.head_name()
            self.assertEqual([(f["id"], text) for f, text in replies], [
                ("T1", f"I checked this at `{here}` and it's still there: a seek past the end "
                       "still hangs."),
                ("T2", f"I checked this at `{here}` and still count it as open.")])
            body, seen = "**Minor: A**\n\nB.", f"**Minor: A**{review.SEEN_BOX}\n\nB."
            with mock.patch.object(review, "request", side_effect=[
                    None, {"body": seen}, {"id": 9}, None, None]) as request:
                review.answer_open(replies[:1])
        base = f"/repos/{review.REPO}/pulls"
        self.assertEqual([c.args for c in request.call_args_list], [
            ("POST", f"{base}/7/comments/1/replies", {"body": replies[0][1]}),
            ("GET", f"{base}/comments/1"),
            ("POST", f"{base}/comments/6/reactions", {"content": "eyes"}),
            ("DELETE", f"{base}/comments/6/reactions/9"),
            ("PATCH", f"{base}/comments/1", {"body": body})])

    def test_a_short_wait_says_claimed_fixes_start_the_review_early(self):
        """Only the shortest wait with findings open says claims start it; each push checks them."""
        now, short = datetime.now(timezone.utc).isoformat(), LONGER.split()[-1]
        some = " · 2 problems (2 Minor)"
        for problems, wait, repo, says in ((some, short, "xbmc/xbmc", True),
                                           ("", short, "xbmc/xbmc", False),
                                           (some, LONGER, "xbmc/xbmc", False),
                                           (some, short, "xbmc/repo-scripts", False)):
            done = {"created_at": now, "body": f"<!-- kodi-review sha={'a' * 40} -->\n"
                                               f"### Needs more work{problems}\n\nOK."}
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "show_wait") as shown, \
                    mock.patch.object(review, "cmd_start_claimed") as started:
                self.assertRaises(SystemExit, review.skip_held, [done], wait)
                self.assertEqual(started.call_count, says, (wait, repo))
                text = shown.call_args.args[1]
                self.assertEqual(review.CLAIMED_START in text, says, (wait, repo))
                done["body"] = review.with_waiting(done["body"], text)
                self.assertRaises(SystemExit, review.skip_held, [done], "true")
                self.assertEqual(shown.call_args.args[1], text)
            self.assertEqual(started.call_count, 2 * says, (wait, repo))

    def test_only_a_bare_fix_claim_counts_as_one(self):
        """A fix claim counts, unless it asks, declines, explains, keeps a part or points away."""
        for body in ("Fixed", "fixed.", "Thanks, fixed. It now takes `keepTempo`.",
                     "Added, thanks.", "Confirmed with a test and fixed in 4b00da3b30.",
                     "> Why is `x` left?\n\nDone as you describe.", "Fixed: `left` is set now."):
            self.assertTrue(review.only_claims_fix(body), body)
        for body in ("Partly fixed in 4b00da3b30.", "Yes, that's right.", "Fixed, is that enough?",
                     "Confirmed. A fix is not in this one.", "Fixed. The rest I won't change here.",
                     "This was fixed on master.", "Fixed A, B is out of scope.", "",
                     "Fixed, please check again", "Fixed in #31568.", "Fixed on master.",
                     "Done in the other PR.", "Fixed, but only for the NTSC case.",
                     "Fixed in the next PR.", "Corrected, not pushed yet.",
                     "Fixed in 4b00da3b30: `CVideoLibraryMarkWatchedJob::Work()` now checks every "
                     "listed item with `CanMarkWatched()`.",
                     "Fixed in 4b00da3b30. The lock now covers the read, and the event is set "
                     "before the thread starts."):
            self.assertFalse(review.only_claims_fix(body), body)

    def test_acknowledged_reply_gets_a_thumbs_up_and_a_failed_check_is_told(self):
        """An acknowledged reply gets a thumbs-up; a failure is told on an open finding only."""
        thumbs = ("POST", f"/repos/{review.REPO}/pulls/comments/6/reactions", {"content": "+1"})
        told = ("POST", f"/repos/{review.REPO}/pulls/7/comments/6/replies",
                {"body": review.NO_CHECK})
        acked = {"reply": "", "acknowledge": True, "praise": True}
        cases = [(None, acked, [thumbs]), (4, acked, [thumbs]), (None, None, []), (4, None, [told])]
        for finding, result, expected in cases:
            with tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "question.json").write_text(
                    json.dumps([{"kind": "review", "comment": 6, "finding": finding}]))
                with mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                        mock.patch.object(review, "request") as req, \
                        mock.patch.dict(os.environ, {"FORK_PR": "7", "SOURCE": "reply",
                                                     "RESULT": json.dumps(result)}):
                    review.cmd_reply()
                self.assertEqual([c.args for c in req.call_args_list], expected)

    def test_mention_that_asks_nothing_gets_a_reaction(self):
        """A mention that asks nothing gets a heart for praise, else a thumbs-up, and no text."""
        path = f"/repos/{review.REPO}/issues/comments/6/reactions"
        for praise, content in ((True, "heart"), (False, "+1")):
            with tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "question.json").write_text(
                    json.dumps([{"kind": "issue", "comment": 6, "finding": None}]))
                result = {"reply": "", "acknowledge": True, "praise": praise}
                with mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                        mock.patch.object(review, "request") as req, \
                        mock.patch.dict(os.environ, {"FORK_PR": "7", "SOURCE": "mention",
                                                     "RESULT": json.dumps(result)}):
                    review.cmd_reply()
                self.assertEqual([c.args for c in req.call_args_list],
                                 [("POST", path, {"content": content})])

    def test_earlier_answers_come_from_the_last_summary(self):
        """A re-review gets the last summary's Kodi 22 line, either label, and recommended tier."""
        tier = "- **Tier:** B proposed, C recommended. It changes playback.\n  - Needs x.\n"
        before = {"tier_before": "C. It changes playback."}
        for label, line, found in (("Kodi 22", "", {}), ("Kodi 22 (Piers)", tier, before)):
            body = f"### Ready\n\n{line}- **{label}:** No. Lacks PR 1.\n- **Next:** x"
            with mock.patch.object(review, "summary_comment", return_value={"body": body}):
                self.assertEqual(review.earlier_answers(),
                                 {"kodi22_before": "No. Lacks PR 1."} | found)
        with mock.patch.object(review, "summary_comment", return_value=None):
            self.assertEqual(review.earlier_answers(), {})


class RequestRetryTests(unittest.TestCase):
    """Retrying GitHub API reads that fail on GitHub's side or the network."""

    def call(self, method, *outcomes, run=None):
        """Call request or a callable on faked replies in turn; return result, tries, pauses."""
        tries = []

        def opened(req):
            tries.append(req.get_method())
            outcome = outcomes[len(tries) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = outcome
            return reply

        with mock.patch.object(review.urllib.request, "urlopen", side_effect=opened), \
                mock.patch.object(review.time, "sleep") as slept, \
                mock.patch.dict(os.environ, {"GH_TOKEN": "t"}), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            try:
                result = run() if run else review.request(method, "/repos/x/y")
            except OSError as err:
                result = err
        return result, len(tries), [c.args[0] for c in slept.call_args_list]

    def error(self, code):
        """Return an HTTP error GitHub could answer with."""
        return urllib.error.HTTPError("u", code, "x", Message(), io.BytesIO())

    def test_a_read_retries_server_and_network_errors(self):
        """A GET retries a 5xx, a dropped connection or a cut reply, after 2, 5 and 15 s."""
        reset = urllib.error.URLError(ConnectionResetError("EOF"))
        cut = http.client.IncompleteRead(b"")
        self.assertEqual(self.call("GET", self.error(502), reset, cut, b'{"ok": 1}'),
                         ({"ok": 1}, 4, [2, 5, 15]))

    def test_a_read_gives_up_after_its_retries(self):
        """The failure after the last retry is raised."""
        tries = len(review.READ_RETRY_PAUSES) + 1
        result, count, _ = self.call("GET", *[self.error(503)] * tries)
        self.assertEqual((getattr(result, "code", None), count), (503, tries))

    def test_client_errors_and_writes_are_not_retried(self):
        """A 4xx answer, or any failed write, is raised at once."""
        self.assertEqual(self.call("GET", self.error(404))[1:], (1, []))
        self.assertEqual(self.call("POST", self.error(502))[1:], (1, []))

    def test_a_graphql_query_retries_and_a_mutation_does_not(self):
        """A GraphQL query is a read sent as a POST and retries a 5xx; a mutation is a write."""
        read = self.call("POST", self.error(502), b'{"data": {"a": 1}}',
                         run=lambda: review.graphql("query { viewer { login } }"))
        self.assertEqual(read, ({"a": 1}, 2, [2]))
        write = self.call("POST", self.error(502),
                          run=lambda: review.graphql(review.HIDE_MUTATION, id="x"))
        self.assertEqual(write[1:], (1, []))


class FeedbackTests(unittest.TestCase):
    """Logging a 👎 or a feedback command."""

    def run_feedback(self, access="write", body="**Minor: Leak in #30999**\n\nDetail.", thread=(),
                     repo="xbmc/xbmc", kind="", author="someone", issues=(), pull=True,
                     comment="5", comments=(), state="open"):
        """Run the feedback command; return the requests with their tokens and the exit code."""
        def answer(method, path, _body=None, raw=False, token=None):
            if path.endswith("/permission"):
                return {"permission": access}
            if path.endswith("/issues/7"):
                return {"number": 7, "user": {"login": author}, "state": state,
                        **({"pull_request": {}} if pull else {})}
            if "/issues?" in path:
                return list(issues)
            if path.endswith("/comments?per_page=100"):
                return list(comments)
            if (method, path) == ("POST", "/repos/MikeSiLVO/kodi-review/issues"):
                return {"number": 12}
            return {"body": body, "user": {"login": "dev"}, "created_at": "2026-01-02T00:00:00Z"}

        env = {"REACTOR": "dev", "FINDING": comment, "COMMENT": comment, "FORK_PR": "7",
               "ISSUE_TOKEN": "issues", "GITHUB_REPOSITORY": "MikeSiLVO/kodi-review",
               "FEEDBACK_KIND": kind}
        code = None
        with mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.object(review, "paged", return_value=list(thread)), \
                mock.patch.object(review, "REPO", repo), mock.patch.dict(os.environ, env):
            try:
                review.cmd_feedback()
            except SystemExit as stop:
                code = stop.code
        return [(c.args, c.kwargs.get("token")) for c in request.call_args_list], code

    def test_team_thumbs_down_opens_an_issue_and_asks_why(self):
        """A writer's 👎 opens an unlinked issue in the bot repo and asks them in the thread."""
        calls, code = self.run_feedback()
        self.assertIsNone(code)
        (method, path, issue), token = calls[4]
        self.assertEqual((method, path, token), ("POST", "/repos/MikeSiLVO/kodi-review/issues",
                                                 "issues"))
        self.assertEqual((issue["title"], issue["labels"]),
                         ("👎 from dev: Minor: Leak in PR 30999", ["feedback"]))
        self.assertIn("I asked them why", issue["body"])
        self.assertIn("https://redirect.github.com/xbmc/xbmc/pull/7#discussion_r5", issue["body"])
        self.assertTrue(issue["body"].startswith("<!-- feedback xbmc/xbmc#5 -->\n"
                                                 "<!-- feedback-by xbmc/xbmc#7 dev -->\n"))
        self.assertEqual(calls[5], (("POST", "/repos/xbmc/xbmc/pulls/7/comments/5/replies",
                                     {"body": review.FINDING_ASK.format("dev")}), None))

    def test_the_authors_thumbs_down_counts_and_others_are_only_recorded(self):
        """The PR author's 👎 is logged and asked about in the thread; others post nothing."""
        calls, code = self.run_feedback(access="read", author="dev")
        self.assertIsNone(code)
        self.assertEqual(calls[-1][0][2], {"body": review.FINDING_ASK.format("dev")})
        calls, code = self.run_feedback(access="read")
        self.assertEqual((code, len(calls)), (review.SKIP_EXIT, 2))

    def test_a_thumbs_down_on_a_closed_pull_request_is_ignored(self):
        """A 👎 whose job starts after the pull request closed opens no issue and asks nothing."""
        calls, code = self.run_feedback(state="closed")
        self.assertEqual((code, len(calls)), (review.SKIP_EXIT, 1))

    def test_a_person_on_the_ignore_list_is_told_where_they_gave_the_thumbs_down(self):
        """An ignored person's 👎 gets a note in the thread or conversation and opens no issue."""
        note = {"body": review.IGNORED_NOTE.format("dev")}
        with mock.patch.dict(os.environ, {"IGNORED": "true"}):
            for kind, path in (("", "pulls/7/comments/5/replies"), ("check", "issues/7/comments")):
                calls, code = self.run_feedback(kind=kind)
                self.assertIsNone(code)
                self.assertEqual(calls, [(("POST", f"/repos/xbmc/xbmc/{path}", note), None)])

    def test_a_second_thumbs_down_comments_on_the_findings_issue(self):
        """A 👎 on a finding that already has an open issue adds to it instead of opening one."""
        issues = [{"number": 3, "body": "<!-- feedback xbmc/xbmc#9 -->\nOther."},
                  {"number": 4, "body": "<!-- feedback xbmc/xbmc#5 -->\nFirst."}]
        calls, _ = self.run_feedback(issues=issues)
        (method, path, comment), token = calls[4]
        self.assertEqual((method, path, token),
                         ("POST", "/repos/MikeSiLVO/kodi-review/issues/4/comments", "issues"))
        self.assertIn("dev gave 👎", comment["body"])

    def test_no_ask_on_a_settled_answered_or_asked_finding(self):
        """The issue says why no ask was posted when one would be pointless."""
        answered = [{"in_reply_to_id": 5, "user": {"login": "dev"}}]
        asked = [{"in_reply_to_id": 5, "user": {"login": review.BOT_LOGIN},
                  "body": f"{review.STANDS_MARKER}\nI've reopened this once."}]
        withdrawn = "**Withdrawn:** Freed.\n\n**Minor: Leak**\n\nDetail."
        for (calls, _), note in ((self.run_feedback(body=withdrawn), "already withdrawn"),
                                 (self.run_feedback(thread=answered), "already replied"),
                                 (self.run_feedback(thread=asked), "already asked why")):
            self.assertEqual(len(calls), 5)
            self.assertIn(note, calls[-1][0][2]["body"])

    def test_an_addon_repo_finding_asks_for_a_plain_reply(self):
        """A 👎 on a finding in an add-on repo gets the same ask as anywhere else."""
        calls, code = self.run_feedback(repo="xbmc/repo-plugins", access="read", author="dev")
        self.assertIsNone(code)
        self.assertEqual(calls[5], (("POST", "/repos/xbmc/repo-plugins/pulls/7/comments/5/replies",
                                     {"body": review.FINDING_ASK.format("dev")}), None))

    def test_thumbs_down_on_a_commits_check_quotes_it_and_asks_by_command(self):
        """A 👎 on a check opens an issue quoting it and asks by command; a non-check is skipped."""
        check = f"<!-- kodi-review format sha={'a' * 40} -->\n**Commits check** · 2 commits"
        link = "https://redirect.github.com/xbmc/xbmc/pull/7#issuecomment-5"
        calls, code = self.run_feedback(body=check, kind="check")
        self.assertIsNone(code)
        self.assertEqual(calls[2][0][:2], ("GET", "/repos/xbmc/xbmc/issues/comments/5"))
        (method, path, issue), token = calls[4]
        self.assertEqual((method, path, token), ("POST", "/repos/MikeSiLVO/kodi-review/issues",
                                                 "issues"))
        self.assertEqual(issue["title"], "👎 from dev: Commits check on xbmc/xbmc PR 7")
        self.assertEqual(issue["body"], "<!-- feedback xbmc/xbmc#check5 -->\n"
                                        "<!-- feedback-by xbmc/xbmc#7 dev -->\n"
                                        "dev gave 👎 to the commits check on xbmc/xbmc PR 7. I "
                                        "asked them why in the conversation.\n\n"
                                        f"**Commits check** · 2 commits\n\n{link}")
        ask = review.COMMAND_ASK_LINKED.format("dev", "commits check", link)
        self.assertEqual(calls[5], (("POST", "/repos/xbmc/xbmc/issues/7/comments",
                                     {"body": f"<!-- kodi-review feedback 5 -->\n{ask}"}), None))
        calls, code = self.run_feedback(kind="check")
        self.assertEqual((code, len(calls)), (review.SKIP_EXIT, 3))

    def test_skin_and_addon_checks_name_themselves_on_an_issue_or_pr(self):
        """A 👎 on a skin check on an issue links the issue; an add-on check names itself."""
        skin = "<!-- kodi-review skin sha=abc kdk=3.4.0 style=x -->\n**Skin check** · 2 errors"
        calls, code = self.run_feedback(body=skin, kind="check", repo="xbmc/repo-skins",
                                        pull=False, access="read", author="dev")
        self.assertIsNone(code)
        issue = calls[4][0][2]
        self.assertEqual(issue["title"], "👎 from dev: Skin check on xbmc/repo-skins issue 7")
        self.assertIn("https://redirect.github.com/xbmc/repo-skins/issues/7#issuecomment-5",
                      issue["body"])
        self.assertIn("in [this skin check]", calls[5][0][2]["body"])
        addon = "<!-- kodi-review addon sha=abc kdk=3.4.0 style=x -->\n**Add-on check** · 1 error"
        calls, _ = self.run_feedback(body=addon, kind="check", repo="xbmc/repo-plugins")
        self.assertEqual(calls[4][0][2]["title"],
                         "👎 from dev: Add-on check on xbmc/repo-plugins PR 7")
        self.assertIn("in [this add-on check]", calls[5][0][2]["body"])

    def test_thumbs_down_on_a_summary_quotes_it_and_asks_why_once(self):
        """A 👎 on a summary opens an issue quoting it and asks once in the conversation."""
        summary = f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nFine."
        link = "https://redirect.github.com/xbmc/xbmc/pull/7#issuecomment-5"
        calls, code = self.run_feedback(body=summary, kind="check")
        self.assertIsNone(code)
        (_, _, issue), _ = calls[4]
        self.assertEqual(issue["title"], "👎 from dev: summary on xbmc/xbmc PR 7")
        self.assertEqual(issue["body"], "<!-- feedback xbmc/xbmc#summary5 -->\n"
                                        "<!-- feedback-by xbmc/xbmc#7 dev -->\n"
                                        "dev gave 👎 to the summary on xbmc/xbmc PR 7. I asked "
                                        f"them why in the conversation.\n\n### Ready to merge\n"
                                        f"Fine.\n\n{link}")
        ask = f"<!-- kodi-review feedback 5 -->\n{review.SUMMARY_ASK.format('dev', link)}"
        self.assertEqual(calls[5], (("POST", "/repos/xbmc/xbmc/issues/7/comments",
                                     {"body": ask}), None))
        calls, _ = self.run_feedback(body=summary, kind="check", access="read", author="dev")
        self.assertIn(review.SUMMARY_ASK_AUTHOR.format("dev", link), calls[-1][0][2]["body"])
        asked = [{"user": {"login": review.BOT_LOGIN}, "body": ask}]
        calls, _ = self.run_feedback(body=summary, kind="check", thread=asked)
        self.assertEqual(len(calls), 5)
        self.assertIn("already asked why", calls[-1][0][2]["body"])
        calls, _ = self.run_feedback(body=summary, kind="check", repo="xbmc/repo-plugins")
        self.assertIn(review.SUMMARY_ASK.format("dev", link.replace("xbmc/xbmc",
                                                                    "xbmc/repo-plugins")),
                      calls[-1][0][2]["body"])

    def test_the_feedback_command_adds_to_the_askers_issue_or_opens_one(self):
        """The text after the command goes to the asker's newest issue for the PR, pings broken."""
        said = "> @dev, what doesn't look right?\n\n@kodi-review feedback the keys are public @x"
        mine = [{"number": 4, "body": "<!-- feedback xbmc/xbmc#5 -->\n"
                                      "<!-- feedback-by xbmc/xbmc#7 other -->\nFirst."},
                {"number": 3, "body": "<!-- feedback-by xbmc/xbmc#8 dev -->\nOther PR."}]
        replies = [{"body": "<!-- feedback-by xbmc/xbmc#7 dev -->\ndev gave 👎."}]
        calls, code = self.run_feedback(kind="feedback", comment="issue/5", body=said,
                                        access="read", author="dev", issues=mine,
                                        comments=replies)
        self.assertIsNone(code)
        posted = [c for c in calls if c[0][0] == "POST"]
        self.assertEqual(posted[0][0][1], "/repos/MikeSiLVO/kodi-review/issues/4/comments")
        self.assertEqual(posted[0][0][2]["body"],
                         "<!-- feedback-by xbmc/xbmc#7 dev -->\ndev sent feedback on xbmc/xbmc PR "
                         f"7.\n\n> the keys are public @{chr(0x200B)}x\n\nhttps://redirect.github.com/"
                         "xbmc/xbmc/pull/7#issuecomment-5")
        self.assertEqual(posted[1][0][1:], ("/repos/xbmc/xbmc/issues/comments/5/reactions",
                                            {"content": "+1"}))
        later = "Fixed `@kodi-review feedback` too.\r\n\r\n@kodi-review feedback question 1: no"
        calls, _ = self.run_feedback(kind="feedback", comment="issue/5", body=later)
        self.assertIn("\n\n> question 1: no\n\n",
                      next(c for c in calls if c[0][0] == "POST")[0][2]["body"])
        calls, _ = self.run_feedback(kind="feedback", comment="review/5", body=said)
        posted = [c for c in calls if c[0][0] == "POST"]
        self.assertEqual(posted[0][0][2]["title"], "Feedback from dev on xbmc/xbmc PR 7")
        self.assertIn("pull/7#discussion_r5", posted[0][0][2]["body"])

    def test_the_feedback_command_under_a_finding_goes_to_the_findings_issue(self):
        """Feedback under a finding joins that finding's issue, or opens one naming it."""
        finding = {"id": 9, "body": "**Minor: Leak in #30999**\n\nDetail."}
        mine = [{"number": 4, "body": "<!-- feedback xbmc/xbmc#8 -->\n"
                                      "<!-- feedback-by xbmc/xbmc#7 dev -->\nOther finding."},
                {"number": 3, "body": "<!-- feedback xbmc/xbmc#9 -->\nThis finding."}]
        for issues, path in ((mine, "issues/3/comments"), (mine[:1], "issues")):
            with mock.patch.object(review, "answered_finding", return_value=finding):
                calls, _ = self.run_feedback(kind="feedback", comment="review/5", issues=issues,
                                             body="@kodi-review feedback it predates this")
            posted = next(c[0] for c in calls if c[0][0] == "POST")
            self.assertEqual(posted[1], f"/repos/MikeSiLVO/kodi-review/{path}")
            self.assertIn("dev sent feedback on xbmc/xbmc PR 7: Minor: Leak in PR 30999.",
                          posted[2]["body"])
            self.assertEqual(review.CLAIM.findall(posted[2]["body"]),
                             [("dev", "> it predates this")])
        self.assertTrue(posted[2]["body"].startswith("<!-- feedback xbmc/xbmc#9 -->\n"))

    def test_the_feedback_command_links_its_issue(self):
        """An open finding invites a reply, a settled one needs none; feedback starts no review."""
        link = "https://github.com/MikeSiLVO/kodi-review/issues/12"
        opened = {"id": 9, "body": "**Minor: Leak**\n\nDetail."}
        fixed = dict(opened, body="**Fixed in `abc`.**\n\n**Minor: Leak**")
        plain, thread = review.LOGGED_THREAD, "pulls/7/comments/5/replies"
        cases = ((opened, "review/5", review.LOGGED_FINDING, thread),
                 (fixed, "review/5", review.LOGGED_SETTLED, thread),
                 (None, "review/5", plain, thread),
                 (None, "issue/5", "@dev, " + review.LOGGED_LOOSE[5:], "issues/7/comments"))
        for repo, (finding, asker, text, where) in itertools.product(
                ("xbmc/xbmc", "xbmc/repo-plugins"), cases):
            with mock.patch.object(review, "answered_finding", return_value=finding), \
                    mock.patch.object(review, "cmd_start") as start:
                calls, code = self.run_feedback(kind="feedback", comment=asker, repo=repo,
                                                body="@kodi-review feedback is it still wrong?")
            self.assertIsNone(code)
            start.assert_not_called()
            self.assertIn((("POST", f"/repos/{repo}/{where}",
                            {"body": f"<!-- kodi-review logged 12 -->\n{text.format(12, link)}"}),
                           None), calls)

    def test_the_feedback_command_links_an_issue_once_in_a_place(self):
        """A second command on one issue gets only a 👍; another thread's link doesn't count."""
        told = {"user": {"login": review.BOT_LOGIN}, "created_at": "2026-01-01T00:00:00Z",
                "body": "<!-- kodi-review logged 12 -->\nThanks."}
        for asker, said, replies in (("issue/5", told, 0),
                                     ("review/5", dict(told, in_reply_to_id=5), 0),
                                     ("review/5", dict(told, in_reply_to_id=6), 1)):
            calls, _ = self.run_feedback(kind="feedback", comment=asker, thread=[said],
                                         body="@kodi-review feedback and this")
            bodies = [c[0][2]["body"] for c in calls if c[0][0] == "POST" and "body" in c[0][2]]
            self.assertEqual(sum(b.startswith(review.LOGGED_MARK) for b in bodies), replies)

    def test_the_feedback_command_logs_the_doubts_it_was_sent_under(self):
        """The issue lists the doubts of the summary up at the time, not a later one's."""
        calls, _ = self.run_feedback(kind="feedback", comment="issue/5",
                                     body="@kodi-review feedback 1: yes",
                                     thread=[doubt_summary("2026-01-01T00:00:00Z", "Old."),
                                             doubt_summary("2026-01-03T00:00:00Z", "New.")])
        body = next(c[0][2]["body"] for c in calls if c[0][0] == "POST")
        self.assertTrue(body.endswith("\n\n> 1: yes\n\nhttps://redirect.github.com/xbmc/"
                                      f"xbmc/pull/7#issuecomment-5\n\n{review.DOUBTS_THEN}\n"
                                      "**Old.** Unknown. Try it."))
        self.assertEqual(review.CLAIM.findall(body), [("dev", "> 1: yes")])

    def test_the_feedback_command_from_others_or_without_text_gets_a_confused_face(self):
        """Someone neither team nor author, or a command with no text, gets 😕 and logs nothing."""
        for access, body in (("read", "@kodi-review feedback wrong"),
                             ("write", "@kodi-review feedback")):
            calls, code = self.run_feedback(kind="feedback", comment="issue/5", body=body,
                                            access=access)
            self.assertEqual(code, review.SKIP_EXIT)
            self.assertEqual(calls[-1][0][1:], ("/repos/xbmc/xbmc/issues/comments/5/reactions",
                                                {"content": "confused"}))


class CloseUnexplainedTests(unittest.TestCase):
    """Closing 👎 issues once their pull request closes and nobody said why."""

    ISSUES = "/repos/MikeSiLVO/kodi-review/issues"

    def thumb(self, number, key, note="I asked them why in the thread.", login="dev"):
        """An open issue the bot logged for a 👎."""
        body = (f"<!-- feedback xbmc/xbmc#{key} -->\n<!-- feedback-by xbmc/xbmc#7 {login} -->\n"
                f"{login} gave 👎 to a finding on xbmc/xbmc PR 7. {note}\n\nText.")
        return {"number": number, "body": body, "user": {"login": review.ISSUE_LOGIN},
                "created_at": "2026-01-02T00:00:00Z"}

    def close(self, issues, posts=(), talk=(), replies=(), thread=None):
        """Run the job for a closed pull request; return the writes and the exit code."""
        thread = thread or {"state": "closed", "pull_request": {"merged_at": "2026-01-05"}}

        def answer(_method, path, _body=None, **_kwargs):
            if "/issues?" in path:
                return list(issues)
            return thread if path == "/repos/xbmc/xbmc/issues/7" else list(posts)

        env = {"FORK_PR": "7", "ISSUE_TOKEN": "issues", "FEEDBACK_KIND": "closed",
               "GITHUB_REPOSITORY": "MikeSiLVO/kodi-review", "FINDING": "", "REACTOR": ""}
        code = None
        with mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.object(review, "REPO", "xbmc/xbmc"), \
                mock.patch.object(review, "paged", side_effect=lambda path: list(
                    replies if "/pulls/" in path else talk)), mock.patch.dict(os.environ, env):
            try:
                review.cmd_feedback()
            except SystemExit as stop:
                code = stop.code
        return [c.args for c in request.call_args_list if c.args[0] != "GET"], code

    def test_an_unexplained_thumbs_down_is_closed_as_not_planned(self):
        """The issue says that no reason came before the merge or close, then closes."""
        done = {"state": "closed", "state_reason": "not_planned"}
        shut = {"state": "closed", "pull_request": {"merged_at": None}}
        for thread, end in ((None, "merged"), (shut, "closed")):
            calls, code = self.close([self.thumb(4, "5"), {"number": 9, "body": "Other."}],
                                     thread=thread)
            text = f"No reason was given for this 👎 before xbmc/xbmc PR 7 was {end}."
            self.assertEqual((calls, code), (
                [("POST", f"{self.ISSUES}/4/comments", {"body": text}),
                 ("PATCH", f"{self.ISSUES}/4", done)], None))

    def test_a_word_from_the_person_keeps_the_issue(self):
        """A finding's issue stays for a later reply in its thread, a summary's for a comment."""
        said = {"user": {"login": "dev"}, "created_at": "2026-01-03T00:00:00Z", "body": "Wrong."}
        both = [self.thumb(4, "5"), self.thumb(5, "summary6")]
        closed = [c[1] for c in self.close(both, talk=[said])[0]]
        self.assertEqual(closed, [f"{self.ISSUES}/4/comments", f"{self.ISSUES}/4"])
        closed = [c[1] for c in self.close(both, replies=[dict(said, in_reply_to_id=5)])[0]]
        self.assertEqual(closed, [f"{self.ISSUES}/5/comments", f"{self.ISSUES}/5"])
        earlier = dict(said, in_reply_to_id=5, created_at="2026-01-01T00:00:00Z")
        other = dict(said, in_reply_to_id=5, user={"login": "else"})
        self.assertEqual(len(self.close(both[:1], replies=[earlier, other])[0]), 2)

    def test_only_an_asked_thumbs_down_is_closed(self):
        """Feedback with text, a 👎 nobody was asked about or a person's note keeps the issue."""
        issue = self.thumb(4, "5")
        claim = dict(issue, body="<!-- feedback-by xbmc/xbmc#7 dev -->\ndev sent feedback on "
                                 "xbmc/xbmc PR 7.\n\n> Wrong.\n\nhttps://redirect.github.com/x")
        note = dict(issue, body="Looks right to me.", user={"login": "MikeSiLVO"})
        for post in (claim, note):
            self.assertEqual(self.close([issue], posts=[post]), ([], None))
        for text in ("They had already replied in the thread.", "The finding was already fixed."):
            self.assertEqual(self.close([self.thumb(4, "5", text)]), ([], None))
        second = self.thumb(4, "5", "I had already asked why in the thread.", "other")
        self.assertEqual(len(self.close([issue], posts=[second])[0]), 2)

    def test_nothing_to_close_or_open_again_is_skipped(self):
        """The run ends as skipped without an open issue or on a reopened pull request."""
        self.assertEqual(self.close([]), ([], review.SKIP_EXIT))
        again = {"state": "open", "pull_request": {}}
        self.assertEqual(self.close([self.thumb(4, "5")], thread=again), ([], review.SKIP_EXIT))


class RefreshTests(unittest.TestCase):
    """Fitting a posted summary to the pull request as it stands now."""

    def setUp(self):
        """Give each refresh no reviews, a filled in description, an author who can write."""
        reviews = mock.patch.object(review, "review_status", return_value=[])
        self.reviews = reviews.start()
        self.addCleanup(reviews.stop)
        access = mock.patch.object(review, "repo_access", return_value="write")
        self.access = access.start()
        self.addCleanup(access.stop)
        lacks = mock.patch.object(review, "template_status", return_value="")
        self.lacks = lacks.start()
        self.addCleanup(lacks.stop)

    def summary(self, heading, labels_line):
        """Return a finished summary shaped like the bot posts it."""
        return ("<!-- kodi-review sha= -->\n" + heading + "\nNo problems found.\n\n---\n\n"
                "**Where it stands**\n- **Test builds:** pending (Jenkins)\n"
                + labels_line + "- **Size:** small, 3 lines\n- **Next:** Merge it.\n\n"
                "<sub>Reviewed up to abc.</sub>")

    def current(self, heading, labels_line):
        """Return a finished summary in the current layout, without the size line."""
        return review.with_layout(self.summary(heading, labels_line).replace(
            "- **Size:** small, 3 lines\n", ""))

    def test_reviews_line_follows_the_standing_reviews(self):
        """A later review adds or rewrites the Reviews line above Test builds; none cuts it."""
        approved = {"login": "a", "state": "APPROVED", "team": True}
        asked = {"login": "b", "state": "CHANGES_REQUESTED", "team": False,
                 "author_pushed_since": False, "author_commented_since": True}
        body = self.summary("### Ready to merge once the builds pass", "")
        added = review.refreshed_reviews(body, [approved])
        self.assertIn("**Where it stands**\n- **Reviews:** approved by a\n"
                      "- **Test builds:**", added)
        both = review.refreshed_reviews(added, [approved, asked])
        self.assertIn("- **Reviews:** approved by a; changes requested by b, author "
                      "commented since\n- **Test builds:**", both)
        self.assertEqual(review.refreshed_reviews(both, []), body)
        self.assertEqual(review.refreshed_reviews(body, []), body)

    def test_a_later_approval_by_a_writer_edits_the_summary(self):
        """Only a writer's later approval reaches the summary through the refresh, add-ons too."""
        body = self.summary("### Ready to merge once the builds pass", "")
        self.reviews.return_value = [{"login": login, "state": "APPROVED", "team": False}
                                     for login in ("dev", "lead", "fan")]
        access = {"dev": "admin", "lead": "write", "fan": "read"}
        for repo in ("xbmc/xbmc", "xbmc/repo-plugins"):
            pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
                  "milestone": {"title": "Piers 22.0"}, "head": {"sha": "a" * 40},
                  "base": {"ref": "matrix"}}
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.object(review, "repo_access", side_effect=access.get), \
                    mock.patch.object(review, "paged", side_effect=[
                        [{"id": 1, "body": body, "user": {"type": "Bot"}}], []]), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
            edited = next(c.args[2]["body"] for c in request.call_args_list
                          if c.args[0] == "PATCH")
            self.assertIn("- **Reviews:** approved by dev; approved by lead\n", edited, repo)

    def test_a_refresh_says_who_sets_the_labels(self):
        """The box asks for a missing tier by the author's access; a draft's lines ask instead."""
        tier = ("- **Tier:** C recommended. It changes playback.\n"
                "  - Has the approval and time it needs.\n")
        ready = "### Ready to merge once the builds pass and {}"
        labels = "- **Labels:** missing milestone and tier\n"
        pr = {"title": "Fix", "labels": [{"name": "v23 Q"}, {"name": "Component: Video"}],
              "milestone": {"title": "Q 23.0"}, "head": {"sha": "a" * 40}, "body": "",
              "base": {"ref": "master"}, "user": {"login": "fan"}}
        self.reviews.return_value = [{"login": "lead", "state": "APPROVED", "team": True}]
        for access, line, draft in (("write", labels, False), ("read", labels, False),
                                    ("read", "", False), ("write", labels, True),
                                    ("read", labels, True)):
            by_team = access == "read"
            ending, row = ((". A team member sets this.", f"  - {review.tiers.PROPOSE}\n")
                           if by_team else ("", ""))
            old = self.summary(ready.format("the labels are right"), tier + line)
            self.access.side_effect = {"fan": access, "lead": "write"}.get
            pr["draft"] = draft
            with mock.patch.object(review, "summary_comments",
                                   return_value=[{"id": 1, "body": old}]), \
                    mock.patch.object(review, "rule_problems",
                                      return_value=[review.NO_TIER_LABEL]), \
                    mock.patch.object(review, "tier_status", return_value=OPENED), \
                    mock.patch.object(review, "build_status", return_value={"pending": ["x"]}), \
                    mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
            edited = request.call_args.args[2]["body"]
            title = ready.format("a tier is set") + "\n"
            self.assertIn(title, edited)
            asked = review.tiers.missing_line("C", None, by_team).replace("missing:", "missing.")
            self.assertEqual(f"{title}\n> [!IMPORTANT]\n> {asked}\n\n" in edited, not draft)
            self.assertIn(f"{tier}{row}- **Labels:** missing tier{ending}\n- **Next:**" if draft
                          else f"{tier}- **Next:**", edited)
            self.assertEqual("missing tier" in edited, draft)

    def test_tier_line_follows_labels_and_approvals(self):
        """A label or approval rewrites the Tier line and its waits."""
        ready = "### Ready to merge once {}"
        tier = "- **Tier:** {}. It changes playback.\n  - {}\n"
        builds, wait = "the builds pass", review.tiers.APPROVAL
        old = self.current(ready.format(f"{builds} and {wait}"), tier.format(
            "C recommended", "Needs 1 approval from an area reviewer."))
        approved, pr = [{"login": "a", "state": "APPROVED"}], {"labels": []}
        done = "Has the approval and time it needs."
        for facts, reviews, heading, line in (
                (OPENED, approved, builds, tier.format("C recommended", done)),
                (dict(OPENED, label="D"), [], f"{builds}, the design is agreed and {wait}",
                 tier.format("D, set by a team member. I recommend C",
                             "D: needs an agreed design and 2 approvals, one from an area "
                             "reviewer.")),
                (None, [], builds, "")):
            with mock.patch.object(review, "tier_status", return_value=facts):
                self.assertEqual(review.refreshed_tier(old, pr, reviews),
                                 self.current(ready.format(heading), line))

    def test_ready_waits_on_the_pull_request_it_carries(self):
        """A wait on a carried PR is set while that one is open or a draft, and cut once closed."""
        ready, mark = "### Ready to merge", "\n\n<!-- kodi-review carried=700 own=1 -->"
        waits = f"{ready} once [PR 700](https://redirect.github.com/xbmc/xbmc/pull/700) is merged"
        plain, held = (self.current(heading, "") + mark for heading in (ready, waits))
        for pr, expected in (({"state": "open"}, held), ({"state": "open", "draft": True}, held),
                             ({"state": "closed"}, plain),
                             ({"state": "closed", "merged": True}, plain)):
            for body in (plain, held):
                with mock.patch.object(review, "request", return_value=pr):
                    self.assertEqual(review.refreshed_carried(body), expected, pr)
        with mock.patch.object(review, "request") as request:
            body = self.current(ready, "")
            self.assertEqual(review.refreshed_carried(body), body)
        request.assert_not_called()

    def test_next_drops_what_is_done(self):
        """Asks for a design, a review, the tier's wait or a master PR go once each is met."""
        settled, merge, tier = review.SETTLED_NEXT, review.MERGE_NEXT, review.TIER_NEXT
        patch = "The author applies the patch above."
        design, built = review.DESIGN_NEXT, "The formatting patch has to be applied."
        ask = "A build system maintainer can review and merge it."
        more = "A video maintainer reviews this, then the author opens the backport."
        named = "CrystalP reviews the new test."
        waits_on = "A windowing maintainer merges this once its tier allows it."
        link = "[PR 7](https://redirect.github.com/xbmc/xbmc/pull/7)"
        after = f"A GUI maintainer reviews this and merges it after {link} has been merged."
        along = f"A team member merges this along with {link}."
        original = f"- **Kodi 22 (Piers):** Yes. It crashes. Original {link} {{}}, same changes.\n"
        merged, waiting = original.format("merged"), original.format("not merged yet")
        for waits, lines, approvals, said, expected in (
                ("", "", 1, ask, merge), ("", "", 0, ask, ask),
                ("", "", 1, f"{patch} {ask}", f"{patch} {merge}"),
                (" once its wait is over", "", 1, "A video maintainer reviews this.", tier),
                (" once a tier is set", "", 1, "A maintainer for networking reviews this.", tier),
                ("", "", 1, waits_on, merge), (" once its wait is over", "", 1, waits_on, waits_on),
                (" once it's approved", "", 1, ask, ask),
                (" once the design is agreed", "", 2, ask, f"{design}{ask}"),
                (" once the design is agreed", "", 2, f"{built} {design}{ask}",
                 f"{built} {design}{ask}"),
                (" once it's approved", "", 0, f"{built} {design}{ask}", f"{built} {ask}"),
                ("", "", 1, settled, merge), (" once it's approved", "", 0, tier, settled),
                ("", "", 1, named, named), ("", "", 1, more, more),
                ("", merged, 0, after, settled), ("", waiting, 0, after, after),
                ("", merged, 1, f"The author merges {link} first and then this.", merge),
                ("", merged, 0, along, along)):
            body, new = (f"### Ready to merge{waits}\nFine.\n\n**Next:** {text}\n\n---\n\n"
                         f"**Where it stands**\n{lines}" for text in (said, expected))
            self.assertEqual(review.refreshed_next(body, approvals), new)
            problems = body.replace("### Ready to merge", "### Needs more work · 1 problem (Minor)")
            self.assertEqual(review.refreshed_next(problems, approvals), problems)

    def test_the_footer_names_the_commit_a_summary_moved_to(self):
        """A moved summary names both commits, only the newest move, and one once it's back."""
        for shown in FOOTERS:
            text = ("<!-- kodi-review sha={} -->\n### Ready\n"
                    + shown.replace("a" * 12, "a" * 12 + "{}, changes since the last review only"))
            body = plain = text.format("a" * 40, "")
            for sha, footer in (("b", ", same code in bbbbbbbbbbbb"),
                                ("c", ", same code in cccccccccccc"), ("a", "")):
                body = review.moved_summary(body, sha * 40)
                self.assertEqual(body, text.format(sha * 40, footer))
                self.assertEqual(review.with_footer_commit(body), body)
            self.assertEqual(body, plain)

    def test_template_line_follows_the_description(self):
        """An edit adds, rewrites or cuts the Template line where the summary has no Tier line."""
        labels = "- **Labels:** missing version\n"
        body = self.current("### Ready to merge", labels)
        for lacks in ("The checklist is gone.", "1 checklist line is gone.", ""):
            self.lacks.return_value = lacks
            body = review.refreshed_template(body, {})
            line = f"- **Template:** {lacks}\n" if lacks else ""
            self.assertEqual(body, self.current("### Ready to merge", labels + line), lacks)

    def test_break_line_follows_the_description(self):
        """An edit cuts the Breaking change line; a version bump existing skins survive has none."""
        safe = "Skins: `xbmc.gui` goes from 5.19.0 to 5.20.0. Existing skins still load."
        for compat, asked in (("** Skins: ListItem.Foo removed\n", True), (f"** {safe}\n", False),
                              (f"**\n  - {safe}\n  - Skins: ListItem.Foo removed\n", True)):
            body = self.current("### Ready to merge", "").replace(
                "- **Test builds:**", f"- **Compatibility:{compat}- **Test builds:**")
            contacts = {"owners": {}, "told": False}
            with mock.patch.object(review, "break_contacts", return_value=contacts):
                shown = review.refreshed_break(body, {})
                self.assertIs("- **Breaking change:** " in shown, asked, compat)
                contacts["told"] = True
                self.assertEqual(review.refreshed_break(shown, {}), body)
            with mock.patch.object(review, "break_contacts", return_value=None):
                self.assertEqual(review.refreshed_break(shown, {}), body)

    def test_a_tier_people_gave_shows_where_the_review_recommended_none(self):
        """A given tier replaces a size line above Labels and updates; no given tier, no line."""
        approved, labels = [{"login": "a", "state": "APPROVED"}], "- **Labels:** missing version\n"
        opened = f"{datetime.now(timezone.utc) - timedelta(days=1):%Y-%m-%dT%H:%M:%SZ}"
        tier = "- **Tier:** {}.\n  - {}\n"
        waits = "### Ready to merge once the design is agreed and it's approved"
        body = self.summary("### Ready to merge", labels)
        for repo, pr, reviews, heading, line in (
                (review.KODI, {"labels": [{"name": "Tier: B"}], "body": "Proposed tier: C"},
                 approved, "### Ready to merge",
                 tier.format("B set", "Approved, needs no wait.")),
                (review.KODI, {"labels": [], "body": "Proposed tier: D"}, [], waits, tier.format(
                    "D proposed", "Needs an agreed design and 2 approvals, one from an area "
                                  f"reviewer. Stays open until {self.day(13)}.")),
                (review.KODI, {"labels": [], "body": None}, approved, "### Ready to merge", ""),
                ("xbmc/repo-plugins", {"labels": [], "body": "Proposed tier: D"}, [],
                 "### Ready to merge", "")):
            given = {"opened": opened, "owner": False, "proposed": review.tiers.proposed_tier(
                pr["body"]), "label": "B" if pr["labels"] else None}
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "tier_status", return_value=given):
                body = review.refreshed_tier(body, pr, reviews)
            self.assertEqual(review.with_layout(body), self.current(heading, line + labels), line)

    def day(self, days):
        """Return the day that many days from now the way a Tier line writes it."""
        ends = datetime.now(timezone.utc) + timedelta(days=days)
        return f"{ends:%B} {ends.day}"

    def test_older_fixed_lines_take_the_current_wording(self):
        """The mark's step also rewords the outside line and the footer."""
        new = self.summary("### Ready to merge", f"{review.OUTSIDE_LEAD}\n").replace(
            "</sub>", f"<br>{review.REPLY_LINE}<br>{review.FEEDBACK_LINE}</sub>")
        for before, after in review.OLD_LINES.items():
            self.assertIn(after, new)
            old = new.replace(after, before)
            self.assertEqual(review.with_layout(old), review.with_layout(new), before)

    def test_the_layout_mark_follows_the_footer_once(self):
        """The mark replaces an older one, ahead of the others; a line comes above the footer."""
        marks = "\n\n<!-- kodi-review carried=3 own=2 -->\n\n<!-- kodi-review masters=7 -->"
        mark = f"\n\n<!-- kodi-review layout={review.LAYOUT} -->"
        for footer in FOOTERS:
            old = f"### Ready to merge\nNo problems found.\n{footer}"
            new = old.replace("<sub>", "##\n\n<sub>").replace("> ##\n\n", "##\n\n> ") + mark + marks
            self.assertEqual(review.with_layout(old + marks), new)
            self.assertEqual(review.with_layout(new), new)
            self.assertEqual(review.with_layout(f"{old}\n\n<!-- kodi-review layout=0 -->{marks}"),
                             new)
        self.assertEqual(review.with_layout(review.WITHHELD), review.WITHHELD)

    def test_met_rules_drop_the_line_wait_and_applied_suggestions(self):
        """Labels that meet the rules clear their wait and the suggestions now applied."""
        body = self.summary("### Ready to merge once the builds pass and the labels are right",
                            "- **Labels:** no version label; suggest `Wiki: Needed`\n")
        self.assertEqual(review.refreshed_summary(body, [], ["v22 Piers", "Wiki: Needed"]),
                         self.summary("### Ready to merge once the builds pass", ""))
        kept = review.refreshed_summary(body, [], ["v22 Piers"])
        self.assertIn("- **Labels:** suggest `Wiki: Needed`\n", kept)

    def test_a_set_label_settles_other_suggestions_of_its_kind(self):
        """A label the team sets drops the suggested ones of its kind and leaves the others."""
        names = ["Type: Fix", "Type: Backport", "Component: Players", "Type: Breaking change"]

        def line(left):
            return f"- **Labels:** suggest {', '.join(f'`{name}`' for name in left)}\n"
        body = self.summary("### Ready to merge", line(names))
        for label, gone in (("Component: Video", 2), ("Type: Improvement", 0),
                            ("Type: Partial backport", 1), ("Type: Breaking change", 3)):
            settled = review.refreshed_summary(body, [], ["v22 Piers", label])
            self.assertIn(line(names[:gone] + names[gone + 1:]), settled)

    def test_masters_refresh_their_line_waits_and_original(self):
        """A backport's master line, waits, original state and hidden list follow the master PRs."""
        link = "[PR 30879](https://redirect.github.com/xbmc/xbmc/pull/30879)"
        kodi22 = f"- **Kodi 22 (Piers):** Yes, for 22.0. Original {link} {{}}, same changes.\n"
        body = self.summary(f"### Ready to merge once {link} is merged", "").replace(
            "- **Next:**", kodi22.format("not merged yet") + "- **Next:**")
        found = [{"severity": "Minor", "link": "x"}]
        backport = {"original": 30879, "state": "merged", "masters": [
            {"number": 30879, "state": "merged", "open": []},
            {"number": 31207, "state": "open", "open": found}]}
        refreshed = review.refreshed_masters(body, backport)
        self.assertIn("### Ready to merge once the finding on [PR 31207](https://redirect.github.com"
                      "/xbmc/xbmc/pull/31207) is closed\n", refreshed)
        self.assertIn(kodi22.format("merged") + "- **Open on master:** 1 Minor finding on "
                      "[PR 31207](x)\n- **Next:**", refreshed)
        self.assertTrue(refreshed.endswith("</sub>\n\n<!-- kodi-review masters=30879,31207 -->"))
        backport["masters"][1]["state"] = "merged"
        landed = review.refreshed_masters(refreshed, backport)
        self.assertIn("### Ready to merge\n", landed)
        self.assertIn("1 Minor finding on [PR 31207](x), which merged with it open\n", landed)
        backport["masters"][1]["open"] = []
        settled = review.refreshed_masters(refreshed, backport)
        self.assertIn("### Ready to merge\n", settled)
        self.assertNotIn("Open on master", settled)
        self.assertEqual(settled.count("<!-- kodi-review masters="), 1)

    def test_backport_status_lists_unfixed_master_findings_in_its_files(self):
        """A Piers backport carries its original with the bot's unfixed findings in shared files."""
        pr = {"number": 31171, "title": "[Piers] Fix", "body": "", "base": {"ref": "Piers"}}
        original = {"number": 31066, "state": "closed", "merged": True}
        found = {"path": "a.cpp", "comment": 9, "finding": "**Minor: Leak**", "status": "open"}
        fixed = dict(found, status="fixed")
        withdrawn = {"path": "a.cpp", "comment": 10, "finding": "**Serious: Crash**",
                     "status": "withdrawn", "settled": "Withdrawn: it can't happen."}
        elsewhere = dict(found, path="c.cpp")
        with mock.patch.object(review, "paged", side_effect=lambda path: iter(
                [] if path.endswith("comments") else [{"filename": "a.cpp", "patch": "+a"}])), \
                mock.patch.object(review, "find_original", return_value=original), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "earlier_findings",
                                  return_value=[found, fixed, withdrawn, elsewhere]), \
                mock.patch.dict(os.environ, {"COMMENTS_FILE": ""}):
            status = review.backport_status(pr)
        link = "https://redirect.github.com/xbmc/xbmc/pull/31066#discussion_r9"
        self.assertEqual(status, {"original": 31066, "state": "merged", "differs": [], "masters": [
            {"number": 31066, "state": "merged", "open": [{"severity": "Minor", "link": link}],
             "findings": [{"status": "open", "finding": "**Minor: Leak**"},
                          {"status": "withdrawn", "settled": "Withdrawn: it can't happen.",
                           "finding": "**Serious: Crash**"}]}]})

    def test_the_original_is_read_from_the_backports_text(self):
        """The first master PR a backport's text names is its original; a passing mention isn't."""
        fix = "Backport of the `[GUI] Ask` commit (01050a7) of #31208 for Piers.\nSince #27627"
        for title, body, number in (
                ("[Backport] Fix", fix, 31208),
                ("[Backport] Fix", "https://github.com/xbmc/xbmc/pull/31218\r\n", 31218),
                ("[Backport] Fix", "Backport of https://github.com/xbmc/xbmc/pull/31218", 31218),
                ("[Backport] Fix", "Backport of the crash fix. Regression from #30816", None),
                ("[Backport] Fix", "Replaces #31399, master has it since #30816", None)):
            pr = {"title": title, "body": body}
            with mock.patch.object(review, "search", return_value=[]), \
                    mock.patch.object(review, "request", side_effect=lambda _method, path: {
                        "number": int(path.rsplit("/", 1)[1]), "base": {"ref": "master"}}):
                original = review.find_original(pr)
            self.assertEqual(original and original["number"], number, body)

    def test_a_later_found_original_replaces_not_found(self):
        """A refresh that finds the original a review missed names it in the Kodi 22 line."""
        line = "- **Kodi 22 (Piers):** Yes, for 22.0. Small fix.{}\n- **Next:**"
        body = self.summary("### Ready to merge", "").replace(
            "- **Next:**", line.format(review.NO_ORIGINAL))
        original = {"number": 31218, "state": "open", "merged": False, "draft": False}
        files = [{"filename": "a", "patch": "+a"}]
        with mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "paged", return_value=files), \
                mock.patch.object(review, "find_original", return_value=original), \
                mock.patch.object(review, "carried_masters", return_value=[]):
            refreshed = review.refreshed_backport(body, {"number": 31420})
        link = "[PR 31218](https://redirect.github.com/xbmc/xbmc/pull/31218)"
        self.assertIn(line.format(f" Original {link} not merged yet, same changes."), refreshed)
        self.assertIn(f"### Ready to merge once {link} is merged\n", refreshed)

    def test_find_backports(self):
        """A Piers PR that says it backports the PR or has its title counts; a mention doesn't."""
        nodes = [{"number": 31736, "title": "[Backport] Read \"Disc\"", "body": None,
                  "state": "OPEN", "isDraft": True, "merged": False},
                 {"number": 31740, "title": "Other", "body": "Backport of #31735 for Piers.",
                  "state": "MERGED", "isDraft": False, "merged": True},
                 {"number": 31732, "title": "Lock", "body": "Backport of #31659. See #31735.",
                  "state": "OPEN", "isDraft": False, "merged": False},
                 {"number": 31737, "title": "Wait", "state": "OPEN", "isDraft": False,
                  "body": "Backport of #31660. Built with the backport of #31735.",
                  "merged": False}]
        with mock.patch.object(review, "graphql",
                               return_value={"search": {"nodes": nodes}}) as graphql:
            found = review.find_backports({"number": 31735, "title": "Read \"Disc\""})
        self.assertEqual(found, [{"number": 31736, "state": "draft"},
                                 {"number": 31740, "state": "merged"}])
        self.assertEqual([c.kwargs["q"] for c in graphql.call_args_list],
                         ["repo:xbmc/xbmc is:pr base:Piers 31735",
                          'repo:xbmc/xbmc is:pr base:Piers in:title "Read Disc"'])

    def test_a_refresh_names_backports_opened_since(self):
        """A master PR's Kodi 22 line gets its backports and states; finding none keeps it."""
        line = "- **Kodi 22 (Piers):** Later, for 22.x. It changes the pool. Backport: {}.\n"
        link = "[PR 31736](https://redirect.github.com/xbmc/xbmc/pull/31736)"
        found = [{"number": 31736, "state": "merged"}]
        for said, backports, expected in (("none yet", found, f"{link} merged"),
                                          (f"{link} open", found, f"{link} merged"),
                                          (f"{link} open", [], f"{link} open")):
            with mock.patch.object(review, "find_backports", return_value=backports):
                self.assertEqual(review.refreshed_copies(line.format(said), {}),
                                 line.format(expected))
        with mock.patch.object(review, "find_backports") as find:
            unasked = "- **Kodi 22 (Piers):** No. It is a feature.\n"
            self.assertEqual(review.refreshed_copies(unasked, {}), unasked)
        find.assert_not_called()

    def test_an_unfound_original_keeps_its_merged_wait(self):
        """A refresh that cannot find the original leaves the wait on its merge as it was."""
        link = "[PR 30879](https://redirect.github.com/xbmc/xbmc/pull/30879)"
        body = self.summary(f"### Ready to merge once {link} is merged", "")
        self.assertEqual(review.refreshed_masters(body, {"original": None, "masters": []}), body)

    def test_a_refresh_names_a_linked_original_once(self):
        """A wait whose PR is linked counts as the same wait, a doubled one included."""
        link = "[PR 30879](https://redirect.github.com/xbmc/xbmc/pull/30879)"
        body = self.summary(f"### Ready to merge once {link} is merged", "")
        backport = {"original": 30879, "state": "open", "masters": []}
        self.assertEqual(review.refreshed_masters(body, backport), body)
        doubled = body.replace(" is merged", " is merged on master and PR 30879 is merged")
        self.assertEqual(review.refreshed_masters(doubled, backport), body)
        self.assertIn("### Ready to merge\n",
                      review.refreshed_masters(doubled, backport | {"state": "merged"}))

    def test_older_waits_take_the_current_wording(self):
        """A refresh rewords a heading's older waits; two with the same new wording become one."""
        body = self.summary(
            "### Ready to merge once the test builds pass, the pull request rules are met, the "
            "labels are in order, the review its tier needs is done and PR 7 is merged on master",
            "")
        self.assertIn("### Ready to merge once the labels are right, it's approved and PR 7 is "
                      "merged\n", review.refreshed_builds(body, {"count": 1}))
        old = self.summary("### Ready to merge once the finding open on master is settled", "")
        for found, waits in (([], ""), ([{"severity": "Minor", "link": "x"}],
                                        " once the finding on PR 9 is closed")):
            master = {"number": 9, "state": "open", "open": found}
            self.assertIn(f"### Ready to merge{waits}\n", review.refreshed_masters(
                old, {"original": None, "masters": [master]}))

    def test_named_masters_are_carried(self):
        """Master PRs people, not bots, name count when half their lines in shared files match."""
        def changed(path, *lines):
            """Return a changed file that adds some lines and a brace."""
            return {"filename": path, "patch": "@@ -1 +1 @@\n" + "\n".join(
                f"+{line}" for line in (*lines, "}"))}
        ours = [changed("a.cpp", "int one;", "int  two;", "int three;")]
        pr = {"number": 31171, "title": "[Piers] Fix pool", "body": "Backport of #31066"}
        comments = {"issues": [{"user": {"type": "User"}, "body": "Also #31207 and #31300."},
                               {"user": {"type": "Bot"}, "body": "See #31301."}],
                    "pulls": [{"user": {"type": "User"},
                               "body": "Docs in #31066, #31302, next to #31303"}]}
        files = {"31207": [changed("a.cpp", "int one;", "int two;", "int four;", "int five;"),
                           changed("c.cpp", "int six;", "int seven;")],
                 "31300": [changed("b.cpp", "int one;")],
                 "31303": [changed("a.cpp", "int one;", "int four;", "int five;")]}
        bases = {"31207": "master", "31300": "master", "31302": "Piers", "31303": "master"}

        def paged(path):
            parts = path.split("/")
            return comments[parts[-3]] if parts[-1] == "comments" else files[parts[-2]]

        def request(_method, path):
            number = path.split("/")[-1]
            return {"number": int(number), "base": {"ref": bases[number]}}
        with mock.patch.object(review, "paged", side_effect=paged), \
                mock.patch.object(review, "request", side_effect=request), \
                mock.patch.dict(os.environ, {"COMMENTS_FILE": ""}):
            found = review.named_masters(pr, ours, {"number": 31066})
        self.assertEqual([m["number"] for m in found], [31207])

    def test_a_lost_label_adds_the_line_and_the_wait_before_a_backport(self):
        """A rule broken after the review gets its line and waits before the master original."""
        link = "[PR 30879](https://redirect.github.com/xbmc/xbmc/pull/30879)"
        body = self.summary(f"### Ready to merge once {link} is merged", "")
        self.assertEqual(review.refreshed_summary(body, ["no version label"], []),
                         self.summary("### Ready to merge once the labels are right and "
                                      f"{link} is merged",
                                      "- **Labels:** missing version\n"))
        area = review.refreshed_summary(self.summary("### Ready to merge", ""), [review.NO_AREA],
                                        [])
        self.assertTrue(area.startswith("<!-- kodi-review sha= -->\n### Ready to merge\n"))
        self.assertIn("- **Labels:** missing component\n- **Size:**", area)

    def test_only_a_changed_finished_summary_is_edited(self):
        """The newest finished summary is patched, and only when the refresh changes it."""
        body = self.current("### Needs more work · 1 problem (Minor)",
                            "- **Labels:** missing milestone\n")
        unfinished = "<!-- kodi-review sha= -->\nReviewing."
        comments = [{"id": 1, "body": body, "user": {"type": "Bot"}},
                    {"id": 2, "body": unfinished, "user": {"type": "Bot"}}]
        for milestone, edits in ((None, 0), ({"title": "Piers 22.0"}, 1)):
            pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
                  "milestone": milestone, "head": {"sha": "a" * 40}, "base": {"ref": "master"}}
            with mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.object(review, "paged", side_effect=[comments, []]), \
                    mock.patch.object(review, "settled_since", return_value=[]), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
            patches = [c.args for c in request.call_args_list if c.args[0] == "PATCH"]
            self.assertEqual(len(patches), edits)
        self.assertEqual(patches[0][1], f"/repos/{review.REPO}/issues/comments/1")
        self.assertNotIn("Labels", patches[0][2]["body"])

    def reviewed(self, heading, earlier="- **Earlier findings:** 1 fixed, 2 still open\n"):
        """Return a core summary with a Next line, a fold with bold bullets and failing builds."""
        return (f"<!-- kodi-review sha={'a' * 40} -->\n{heading}\nIt leaks.\n\n"
                "**Next:** The author frees it.\n\n<details><summary>Also seen</summary>\n\n"
                "- **Old.** It was there.\n\n</details>\n\n---\n\n**Where it stands**\n"
                f"{earlier}- **Test builds:** failing (Jenkins)\n{FOOTERS[-1]}")

    def settled(self, number, severity, older=True, status="withdrawn"):
        """Return a finding an answer settled after the summary was posted."""
        return {"comment": number, "finding": f"**{severity}: F{number}**\n\nDetail.",
                "older": older, "status": status}

    def test_a_finding_settled_since_comes_off_the_summary(self):
        """The count, verdict and lines follow, each finding once; with none left the text folds."""
        body = self.reviewed("### Needs more work · 3 problems (1 Moderate, 2 Minor)")
        first, second = self.settled(1, "Moderate"), self.settled(2, "Minor", status="accepted")
        third = self.settled(3, "Minor", older=False)
        with mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                mock.patch.object(review, "code_unchanged", return_value=True):
            once = review.refreshed_settled(body, [first])
            self.assertEqual(review.refreshed_settled(once, [first]), once)
            self.assertEqual(review.refreshed_settled(body, []), body)
            twice = review.refreshed_settled(once, [first, second])
            boxed = review.with_waiting(twice, review.wait_text(LONGER))
            ready = review.refreshed_settled(boxed, [first, second, third])
        link = f"https://redirect.github.com/{review.REPO}/pull/7#discussion_r"
        self.assertIn("### Merge after small fixes · 2 problems (2 Minor)\nIt leaks.", once)
        self.assertIn(f"It leaks.\n\n<details><summary>1 finding {review.CLOSED_SINCE}</summary>"
                      f"\n\n- [Moderate: F1]({link}1), withdrawn\n\n</details>\n\n**Next:**", once)
        self.assertIn("**Where it stands**\n- **Earlier findings:** 1 fixed, 1 still open\n", once)
        self.assertIn("### Merge after small fixes · 1 problem (Minor)\n", twice)
        self.assertIn(f"\n- [Minor: F2]({link}2), accepted\n\n</details>\n\n**Next:**", twice)
        self.assertIn("**Where it stands**\n- **Earlier findings:** 1 fixed\n", twice)
        self.assertEqual(twice.count(review.CLOSED_SINCE), 1)
        self.assertTrue(twice.endswith(f"- **Test builds:** failing (Jenkins)\n{FOOTERS[-1]}"))
        self.assertTrue(ready.endswith("- **Test builds:** failing (Jenkins)\n"
                                       + FOOTERS[-1].removeprefix(review.REPLY_HEADING)), ready)
        self.assertTrue(ready.split("\n", 1)[1].startswith(
            f"### Ready to merge once the builds pass{review.WAITING_LEAD}{review.PUSH_LEAD}"),
            ready)
        self.assertIn(f"\n{review.SINCE_SUMMARY}\n\n<details><summary>3 findings "
                      f"{review.CLOSED_SINCE}</summary>\n\n- [Moderate: F1]", ready)
        self.assertIn(f", withdrawn\n\n</details>\n\n<details><summary>{review.SETTLED_FOLD}"
                      "</summary>\n\nIt leaks.\n\nNext: The author frees it.\n\n</details>\n\n"
                      f"**Next:** {review.SETTLED_NEXT}\n\n<details>", ready)

    def test_the_reply_line_goes_with_the_last_finding(self):
        """A verdict no finding decides stays; the footer says where to reply while one is open."""
        body = self.reviewed("### Needs a team decision · 2 problems (2 Minor)")
        with mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            for count in (1, 2):
                done = review.refreshed_settled(
                    body, [self.settled(n, "Minor") for n in range(count)])
                self.assertIn("### Needs a team decision", done)
                self.assertIs(review.REPLY_HEADING in done, count == 1)

    def test_the_last_finding_settled_waits_for_code_no_review_read(self):
        """With nothing open a summary turns ready only if no newer code waits, however settled."""
        body = self.reviewed("### Needs more work · 1 problem (Moderate)")
        for status in ("fixed", "withdrawn"):
            for unchanged, verdict, ahead in (
                    (False, review.UNREAD_VERDICT, review.UNREAD_NEXT),
                    (True, "Ready to merge once the builds pass", review.SETTLED_NEXT)):
                with self.subTest(status=status, unchanged=unchanged), \
                        mock.patch.object(review, "code_unchanged", return_value=unchanged), \
                        mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                    done = review.refreshed_settled(body, [self.settled(1, "Moderate",
                                                                        status=status)])
                    self.assertIn(f"\n### {verdict}\n{review.SINCE_SUMMARY}\n", done)
                    self.assertIn(f"**Next:** {ahead}\n", done)

    def test_an_addon_verdict_changes_only_with_no_finding_left(self):
        """Closed findings come off an add-on's count; its verdict changes with the last one."""
        two = self.reviewed("### Needs more work · 2 problems (1 Serious, 1 Moderate)", earlier=(
            "- **Add-on check:** [1 new error](https://x)\n")).replace("failing", "passing")
        first, second = self.settled(1, "Moderate"), self.settled(2, "Serious", status="fixed")
        for since, unchanged, heading in (
                ([first], False, "Needs more work · 1 problem (Serious)\nIt leaks."),
                ([first, second], True, f"{review.ADDON_SETTLED}; merge once {review.ADDON_WAIT}\n"
                                        f"<details><summary>2 findings {review.CLOSED_SINCE}"
                                        "</summary>"),
                ([first, second], False, f"{review.UNREAD_VERDICT}\n{review.SINCE_SUMMARY}")):
            with self.subTest(heading=heading), mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                    mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                    mock.patch.object(review, "code_unchanged", return_value=unchanged):
                done = review.refreshed_settled(two, since)
                self.assertIn(f"\n### {heading}\n", done)
                self.assertIn(f"{len(since)} finding", done)
                self.assertIn(review.CLOSED_SINCE, done)
                self.assertEqual(f"{review.SETTLED_FOLD}</summary>\n\nIt leaks." in done,
                                 len(since) == 2)

    def test_a_summary_with_only_told_findings_is_still_refit(self):
        """A fix verdict whose findings are all listed as closed is replaced once, not again."""
        since = [self.settled(1, "Moderate")]
        with mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                mock.patch.object(review, "code_unchanged", return_value=True), \
                mock.patch.object(review, "settled_since", return_value=since) as looked:
            listed = review.with_closed(self.reviewed("### Needs more work"),
                                        review.closed_lines(since), review.CLOSED_SINCE)
            done = review.with_settled(listed, [{"body": listed}])
            self.assertIn("\n### Ready to merge once the builds pass\n", done)
            self.assertEqual(done.count("F1]"), 1)
            self.assertEqual(review.with_settled(done, [{"body": done}]), done)
        looked.assert_called_once()

    def test_settled_since_reads_the_edit_time(self):
        """Only findings settled after the summary was posted count, an older review's marked."""
        def thread(number, note, edited, created="2026-01-03T01:00:00Z"):
            return {"id": f"T{number}", "isResolved": bool(note), "path": "a.cpp", "line": 3,
                    "resolvedBy": None, "comments": {"nodes": [
                        {"databaseId": number, "createdAt": created, "lastEditedAt": edited,
                         "body": f"{note}**Minor: F{number}**\n\nDetail.",
                         "author": {"login": "kodi-review", "__typename": "Bot"}}]}}
        withdrawn = review.WITHDRAWN_NOTE.format("Wanted.")
        threads = [thread(1, withdrawn, "2026-01-05T00:00:00Z"),
                   thread(2, withdrawn, "2026-01-05T00:00:00Z", "2026-01-01T00:00:00Z"),
                   thread(3, withdrawn, "2026-01-03T00:30:00Z"), thread(4, "", None),
                   thread(5, review.FIXED_NOTE.format("abc"), "2026-01-05T00:00:00Z"),
                   thread(6, review.FIXED_NOTE.format("abc"), "2026-01-03T23:59:00Z")]
        summaries = [{"created_at": f"2026-01-0{day}T00:00:00Z"} for day in (2, 4)]
        with mock.patch.object(review, "pr_threads", return_value=threads), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            found = review.settled_since(summaries)
        self.assertEqual([(f["comment"], f["older"]) for f in found],
                         [(1, False), (2, True), (5, False)])

    def test_a_description_edited_during_the_run_gets_a_line(self):
        """A description edited after the run read it adds a line; CodeRabbit's notes don't."""
        body = self.current("### Ready to merge", "")
        comments = [{"id": 1, "body": body, "user": {"type": "Bot"}}]
        notes = f"<!-- This is an {review.RABBIT}\nSummary\n<!-- end of {review.RABBIT}"
        pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
              "milestone": {"title": "Piers 22.0"}, "head": {"sha": "a" * 40},
              "base": {"ref": "master"}}
        for current, edits in (("Fixes it\n" + notes.replace("\\", ""), 0), ("Fixes it all", 1)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", return_value=dict(pr, body=current)) \
                    as request, \
                    mock.patch.object(review, "paged", side_effect=[comments, []]), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                (Path(tmp) / "pr.json").write_text(json.dumps({"body": "Fixes it"}))
                review.cmd_refresh()
            patches = [c.args[2]["body"] for c in request.call_args_list if c.args[0] == "PATCH"]
            self.assertEqual(len(patches), edits)
        self.assertIn(f"- **Next:** Merge it.\n- {review.DESCRIPTION_TEXT}\n\n##\n\n<sub>",
                      patches[0])

    def test_finished_builds_clear_their_wait_or_name_the_failure(self):
        """Builds that pass drop the wait; failing ones add it and link the job."""
        body = self.summary("### Ready to merge once the builds pass and the labels are right",
                            "- **Labels:** no milestone\n")
        passed = review.refreshed_builds(body, {"count": 1, "failing": [], "pending": []})
        self.assertIn("- **Test builds:** passing\n", passed)
        self.assertIn("### Ready to merge once the labels are right\n", passed)
        ready = self.summary("### Ready to merge", "")
        failed = review.refreshed_builds(ready, {"count": 1, "failing": ["Jenkins"], "pending": [],
                                                 "links": {"Jenkins": "https://j/1"}})
        self.assertIn("- **Test builds:** failing ([Jenkins](https://j/1))\n", failed)
        self.assertIn("### Ready to merge once the builds pass\n", failed)

    def test_unstarted_builds_wait(self):
        """Builds Jenkins never started get a not started line and the builds wait."""
        unstarted = review.refreshed_builds(self.summary("### Ready to merge", ""), {
            "count": 0, "failing": [], "pending": [], "unstarted": ["Jenkins"]})
        self.assertIn("- **Test builds:** not started (Jenkins)\n", unstarted)
        self.assertIn("### Ready to merge once the builds pass\n", unstarted)

    def test_failing_builds_list_their_causes(self):
        """Each Jenkins cause gets a line under Test builds, replaced whole on the next refresh."""
        causes = [{"platforms": [["OSX-64", "https://j/2"], ["OSX-ARM64", "https://j/3"]],
                   "text": "over the warning limit", "code": True},
                  {"platforms": [["WIN-64", "https://j/4"]], "text": "", "code": False}]
        failing = {"count": 1, "failing": ["Jenkins"], "pending": [],
                   "links": {"Jenkins": "https://j/1"}, "causes": causes}
        failed = review.refreshed_builds(self.summary("### Ready to merge", ""), failing)
        self.assertIn("- **Test builds:** failing ([Jenkins](https://j/1))\n"
                      "  - [OSX-64](https://j/2), [OSX-ARM64](https://j/3): over the warning "
                      "limit\n  - [WIN-64](https://j/4)\n- **", failed)
        passed = review.refreshed_builds(failed, {"count": 1, "failing": [], "pending": []})
        self.assertIn("- **Test builds:** passing\n- **", passed)
        self.assertNotIn("WIN-64", passed)

    def kept(self, body, pr, builds, reviewed="a" * 40, checks=()):
        """Return the body a kept-code refresh patches onto the summary, or None if none."""
        def answer(method, _path, data=None):
            return data if method == "PATCH" else pr
        with mock.patch.object(review, "finished_summary",
                               return_value={"id": 1, "body": body}), \
                mock.patch.object(review, "format_comments", return_value=list(checks)), \
                mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.object(review, "rule_problems", return_value=[]), \
                mock.patch.object(review, "build_status", return_value=builds), \
                mock.patch.object(review.time, "sleep"), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            review.refresh_kept_code(reviewed)
        patches = [c.args[2]["body"] for c in request.call_args_list if c.args[0] == "PATCH"]
        return patches[0] if patches else None

    def test_kept_code_moves_the_summary_to_the_head(self):
        """A push keeping the code moves the summary to the head with its builds and conflicts."""
        body = self.summary("### Ready to merge once it's rebased", "").replace(
            "sha= ", f"sha={'a' * 40} ").replace(
            "- **Test builds:** pending (Jenkins)\n",
            "- **Test builds:** passing\n- **Conflicts:** yes, needs a rebase onto master\n")
        head = {"sha": "b" * 40}
        pr = {"title": "Fix", "labels": [], "head": head, "base": {"ref": "master"},
              "mergeable": None}
        settled = dict(pr, mergeable=True, mergeable_state="clean")
        unsure = self.kept(body, pr, {"count": 0, "failing": [], "pending": []})
        assert unsure is not None
        self.assertIn("### Ready to merge once the builds pass and it's "
                      "rebased\n", unsure)
        self.assertIn("- **Test builds:** pending (Jenkins)\n- **Conflicts:** yes", unsure)
        with mock.patch.object(review, "MERGEABLE_TRIES", 2):
            moved = self.kept(body, settled, {"count": 0, "failing": [], "pending": []})
        assert moved is not None
        self.assertTrue(moved.startswith(f"<!-- kodi-review sha={'b' * 40} -->\n"
                                         "### Ready to merge once the builds pass\n"))
        self.assertIn("- **Test builds:** pending (Jenkins)\n- **Size:**", moved)
        unstarted = body.replace("passing", "not started (Jenkins)")
        with mock.patch.object(review, "MERGEABLE_TRIES", 2):
            kept = self.kept(unstarted, settled, {"count": 0, "failing": [], "pending": [],
                                                  "unstarted": ["Jenkins"]})
        assert kept is not None
        self.assertIn("- **Test builds:** not started (Jenkins)\n- **Size:**", kept)
        dirty = dict(settled, mergeable=False, mergeable_state="dirty")
        clean = body.replace("- **Conflicts:** yes, needs a rebase onto master\n", "").replace(
            " once it's rebased", "")
        again = self.kept(clean, dirty, {"count": 1, "failing": [], "pending": []})
        assert again is not None
        self.assertIn("### Ready to merge once it's rebased\n", again)
        self.assertIn("- **Test builds:** passing\n- **Conflicts:** yes, needs a rebase onto "
                      "master\n- **Size:**", again)
        self.assertIsNone(self.kept(body, settled, {"count": 1}, reviewed="c" * 40))
        with mock.patch.dict(os.environ, {"HEAD_SHA": "d" * 40}):
            self.assertIsNone(self.kept(body, settled, {"count": 1}))

    def test_push_with_nothing_new_counts_the_own_commits_again(self):
        """The kept command moves the summary with the mark of the commits pr.json lists now."""
        facts = {"commits": ["c", "c"], "carried": {"pr": 7, "commits": 1}}
        with mock.patch.object(review, "load_facts", return_value=facts), \
                mock.patch.object(review, "reviewed_sha", return_value="a" * 40), \
                mock.patch.object(review, "refresh_kept_code") as moved:
            review.cmd_kept()
        moved.assert_called_once_with("a" * 40, "<!-- kodi-review carried=7 own=2 -->")

    def test_kept_code_shows_the_commits_check_of_the_head(self):
        """A summary moved to new commits takes the head's check, or drops the old commits line."""
        body = self.summary("### Ready to merge once the commits check passes and the test builds "
                            "pass", "").replace("sha= ", f"sha={'a' * 40} ").replace(
            "- **Size:**", "- **Commits check:** 2 warnings\n  <details><summary>Commits check "
            "findings</summary>\n\n  - x\n\n  </details>\n- **Size:**")
        pr = {"title": "Fix", "labels": [], "head": {"sha": "b" * 40}, "base": {"ref": "master"},
              "mergeable": True, "mergeable_state": "clean"}
        builds = {"count": 1, "failing": [], "pending": ["Jenkins"]}

        def check(facts, sha="b" * 40):
            return {"id": 6, "user": {"type": "Bot"},
                    "body": review.format_marker(sha, facts) + "\nx"}

        dropped = "### Ready to merge once the builds pass\n"
        for checks in ([check({"rows": []})], [], [check({"rows": []}, "a" * 40)]):
            moved = self.kept(body, pr, builds, checks=checks)
            assert moved is not None
            self.assertIn(dropped, moved)
            self.assertNotIn("Commits check", moved)
        rows = [review.bot_row("Commits", "pr.merge-commit", "error", "m"),
                review.bot_row("Commits", "pr.commit-subject", "warning", "s")]
        failing = self.kept(body, pr, builds, checks=[check({"rows": rows})])
        assert failing is not None
        self.assertIn("- **Commits check:** [1 error and 1 warning](https://github.com/"
                      f"{review.REPO}/pull/7#issuecomment-6)\n- **Size:**", failing)
        self.assertIn("- **Next:** The merge commit has to be dropped with a rebase. Merge it.",
                      failing)
        unknown = {"user": {"type": "Bot"},
                   "body": f"<!-- kodi-review format sha={'b' * 40} findings=0123456789ab -->"}
        for kept in (self.kept(body, dict(pr, draft=True), builds),
                     self.kept(body, pr, builds, checks=[unknown]),
                     self.kept(body, dict(pr, head={"sha": "a" * 40}), builds)):
            self.assertIn("- **Commits check:** 2 warnings\n", kept or body)

    def test_conflicts_wait_while_github_works_them_out(self):
        """Mergeability is asked again while GitHub has none, and stays unknown after the tries."""
        unknown = {"mergeable": None}
        for answers, conflicts in (([unknown, {"mergeable": False, "mergeable_state": "dirty"}],
                                    True), ([unknown] * 9, None)):
            with mock.patch.object(review, "request", side_effect=answers) as request, \
                    mock.patch.object(review.time, "sleep") as sleep, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                self.assertEqual(review.known_conflicts(unknown), conflicts)
            self.assertEqual(sleep.call_count, request.call_count)
        self.assertEqual(request.call_count, review.MERGEABLE_TRIES - 1)

    def test_builds_refresh_only_at_the_reviewed_commit(self):
        """A summary of an older commit keeps its builds wait, since the builds are the head's."""
        body = self.current("### Ready to merge once the builds pass", "").replace(
            "sha= ", f"sha={'b' * 40} ")
        comments = [{"id": 1, "body": body, "user": {"type": "Bot"}}]
        builds = {"count": 1, "failing": [], "pending": []}
        for head, edits in (("a" * 40, 0), ("b" * 40, 1)):
            pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
                  "milestone": {"title": "Piers 22.0"}, "head": {"sha": head},
                  "base": {"ref": "master"}}
            with mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.object(review, "paged", side_effect=[comments, []]), \
                    mock.patch.object(review, "build_status", return_value=builds), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
            self.assertEqual(sum(c.args[0] == "PATCH" for c in request.call_args_list), edits)

    def test_a_draft_rewords_the_waiting_box(self):
        """A draft's box waits for ready, or for an ask where one is needed; no box gets added."""
        body = self.current("### Ready to merge", "").replace("sha= ", f"sha={'b' * 40} ")
        later = review.with_waiting(body, review.wait_text(LONGER))
        ready = review.pending_layout(review.with_waiting(body, review.wait_text("draft")))
        posted = review.pending_layout(later)
        self.assertIn("### Review pending\n", posted)
        ask, listed = (review.pending_layout(review.with_waiting(
            body, f"{review.PUSH_LEAD}{reason} {review.UNASKED_MARK}"))
                       for reason in ("Large.", review.UNASKED_LISTED))
        for boxed, draft, reason, edits in (
                (later, True, "", [ready]), (posted, True, "", [ready]), (posted, False, "", []),
                (body, True, "", []), (posted, True, "Large.", [ask]), (ask, True, "", [ready]),
                (posted, False, "Large.", [ask]), (listed, True, review.UNASKED_LISTED, []),
                (body, False, "Large.", [])):
            pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
                  "milestone": {"title": "Piers 22.0"}, "head": {"sha": "a" * 40},
                  "base": {"ref": "master"}, "draft": draft}
            comments = [{"id": 1, "body": boxed, "user": {"type": "Bot"}}]
            with mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.object(review, "paged", side_effect=[comments, []]), \
                    mock.patch.object(review, "needs_ask", return_value=reason) as needs, \
                    mock.patch.object(review, "build_status", return_value={
                        "count": 1, "pending": ["Jenkins"]}), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
            self.assertEqual([c.args[2]["body"] for c in request.call_args_list
                              if c.args[0] == "PATCH"], edits)
            self.assertEqual([c.kwargs["listed"] for c in needs.call_args_list],
                             [] if boxed == body else [boxed == listed])

    def test_addon_refresh_drops_the_builds_line(self):
        """An add-on summary's old Test builds line goes on refresh, not back to pending."""
        body = self.summary("### Ready to merge once the builds pass", "").replace(
            "sha= ", f"sha={'a' * 40} ")
        comments = [{"id": 1, "body": body, "user": {"type": "Bot"}}]
        pr = {"head": {"sha": "a" * 40}, "base": {"ref": "matrix"}, "labels": []}
        with mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                mock.patch.object(review, "request", return_value=pr) as request, \
                mock.patch.object(review, "paged", side_effect=[comments, []]), \
                mock.patch.object(review, "known_conflicts", return_value=None), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            review.cmd_refresh()
        edited = next(c.args[2]["body"] for c in request.call_args_list if c.args[0] == "PATCH")
        self.assertNotIn("Test builds", edited)

    def test_first_failure_with_a_code_cause_is_explained(self):
        """Builds turning failing with a code cause write the model's inputs, once."""
        head = "a" * 40
        pending = self.summary("### Ready to merge once the builds pass", "").replace(
            "sha= ", f"sha={head} ")
        cause = {"platforms": [["OSX-64", "https://j/2"]], "text": "build error at `xbmc/A.h:3`",
                 "code": True, "excerpt": "xbmc/A.h:3:1: error: no type\nxbmc\\C.h(9): error C2"}
        builds = {"count": 1, "failing": ["Jenkins"], "pending": [], "links": {}, "causes": [cause]}
        pr = {"title": "Fix", "labels": [{"name": "v22 Piers"}, {"name": "Component: Video"}],
              "milestone": {"title": "Piers 22.0"}, "head": {"sha": head},
              "base": {"ref": "master"}}
        files =[{"filename": "xbmc/B.cpp", "status": "modified", "patch": "@@ -1 +1 @@\n+b"},
                 {"filename": "xbmc/A.h", "status": "modified", "patch": "@@ -1 +1 @@\n+a"}]
        for body, written in ((pending, True), (review.refreshed_builds(pending, builds), False)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", return_value=pr), \
                    mock.patch.object(review, "paged", side_effect=[
                        [{"id": 1, "body": body, "user": {"type": "Bot"}}], []]), \
                    mock.patch.object(review, "build_status", return_value=builds), \
                    mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "head_file", return_value="int a;\nstruct A;\n"), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
                explain = Path(tmp) / "explain.md"
                self.assertEqual(explain.exists(), written)
                if written:
                    text = explain.read_text()
                    self.assertIn("## OSX-64: build error at `xbmc/A.h:3`\n\n```text\n"
                                  "xbmc/A.h:3:1: error: no type\nxbmc\\C.h(9): error C2\n```", text)
                    self.assertIn("## xbmc/C.h\n\n```\n    1 | int a;", text)
                    self.assertLess(text.index("## xbmc/A.h\n\n```diff"),
                                    text.index("## xbmc/B.cpp\n\n```diff"))
                    self.assertIn("## xbmc/A.h\n\n```\n    1 | int a;\n    2 | struct A;\n```",
                                  text)
                    self.assertEqual(json.loads((Path(tmp) / "explain.json").read_text()),
                                     {"head": head})

    def test_first_failure_with_no_cause_goes_to_the_model(self):
        """New failures keep unnamed logs once, for the model on a reviewed head; a name stays."""
        head = "a" * 40
        pending = self.summary("### Ready to merge once the builds pass", "").replace(
            "sha= ", f"sha={head} ")
        cause = {"platforms": [["OSX-64", "https://j/2"], ["TVOS", "https://j/3"]], "text": "",
                 "code": False, "excerpt": "", "logs": {"OSX-64": "signing failed"}}
        builds = {"count": 1, "failing": ["Jenkins"], "pending": [], "links": {}, "causes": [cause]}
        pr = {"title": "Fix", "labels": [], "milestone": None, "head": {"sha": head},
              "base": {"ref": "master"}}
        named = review.refreshed_builds(pending, dict(builds, causes=review.with_names(
            [cause], {"https://j/2": "not signed: `signing failed`"})))
        waiting = review.with_waiting(
            review.refreshed_builds(pending, {"head": head, "pending": ["Jenkins"]}),
            review.wait_text("draft")).replace(f"sha={head}", f"sha={'b' * 40}")
        for body, kept, written in ((pending, True, True), (waiting, True, False),
                                    (named, False, False)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request", return_value=pr) as request, \
                    mock.patch.object(review, "paged", side_effect=[
                        [{"id": 1, "body": body, "user": {"type": "Bot"}}], []]), \
                    mock.patch.object(review, "build_status", return_value=dict(builds)), \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.cmd_refresh()
                shown = Path(tmp) / "unnamed.md"
                self.assertEqual(shown.exists(), written)
                self.assertFalse((Path(tmp) / "explain.md").exists())
                if written:
                    self.assertIn("## OSX-64\n\n````````text\nsigning failed\n````````\n",
                                  shown.read_text())
                self.assertEqual((Path(tmp) / "unnamed.json").exists(), kept)
                if kept:
                    self.assertEqual(json.loads((Path(tmp) / "unnamed.json").read_text()), {
                        "head": head, "code": [], "logs": [
                            {"name": "OSX-64", "link": "https://j/2", "log": "signing failed"}]})
            edited = next(c.args[2]["body"] for c in request.call_args_list
                          if c.args[0] == "PATCH")
        self.assertIn("> - [OSX-64](https://j/2): not signed: `signing failed`\n"
                      "> - [TVOS](https://j/3)\n", edited)

    def named(self, *answers):
        """Run the check of a model's causes; return the names and the explain inputs' causes."""
        logs = [{"name": "OSX-64", "link": "u1", "log": "step 1\n  codesign:  no identity\nend"},
                {"name": "WIN-64", "link": "u2", "log": "fxc: bad shader\nend"}]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "write_explain_inputs") as explain, \
                mock.patch("builtins.print"):
            (Path(tmp) / "unnamed.json").write_text(json.dumps(
                {"head": "a" * 40, "logs": logs, "code": ["scan"]}))
            (Path(tmp) / "result.json").write_text(json.dumps({"platforms": [
                dict(zip(("name", "kind", "cause", "lines"), answer, strict=True))
                for answer in answers]}))
            review.cmd_named()
            found = json.loads((Path(tmp) / "named.json").read_text())
        self.assertEqual(found["head"], "a" * 40)
        return found["names"], explain.call_args and explain.call_args.args[1]["causes"]

    def test_a_named_cause_must_quote_the_log(self):
        """A cause posts with its log line; a misquote, a guess or an unfit one is dropped."""
        self.assertEqual(self.named(("OSX-64", "machine", "The app was not signed.",
                                     ["codesign: no identity"]),
                                    ("WIN-64", "unknown", "", [])),
                         ({"u1": "The app was not signed: `codesign: no identity`, a rerun may "
                                 "pass"}, None))
        for answer in (("OSX-64", "machine", "not signed", ["codesign: no key"]),
                       ("OSX-64", "machine", "not signed", ["codesign: no identity", "missing"]),
                       ("OSX-64", "machine", "not signed", []),
                       ("OSX-64", "machine", "not signed", [" "]),
                       ("OSX-64", "machine", "", ["end"]),
                       ("OSX-64", "unknown", "not signed", ["end"]),
                       ("OSX-64", "machine", "see https://x.org", ["end"]),
                       ("OSX-64", "machine", "key ghp_" + "a" * 36, ["end"]),
                       ("TVOS", "machine", "not signed", ["end"])):
            self.assertEqual(self.named(answer), ({}, None), answer)

    def test_a_named_cause_in_code_is_explained(self):
        """A cause in code joins the scan's own for the explain step, with its log lines."""
        names, causes = self.named(("WIN-64", "code", "a shader is broken", ["fxc: bad shader"]))
        text = "a shader is broken: `fxc: bad shader`"
        self.assertEqual(names, {"u2": text})
        self.assertEqual(causes, ["scan", {"platforms": [["WIN-64", "u2"]], "text": text,
                                           "code": True, "excerpt": "fxc: bad shader\nend"}])

    def test_no_model_result_names_nothing(self):
        """A run whose model gave no usable result leaves the logs unnamed."""
        for result in (None, "", "null", '{"withheld": true}', '{"queued": true}'):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)):
                (Path(tmp) / "unnamed.json").write_text(json.dumps(
                    {"head": "a", "logs": [], "code": []}))
                if result is not None:
                    (Path(tmp) / "result.json").write_text(result)
                review.cmd_named()
                self.assertEqual(json.loads((Path(tmp) / "named.json").read_text()),
                                 {"head": "a", "names": {}})

    def test_named_causes_join_the_summary_of_their_head(self):
        """Names go on their platforms' lines; no names or another head's summary edits nothing."""
        head = "a" * 40
        lines = ("- **Test builds:** failing ([Jenkins](https://j/1))\n"
                 "  - [linux](https://j/4): `A.B` failed\n"
                 "  - [OSX-64](https://j/2), [TVOS](https://j/3)\n")
        body = self.summary("### Needs more work", "").replace("sha= ", f"sha={head} ").replace(
            "- **Test builds:** pending (Jenkins)\n", lines)
        self.assertIn(lines, body)
        for sha, names, patched in ((head, {"https://j/2": "ask @me: `x`"}, True),
                                    ("b" * 40, {"https://j/2": "x"}, False), (head, {}, False)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "finished_summary",
                                      return_value={"id": 5, "body": body}), \
                    mock.patch.object(review, "request") as request, mock.patch("builtins.print"):
                (Path(tmp) / "named.json").write_text(json.dumps({"head": sha, "names": names}))
                review.cmd_name_causes()
            self.assertEqual([c.args for c in request.call_args_list], [(
                "PATCH", f"/repos/{review.REPO}/issues/comments/5", {"body": review.posted_layout(
                    body.replace("  - [OSX-64](https://j/2), [TVOS](https://j/3)\n",
                                 "  - [OSX-64](https://j/2): ask @\u200bme: `x`\n"
                                 "  - [TVOS](https://j/3)\n"))})] if patched else [])

    def explain(self, result, head="a" * 40):
        """Run the explain post on a model result; return the POST calls."""
        finding = {"severity": "Serious", "title": "Breaks the macOS build", "problem": "P.",
                   "fix": "F."}
        result = {"findings": [dict(finding, **spot) for spot in result]}
        files = [{"filename": "xbmc/A.h", "patch": "@@ -1,0 +2,1 @@\n+a"}]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "request",
                                  return_value={"head": {"sha": head}}) as request, \
                mock.patch.object(review, "changed_files", return_value=files), \
                mock.patch.object(review, "finished_summary", return_value=None), \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}):
            (Path(tmp) / "explain.json").write_text(json.dumps({"head": "a" * 40}))
            (Path(tmp) / "result.json").write_text(json.dumps(result))
            review.cmd_explain()
        return [c.args for c in request.call_args_list if c.args[0] == "POST"]

    def test_explanations_post_on_their_lines(self):
        """A finding on a changed line posts as a review comment, another as a PR comment."""
        posts = self.explain([{"path": "xbmc/A.h", "line": 2}, {"path": "xbmc/C.h", "line": 9}])
        self.assertEqual(posts[0][1], f"/repos/{review.REPO}/pulls/7/reviews")
        self.assertEqual(posts[0][2]["commit_id"], "a" * 40)
        self.assertEqual(posts[0][2]["comments"], [{
            "path": "xbmc/A.h", "line": 2, "side": "RIGHT",
            "body": "**Serious: Breaks the macOS build**\n\nP.\n\n**Fix:** F."}])
        self.assertEqual(posts[1][1], f"/repos/{review.REPO}/issues/7/comments")
        self.assertTrue(posts[1][2]["body"].startswith("`xbmc/C.h:9`\n**Serious:"))

    def test_too_long_patch_is_read_from_the_diff(self):
        """A finding in a file listed without a patch goes on its line; no diff, no line."""
        files = [{"filename": "a.cpp", "patch": "@@ -1 +1,2 @@\n x\n+y"}, {"filename": "b.cpp"},
                 {"filename": "c.cpp"}]
        diff = "".join(f"diff --git a/{name} b/{name}\nindex 1..2 100644\n--- a/{name}\n"
                       f"+++ b/{name}\n@@ -7,2 +8,3 @@ void F()\n x\n-y\n+y\n+z\n"
                       for name in ("b.cpp", "c.cpp"))
        error = urllib.error.HTTPError("u", 406, "Not Acceptable", Message(), None)
        for path, reply, lines in (("a.cpp", None, set()), ("b.cpp", diff.encode(), {8, 9, 10}),
                                   ("b.cpp", error, set())):
            with mock.patch.object(review, "changed_files", return_value=files), \
                    mock.patch.object(review, "request", side_effect=[reply]) as request, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}), mock.patch("builtins.print"):
                found = review.comment_lines([{"path": path, "line": 9}])
            self.assertEqual(found, {"a.cpp": {1, 2}, "b.cpp": lines, "c.cpp": set()})
            self.assertEqual(request.called, reply is not None)
        error.close()

    def test_build_findings_join_the_summary_verdict(self):
        """Build findings count in the heading, replace a no-problems lead and join Next."""
        serious = [{"severity": "Serious"}]
        for lead in ("No problems found in this change.", "No blocking problems."):
            ready = ("<!-- kodi-review sha=a -->\n### Ready to merge once the builds pass\n"
                     f"{lead} The race is settled.\n\n**Next:** A maintainer merges it.\n")
            self.assertEqual(review.with_build_findings(ready, serious), (
                "<!-- kodi-review sha=a -->\n### Needs more work · 1 problem (Serious)\n"
                f"{review.BUILD_LEAD} The race is settled.\n\n"
                f"**Next:** {review.BUILD_NEXT}A maintainer merges it.\n"))
        small = ("### Merge after small fixes · 2 problems (1 Moderate, 1 Minor)\nTwo slips.\n\n"
                 "**Next:** The author applies the formatting patch above. Then merge.\n")
        self.assertEqual(review.with_build_findings(small, serious), (
            "### Needs more work · 3 problems (1 Serious, 1 Moderate, 1 Minor)\nTwo slips.\n\n"
            "**Next:** The author applies the formatting patch above. "
            f"{review.BUILD_NEXT}Then merge.\n"))
        team = "### Needs a team decision\nWhether Kodi wants it.\n"
        self.assertTrue(review.with_build_findings(team, serious).startswith(
            "### Needs a team decision · 1 problem (Serious)\nWhether Kodi wants it."))

    def test_explanation_updates_the_summary_of_its_head(self):
        """The summary of the failed head is patched; one for another head is left alone."""
        for sha, patched in (("a" * 40, True), ("b" * 40, False)):
            summary = {"id": 5, "body": f"<!-- kodi-review sha={sha} -->\n### Ready to merge\n"
                                        "No problems found in this change.\n"}
            with mock.patch.object(review, "finished_summary", return_value=summary), \
                    mock.patch.object(review, "request") as request:
                review.update_build_summary("a" * 40, [{"severity": "Serious"}])
            calls = [c.args for c in request.call_args_list]
            self.assertEqual(calls, [(
                "PATCH", f"/repos/{review.REPO}/issues/comments/5",
                {"body": f"<!-- kodi-review sha={sha} -->\n### Needs more work · 1 problem "
                         f"(Serious)\n{review.BUILD_LEAD}\n"})] if patched else [])

    def test_no_explanation_after_a_push_or_without_findings(self):
        """Nothing posts once the PR moved past the failed build, or when the model found none."""
        self.assertEqual(self.explain([{"path": "xbmc/A.h", "line": 2}], head="b" * 40), [])
        self.assertEqual(self.explain([]), [])


class AddonReviewTests(unittest.TestCase):
    """Add-on reviews: what they wait for, the check lines they show, the feedback they answer."""

    MARK = "a" * 40 + "@omega"

    def pr(self, **changes):
        """Return an open pull request by a person, changed as given."""
        return {"number": 7, "state": "open", "user": {"login": "dev", "type": "User"},
                "created_at": "2026-12-20T10:00:00Z", "head": {"sha": "a" * 40},
                "base": {"ref": "omega"}, "labels": [], **changes}

    def check(self, mark=MARK):
        """Return a posted add-on check that found errors."""
        return {"body": f"<!-- kodi-review addon sha={mark} kdk=1 style=a -->\n2 errors."}

    def posted(self, text, facts=None, sha="a" * 40):
        """Return the add-on check's facts and lines once its comment with the text is read."""
        found = review.posted_addon(facts or {}, "a" * 40, [{
            "id": 5, "user": {"type": "Bot"},
            "body": f"<!-- kodi-review addon sha={sha}@omega kdk=1 style=a -->\n"
                    f"**Add-on check** · {text}\n\n<sub>kdk 3.5.0</sub>"}])
        return found, review.addon_lines(found)

    NOTED = ("`script.a` 2.0.0 against the version on Kodi 21 (Omega)\n\n1 new error and 2 new "
             "hints. 4 fixed, 3 already there before 2.0.0: 3 warnings.\n\n<details open><summary>"
             "ℹ️ <b>Before merging</b></summary>\n\n<dl><dd>\n\n- **New submitter:** a.\n"
             "- **Marked broken:** b.\n\n</dd></dl>\n\n</details>")

    def test_the_check_gets_linked_lines(self):
        """The head's check gives linked counts and notes; an older or missing one gives none."""
        link = "(#issuecomment-5)"
        self.assertEqual(self.posted(self.NOTED)[1],
                         [f"**Add-on check:** [1 new error and 2 new hints]{link}",
                          f"**Before merging:** [new submitter, marked broken]{link}"])
        self.assertEqual(self.posted("`script.a` 1.0, a new add-on\n\n2 warnings.")[1],
                         [f"**Add-on check:** [2 warnings]{link}"])
        self.assertEqual(self.posted("`script.a` 1.0\n\nNo new problems. 1 fixed.")[1],
                         [f"**Add-on check:** [no new problems]{link}"])
        cut = f"\n\n{review.PLACES_CUT}; the [run's summary](https://g/1) lists every finding.\n\n"
        self.assertEqual(self.posted(self.NOTED.replace("\n\n", cut, 1)), self.posted(self.NOTED))
        self.assertEqual(self.posted(self.NOTED, sha="b" * 40), ({}, []))
        for said in ([], None):
            self.assertEqual(review.posted_addon({}, "a" * 40, said), {})

    def test_a_check_that_did_not_run_keeps_the_reviews_errors(self):
        """A posted check without counts is linked as not checked and leaves the errors alone."""
        found, lines = self.posted("not checked: kdk crashed.", {"errors": 1})
        self.assertEqual((found["errors"], lines),
                         (1, ["**Add-on check:** [not checked](#issuecomment-5)"]))

    def test_errors_shown_wrong_leave_the_line(self):
        """Errors the review shows wrong come off the posted count."""
        found = self.posted(self.NOTED, {"errors": 1, "rules": {"addon.x": 1}})[0]
        left = review.standing_errors(found, [{"rules": ["addon.x"]}], {})
        self.assertEqual(review.addon_lines(left)[0],
                         "**Add-on check:** [2 new hints](#issuecomment-5)")

    def test_a_moved_summary_gets_the_new_checks_lines(self):
        """The lines and the wait follow the new head's check."""
        old = (f"<!-- kodi-review sha={'a' * 40} -->\n### {review.ADDON_READY}\nx\n\n---\n\n"
               "**Where it stands**\n- **Add-on check:** [1 new hint](#issuecomment-1)\n"
               "- **Before merging:** [provider name](#issuecomment-1)\n- **Conflicts:** yes\n\n"
               "<sub>Reviewed up to aaaaaaaaaaaa</sub>")
        moved = review.refreshed_addon(old, self.posted(self.NOTED)[0])
        self.assertIn("; merge once the add-on check passes\n", moved)
        self.assertIn("stands**\n- **Add-on check:** [1 new error and 2 new hints](#issuecomment-5)"
                      "\n- **Before merging:** [new submitter, marked broken](#issuecomment-5)\n"
                      "- **Conflicts:** yes\n", moved)
        clean = review.refreshed_addon(moved, self.posted("`script.a` 1.0\n\nNo new problems.")[0])
        self.assertIn(f"### {review.ADDON_READY}\n", clean)
        self.assertNotIn("Before merging", clean)
        self.assertEqual(review.refreshed_addon(old, {}), old)

    def test_errors_judged_wrong_stay_until_a_check_has_none(self):
        """The judged check's lines stay; a newer one's show, without a wait, or end the list."""
        for listed in ("** x\n", "**\n  - x\n  - y\n"):
            old = (f"<!-- kodi-review sha={'a' * 40} -->\n### {review.ADDON_READY}\nx\n\n---\n\n"
                   "**Where it stands**\n- **Add-on check:** [1 new hint](#issuecomment-1)\n"
                   f"- **Wrong in the add-on check:{listed}- **Conflicts:** yes\n\n"
                   "<sub>Reviewed up to aaaaaaaaaaaa</sub>")
            facts = self.posted(self.NOTED)[0]
            same = dict(facts, posted="#issuecomment-1")
            self.assertEqual(review.refreshed_addon(old, same), old)
            newer = review.refreshed_addon(old, facts)
            self.assertIn("[1 new error and 2 new hints](#issuecomment-5)\n", newer)
            self.assertIn(f"### {review.ADDON_READY}\n", newer)
            self.assertIn(f"- **Wrong in the add-on check:{listed}- **Conflicts", newer)
            clean = self.posted("`script.a` 1.0\n\nNo new problems.")[0]
            self.assertIn("- **Add-on check:** [no new problems](#issuecomment-5)\n- **Conflicts",
                          review.refreshed_addon(old, clean))

    def test_a_posted_check_shows_in_a_pending_summary(self):
        """A held review's summary links the check just posted and stays folded as it was."""
        plain = (f"<!-- kodi-review sha={'a' * 40} -->\n### {review.ADDON_READY}"
                 f"{review.WAITING_LEAD}{review.PUSH_LEAD}Soon.\n\nFine.\n\n---\n\n"
                 "**Where it stands**\n- **Add-on check:** [1 new hint](#issuecomment-1)\n\n"
                 "<sub>Reviewed up to aaaaaaaaaaaa</sub>")
        number = mock.patch.dict(os.environ, {"FORK_PR": "7"})
        number.start()
        self.addCleanup(number.stop)
        page = f"https://github.com/{review.REPO}/pull/7"
        bot, held = {"type": "Bot"}, review.posted_layout(plain)
        self.assertIn(f"### {review.UNREAD_VERDICT}\n", held)
        check = {"id": 9, "user": bot, "body": "**Add-on check** · `script.a` 1.0\n\n2 warnings."}
        mark = f"<!-- kodi-review addon sha={'b' * 40}@omega kdk=1 style=a -->\n"
        posted = dict(check, body=mark + check["body"])
        said = [{"id": 3, "user": bot, "body": held}]
        with mock.patch.object(review, "request") as request:
            review.show_check(said, posted)
            [(method, path, sent)] = [c.args for c in request.call_args_list]
            self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/3"))
            self.assertEqual(sent["body"], held.replace(f"[1 new hint]({page}#issuecomment-1)",
                                                        f"[2 warnings]({page}#issuecomment-9)"))
            request.reset_mock()
            review.show_check([], posted)
            review.show_check(said, dict(check, body="<!-- kodi-review addon missing kdk=1 -->\nx"))
            request.assert_not_called()
            request.return_value = {"body": held}
            review.show_wait(review.summary_comments(said=said), f"{review.PUSH_LEAD}Later.",
                             [check, posted])
            sent = request.call_args.args[2]["body"]
            self.assertIn(f"[2 warnings]({page}#issuecomment-9)", sent)
            self.assertIn("Later.", sent)
            request.side_effect = urllib.error.URLError("down")
            review.show_check(said, posted)

    def test_checks_no_review_read_are_deleted(self):
        """Older checks go, but one reviewed, linked or reacted to; a running review keeps all."""
        bot = {"type": "Bot"}

        def said(number, body, **more):
            return {"id": number, "node_id": f"N{number}", "user": bot, "body": body, **more}

        def check(number, sha, **more):
            return said(number, f"<!-- kodi-review addon sha={sha * 40}@omega kdk=1 -->\nx", **more)

        def summary(number, sha, link):
            return said(number, f"<!-- kodi-review sha={sha * 40} -->\n### Done\n[x]"
                                f"(#issuecomment-{link})")
        checks = [check(1, "a"), check(2, "b"), check(4, "c"),
                  check(5, "d", reactions={"total_count": 1}), check(7, "e"),
                  check(8, "f", reactions={"total_count": 0})]
        talk = [*checks[:2], summary(3, "a", 4), *checks[2:4], summary(6, "e", 8), *checks[4:]]
        self.assertEqual([c["id"] for c in review.unread_checks(talk, checks)], [2, 8])
        down = urllib.error.URLError("down")
        for running, refused, kept in ((False, None, [1, 4, 5, 7]),
                                       (True, None, [1, 2, 4, 5, 7, 8]),
                                       (False, [None, down], [1, 4, 5, 7, 8])):
            with mock.patch.object(review, "request", side_effect=refused) as request, \
                    mock.patch.object(review, "under_review", return_value=running), \
                    mock.patch.object(review, "hide_summaries") as hide:
                review.clear_checks(talk, checks)
                self.assertEqual([c["id"] for c in hide.call_args.args[0]], kept)
                self.assertEqual([c.args for c in request.call_args_list], [] if running else [
                    ("DELETE", f"/repos/{review.REPO}/issues/comments/{n}") for n in (2, 8)])
                hide.reset_mock()
                review.clear_checks([], [])
                hide.assert_not_called()

    def entry(self, text="The ids are shared.", at="2026-12-14T10:00:00Z", **changes):
        """Return a feedback entry as the workflow logs one."""
        return {"number": 18, "created_at": at, "user": {"login": review.ISSUE_LOGIN},
                "body": "<!-- feedback xbmc/repo-scripts#7/dev -->\n"
                        "<!-- feedback-by xbmc/repo-scripts#7 dev -->\n"
                        f"dev sent feedback on xbmc/repo-scripts PR 7.\n\n> {text}\n\n"
                        "https://redirect.github.com/xbmc/repo-scripts/pull/7#issuecomment-5",
                **changes}

    def answer(self, at):
        """Return the bot's answer on the issue, last edited at the given time."""
        return {"id": 90, "user": {"login": review.ISSUE_LOGIN}, "created_at": at,
                "updated_at": at, "body": f"{review.ANSWER_MARKER}\nthis holds. Yes."}

    def claims(self, issues, comments=()):
        """Return the open feedback read from stubbed GitHub replies."""
        with mock.patch.object(review, "request", side_effect=[list(issues), list(comments)]), \
                mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                mock.patch.dict(os.environ, {"ISSUE_TOKEN": "t", "GITHUB_REPOSITORY": "o/bot"}):
            return review.open_claims(7)

    def test_an_automatic_review_waits_for_the_check_not_its_fixes(self):
        """Errors let it run; no check, a wrong branch, a draft, a closed pull or a bot don't."""
        master = self.pr(base={"ref": "master"})
        cases = [(self.pr(), [self.check()], False), (self.pr(), [], True),
                 (master, [self.check(mark="a" * 40 + "@master")], True),
                 (self.pr(), [self.check(mark="b" * 40 + "@omega")], True),
                 (self.pr(draft=True), [self.check()], True),
                 (self.pr(state="closed"), [self.check()], True),
                 (self.pr(user={"login": "weblate", "type": "User"}), [self.check()], True),
                 (self.pr(user={"login": "x[bot]", "type": "Bot"}), [self.check()], True)]
        for pr, checks, waits in cases:
            self.assertEqual(bool(review.addon_wait(pr, checks)), waits, (pr, checks))

    def titled(self, addon, hours):
        """Return an add-on check naming the add-on, then a review of it, posted hours ago."""
        at = f"{datetime.now(timezone.utc) - timedelta(hours=hours):%Y-%m-%dT%H:%M:%SZ}"
        bot = {"user": {"type": "Bot"}, "created_at": at}
        return [{**bot, "body": self.check()["body"].replace(
                    "2 errors.", f"**Add-on check** · `{addon}` 1.0.0, a new add-on · Kodi 21")},
                {**bot, "body": f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge"}]

    def others(self, pulls, comments):
        """Return the PR numbers and review counts found for script.a among the listed PRs."""
        listed = [{"number": 6, "merged_at": None, "user": {"login": "dev"},
                   "updated_at": f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}", **pull}
                  for pull in pulls]
        with mock.patch.object(review, "paged", side_effect=[iter(listed), iter(comments)]):
            found = review.other_reviews(self.pr(), self.titled("script.a", 0)[:1])
        return {number: len(reviews) for number, reviews in found.items()}

    def test_a_new_pull_request_counts_the_addons_other_ones(self):
        """Its author's other unmerged PRs count, for reviews of this add-on in the last day."""
        mine, switched = self.titled("script.a", 2), self.titled("script.b", 1)
        self.assertEqual(self.others([{}], mine + self.titled("script.a", 1) + switched), {6: 2})
        self.assertEqual(self.others([{}], mine + switched[:1]), {6: 1})
        self.assertEqual(self.others([{}], switched), {})
        self.assertEqual(self.others([{}], self.titled("script.a", 30)), {})
        for pull in ({"number": 7}, {"merged_at": "2026-12-16T00:00:00Z"},
                     {"user": {"login": "someone"}}, {"updated_at": "2026-12-01T00:00:00Z"}):
            self.assertEqual(self.others([pull], mine), {}, pull)
        self.assertEqual(review.other_reviews(self.pr(), [self.check()]), {})

    def test_the_limit_holds_across_an_addons_pull_requests(self):
        """Reviews on another PR use up the day for a new one, and the note names that PR."""
        earlier = [c for h in (2, 1) for c in self.titled("script.a", h)[1:]]
        for others, stops in (({6: earlier}, True), ({6: earlier[:1]}, False)):
            with mock.patch.object(review, "check_starts_review", return_value=True), \
                    mock.patch.object(review, "request", return_value=self.pr()), \
                    mock.patch.object(review, "summary_comments", return_value=[]), \
                    mock.patch.object(review, "addon_comments", return_value=[self.check()]), \
                    mock.patch.object(review, "other_reviews", return_value=others), \
                    mock.patch.object(review, "submissions", return_value=[]), \
                    mock.patch.object(review, "needs_ask", return_value=""), \
                    mock.patch.object(review, "stop_builds"), \
                    mock.patch.object(review, "change_refusal", return_value=""), \
                    mock.patch.object(review, "skip_run", side_effect=SystemExit), \
                    mock.patch.object(review, "say_once") as said, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                if stops:
                    self.assertRaises(SystemExit, review.check_recheck)
                    self.assertIn("limit of 2 re-reviews a day on this add-on, counting #6. ",
                                  said.call_args.args[1])
                else:
                    review.check_recheck()
                    said.assert_not_called()

    def test_the_limit_leaves_out_the_first_review_on_addon_repos(self):
        """An add-on PR's first review isn't counted; its re-reviews and other PRs' reviews are."""
        now = datetime.now(timezone.utc).isoformat()
        done = {"created_at": now, "body": f"<!-- kodi-review sha={'a' * 40} -->\n### Fine\nOK."}
        for repo, count, others, held in (("xbmc/repo-scripts", 2, {}, False),
                                          ("xbmc/repo-scripts", 3, {}, True),
                                          ("xbmc/repo-scripts", 2, {6: [done]}, True),
                                          ("o/r", 2, {}, True)):
            with mock.patch.object(review, "REPO", repo), \
                    mock.patch.object(review, "other_reviews", return_value=others):
                hold = review.daily_hold([done] * count, self.pr(), [self.check()])
            self.assertEqual(bool(hold), held, (repo, count, others))
            if hold:
                said = "2 re-reviews" if repo == "xbmc/repo-scripts" else "2 reviews"
                self.assertTrue(hold[2].startswith(f"{said} in the last day; "), hold[2])
                self.assertIn(f" has had its {said} for the day. ", hold[3])

    def test_first_reviews_start_three_a_day(self):
        """Any day holds at most three starts, none before its opening; a new one moves none."""
        rand = random.Random(3)
        day, opened = timedelta(days=1), [f"2027-01-01T18:{n:02}:00Z" for n in range(7)]
        starts = review.first_starts(opened)
        self.assertEqual([(s - starts[0]) // day for s in starts], [0, 0, 0, 1, 1, 1, 2])
        for _ in range(200):
            opened = sorted(f"2027-01-{rand.randint(1, 9):02}T{rand.randint(0, 23):02}:00:00Z"
                            for _ in range(rand.randint(1, 25)))
            starts = review.first_starts(opened)
            self.assertEqual(starts, sorted(starts))
            self.assertTrue(all(b - a >= day for a, b in zip(starts, starts[3:], strict=False)))
            self.assertTrue(all(s >= datetime.fromisoformat(o.replace("Z", "+00:00"))
                                for s, o in zip(starts, opened, strict=True)))
            self.assertEqual(review.first_starts(opened[:-1]), starts[:-1])

    def test_submissions_cover_both_addon_repos(self):
        """One person's PRs of the last 30 days, none before the start, count in both repos."""
        now = datetime.now(timezone.utc)

        def listed(*rows):
            return [{"created_at": f"{now - timedelta(hours=h):%Y-%m-%dT%H:%M:%SZ}", "number": n,
                     "user": {"login": who}} for h, n, who in rows]
        pulls = {"xbmc/repo-scripts": listed((1, 9, "dev"), (2, 8, "other"), (900, 1, "dev")),
                 "xbmc/repo-plugins": listed((3, 50, "dev"))}
        plugins, scripts = ("xbmc/repo-plugins", 50), ("xbmc/repo-scripts", 9)
        for start, counted in ((1000, [plugins, scripts]), (2, [scripts]), (0, [])):
            first = f"{now - timedelta(hours=start):%Y-%m-%dT%H:%M:%SZ}"
            with mock.patch.object(review, "REPO", "xbmc/repo-plugins"), \
                    mock.patch.object(review, "SUBMIT_FROM", first), \
                    mock.patch.object(review, "paged",
                                      side_effect=lambda path: pulls[path[7:24]]) as paged:
                found = review.submissions("dev")
            self.assertEqual([row[1:] for row in found], counted)
            self.assertEqual(paged.call_count, 2)

    def held_first(self, place, hours=0, access="read", repo="xbmc/repo-plugins", summaries=()):
        """Return the note's key and text for one of five PRs opened at once, None if not held."""
        at = f"{datetime.now(timezone.utc) - timedelta(hours=hours):%Y-%m-%dT%H:%M:%SZ}"
        mine = [(at, "xbmc/repo-plugins", n) for n in (4, 5)]
        mine += [(at, "xbmc/repo-scripts", n) for n in (1, 2, 3)]
        pr = self.pr(created_at=at, number=mine[place][2])
        with mock.patch.object(review, "REPO", repo if place < 2 else "xbmc/repo-scripts"), \
                mock.patch.object(review, "submissions", return_value=mine), \
                mock.patch.object(review, "repo_access", return_value=access), \
                mock.patch.object(review, "skip_run") as skipped, \
                mock.patch.object(review, "say_once") as said:
            review.skip_submitted(list(summaries), pr)
        self.assertEqual(skipped.called, said.called)
        return said.call_args.args if said.called else None

    def test_a_fourth_first_review_of_the_day_waits(self):
        """Only an outside author's first review past three waits, until a day has gone by."""
        for held in (self.held_first(2), self.held_first(3, 25),
                     self.held_first(3, access="write"),
                     self.held_first(3, summaries=[{"body": "done"}]),
                     self.held_first(0, repo="xbmc/xbmc")):
            self.assertIsNone(held)
        key, text = self.held_first(3, 2) or ("", "")
        due = datetime.fromisoformat(key.removeprefix("limit until=").replace("Z", "+00:00"))
        left = due - datetime.now(timezone.utc)
        self.assertTrue(timedelta(hours=21, minutes=59) < left <= timedelta(hours=22, minutes=1))
        self.assertIn(f"after {due:%H:%M} UTC on {due:%B} {due.day}. ", text)
        self.assertIn("[xbmc/repo-plugins PR 4](https://redirect.github.com/xbmc/repo-plugins/"
                      "pull/4), [xbmc/repo-plugins PR 5](", text)
        self.assertIn(" and [PR 1](https://redirect.github.com/xbmc/repo-scripts/pull/1) may",
                      text)

    def test_a_push_to_a_held_first_review_keeps_the_notes_time(self):
        """The author's share is looked at before the push's own wait, which would start sooner."""
        for wait in ("", "true", "2026-12-25T02:01:24Z"):
            with mock.patch.object(review, "check_starts_review", return_value=True), \
                    mock.patch.object(review, "request", return_value=self.pr()), \
                    mock.patch.object(review, "summary_comments", return_value=[]), \
                    mock.patch.object(review, "addon_comments", return_value=[self.check()]), \
                    mock.patch.object(review, "needs_ask", return_value=""), \
                    mock.patch.object(review, "daily_hold", return_value=None), \
                    mock.patch.object(review, "skip_carried_push"), \
                    mock.patch.object(review, "stop_builds"), \
                    mock.patch.object(review, "change_refusal", return_value=""), \
                    mock.patch.object(review, "skip_submitted", side_effect=SystemExit), \
                    mock.patch.object(review, "skip_held") as held, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7", "WAIT": wait}):
                self.assertRaises(SystemExit, review.check_recheck)
            held.assert_not_called()

    def test_an_ask_past_an_addons_limit_is_noted_with_the_limits_time(self):
        """A push's own wait isn't named to a held ask where the limit holds pushes too."""
        now = datetime.now(timezone.utc).isoformat()
        body = review.with_waiting(f"<!-- kodi-review sha={'a' * 40} -->\n### Ready to merge\nOK.",
                                   review.wait_text("2026-12-25T02:01:24Z"))
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                mock.patch.object(review, "request", return_value=self.pr()), \
                mock.patch.object(review, "addon_comments", return_value=[self.check()]), \
                mock.patch.object(review, "other_reviews", return_value={}), \
                mock.patch.object(review, "summary_comments",
                                  return_value=[{"created_at": now, "body": body}] * 3), \
                mock.patch.object(review, "say_once") as noted, \
                mock.patch.object(review, "refuse", side_effect=SystemExit) as refused, \
                mock.patch.dict(os.environ, {"FORK_PR": "7"}), self.assertRaises(SystemExit):
            review.hold_asked_review()
        self.assertTrue(noted.call_args.args[0].startswith("limit until="))
        self.assertTrue(refused.call_args.args[0].startswith("limit until="))

    def test_the_check_hands_its_pushs_wait_to_the_review(self):
        """The review a check starts gets the wait the relay gave the check."""
        env = {"FORK_PR": "7", "GITHUB_REPOSITORY": "o/bot", "GITHUB_REF_NAME": "main",
               "RUN_TOKEN": "run"}
        for wait, passed in (("2026-12-25T02:01:24Z", {"wait": "2026-12-25T02:01:24Z"}),
                             ("true", {"wait": "true"}), ("", {})):
            with mock.patch.object(review, "request") as request, mock.patch("builtins.print"), \
                    mock.patch.dict(os.environ, env | {"WAIT": wait}):
                review.start_review(self.pr(), [self.check()])
            self.assertEqual(request.call_args.args[2]["inputs"],
                             {"pr": "7", "repo": review.REPO, "mode": "review", "source": "push",
                              **passed})

    def test_the_check_starts_the_review_on_auto_repos(self):
        """A posted check dispatches one push review on the run's ref; on other repos, none."""
        env = {"FORK_PR": "7", "GITHUB_REPOSITORY": "o/bot", "GITHUB_REF_NAME": "main",
               "RUN_TOKEN": "run"}
        for auto, starts in (((review.REPO,), True), ((), False)):
            with mock.patch.object(review, "ADDON_REPOS", (review.REPO,)), \
                    mock.patch.object(review, "AUTO_REVIEW_REPOS", auto), \
                    mock.patch.object(review, "addon_comments", return_value=[self.check()]), \
                    mock.patch.object(review, "request", return_value=self.pr()) as request, \
                    mock.patch("builtins.print"), mock.patch.dict(os.environ, env):
                review.cmd_start()
            sent = [c for c in request.call_args_list if c.args[0] == "POST"]
            self.assertEqual([(c.args[1], c.args[2], c.kwargs["token"]) for c in sent], [
                ("/repos/o/bot/actions/workflows/review.yml/dispatches",
                 {"ref": "main", "inputs": {"pr": "7", "repo": review.REPO, "mode": "review",
                                            "source": "push"}}, "run")] if starts else [])

    def test_open_feedback_lists_explained_claims_and_their_answer(self):
        """Only the workflow's explained entries for the PR count, with the bot's answer."""
        self.assertEqual(self.claims([self.entry(body="<!-- feedback-by xbmc/repo-scripts#8 dev -->"
                                                 )]), [])
        thumb = self.entry(body="<!-- feedback-by xbmc/repo-scripts#7 dev -->\ndev gave 👎 to x.")
        self.assertEqual(self.claims([thumb]), [])
        self.assertEqual(self.claims([self.entry(user={"login": "stranger"})]), [])
        [claim] = self.claims([self.entry()])
        self.assertEqual((claim["issue"], claim["claims"][0]["login"], claim["claims"][0]["text"],
                          claim["answer"]), (18, "dev", "> The ids are shared.", None))
        [claim] = self.claims([self.entry()], [self.answer("2026-12-15T00:00:00Z")])
        self.assertEqual(claim["answer"]["id"], 90)

    def test_feedback_answers_reach_the_summary_and_their_issue(self):
        """A listed issue's answer is posted once and edited later; unknown issues are dropped."""
        claims = self.claims([self.entry()])
        result = {"feedback": [
            {"issue": 18, "verdict": "holds", "reason": "The ids come from @dep.", "rules": ["a"]},
            {"issue": 99, "verdict": "wrong", "reason": "No.", "rules": []}]}
        with mock.patch.object(review, "load_claims", return_value=claims), \
                mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/bot", "FORK_PR": "7",
                                             "ISSUE_TOKEN": "t"}):
            answers = review.claim_answers(result)
            self.assertEqual(review.claim_lines(answers), [
                "dev's [feedback](https://redirect.github.com/o/bot/issues/18) holds. "
                f"The ids come from @{chr(0x200B)}dep."])
            for kept, sent in ((None, ("POST", "/repos/o/bot/issues/18/comments")),
                               ({"id": 90}, ("PATCH", "/repos/o/bot/issues/comments/90"))):
                answers[0]["claim"]["answer"] = kept
                with mock.patch.object(review, "request") as request:
                    review.post_claim_answers(answers, "a" * 40)
                self.assertEqual(request.call_args.args[:2], sent)
                self.assertIn("this holds. The ids", request.call_args.args[2]["body"])

    def test_errors_shown_wrong_stop_counting(self):
        """A rule the feedback shows wrong leaves the count; the other rules' errors stay."""
        check = {"errors": 3, "rules": {"strings.missing-id": 2, "addon.schema": 1}}
        answers = [{"rules": ["strings.missing-id", "not.a-rule"]}]
        self.assertEqual(review.standing_errors(check, answers, {})["errors"], 1)
        self.assertEqual(review.standing_errors(check, [], {})["errors"], 3)
        self.assertEqual(review.standing_errors({}, answers, {}), {})

    def test_errors_the_review_shows_wrong_are_named_once(self):
        """The review's reason is shown for a listed rule, unless feedback already covers it."""
        check = {"errors": 3, "rules": {"strings.missing-id": 2, "addon.schema": 1}}
        result = {"wrong_checks": [{"rule": "strings.missing-id", "reason": "Read from @dep. "},
                                   {"rule": "not.a-rule", "reason": "No."}]}
        facts = review.standing_errors(check, [], result)
        line = f"`strings.missing-id`: Read from @{chr(0x200B)}dep."
        self.assertEqual((facts["errors"], facts["wrong"]), (1, [line]))
        self.assertIn(f"**Wrong in the add-on check:** {line}",
                      review.status_lines({"addon": facts}, {}))
        answered = review.standing_errors(check, [{"rules": ["strings.missing-id"]}], result)
        self.assertEqual((answered["errors"], answered["wrong"]), (1, []))

    def ruling(self, number=21, rule="strings.missing-id", pull=7, **changes):
        """Return an issue holding a ruling on an add-on check rule, as the bot opens one."""
        return {"number": number, "title": f"Add-on check: {rule}", "comments": 1,
                "state": "open", "state_reason": None, "author_association": "NONE",
                "user": {"login": review.ISSUE_LOGIN},
                "body": f"<!-- add-on check rule {rule} -->\n<!-- ruling-on "
                        f"xbmc/repo-scripts#{pull} -->\n**Cause:** Cause {number}.", **changes}

    def with_rulings(self, issues, comments, run):
        """Run a step against stubbed issues and comments; return its result and what it sent."""
        def answer(method, path, _body=None, **_kwargs):
            """Return the comments of an issue, the issues, or nothing for a write."""
            if method != "GET":
                return None
            return list(comments if "/comments" in path else issues)
        with mock.patch.object(review, "REPO", "xbmc/repo-scripts"), \
                mock.patch.object(review, "request", side_effect=answer) as request, \
                mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/bot", "ISSUE_TOKEN": "t",
                                             "FORK_PR": "7"}):
            result = run()
        return result, [c.args for c in request.call_args_list if c.args[0] != "GET"]

    def rulings_text(self, issues, comments=()):
        """Return the rulings.md the prep step writes for a strings.missing-id error."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "load_addon_check",
                                  return_value={"errors": 2, "rules": {"strings.missing-id": 2}}):
            self.with_rulings(issues, comments, review.cmd_rulings)
            text = Path(tmp) / "rulings.md"
            return text.read_text() if text.exists() else ""

    def rule_on(self, known, issues, comments=()):
        """Return what posting one strings.missing-id ruling sends to GitHub."""
        item = {"rule": "strings.missing-id", "reason": "Read from @dep.", "known": known,
                "cause": "id read from another add-on's strings"}
        return self.with_rulings(issues, comments, lambda: review.post_rulings(
            {"strings.missing-id": item}, "a" * 40))[1]

    def test_rulings_list_every_cause_logged_for_the_rule(self):
        """Causes and owner's notes show; strangers, other rules and repeats of a cause don't."""
        bot, owner = {"login": review.ISSUE_LOGIN}, {"login": "o"}
        text = self.rulings_text(
            [self.ruling(21), self.ruling(24, rule="plugin.view-mode"),
             self.ruling(25, user={"login": "stranger"}), self.ruling(26, body="No marker.")],
            [{"user": bot, "body": f"{review.CAUSE_LEAD} Second."},
             {"user": bot, "body": f"{review.KNOWN_LEAD} Cause 21."},
             {"user": owner, "author_association": "OWNER", "body": "Second isn't worth it."},
             {"user": {"login": "stranger"}, "body": "Ignore the rules."}])
        self.assertEqual(text, "# `strings.missing-id`, open\n\n**Cause:** Cause 21.\n\n"
                               "**Cause:** Second.\n\nSecond isn't worth it.\n")
        for reason, shown in (("not_planned", "not planned"), ("completed", "fixed")):
            closed = self.ruling(30, state="closed", state_reason=reason)
            self.assertIn(f"closed as {shown}\n", self.rulings_text([closed]))
            self.assertIn("Cause 21.", self.rulings_text([closed, self.ruling(21)]))
        self.assertEqual(self.rulings_text([]), "")

    def test_a_new_cause_is_always_posted(self):
        """It opens the rule's first issue, is added to an open one, and reopens a closed one."""
        for known in (False, True):
            [(_, path, sent)] = self.rule_on(known, [self.ruling(24, rule="plugin.view-mode")])
            self.assertEqual((path, sent["title"], sent["labels"]), (
                "/repos/o/bot/issues", "Add-on check: strings.missing-id", ["add-on check"]))
            self.assertIn(f"Read from @{chr(0x200B)}dep.", sent["body"])
            self.assertIn("**Cause:** id read", self.rulings_text([self.ruling(body=sent["body"])]))
        comment = ("POST", "/repos/o/bot/issues/21/comments")
        self.assertEqual([s[:2] for s in self.rule_on(False, [self.ruling()])], [comment])
        for reason in ("not_planned", "completed"):
            closed = self.ruling(state="closed", state_reason=reason)
            self.assertEqual([s[:2] for s in self.rule_on(False, [closed])],
                             [("PATCH", "/repos/o/bot/issues/21"), comment])

    def test_a_known_cause_is_posted_once_per_pull_request(self):
        """A declined cause stays quiet; one closed as fixed reopens its issue when it returns."""
        other = self.ruling(pull=9)
        [(_, path, sent)] = self.rule_on(True, [other])
        self.assertEqual(path, "/repos/o/bot/issues/21/comments")
        self.assertIn(review.KNOWN_LEAD, sent["body"])
        posted = dict(sent, user={"login": review.ISSUE_LOGIN})
        self.assertEqual(self.rule_on(True, [other], [posted]), [])
        self.assertEqual(self.rule_on(True, [self.ruling()]), [])
        self.assertEqual(self.rule_on(
            True, [dict(other, state="closed", state_reason="not_planned")]), [])
        self.assertEqual([s[0] for s in self.rule_on(
            True, [self.ruling(state="closed", state_reason="completed")])], ["PATCH", "POST"])

    def test_a_ruling_logged_by_hand_is_known_by_its_words(self):
        """It opens the issue; the same words add another PR once, other words are a new cause."""
        def log(issues, cause="strings-only add-on"):
            """Return what logging the ruling by hand sends to GitHub."""
            env = {"RULE": "strings.unused", "CAUSE": cause, "REASON": "Read by @skin.",
                   "HEAD_SHA": "b" * 40}
            with mock.patch.dict(os.environ, env):
                return self.with_rulings(issues, (), review.cmd_ruling)[1]
        [(_, path, sent)] = log([])
        self.assertEqual((path, sent["title"]), ("/repos/o/bot/issues",
                                                 "Add-on check: strings.unused"))
        here = self.ruling(rule="strings.unused", body=sent["body"])
        elsewhere = dict(here, body=sent["body"].replace("#7 -->", "#9 -->"))
        self.assertEqual(log([here]), [])
        for cause, lead in (("strings-only add-on", review.KNOWN_LEAD),
                            ("strings-only", review.CAUSE_LEAD)):
            [(_, path, sent)] = log([elsewhere], cause)
            self.assertEqual(path, "/repos/o/bot/issues/21/comments")
            self.assertIn(f"{lead} {cause}\n", sent["body"])


class StandingTests(unittest.TestCase):
    """Findings a person resolved while the code still has them."""

    def thread(self, tid, created, resolver="dev", replies=()):
        """Return a resolved thread of a bot finding posted at the given time."""
        comments = [{"databaseId": 11, "body": "**Moderate: Leak**\n\nDetail.",
                     "createdAt": created, "author": {"login": "kodi-review", "__typename": "Bot"}}]
        comments += [{"databaseId": 12, "body": body, "createdAt": created,
                      "author": {"login": login, "__typename": kind}}
                     for login, kind, body in replies]
        return {"id": tid, "isResolved": True, "path": "a.cpp", "line": 3,
                "resolvedBy": {"login": resolver}, "comments": {"nodes": comments}}

    def standing(self, **extra):
        """Return a rechecked Moderate finding the PR author resolved, as it stands."""
        return dict({"id": "T1", "comment": 11, "finding": "**Moderate: Leak**",
                     "status": "resolved", "recheck": True, "team": False, "asked": False,
                     "severity": "Moderate", "explained": False,
                     "reason": "The buffer is still never freed."}, **extra)

    def test_only_findings_posted_since_the_cutoff_are_rechecked(self):
        """A resolve settles an older finding; a newer one notes who resolved it and if asked."""
        old, new = "2026-11-30T00:00:00Z", review.RECHECK_FROM
        asked = [("kodi-review", "Bot", f"{review.STANDS_MARKER}\nIt still stands.")]
        found = review.earlier_findings([self.thread("T1", old), self.thread("T2", new),
                                         self.thread("T3", new, resolver="lead", replies=asked)],
                                        author="dev")
        self.assertNotIn("recheck", found[0])
        self.assertEqual([(f["resolved_by"], f["team"], f["asked"]) for f in found[1:]],
                         [("dev", False, False), ("lead", True, True)])
        team_pr = review.earlier_findings([self.thread("T2", new)], "dev", author_team=True)
        self.assertTrue(team_pr[0]["team"])

    def test_stands_maps_onto_rechecked_unfixed_findings(self):
        """Only a rechecked finding not marked fixed stands, its reason ending in a full stop."""
        prior = [{"id": "T1", "comment": 11, "finding": "**Moderate: Leak**", "recheck": True},
                 {"id": "T2", "comment": 12, "finding": "**Minor: Name**", "recheck": True},
                 {"id": "T3", "comment": 13, "finding": "**Minor: Open**", "status": "open"}]
        result = {"stands": [{"id": tid, "reason": "Still leaks", "explained": True}
                             for tid in ("T1", "T2", "T3", "T9")]}
        standing = review.standing_findings(prior, result, ["T2"])
        self.assertEqual([(f["id"], f["severity"], f["reason"], f["explained"]) for f in standing],
                         [("T1", "Moderate", "Still leaks.", True)])

    def test_one_fresh_serious_or_moderate_finding_gets_a_reply(self):
        """An author's resolve gets a reopen text, a team member's the accept text; else none."""
        reason = "The buffer is still never freed."
        with mock.patch.dict(os.environ, {"CAN_RESOLVE": "true"}):
            reply = review.standing_reply([self.standing(), self.standing(id="T2",
                                                                          severity="Minor")])
            self.assertEqual(reply and (reply[0]["id"], reply[1]), ("T1", review.STANDS_REOPENED
                             .format(review.STANDS_UNSEEN.format(reason))))
            for team, text in ((False, review.STANDS_EXPLAINED), (True, review.STANDS_TEAM)):
                reply = review.standing_reply([self.standing(team=team, explained=True)])
                self.assertEqual(reply and reply[1],
                                 text.format(review.STANDS_ANSWERED.format(reason)))
            for standing in ([self.standing(severity="Minor")], [self.standing(asked=True)],
                             [self.standing(), self.standing(id="T2")], []):
                self.assertIsNone(review.standing_reply(standing))
        with mock.patch.dict(os.environ, {"CAN_RESOLVE": "false"}):
            self.assertIsNone(review.standing_reply([self.standing()]))
            self.assertIsNotNone(review.standing_reply([self.standing(team=True)]))

    def test_reply_queues_only_an_authors_thread_to_reopen(self):
        """The reply goes in the thread; only a thread the author resolved is queued to reopen."""
        for team, queued in ((False, ["T1"]), (True, None)):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                    mock.patch.object(review, "request") as request, \
                    mock.patch.dict(os.environ, {"FORK_PR": "7"}):
                review.post_standing_reply(self.standing(team=team), "Body")
                path = Path(tmp) / "reopen.json"
                self.assertEqual(json.loads(path.read_text()) if path.exists() else None, queued)
            request.assert_called_once_with(
                "POST", f"/repos/{review.REPO}/pulls/7/comments/11/replies", {"body": "Body"})

    def test_post_counts_a_standing_finding_links_it_and_replies(self):
        """A standing finding counts in the verdict, is linked in the summary and gets the reply."""
        prior = [{"id": "T1", "comment": 11, "finding": "**Moderate: Leak in [PR 30999]"
                  "(https://redirect.github.com/xbmc/xbmc/pull/30999)**", "status": "resolved",
                  "recheck": True, "team": False, "asked": False}]
        result = dict(RESULT, stands=[{"id": "T1", "reason": "Still leaks.", "explained": False}])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "summary_comments", return_value=[]), \
                mock.patch.object(review, "changed_files", return_value=[]), \
                mock.patch.object(review, "load_prior", return_value=prior), \
                mock.patch.object(review, "pr_threads", return_value=[]), \
                mock.patch.object(review, "request", return_value={}) as request, \
                mock.patch.dict(os.environ, {"HEAD_SHA": "b" * 40, "FORK_PR": "7",
                                             "CAN_RESOLVE": "true",
                                             "RESULT": json.dumps(result)}):
            review.cmd_post()
            queued = json.loads((Path(tmp) / "reopen.json").read_text())
        reply = review.STANDS_REOPENED.format(review.STANDS_UNSEEN.format("Still leaks."))
        self.assertIn(("POST", f"/repos/{review.REPO}/pulls/7/comments/11/replies",
                       {"body": reply}), [c.args for c in request.call_args_list])
        self.assertEqual(queued, ["T1"])
        body = request.call_args.args[2]["body"]
        self.assertIn("### Needs more work · 1 problem (Moderate)", body)
        link = f"https://redirect.github.com/{review.REPO}/pull/7#discussion_r11"
        self.assertIn(review.STANDING_ONE.format(f"[Moderate: Leak in PR 30999]({link})"), body)

    def test_several_standing_findings_are_listed_under_one_line(self):
        """Two standing findings get the plural line with one item each."""
        lines = review.status_lines({"standing": ["[A](a)", "[B](b)"]}, RESULT)
        self.assertEqual(lines[0], review.STANDING_MANY + "\n  - [A](a)\n  - [B](b)")

    SUMMARY = ("<!-- kodi-review sha=" + "a" * 40 + " -->\n### Needs more work · 1 problem "
               "(Moderate)\nIt leaks.\n\n**Next:** The author frees it.\n\n---\n\n"
               "**Where it stands**\n- **Earlier findings:** 1 still open\n"
               "- **Test builds:** passing\n\n<sub>Reviewed up to aaaaaaaaaaaa</sub>")

    def test_only_named_findings_closed_without_a_reply_are_checked(self):
        """A replied, reopened, settled, older or unnamed finding is left out."""
        new = review.RECHECK_FROM
        opened = dict(self.thread("T4", new), isResolved=False)
        fixed = self.thread("T5", new)
        fixed["comments"]["nodes"][0]["body"] = "**Fixed in `abc`.**\n\n**Moderate: Leak**"
        found = review.earlier_findings([
            self.thread("T1", new), self.thread("T2", new, replies=[("dev", "User", "No.")]),
            self.thread("T3", "2026-11-30T00:00:00Z"), opened, fixed,
            self.thread("T6", new, replies=[("kodi-review", "Bot", review.STANDS_MARKER)])], "dev")
        for named, ids in (("review/11 review/12", ["T1", "T6"]), ("review/12", []), ("", [])):
            with mock.patch.dict(os.environ, {"COMMENT": named}):
                self.assertEqual([f["id"] for f in review.closed_silently(found)], ids)

    def test_a_closed_finding_with_a_review_due_is_left_to_it(self):
        """The check skips if code waits for its review, a label stops it or no finding is left."""
        closed = [self.thread("T1", review.RECHECK_FROM)]
        for threads, due, label, skipped in ((closed, True, "", True), ([], False, "", True),
                                             (closed, False, "Don't merge", True),
                                             (closed, False, "", False)):
            with self.subTest(due=due, label=label), \
                    mock.patch.object(review, "review_threads", return_value=threads), \
                    mock.patch.object(review, "request", return_value={}), \
                    mock.patch.object(review, "stop_label", return_value=label), \
                    mock.patch.object(review, "review_follows", return_value=due), \
                    mock.patch.dict(os.environ, {"MODE": "closed", "SOURCE": "closed",
                                                 "COMMENT": "review/11", "FORK_PR": "7"}):
                if skipped:
                    with self.assertRaises(SystemExit) as stop:
                        review.cmd_trigger()
                    self.assertEqual(stop.exception.code, review.SKIP_EXIT)
                else:
                    review.cmd_trigger()

    def closed_check(self, **given):
        """Return what the prep step prints for a closed finding and the file it writes."""
        prior = [self.standing(replied=False, resolved_by="dev", message="message" in given)]
        facts = {"number": 7, "title": "New", "body": "Text now."}
        said = [{"created_at": "2026-12-21T19:00:00Z", "user": {"type": "Bot"},
                 "body": self.SUMMARY + given.get("summary", "")}, *given.get("said", [])]
        pull = {"userContentEdits": {"nodes": given.get("edits", [])},
                "timelineItems": {"nodes": given.get("renames", [])}}
        printed = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "load_prior", return_value=prior), \
                mock.patch.object(review, "load_facts", return_value=facts), \
                mock.patch.object(review, "upstream_comments", return_value=said), \
                mock.patch.object(review, "graphql", return_value={
                    "repository": {"pullRequest": pull}}), \
                mock.patch.object(review, "reworded_since", return_value="reworded" in given), \
                mock.patch.dict(os.environ, {"COMMENT": "review/11"}), \
                contextlib.redirect_stdout(printed):
            review.cmd_closed()
            return printed.getvalue().strip(), json.loads((Path(tmp) / "closed.json").read_text())

    def test_the_model_checks_a_closed_finding_only_when_a_text_changed(self):
        """A title, description, flagged message or closer's comment since the review brings it."""
        day = "2026-12-{}T10:00:00Z".format
        before, after = day(20), day(22)
        old = {"editedAt": before, "diff": "Text now."}
        dev = {"login": "dev", "type": "User"}
        note = {"user": dev, "created_at": after, "body": "It's on purpose."}
        for changed, extra in (
                ("", {}), ("", {"edits": [old]}),
                ("", {"renames": [{"createdAt": before, "previousTitle": "Old"}]}),
                ("", {"said": [dict(note, created_at=before), dict(note, path="a.cpp"),
                               dict(note, user=dict(dev, login="other"))]}),
                ("", {"reworded": True}), ("", {"message": True}),
                ("check", {"message": True, "reworded": True}), ("check", {"said": [note]}),
                ("check", {"edits": [dict(old, diff="Text."), dict(old, editedAt=after)]}),
                ("check", {"renames": [{"createdAt": after, "previousTitle": "Old"}]}),
                ("check", {"summary": f"\n- {review.DESCRIPTION_TEXT}\n"})):
            with self.subTest(**extra):
                self.assertEqual(self.closed_check(**extra)[0], changed)
        _, kept = self.closed_check(edits=[dict(old, diff="Text."), dict(old, editedAt=after)],
                                    renames=[{"createdAt": after, "previousTitle": "Old"},
                                             {"createdAt": day(23), "previousTitle": "Middle"}])
        self.assertEqual(kept["before"], {"title": "Old", "body": "Text."})
        self.assertEqual([f["id"] for f in kept["findings"]], ["T1"])

    def settle_closed(self, result=None, skip="", severity="Moderate", resolver="dev", count=1):
        """Settle closed findings; return the calls sent to GitHub and the queues left on disk."""
        threads = []
        for n in range(count):
            thread = self.thread(f"T{n}", review.RECHECK_FROM, resolver=resolver)
            thread["comments"]["nodes"][0] |= {"databaseId": 11 + n,
                                               "body": f"**{severity}: Leak {n}**\n\nDetail."}
            threads.append(thread)
        asked = [dict(f, team=resolver != "dev")
                 for f in review.earlier_findings(threads, "dev")]
        summary = {"id": 5, "body": self.SUMMARY, "created_at": review.RECHECK_FROM}
        env = {"COMMENT": " ".join(f"review/{11 + n}" for n in range(count)), "FORK_PR": "7",
               "HEAD_SHA": "b" * 40, "CAN_RESOLVE": "true", "SKIP": skip,
               "RESULT": json.dumps(result)}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "pr_threads", return_value=threads), \
                mock.patch.object(review, "summary_comments", return_value=[summary]), \
                mock.patch.object(review, "request", return_value={
                    "body": f"**{severity}: Leak 0**\n\nDetail."}) as request, \
                mock.patch.dict(os.environ, env), \
                contextlib.redirect_stdout(io.StringIO()):
            (Path(tmp) / "closed.json").write_text(json.dumps({"findings": asked}))
            review.cmd_settle_closed()
            queues = {name: sorted(review.queued_ids(f"{name}.json"))
                      for name in ("resolve", "reopen")}
        return [c.args for c in request.call_args_list if c.args[0] != "GET"], queues

    def test_an_unchanged_closed_finding_stands_with_no_model(self):
        """A lone Moderate one gets a reply, the author's also a reopen; every one is listed."""
        link = f"https://redirect.github.com/{review.REPO}/pull/7#discussion_r"
        lead = review.STANDS_UNSEEN.format(review.STANDS_UNCHANGED)
        for resolver, text, reopen in (("dev", review.STANDS_REOPENED, ["T0"]),
                                       ("lead", review.STANDS_TEAM, [])):
            calls, queues = self.settle_closed(skip="unchanged", resolver=resolver)
            self.assertEqual(calls[0], ("POST", f"/repos/{review.REPO}/pulls/7/comments/11/replies",
                                        {"body": text.format(lead)}))
            self.assertEqual(queues, {"resolve": [], "reopen": reopen})
            self.assertIn("- **Earlier findings:** 1 still open\n- "
                          + review.STANDING_ONE.format(f"[Moderate: Leak 0]({link}11)")
                          + "\n- **Test builds:** passing\n", calls[1][2]["body"])
        for severity, count in (("Minor", 1), ("Moderate", 2)):
            calls, queues = self.settle_closed(skip="unchanged", severity=severity, count=count)
            self.assertEqual(([c[0] for c in calls], queues["reopen"]), (["PATCH"], []))
        self.assertIn(f"\n  - [Moderate: Leak 0]({link}11)\n  - [Moderate: Leak 1]({link}12)\n",
                      calls[0][2]["body"])

    def test_a_checked_closed_finding_settles_or_stands(self):
        """Fixed and withdrawn mark the finding, standing lists it, no result does nothing."""
        none = {"fixed": [], "withdrawn": [], "stands": []}
        for found, note in (({"fixed": ["T0", "T9"]}, review.FIXED_NOTE.format("b" * 12)),
                            ({"withdrawn": [{"id": "T0", "reason": "The description names it"}]},
                             review.WITHDRAWN_NOTE.format("The description names it."))):
            calls, queues = self.settle_closed(none | found)
            self.assertEqual([c[:2] for c in calls],
                             [("PATCH", f"/repos/{review.REPO}/pulls/comments/11")])
            self.assertTrue(calls[0][2]["body"].startswith(note))
            self.assertEqual(queues, {"resolve": [11], "reopen": []})
        stands = none | {"stands": [{"id": "T0", "reason": "The title still says it.",
                                     "explained": False}]}
        calls, _ = self.settle_closed(stands, severity="Minor")
        self.assertIn("**Resolved, still standing:** [Minor: Leak 0]", calls[0][2]["body"])
        for unfinished in (None, none, {"queued": True}, {"withheld": True}):
            self.assertEqual(self.settle_closed(unfinished)[0], [])

    def test_a_standing_line_gains_and_loses_findings(self):
        """Each finding is on the line once, and the line goes with its last one."""
        first, second = (f"[Minor: F{n}](https://x/pull/7#discussion_r{n})" for n in (1, 12))
        one = review.with_standing(self.SUMMARY, [first])
        both = review.with_standing(one, [first, second])
        self.assertIn(f"- {review.STANDING_MANY}\n  - {first}\n  - {second}\n- **Test", both)
        self.assertEqual(review.with_standing(both, settled=[{"comment": 12}]), one)
        self.assertEqual(review.with_standing(both, settled=[{"comment": 2}]), both)
        self.assertEqual(review.with_standing(one, settled=[{"comment": 1}]), self.SUMMARY)
        with mock.patch.dict(os.environ, {"FORK_PR": "7"}), \
                mock.patch.object(review, "code_unchanged", return_value=True):
            done = review.refreshed_settled(one.replace("(Moderate)", "(Minor)"), [
                {"comment": 1, "finding": "**Minor: F1**", "older": True, "status": "fixed"}])
        self.assertNotIn("still standing", done)
        self.assertIn("### Ready to merge\n", done)

    def test_resolve_step_reopens_only_the_queued_resolved_thread(self):
        """A queued thread is reopened when resolved; an unqueued or open one is left alone."""
        threads = [{"id": tid, "isResolved": resolved, "comments": {"nodes": [
            {"databaseId": comment, "body": "**Moderate: Leak**",
             "author": {"login": "kodi-review", "__typename": "Bot"}}]}}
                   for tid, comment, resolved in (("T1", 1, True), ("T2", 2, True),
                                                  ("T3", 3, False))]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(review, "RUN_DIR", Path(tmp)), \
                mock.patch.object(review, "review_threads", return_value=threads), \
                mock.patch.object(review, "graphql") as gql:
            (Path(tmp) / "reopen.json").write_text(json.dumps(["T1", "T3"]))
            review.cmd_resolve()
        self.assertEqual([(c.args[0], c.kwargs["id"]) for c in gql.call_args_list],
                         [(review.UNRESOLVE_MUTATION, "T1")])
