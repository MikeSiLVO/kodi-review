"""Offline tests for the add-on check comment: steps, box, squash help, folds and its size limit."""

import re
import unittest

import review
import steps

RULES = {"addon.schema": {"fix": "Correct these parts of addon.xml", "why": "Not accepted."},
         "strings.missing-id": {"fix": "Add the missing texts", "why": "They show empty.",
                                "shows": "subject"},
         "files.git": {"fix": "Delete the git files", "why": "They don't belong.",
                       "shows": "places"},
         "art.size": {"fix": "Resize these images", "shows": "fact"},
         "deps.unavailable": {"fix": "Submit the missing add-on first", "shows": "subject"},
         "py.print": {"description": "print() used"}}


def row(rule, severity="error", message="Bad", file="addon.xml", line=3, **changes):
    """Return a new finding of kdk's, changed as given."""
    return {"check": "Kodi Repo", "rule": rule, "subject": "", "severity": severity,
            "file": file, "line": line, "message": message, "muted": False, "reason": "",
            "status": "new", "count": 1, **changes}


def pull_row(rule, message="Bad", severity="error"):
    """Return a finding on the pull request itself."""
    return review.bot_row("Pull request", rule, severity, message)


def facts(rows=(), pull=(), addon=None, **changes):
    """Return a check's facts for a new add-on with the findings, changed as given."""
    result = {"id": "script.test", "version": "1.2.0", "provider": "someone",
              "folder": "script.test", "release": "omega", "kdk": "3.6.0+abc1234", "notices": [],
              "new": True, "from_branch": None, "base_facts": None, "rows": list(rows),
              "there": [], **(addon or {})}
    return {"branch": "omega", "head": "a" * 40, "base": "b" * 40, "checked": "`aaaaaaaaaaaa`",
            "commits": 3, "source": {"branch": "fix", "fork": "dev/repo-scripts"},
            "pull": list(pull), "addons": [result], "rules": RULES, "run": "https://run",
            **changes}


SQUASH = pull_row("pr.single-commit", "The pull request has 3 commits")
MERGE = pull_row("pr.merge-commit", "A commit is a merge commit")


