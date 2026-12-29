"""Offline tests for the type and component labels picked for a pull request."""

import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import labels
import review

FIX, VIDEO, LINUX = "Type: Fix", "Component: Video", "Platform: Linux"
POLISH = "Type: Improvement (v22 new feature polish)"
LISTED = [{"name": name, "description": text} for name, text in (
    (FIX, "fixes an issue"), ("Type: Improvement", None), (POLISH, "v22"),
    ("Type: Backport", None), ("Type: Partial backport", None), ("Type: Breaking change", None),
    ("Type: Student submission", None), (VIDEO, None), (LINUX, None), ("v23 Q*", None))]


def changed(name, lines, status="modified", patch="@@ -1 +1 @@"):
    """Return a changed file as GitHub lists it."""
    return {"filename": name, "status": status, "additions": lines, "deletions": 0,
            "patch": patch}


class PastTests(unittest.TestCase):
    """The component labels of past merges that changed the same files."""

    def test_merges_are_counted_once_from_the_top_files(self):
        """A merge that changed two of the files counts once; unmerged and unlabeled ones don't."""
        def merge(number, *names, merged=True):
            found = {"nodes": [{"name": name} for name in names]}
            return {"associatedPullRequests": {"nodes": [
                {"number": number, "merged": merged, "labels": found}]}}
        top = [merge(1, VIDEO, LINUX), merge(2, VIDEO), merge(5, FIX),
               merge(6, "Component: PVR", merged=False)]
        rest = [merge(1, VIDEO, LINUX), merge(3, "Component: Audio")]
        files = [changed("b.cpp", 5), changed("new.cpp", 500, "added"), changed("a.cpp", 100)]
        with mock.patch.object(labels, "graphql", return_value={"repository": {"object": {
                "p0": {"nodes": top}, "p1": {"nodes": rest}}}}) as query:
            tally, merges = labels.past_areas({"base": {"ref": "master"}}, files)
        self.assertEqual((tally, merges),
                         (Counter({VIDEO: 2, LINUX: 1, "Component: Audio": 1}), 3))
        asked = query.call_args.kwargs
        self.assertEqual([asked["ref"], asked["p0"], asked["p1"], "p2" in asked],
                         ["master", "a.cpp", "b.cpp", False])

    def test_two_thirds_of_five_merges_agree(self):
        """A label needs two-thirds of the merges, and there must be five."""
        self.assertEqual(labels.agreed_areas(Counter({VIDEO: 4, LINUX: 3}), 5), [VIDEO])
        self.assertEqual(labels.agreed_areas(Counter({VIDEO: 4}), 4), [])