class StepTests(unittest.TestCase):
    """Errors as numbered steps in the order to fix them."""

    def numbered(self, text):
        """Return the comment's steps, each without its number's dot."""
        return re.findall(r"^(\d+)\. \*\*(.+?)\.\*\*", text, re.M)

    def test_order(self):
        """What stops a submission comes first, then addon.xml by line, files, texts, code, git."""
        text = steps.addon_text(facts(
            [row("py.print"), row("strings.missing-id"), row("files.git"),
             row("license.spdx", line=9), row("addon.schema", line=20), row("deps.unavailable")],
            [SQUASH, pull_row("pr.one-addon"), MERGE]))
        self.assertEqual([step for _, step in self.numbered(text)],
                         ["Submit the missing add-on first",
                          "Keep the pull request to one add-on folder", "license.spdx",
                          "Correct these parts of addon.xml", "Delete the git files",
                          "Add the missing texts", "print() used",
                          "Squash the commits into one, last"])
        self.assertIn("### Add-on check: 8 errors to fix\n\n`script.test` 1.2.0, a new add-on · "
                      "Kodi 21 (Omega)\n", text)
        self.assertIn("> [!CAUTION]\n> **Start with step 1.** Kodi users can't get this version "
                      "until it is done.\n", text)
        self.assertIn("You can do the other steps meanwhile.", text)

    def test_one_error(self):
        """A single error has no number; the line above it says what to do."""
        text = steps.addon_text(facts([row("files.git", file=".gitignore", line=0)]))
        self.assertIn("### Add-on check: 1 error to fix\n", text)
        self.assertIn("**Next:** Fix the error below.\n\n**Delete the git files.** They don't "
                      "belong.<br>`.gitignore` · `files.git`\n\n##\n\n> <sub>", text)

    def test_next_line(self):
        """It names the squash and the warnings where there are any."""
        warned = row("py.print", "warning")
        for rows, pull, said in (
                ([row("files.git")], [SQUASH], "Do the steps in order and squash the commits last"),
                ([row("files.git"), warned], [SQUASH], "Do the steps in order, squash the commits "
                                                       "last, then look through the warning"),
                ([warned, row("files.git", "warning")], [SQUASH],
                 "Squash the 3 commits into one, then look through the warnings"),
                ([row("files.git"), row("addon.schema")], [], "Do the steps in order")):
            self.assertIn(f"**Next:** {said}.\n", steps.addon_text(facts(rows, pull)))
        self.assertIn("**Next:** Replace the merge commit.\n",
                      steps.addon_text(facts(pull=[MERGE], commits=1)))

    def test_box_warns_that_the_list_can_change(self):
        """A wrong branch, repo or addon.xml can change the rest, a version can't."""
        base = pull_row("pr.base-branch", "No Kodi release installs from 'master'")
        version = row("addon.version-not-higher")
        for rows, pull, said in (
                ([version, row("deps.unavailable")], [base], "**Start with steps 1 to 3.** Kodi "
                 "users can't get this version until they are done. Step 1 can also change"),
                ([version, row("deps.unavailable"), row("files.git")], [],
                 "**Start with steps 1 and 2.** Kodi users can't get this version until they are "
                 "done.\n"),
                ([version], [], "**Kodi users can't get this version until this is done.**\n")):
            self.assertIn(f"> [!CAUTION]\n> {said}", steps.addon_text(facts(rows, pull)))
        self.assertNotIn("CAUTION", steps.addon_text(facts([row("files.git")])))
        self.assertNotIn("CAUTION", steps.addon_text(facts([row("deps.unavailable", "warning")])))

    def test_box_names_bundled_libraries(self):
        """The box counts the files, links each library and shows an odd name as plain code."""
        def box(*entries):
            """Return the comment of an add-on that bundles the given folders and libraries."""
            held = [{"folder": folder, "files": n, "names": names} for folder, n, names in entries]
            return steps.addon_text(facts(addon={"libraries": held}))
        link = "https://osv.dev/list?q={}&ecosystem=PyPI"
        self.assertIn(
            "Kodi 21 (Omega)\n\n> [!WARNING]\n> **Bundled libraries, not reviewed**\n>\n"
            "> `lib/vendor/` (96 files) looks like third-party code, so I didn't review it. "
            "Libraries are usually submitted as their own `script.module` add-ons, which this one "
            "then imports. A maintainer decides whether these can stay.\n>\n"
            f"> Look up known security problems: [js2py]({link.format('js2py')}) · "
            f"[yaml]({link.format('pyyaml')})\n\n",
            box(("lib/vendor/", 96, ["yaml", "js2py"])))
        one = box(("lib/six/", 1, ["six"]))
        self.assertIn("**Bundled library, not reviewed**", one)
        self.assertIn("`lib/six/` (1 file) looks like", one)
        self.assertIn("whether it can stay", one)
        self.assertIn("`a/` (1 file), `b/` (2 files) and `c/` (3 files) look like third-party "
                      "code, so I didn't review them.",
                      box(("a/", 1, ["a"]), ("b/", 2, ["b"]), ("c/", 3, ["c"])))
        self.assertIn("security problems: `x](https://bad)`\n",
                      box(("lib/x/", 1, ["x](https://bad)"])))
        self.assertIn(" · 2 more\n", box(("lib/", 9, [f"m{i}" for i in range(10)])))
        self.assertNotIn("WARNING", steps.addon_text(facts()))

    def test_schema_step_covers_the_english_text(self):
        """A wrong en_GB code found by both rules is said to need one change."""
        both = [row("addon.schema", line=5), row("addon.schema", line=6),
                row("addon.lang-en-gb", line=6)]
        self.assertIn("Writing `en_GB` in step 1 fixes this too.", steps.addon_text(facts(both)))
        both[2]["line"] = 7
        self.assertNotIn("fixes this too", steps.addon_text(facts(both)))


class EntryTests(unittest.TestCase):
    """What an entry prints of its findings and where it links."""

    def text(self, *rows):
        """Return the comment's part between the Next line and the footer."""
        text = steps.addon_text(facts(rows))
        return text.split("below.\n\n", 1)[1].split("\n\n##\n\n> <sub>", 1)[0]

    def test_one_place(self):
        """A lone finding's message is a sentence, its names in code and its line linked."""
        page = f"https://github.com/{review.REPO}/blob/{'a' * 40}/script.test"
        self.assertEqual(self.text(row("addon.schema", message="xbmc.foo is 'x' in a.py; drop it",
                                       file="lib/a b.py", line=7)),
                         "**Correct these parts of addon.xml.** `xbmc.foo` is `x` in `a.py`; drop "
                         f"it. Not accepted.<br>`lib/a b.py` [7]({page}/lib/a%20b.py#L7) · "
                         "`addon.schema`")

    def test_names_as_code(self):
        """A subject is code where it stands alone, chained calls and apostrophes stay whole."""
        for subject, message, said in (
                ("GPL-2.0", "GPL-2.0 is now GPL-2.0-only", "`GPL-2.0` is now GPL-2.0-only"),
                ("xbmc.gui", "Needs xbmc.gui.", "Needs `xbmc.gui`"),
                ("", "Use Addon().getSettings()", "Use `Addon().getSettings()`"),
                ("id", "eval's id is <b> & 'a'", "eval's id is `<b>` &amp; `a`")):
            self.assertEqual(steps.prose(message, subject), said)

    def test_shows(self):
        """A rule says whether its places, a finding's name or its first clause is enough."""
        self.assertIn("**Resize these images.** Icon is 10x10.<br>`icon.png` · `art.size`",
                      self.text(row("art.size", message="Icon is 10x10; use 256x256",
                                    file="icon.png", line=0)))
        self.assertIn("They show empty.<br>`30900` · `addon.xml` [3](",
                      self.text(row("strings.missing-id", subject="30900")))
        self.assertIn("They don't belong.<br>`addon.xml` [3](", self.text(row("files.git")))

    def test_few_different_findings_are_bullets(self):
        """Up to six findings with their own texts get a line each, those alike share one."""
        text = self.text(*(row("strings.missing-id", subject=s, line=n)
                           for s, n in (("1", 1), ("2", 2), ("1", 9))))
        self.assertEqual([re.sub(r"\(http\S+\)", "", line) for line in text.splitlines()],
                         ["**Add the missing texts.** They show empty.<br>`strings.missing-id`",
                          "- `1` · `addon.xml` [1], [9]", "- `2` · `addon.xml` [2]"])

    def test_long_lists_fold_with_every_place(self):
        """More places go in a code block by file and line, nothing cut, backticks replaced."""
        text = self.text(*(row("strings.missing-id", subject=f"3{n}`\n x", line=n, file=f)
                           for f in ("b.xml", "a.xml") for n in range(98, 103)))
        self.assertIn("<details><summary>10 places</summary>\n\n```text\na.xml\n"
                      "   98  398' x\n   99  399' x\n  100  3100' x\n", text)
        self.assertEqual(text.count("' x"), 10)
        alike = self.text(*(row("files.git", line=n) for n in range(1, 40)))
        self.assertIn("```text\naddon.xml\n  1, 2, 3, 4,", alike)
        self.assertIn("38, 39\n```", alike)
        bare = self.text(*(row("files.git", file=f"{n}.pyc", line=0) for n in range(7)))
        self.assertIn("```text\n0.pyc\n1.pyc\n", bare)

    def test_no_place_for_the_whole_add_on(self):
        """A finding on the add-on's root shows its rule id alone."""
        for file in ("", "."):
            self.assertTrue(self.text(row("files.git", file=file, line=0)).endswith(
                "They don't belong.<br>`files.git`"))

    def test_a_row_of_many_language_files(self):
        """A finding grouped over files lists each of them."""
        text = self.text(row("files.git", files=["de.po", "fr.po"], lines=[4, 0]))
        self.assertRegex(text, r"`de.po` \[4\]\(\S+\), `fr.po` · `files.git`")

    def test_a_pull_request_that_submits_what_is_missing(self):
        """The open pull request with the missing add-on is named after the reason, linked."""
        text = self.text(row("deps.unavailable", subject="script.x", message="No; PR 3007 has it",
                             note="PR 3007 submits script.x 1.0 to omega"))
        self.assertIn("**Submit the missing add-on first.** PR 3007 submits `script.x` 1.0 to "
                      "omega.<br>`script.x` · ", text)
        self.assertIn("[PR 3007](https://redirect.github.com/", review.unlinked(text))

    def test_unknown_rule(self):
        """A rule kdk gave no texts for goes by its description or id, with the whole message."""
        self.assertIn("**print() used.** Bad; go.<br>", self.text(row("py.print",
                                                                     message="Bad; go")))
        self.assertIn("**x\\_y.** Bad.<br>", self.text(row("x_y")))