class AskTests(unittest.TestCase):
    """What is settled without a model, and what the model is asked."""

    def ask(self, have=(), summary="", agreed=(), files=None, original=None, base="master"):
        """Return labels.json, the schema and labels.md that a pull request leads to."""
        pr = {"number": 7, "title": "Fix it", "body": "Before.<!-- hidden -->",
              "base": {"ref": base}, "labels": [{"name": name} for name in have]}
        master = original and {"labels": [{"name": name} for name in original]}
        files = files or [changed("a.cpp", 1)]
        past = (Counter({name: 5 for name in agreed} or {VIDEO: 1, LINUX: 2, "x": 2}), 5)
        with tempfile.TemporaryDirectory() as folder:
            run, output = Path(folder, "run"), Path(folder, "output")
            output.touch()
            with mock.patch.dict(os.environ, FORK_PR="7", GITHUB_OUTPUT=str(output)), \
                    mock.patch.multiple(
                        labels, RUN_DIR=run, request=lambda *_: pr, paged=lambda _: LISTED,
                        changed_files=lambda: files, past_areas=lambda *_: past,
                        find_original=lambda _: master,
                        finished_summary=lambda: summary and {"body": summary}), \
                    mock.patch("builtins.print"):
                labels.cmd_ask()
            schema = output.read_text().removeprefix("schema=")
            picks, question = (Path(run, name).read_text() if Path(run, name).exists() else ""
                               for name in ("labels.json", "labels.md"))
        return (json.loads(picks or "null"), json.loads(schema or "{}").get("properties", {}),
                question)

    def test_nothing_is_asked_when_both_are_set(self):
        """A pull request with a type and a platform label gets no picks and no question."""
        self.assertEqual(self.ask([POLISH, LINUX]), (None, {}, ""))

    def test_only_what_is_missing_is_asked(self):
        """Each kind is asked about on its own, and agreeing merges settle the component."""
        picks, asked, text = self.ask([FIX])
        self.assertEqual((picks, list(asked)), ({"areas": []}, ["areas"]))
        self.assertIn("Of 5 merges that changed these files: ", text)
        self.assertIn("`Component: Video` on 1", text)
        picks, asked, text = self.ask(agreed=[VIDEO])
        self.assertEqual((picks["areas"], list(asked)), ([VIDEO], ["type"]))
        self.assertNotIn("Past merges", text)
        self.assertEqual(self.ask([FIX], agreed=[VIDEO])[1:], ({}, ""))

    def test_the_last_summary_answers_first(self):
        """Labels the last summary suggested stand, and a lone breaking change is no type."""
        line = "- **Labels:** suggest `{}`, `Component: Video`; missing version\n"
        picks, asked, _ = self.ask(summary=line.format(FIX))
        self.assertEqual((picks, asked), ({"type": [FIX], "areas": [VIDEO]}, {}))
        picks, asked, _ = self.ask(summary=line.format("Type: Breaking change"))
        self.assertEqual((picks["type"], list(asked)), ([], ["type"]))

    def test_a_backport_takes_what_its_original_has(self):
        """The original's labels go ahead of the last summary's; what it lacks is still asked."""
        had = [FIX, VIDEO, LINUX, "Backport: Needed", "Type: Breaking change", "v23 Q*", "Tier: B"]
        line = "- **Labels:** suggest `Type: Improvement`, `Component: Music`; missing version\n"
        for summary in ("", line):
            self.assertEqual(self.ask(summary=summary, original=had, base="Piers")[:2],
                             ({"type": [FIX], "areas": [VIDEO, LINUX]}, {}))
        self.assertEqual(self.ask([FIX], original=had, base="Piers")[0], {"areas": [VIDEO, LINUX]})
        for original in ([POLISH, VIDEO], [VIDEO]):
            picks, asked, _ = self.ask(original=original, base="Piers")
            self.assertEqual((picks, list(asked)), ({"type": [], "areas": [VIDEO]}, ["type"]))
        self.assertEqual(list(self.ask(original=had)[1]), ["type", "areas"])

    def test_only_types_a_model_can_tell_are_offered(self):
        """Only plain types are offered; backport and breaking change don't count as a type."""
        for have in ([VIDEO], [VIDEO, "Type: Backport"], [VIDEO, "Type: Breaking change"]):
            self.assertEqual(self.ask(have)[1]["type"]["enum"],
                             [FIX, "Type: Improvement", "none"])

    def test_the_question_stays_within_its_limits(self):
        """Hidden text is left out, a long patch cut, and later patches and files left out."""
        files = [changed(f"{n}.cpp", 1, patch=f"{n}:" + "x" * 9_000) for n in range(120)]
        text = self.ask([VIDEO], files=files)[2]
        self.assertIn("## Description\n\nBefore.\n", text)
        self.assertIn("- `Type: Fix`: fixes an issue\n- `Type: Improvement`\n", text)
        self.assertIn("- 99.cpp (modified, +1 -0)\n- and 20 more files\n", text)
        self.assertIn("### 9.cpp", text)
        self.assertNotIn("### 10.cpp", text)
        self.assertLess(len(text), 50_000)


class SettleTests(unittest.TestCase):
    """The model's picks joining the ones already known."""

    def settle(self, result, known=None):
        """Return labels.json once the model's result is added."""
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            (run / "labels.json").write_text(json.dumps(known or {"type": [], "areas": []}))
            (run / "result.json").write_text(result)
            with mock.patch.object(labels, "RUN_DIR", run), \
                    mock.patch.object(review, "RUN_DIR", run), mock.patch("builtins.print"):
                labels.cmd_settle()
            return json.loads((run / "labels.json").read_text())

    def test_picks_are_added(self):
        """The type and each component are added once, beside what was known."""
        self.assertEqual(self.settle(json.dumps({"type": FIX, "areas": [VIDEO, LINUX, VIDEO]})),
                         {"type": [FIX], "areas": [VIDEO, LINUX]})
        self.assertEqual(self.settle(json.dumps({"type": FIX}), {"type": [], "areas": [LINUX]}),
                         {"type": [FIX], "areas": [LINUX]})

    def test_no_answer_adds_nothing(self):
        """A declined type, no usage left or a lost result leave the picks as they were."""
        for result in (json.dumps({"type": "none", "areas": []}), json.dumps({"queued": True}),
                       ""):
            self.assertEqual(self.settle(result), {"type": [], "areas": []})


if __name__ == "__main__":
    unittest.main()