class SquashTests(unittest.TestCase):
    """The squash step's commands and its help for GitHub Desktop and the website."""

    COMMANDS = ("```bash\ngit pull --no-rebase --no-edit\ngit reset --soft bbbbbbbbbbbb\n"
                'git commit -m "[script.test] 1.2.0"\ngit push --force-with-lease\n```')

    def test_commands(self):
        """They start from the merge base on the author's branch and hold for later commits."""
        text = steps.addon_text(facts(pull=[SQUASH]))
        self.assertIn("**Squash the commits into one.** The pull request has 3 commits; an add-on "
                      "update is one commit. Commit your other fixes first, then run this on your "
                      f"branch, `fix`:\n\n{self.COMMANDS}\n\nIf you add commits later, run the "
                      "same lines again.<br>`pr.single-commit`\n\n<details><summary>With GitHub "
                      "Desktop, or if you only used the website</summary>", text)
        self.assertIn("select your 3 commits with Shift, right-click one and choose **Squash 3 "
                      "commits…**. Enter `[script.test] 1.2.0` as the summary", text)
        self.assertIn("  git clone --single-branch --branch fix "
                      "https://github.com/dev/repo-scripts.git\n  cd repo-scripts\n", text)

    def test_inside_the_list(self):
        """As a step its lines are indented under the number."""
        text = steps.addon_text(facts([row("files.git")], [SQUASH]))
        self.assertIn(self.COMMANDS.replace("\n", "\n   "), text)
        self.assertIn("\n   <details><summary>With GitHub Desktop", text)

    def test_merge_commit(self):
        """One step covers both commit errors; GitHub Desktop can't do this one."""
        text = steps.addon_text(facts(pull=[SQUASH, MERGE]))
        self.assertIn("### Add-on check: 1 error to fix", text)
        self.assertIn("has 3 commits, one of them a merge; an add-on", text)
        self.assertIn("same lines again.<br>`pr.single-commit` · `pr.merge-commit`", text)
        self.assertIn("**GitHub Desktop:** it can't squash when one of the commits is a merge.",
                      text)
        alone = steps.addon_text(facts(pull=[MERGE], commits=1))
        self.assertIn("**Replace the merge commit.** An add-on update", alone)
        self.assertIn(self.COMMANDS, alone)

    def test_no_commands_for_the_wrong_branch_or_repo(self):
        """Nothing to run shows while the pull request has to move."""
        base = pull_row("pr.base-branch", "No")
        text = steps.addon_text(facts(pull=[base, SQUASH], branch="master"))
        self.assertIn("so they show here once step 1 is done.<br>`pr.single-commit`", text)
        self.assertNotIn("git ", text)
        self.assertNotIn("git ", steps.addon_text(facts(pull=[pull_row("pr.wrong-repo"), SQUASH])))

    def test_version_to_raise(self):
        """After a refused version, the author is told to put the new one in the commit line."""
        text = steps.addon_text(facts([row("addon.version-not-higher")], [SQUASH]))
        self.assertIn("first, put your new version number in the third line, then run", text)

    def test_odd_names_stay_out_of_the_commands(self):
        """An id, version or branch a shell would act on is replaced or quoted."""
        odd = {"id": 'x"; rm -rf ~; "', "version": "1.0"}
        text = steps.addon_text(facts(pull=[SQUASH], addon=odd,
                                      source={"branch": "a;$(id)", "fork": "dev/r"}))
        self.assertIn('git commit -m "[<id>] <version>"', text)
        self.assertIn("--branch 'a;$(id)' https://github.com/dev/r.git", text)
        gone = steps.addon_text(facts(pull=[SQUASH], source={"branch": "", "fork": ""}))
        self.assertIn("then run this on your branch:\n", gone)
        self.assertNotIn("Only the website", gone)

    def test_the_commit_subject_is_covered(self):
        """A commit subject's warning is left out, comment and counts, beside a squash."""
        subject = pull_row("pr.commit-subject", "It is 'x'", "warning")
        self.assertIn("**Name the commit after the release.** It is `x`.<br>",
                      steps.addon_text(facts(pull=[subject])))
        checked = facts(pull=[subject, SQUASH])
        self.assertNotIn("Name the commit", steps.addon_text(checked))
        self.assertEqual(steps.found_mark(checked),
                         "<!-- kodi-review found error/pr.single-commit=1 -->\n")


class FoldTests(unittest.TestCase):
    """Warnings, hints and everything that isn't new."""

    def test_passed(self):
        """Without errors the title says so, warnings are open and hints closed."""
        text = steps.addon_text(facts([row("py.print", "warning"), row("files.git", "hint")]))
        self.assertTrue(text.startswith("### Add-on check passed\n\n`script.test` 1.2.0, a new "
                                        "add-on · Kodi 21 (Omega)\n\n<details open><summary><b>1 "
                                        "warning</b> · worth a look</summary>\n\n- **print() used"))
        self.assertIn("<details><summary><b>1 hint</b> · optional</summary>", text)
        clean = steps.addon_text(facts())
        self.assertEqual(clean.count("\n\n"), 3)
        self.assertTrue(clean.endswith("\n\n##\n\n> <sub>[kdk 3.6.0+abc1234](https://github.com/"
                                       "MikeSiLVO/kdk/commit/abc1234) · checked "
                                       "`aaaaaaaaaaaa`.</sub>"))

    def test_update(self):
        """An update counts new findings and folds the fixed, muted and older ones."""
        older = [row("strings.missing-id", "warning", subject="3", status="there"),
                 row("files.git", status="there")]
        rows = [row("py.print", status="fixed", count=4),
                row("addon.schema", status="muted", muted=True, reason="mine"),
                row("files.git"), row("py.print", "warning")]
        text = steps.addon_text(facts(rows, addon={"new": False, "there": older,
                                                   "base_facts": {"version": "1.1.0"}}))
        self.assertIn("### Add-on check: 1 new error to fix\n\n`script.test` 1.2.0, an update from "
                      "1.1.0 · Kodi 21 (Omega)\n", text)
        self.assertIn("<details><summary><b>1 new warning</b> · worth a look</summary>", text)
        self.assertIn("<b>1 fixed</b></summary>\n\n- print() used · 4 places · `py.print`\n", text)
        self.assertIn("<b>1 muted by the add-on</b></summary>\n\n- addon.schema · muted as `mine` "
                      "· `addon.schema`\n", text)
        self.assertIn("<b>2 older problems</b> · there before 1.2.0</summary>\n\n**Errors**\n\n- "
                      "**Delete the git files.**", text)
        self.assertIn("\n\n**Warnings**\n\n- **Add the missing texts.**", text)

    def test_copy_of_an_older_branch(self):
        """A submission new to its branch names the version it updates and where from."""
        text = steps.addon_text(facts(addon={
            "new": False, "release": "piers", "from_branch": "omega",
            "base_facts": {"version": "1.1.0"}}, branch="piers"))
        self.assertIn("1.2.0, updates 1.1.0 from Kodi 21 (Omega), new to Kodi 22 (Piers)\n", text)

    def test_merge_notes(self):
        """Notes for whoever merges go in one box, out of the counts, and the summary reads them."""
        rows = [pull_row("addon.new-submitter", "someone did it, in PR 357 ('[a] 1')", "hint"),
                pull_row("addon.mark-removed", "the version is", "hint")]
        checked = facts([row("files.git")], rows)
        text = review.unlinked(steps.addon_text(checked))
        self.assertIn("> [!NOTE]\n> **Before merging**\n> - **New submitter:** someone did it, in "
                      "[PR 357](https://redirect.github.com/", text)
        self.assertIn("> - **Marked broken:** the version is. Check that the reason no longer "
                      "holds.\n\n**Delete", text)
        self.assertNotIn("hint", text)
        comment = {"id": 5, "user": {"type": "Bot"},
                   "body": f"<!-- kodi-review addon sha={'a' * 40}@omega kdk=1 style=a -->\n"
                           f"{steps.found_mark(checked)}{text}"}
        found = review.posted_addon({}, "a" * 40, [comment])
        self.assertEqual((found["counts"], found["errors"], found["notes"]),
                         ({"error": 1}, 1, ["new submitter", "marked broken"]))
        self.assertEqual(review.checked_addon(comment["body"]), "script.test")

    def test_notices(self):
        """What kdk says about its own run is quoted."""
        self.assertIn("\n\n> Skipped `a.py`\n\n",
                      steps.addon_text(facts(addon={"notices": ["Skipped 'a.py'"]})))


class WholeTests(unittest.TestCase):
    """Checks without an add-on, the hidden counts and the size limit."""

    def test_pull_request_alone(self):
        """Without an add-on folder the comment holds the pull request's findings."""
        base = pull_row("pr.base-branch", "No Kodi release installs from 'master'")
        text = steps.addon_text(facts(pull=[base], addons=[], branch="master"))
        self.assertTrue(text.startswith("### Add-on check: 1 error to fix\n\nThe pull request into "
                                        "`master`\n\n> [!CAUTION]\n> **Kodi users"), text)
        self.assertIn("No Kodi release installs from `master`. Click **Edit** next to", text)
        self.assertIn("<sub>no add-on checked · ", text)
        gone = steps.addon_text(facts(pull=[pull_row("pr.removal", "It deletes x; do", "warning")],
                                      addons=[]))
        self.assertTrue(gone.startswith("### Add-on check: no add-on checked\n\nThe pull request "
                                        "into Kodi 21 (Omega)\n\n<details open>"), gone)

    def test_not_checked(self):
        """A check that didn't run gives its reason and no counts."""
        for checked, reason in (({"error": "the pull request targets leia"},
                                 "The pull request targets leia."),
                                ({"addons": [], "pull": []},
                                 "The pull request changes no add-on folder.")):
            self.assertEqual(steps.addon_text(checked),
                             f"### Add-on check: not checked\n\n{reason}")
            self.assertEqual(steps.found_mark(checked), "")

    def test_hidden_counts(self):
        """The hidden line counts new findings per rule, both commit errors as one."""
        checked = facts([row("files.git"), row("files.git"), row("py.print", "hint"),
                         row("py.print", status="fixed")], [SQUASH, MERGE], {"new": False})
        mark = steps.found_mark(checked)
        self.assertEqual(mark, "<!-- kodi-review found new error/files.git=2 "
                               "error/pr.single-commit=2 hint/py.print=1 -->\n")
        prefix, counts = review.found_counts(mark) or ("", {})
        self.assertEqual((prefix, counts), ("new ", {
            ("error", "files.git"): 2, ("error", "pr.single-commit"): 2, ("hint", "py.print"): 1}))
        self.assertEqual(review.noun_counts(mark), {"new error": 2, "new hint": 1})
        self.assertEqual(review.noun_counts(steps.found_mark(facts())), {})

    def test_too_long(self):
        """Over the limit, older lists go to the run's summary first and errors stay."""
        def many(rule, severity, n, **changes):
            """Return findings with long names of their own."""
            return [row(rule, severity, subject=f"{i:05}" + "x" * 200, line=i, **changes)
                    for i in range(n)]
        rows = many("strings.missing-id", "error", 100) + many("strings.missing-id", "hint", 100)
        older = many("strings.missing-id", "error", 150, status="there")
        text = steps.addon_text(facts(rows, addon={"new": False, "there": older}))
        self.assertLessEqual(len(text), steps.COMMENT_LIMIT)
        self.assertIn("150 places, listed in the [run's summary](https://run).", text)
        self.assertEqual(text.count("<summary>100 places</summary>"), 2)
        self.assertTrue(text.endswith("</sub>"))


if __name__ == "__main__":
    unittest.main()
