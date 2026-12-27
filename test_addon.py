"""Offline tests for the add-on check's own rules: pull request shape, titles, links, provider."""

import gzip
import io
import re
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

import addon
import review
import skin

ADDON = {"id": "script.test", "version": "1.2.0", "provider": "someone"}
METADATA = ('<addon id="script.test" version="1.2.0"><extension point="xbmc.addon.metadata">'
            "<forum>https://forum.kodi.tv/showthread.php?tid=1</forum>"
            "<source> https://github.com/someone/script.test </source><website/>"
            '</extension><extension point="xbmc.python.script" library="default.py"/></addon>')


def rules(rows):
    """Return the rule ids of some rows, in order."""
    return [r["rule"] for r in rows]


def commit(subject, parents=1):
    """Return a pull request commit as the API lists it."""
    return {"commit": {"message": f"{subject}\n\nbody"}, "parents": [{}] * parents}


class PullShapeTests(unittest.TestCase):
    """Folders, commits and titles of a pull request."""

    def test_one_folder_one_commit(self):
        """One add-on folder in one commit raises nothing."""
        folders, loose = addon.changed_places([{"filename": "script.test/addon.xml"},
                                               {"filename": "script.test/default.py"}])
        self.assertEqual((folders, loose), (["script.test"], []))
        self.assertEqual(addon.commit_rows([commit("[script.test] 1.2.0")], folders, loose), [])

    def test_second_folder_or_root_file(self):
        """A second folder or a file at the repo root breaks the one add-on rule."""
        for files in (["script.a/addon.xml", "script.b/addon.xml"],
                      ["script.a/addon.xml", "README.md"]):
            folders, loose = addon.changed_places([{"filename": f} for f in files])
            self.assertEqual(rules(addon.commit_rows([commit("x")], folders, loose)),
                             ["pr.one-addon"])

    def test_commits(self):
        """More than one commit, or a merge commit, is an error."""
        rows = addon.commit_rows([commit("a"), commit("b", parents=2)], ["script.test"], [])
        self.assertEqual(rules(rows), ["pr.single-commit", "pr.merge-commit"])

    def test_wrong_repo(self):
        """An id prefix of another repo's type is flagged; an error for a repo of its own."""
        folders = ["plugin.video.a", "script.b", "resource.images.c", "audiodecoder.d"]
        with mock.patch.object(addon, "REPO", "xbmc/repo-plugins"):
            rows = addon.repo_rows(folders)
        self.assertEqual([(r["severity"], r["message"].split()[0]) for r in rows],
                         [("warning", "`script.b`"), ("error", "`resource.images.c`")])
        with mock.patch.object(addon, "REPO", "MikeSiLVO/repo-scripts"):
            rows = addon.repo_rows(["plugin.video.a", "script.b"])
        self.assertEqual([(r["severity"], r["rule"]) for r in rows], [("warning", "pr.wrong-repo")])
        self.assertIn("goes to xbmc/repo-plugins", rows[0]["message"])

    def test_wrong_repo_by_point(self):
        """A weather point names the type over a plugin id in any repo; a script point does not."""
        other = [addon.bot_row("Pull request", "pr.title", "hint", "t")]
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp) / "addon.xml"
            xml.write_text('<addon id="plugin.weather.a"><extension point="xbmc.addon.metadata"/>'
                           '<extension point="xbmc.python.weather" library="default.py"/></addon>')
            with mock.patch.object(addon, "REPO", "xbmc/repo-plugins"):
                rows = addon.point_rows("plugin.weather.a", xml, other)
                self.assertEqual([(r["severity"], r["message"]) for r in rows[1:]],
                                 [("warning", "`plugin.weather.a` is a weather add-on "
                                   "(`xbmc.python.weather`), which goes to xbmc/repo-scripts")])
                self.assertEqual(rows[0], other[0])
                self.assertEqual(addon.point_rows("weather.a", xml, other), other)
            with mock.patch.object(addon, "REPO", "xbmc/repo-scripts"):
                pull = other + addon.repo_rows(["plugin.weather.a"])
                self.assertEqual(len(pull), 2)
                self.assertEqual(addon.point_rows("plugin.weather.a", xml, pull), other)
            xml.write_text('<addon id="plugin.a">'
                           '<extension point="xbmc.python.script" library="a.py"/></addon>')
            with mock.patch.object(addon, "REPO", "xbmc/repo-scripts"):
                pull = addon.repo_rows(["plugin.a"])
                self.assertEqual(addon.point_rows("plugin.a", xml, pull), pull)

    def test_plugin_named_as_another_type(self):
        """In repo-plugins a plugin named as a service gets a hint, none once the repo has it."""
        other = [addon.bot_row("Pull request", "pr.title", "hint", "t")]
        service = '<extension point="xbmc.service" library="service.py"/>'
        plugin = '<extension point="xbmc.python.pluginsource" library="plugin.py"/>'
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(addon, "REPO", "xbmc/repo-plugins"):
            xml = Path(tmp) / "addon.xml"
            xml.write_text(f'<addon id="service.a">{service}{plugin}</addon>')
            pull = other + addon.repo_rows(["service.a"])
            rows = addon.plugin_rows("service.a", xml, pull, False)
            self.assertEqual([(r["severity"], r["message"]) for r in rows[1:]],
                             [("hint", "`service.a` is named as a service add-on and also has a "
                               "plugin entry point; check that xbmc/repo-plugins is where you "
                               "want it")])
            self.assertEqual(addon.plugin_rows("service.a", xml, pull, True), other)
            self.assertEqual(addon.plugin_rows("plugin.a", xml, other, False), other)
            skin = addon.repo_rows(["skin.a"])
            self.assertEqual(addon.plugin_rows("skin.a", xml, skin, False), skin)
            with mock.patch.object(addon, "REPO", "xbmc/repo-scripts"):
                pull = addon.repo_rows(["plugin.a"])
                self.assertEqual(addon.plugin_rows("plugin.a", xml, pull, True), pull)
            xml.write_text(f'<addon id="service.a">{service}</addon>')
            pull = addon.repo_rows(["service.a"])
            self.assertEqual(addon.plugin_rows("service.a", xml, pull, True), pull)

    def test_titles(self):
        """Subject and title read [<id>] <version>; v and @<target> pass, other branches do not."""
        base = {"base": {"ref": "matrix"}}
        meta = {**base, "title": "[script.test@matrix] v1.2.0"}
        self.assertEqual(addon.title_rows(meta, [commit("[script.test] 1.2.0")], ADDON), [])
        rows = addon.title_rows({**base, "title": "Update"},
                                [commit("[script.test@omega] 1.2.0")], ADDON)
        self.assertEqual(rules(rows), ["pr.commit-subject", "pr.title"])
        self.assertIn("'[script.test@omega] 1.2.0', not '[script.test] 1.2.0'",
                      rows[0]["message"])

    def test_older_branch(self):
        """Older branch: identical folder is an error, other code not below this version warns."""
        def pull(number, branch, title, head):
            return {"number": number, "base": {"ref": branch}, "title": title,
                    "head": {"sha": head}}
        meta = pull(8, "piers", "[script.test] 1.2.0", "p")
        trees = {"p": "T1", "o": "T1", "d": "T2", "n": "T1"}
        opened = [pull(7, "omega", "[script.test] 1.2.0", "o"),
                  pull(6, "q", "[script.test] 1.2.0", "n"),
                  pull(5, "nexus", "[script.other] 1.0.0", "n"), meta]
        above = mock.Mock(return_value=False)

        def tree(sha, folder):
            return trees[sha] if folder == "script.test" else None

        def check(pr=meta):
            return addon.older_branch_rows(pr, "script.test", "1.2.0", Path("scratch"), opened)
        with mock.patch.object(addon, "folder_tree", side_effect=tree), \
                mock.patch.object(addon, "head_folder_tree",
                                  side_effect=lambda _scratch, sha, folder: tree(sha, folder)), \
                mock.patch.object(addon, "addon_version", return_value="1.2.0"), \
                mock.patch.object(addon, "version_above", above):
            rows = check()
            self.assertEqual([(r["rule"], r["severity"]) for r in rows],
                             [("pr.older-branch", "error")])
            self.assertIn("PR 7 submits the same script.test to omega, which Kodi 22 (Piers) "
                          "installs also get", rows[0]["message"])
            opened[0]["head"]["sha"] = "d"
            rows = check()
            self.assertEqual([r["severity"] for r in rows], ["warning"])
            self.assertIn("PR 7 submits version 1.2.0 to omega, not below this 1.2.0",
                          rows[0]["message"])
            for result in (True, None):
                above.return_value = result
                self.assertEqual(check(), [])
            above.return_value = False
            self.assertEqual(check(pull(7, "omega", "[script.test] 1.2.0", "o")), [])

    def test_version_above(self):
        """The sandbox's answer reads as above, not above, or unknown when it prints nothing."""
        for printed, wanted in (("1\n", True), ("0\n", False), ("\n", None)):
            done = mock.Mock(stdout=printed)
            with mock.patch.object(addon.subprocess, "run", return_value=done), \
                    mock.patch.object(addon, "sandbox_command", return_value=["x"]):
                self.assertIs(addon.version_above("1.0.1", "1.0.0", Path("s")), wanted)


class LinkTests(unittest.TestCase):
    """Metadata links: which are read, which are quiet, and what a redirect or failure gives."""

    def test_links_read_from_metadata(self):
        """Forum and source links are read from the metadata; a DTD or entity reads none."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "addon.xml")
            path.write_text(METADATA)
            self.assertEqual(addon.metadata_links(path),
                             [("forum", "https://forum.kodi.tv/showthread.php?tid=1"),
                              ("source", "https://github.com/someone/script.test")])
            path.write_text('<!DOCTYPE x [<!ENTITY a "b">]>' + METADATA)
            self.assertEqual(addon.metadata_links(path), [])

    def test_quiet_hosts_never_opened(self):
        """Links on hosts that refuse automated requests are never opened."""
        with mock.patch.object(addon, "open_link") as opened:
            self.assertEqual(addon.link_rows("forum", "https://forum.kodi.tv/x"), [])
            self.assertEqual(addon.link_rows("website", "https://www.kodi.wiki/y"), [])
        opened.assert_not_called()

    def test_redirects(self):
        """A redirect elsewhere is a hint; scheme, www., slash changes and quiet hosts pass."""
        cases = [("http://example.com/a", "https://www.example.com/a/", []),
                 ("https://example.com/a", "https://example.org/a", ["addon.url-redirect"]),
                 ("https://example.com/a", "https://forum.kodi.tv/b", [])]
        for given, final, wanted in cases:
            with mock.patch.object(addon, "open_link", return_value=final):
                self.assertEqual(rules(addon.link_rows("website", given)), wanted)

    def test_refused_after_a_redirect_to_a_quiet_host(self):
        """A link refused only after it redirects to a quiet host counts as quiet."""
        refused = urllib.error.HTTPError("https://forum.kodi.tv/showthread.php?tid=1", 403,
                                         "Forbidden", Message(), io.BytesIO())
        with mock.patch.object(addon, "open_link", side_effect=refused):
            self.assertEqual(addon.link_rows("forum", "https://addon.example/forum"), [])

    def test_bot_check_is_not_broken(self):
        """A rate limit or a bot check challenge counts as opening; a plain 403 does not."""
        challenge = Message()
        challenge["x-vercel-mitigated"] = "challenge"
        for code, headers, wanted in ((429, Message(), []), (403, challenge, []),
                                      (403, Message(), ["addon.url-broken"])):
            refused = urllib.error.HTTPError("https://addon.example/", code, "No", headers,
                                             io.BytesIO())
            with mock.patch.object(addon, "open_link", side_effect=refused):
                self.assertEqual(rules(addon.link_rows("website", "https://addon.example/")),
                                 wanted)

    def test_failure_tries_https_then_http(self):
        """A link without a scheme tries https then http, then reports why it failed."""
        refused = urllib.error.HTTPError("u", 404, "Not Found", Message(), io.BytesIO())
        with mock.patch.object(addon, "open_link", side_effect=refused) as opened:
            rows = addon.link_rows("source", "example.com/repo")
        self.assertEqual([c.args[0] for c in opened.call_args_list],
                         ["https://example.com/repo", "http://example.com/repo"])
        self.assertEqual(rules(rows), ["addon.url-broken"])
        self.assertTrue(rows[0]["message"].endswith("does not open: HTTP 404"))

    def test_no_answer_is_tried_again(self):
        """A link no server answered is opened once more before it counts as broken."""
        url, lost = "https://addon.example/", urllib.error.URLError("Network is unreachable")
        for outcomes, wanted in (([lost, url], []), ([lost, lost], ["addon.url-broken"])):
            with mock.patch.object(addon, "open_link", side_effect=outcomes), \
                    mock.patch.object(addon.time, "sleep") as slept:
                self.assertEqual(rules(addon.link_rows("website", url)), wanted)
            slept.assert_called_once_with(addon.LINK_PAUSE)

    def test_failed_lookup_is_tried_again(self):
        """A name lookup that fails once does not make a link broken."""
        found = [(0, 0, 0, "", ("93.184.215.14", 443))]
        with mock.patch.object(skin.socket, "getaddrinfo", side_effect=[OSError("again"), found]), \
                mock.patch.object(addon.time, "sleep") as slept, \
                mock.patch.object(addon.urllib.request, "build_opener") as opener:
            answer = opener.return_value.open.return_value.__enter__.return_value
            answer.geturl.return_value = "https://addon.example/"
            self.assertEqual(addon.link_rows("website", "https://addon.example/"), [])
        slept.assert_called_once_with(addon.LINK_PAUSE)

    def test_private_address_refused(self):
        """A link to a private address counts as broken without being opened."""
        with mock.patch.object(skin.socket, "getaddrinfo",
                               return_value=[(0, 0, 0, "", ("10.0.0.1", 80))]):
            rows = addon.link_rows("website", "http://intranet.example/")
        self.assertEqual(rules(rows), ["addon.url-broken"])


class CopiesTests(unittest.TestCase):
    """Newer release branches that hold their own copy of the add-on."""

    def test_newer_branches_only(self):
        """Only branches above the target are asked; a 404 is no copy, other failures unknown."""
        def answer(method, path):
            """Stand in for the contents API: piers lacks the folder, nexus fails."""
            if "ref=piers" in path:
                raise urllib.error.HTTPError(path, 404, "Not Found", Message(), io.BytesIO())
            if "ref=nexus" in path:
                raise urllib.error.HTTPError(path, 500, "Error", Message(), io.BytesIO())
            return []
        with mock.patch.object(addon, "request", side_effect=answer):
            self.assertEqual(addon.own_copies("script.test", "matrix"),
                             {"omega": True, "piers": False, "q": True})
            self.assertEqual(addon.own_copies("script.test", "piers"), {"q": True})
            self.assertEqual(addon.own_copies("script.test", "q"), {})


class PendingDependencyTests(unittest.TestCase):
    """Open pull requests that submit a dependency the add-on check finds missing."""

    DEP = "script.module.dep"

    @staticmethod
    def pull(number, branch, title, head, draft=False):
        """Return an open pull request as the API lists it."""
        return {"number": number, "base": {"ref": branch}, "title": title,
                "head": {"sha": head}, "draft": draft}

    @staticmethod
    def above(version, other, scratch):
        """Stand in for kdk's version order on dotted numbers."""
        return tuple(map(int, version.split("."))) > tuple(map(int, other.split(".")))

    def find(self, pulls, needed: str | None = "0.2.39", held=None, copies=None, branch="piers"):
        """Find the dependency's open submission in repo-scripts with stand-in GitHub answers."""
        versions = held or {}
        copies = copies or {}
        with mock.patch.object(addon, "REPO", "xbmc/repo-scripts"), \
                mock.patch.object(addon, "addon_version",
                                  side_effect=lambda sha, folder, repo: versions.get(sha)), \
                mock.patch.object(addon, "holds_folder",
                                  side_effect=lambda folder, ref, repo: copies.get(ref, False)), \
                mock.patch.object(addon, "version_above", side_effect=self.above):
            return addon.pending_submission(self.DEP, needed, branch, pulls, Path("scratch"))

    def test_target_branch_submission(self):
        """A pull request to the target with the needed version or above is named."""
        pulls = [self.pull(9, "piers", "[script.module.other] 1.0.0", "x"),
                 self.pull(10, "q", f"[{self.DEP}] 0.3.0", "q"),
                 self.pull(11, "piers", f"[{self.DEP}] 0.2.39", "p")]
        held = {"q": "0.3.0", "p": "0.2.39"}
        self.assertEqual(self.find(pulls, held=held), "PR 11 submits 0.2.39 to piers")
        self.assertEqual(self.find(pulls, needed=None, held=held),
                         "PR 11 submits 0.2.39 to piers")
        self.assertIsNone(self.find(pulls, needed="0.2.40", held=held))
        self.assertIsNone(self.find(pulls, held={"q": "0.3.0"}))
        pulls[2]["draft"] = True
        self.assertIsNone(self.find(pulls, held=held))

    def test_older_branch_submission(self):
        """An older branch's submission counts only when no branch up to the target has a copy."""
        pulls = [self.pull(12, "omega", f"[{self.DEP}] 0.2.40", "o")]
        held = {"o": "0.2.40"}
        self.assertEqual(self.find(pulls, held=held), "PR 12 submits 0.2.40 to omega")
        self.assertIsNone(self.find(pulls, held=held, copies={"piers": True}))
        self.assertIsNone(self.find(pulls, held=held, copies={"piers": None}))
        self.assertEqual(self.find(pulls, held=held, copies={"q": True}),
                         "PR 12 submits 0.2.40 to omega")

    def test_dependency_repo(self):
        """A submission is looked up in and named with its type's repository, none if unknown."""
        listed = mock.Mock(return_value=[self.pull(13, "piers", f"[{self.DEP}] 0.2.39", "p")])
        with mock.patch.object(addon, "REPO", "xbmc/repo-plugins"), \
                mock.patch.object(addon, "paged", listed), \
                mock.patch.object(addon, "addon_version", return_value="0.2.39") as version, \
                mock.patch.object(addon, "version_above", side_effect=self.above):
            self.assertEqual(addon.pending_submission(self.DEP, "0.2.39", "piers", [],
                                                      Path("scratch")),
                             "xbmc/repo-scripts#13 submits 0.2.39 to piers")
            listed.assert_called_once_with("/repos/xbmc/repo-scripts/pulls?state=open")
            version.assert_called_once_with("p", self.DEP, "xbmc/repo-scripts")
            self.assertIsNone(addon.pending_submission("inputstream.adaptive", "21.0.0", "piers",
                                                       [], Path("scratch")))
            listed.assert_called_once()

    def test_note_on_findings(self):
        """Each new or unchanged missing dependency finding gets the note once; fixed ones don't."""
        def row(rule, status, message):
            return {"rule": rule, "subject": self.DEP, "status": status, "message": message}
        new = row("deps.version-unavailable", "new", "dep 0.2.39 is needed")
        there = row("deps.unavailable", "there", "dep is missing")
        fixed = row("deps.unavailable", "fixed", "dep is missing")
        other = {**row("deps.no-version", "new", "no version"), "subject": "script.module.x"}
        result = {"rows": [new, fixed, other], "there": [there], "all": [new]}
        with tempfile.TemporaryDirectory() as folder:
            xml = Path(folder) / "addon.xml"
            xml.write_text(f'<addon><requires><import addon="{self.DEP}" version="0.2.39"/>'
                           "</requires></addon>")
            with mock.patch.object(addon, "pending_submission",
                                   return_value="PR 11 submits 0.2.39 to piers") as find:
                addon.note_pending(result, xml, "piers", [], Path("scratch"))
        find.assert_called_once_with(self.DEP, "0.2.39", "piers", [], Path("scratch"))
        self.assertEqual(new["message"], "dep 0.2.39 is needed; PR 11 submits 0.2.39 to piers")
        self.assertEqual(there["message"], "dep is missing; PR 11 submits 0.2.39 to piers")
        self.assertEqual((fixed["message"], other["message"]), ("dep is missing", "no version"))


class BaseCopyTests(unittest.TestCase):
    """The copy a submission is compared with: the branch's own, else an older branch's."""

    def find(self, branch, own, held, fail=()):
        """Find the base copy over stubbed GitHub APIs, with the paths it requested."""
        asked = []

        def answer(method, path):
            """Stand in for the branches and contents APIs."""
            asked.append(path)
            name = path.split("/branches/")[-1] if "/branches/" in path else None
            if name in fail:
                raise urllib.error.HTTPError(path, 500, "Error", Message(), io.BytesIO())
            if name:
                return {"commit": {"sha": f"{name}-sha"}}
            if path.split("ref=")[1].removesuffix("-sha") not in held:
                raise urllib.error.HTTPError(path, 404, "Not Found", Message(), io.BytesIO())
            return []
        with mock.patch.object(addon, "addon_tree", side_effect=lambda sha, *_: sha != "base"
                               or own), mock.patch.object(addon, "request", side_effect=answer):
            return addon.base_copy("base", "script.test", branch, Path("s"), Path("i")), asked

    def test_own_copy_first(self):
        """The branch's own copy is used without asking about older branches."""
        copy, asked = self.find("piers", True, {"omega"})
        self.assertEqual(copy, addon.Copy(Path("s/base/script.test"), "base", None))
        self.assertEqual(asked, [])

    def test_newest_older_copy(self):
        """Without one, the newest older branch holding the folder gives the copy."""
        copy, asked = self.find("piers", False, {"nexus", "matrix"})
        self.assertEqual(copy, addon.Copy(Path("s/nexus/script.test"), "nexus-sha", "nexus"))
        self.assertEqual([p.split("/")[-1] for p in asked if "/branches/" in p], ["omega", "nexus"])

    def test_none_or_unknown(self):
        """No older copy, no older branch, or a failed lookup leaves the add-on new."""
        self.assertIsNone(self.find("piers", False, set())[0])
        self.assertIsNone(self.find("matrix", False, {"matrix"})[0])
        copy, asked = self.find("piers", False, {"nexus"}, fail={"omega"})
        self.assertIsNone(copy)
        self.assertNotIn("nexus", " ".join(asked))


class TargetTests(unittest.TestCase):
    """The release and copy a pull request is checked against, by its target branch."""

    def check(self, target, held=None):
        """Check a one-commit submission, asserting it ran for Omega; return its facts and base."""
        meta = {"number": 7, "title": "[script.test] 1.2.0", "head": {"sha": "h" * 40},
                "base": {"ref": target}, "user": {"login": "dev"}}
        result = {**ADDON, "base_facts": None, "from_branch": None, "rows": [], "all": [],
                  "there": [], "new": True, "release": "omega", "folder": "script.test"}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "index").mkdir()
            with mock.patch.object(addon, "REPO", "xbmc/repo-scripts"), \
                    mock.patch.object(addon, "fetch_indexes"), \
                    mock.patch.object(addon, "own_copies", return_value={}) as copies, \
                    mock.patch.object(addon, "held_copy", return_value=held), \
                    mock.patch.object(addon, "base_copy", return_value=None) as base, \
                    mock.patch.object(addon, "addon_tree", return_value=True), \
                    mock.patch.object(addon, "metadata_links", return_value=[]), \
                    mock.patch.object(addon, "provider_rows", return_value=[]), \
                    mock.patch.object(addon, "paged", return_value=[]), \
                    mock.patch.object(addon, "commits_checked", return_value="x"), \
                    mock.patch.object(addon, "addon_result", return_value=result) as run:
                facts = addon.check_pull(Path(tmp), meta, "base", [
                    {"filename": "script.test/addon.xml"}], [commit("[script.test] 1.2.0")])
        self.assertEqual({run.call_args.args[3], copies.call_args.args[1], base.call_args.args[2]},
                         {"omega"})
        return facts, base.call_args.args[0]

    def test_checked_for_the_current_release(self):
        """The add-on is still checked, against the current release's copy, and the target named."""
        facts, base = self.check("master", held="omega-head")
        self.assertEqual(rules(facts["pull"]), ["pr.base-branch"])
        self.assertEqual((facts["key"], base), (f"sha={'h' * 40}@master", "omega-head"))
        self.assertEqual(len(facts["addons"]), 1)
        self.assertEqual(self.check("master")[1], "base")

    def test_release_branch(self):
        """A release branch is checked for its own release, against the copy at the base."""
        facts, base = self.check("omega", held="omega-head")
        self.assertEqual((facts["pull"], base), ([], "base"))


class IndexTests(unittest.TestCase):
    """Add-on indexes fetched from the Kodi mirror."""

    def test_stand_in_copied_once_missing(self):
        """A branch the mirror lacks takes its stand-in's index after one try, with no pause."""
        tried = []

        def fetch(link, target):
            """Stand in for download: the Kodi 23 (Q) mirror is missing, the rest answer."""
            tried.append(link)
            if "/q/" in link:
                raise addon.SkinError("404")
            target.write_bytes(link.encode())
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(skin, "download", side_effect=fetch), \
                mock.patch.object(skin.time, "sleep") as sleep:
            folder = Path(tmp)
            addon.fetch_indexes(folder)
            self.assertEqual((folder / "q.xml.gz").read_bytes(),
                             (folder / "piers.xml.gz").read_bytes())
        self.assertEqual(sum("/q/" in link for link in tried), 1)
        sleep.assert_not_called()

    def test_cache_holds_closed_releases_only(self):
        """Both jobs cache the closed releases' indexes and none that still takes add-ons."""
        workflow = Path(addon.__file__).parent / ".github" / "workflows" / "review.yml"
        cached = re.findall(r"/addon/index(?:/(\w+)\.xml\.gz)?$", workflow.read_text(), re.M)
        self.assertEqual(cached, [*addon.OLD_RELEASES] * 2)


class ProviderTests(unittest.TestCase):
    """Provider name and submitter changes against the served copy or merged submissions."""

    META = {"number": 500, "user": {"login": "newcomer"}}

    def rows(self, *replies, provider="someone", base: dict | None = ADDON):
        """Return rule and message of each row for GitHub's replies to the lookups in turn."""
        with mock.patch.object(addon, "request", side_effect=replies):
            found = addon.provider_rows(self.META, {**ADDON, "provider": provider}, base,
                                        "script.test", "piers")
        return [(r["rule"], r["message"]) for r in found]

    def test_changes(self):
        """A new submitter and a provider name alone get their own rules, logins case-blind."""
        self.assertEqual(self.rows([{"author": {"login": "someone"}}], provider="other"),
                         [("addon.new-submitter",
                           "someone submitted the version on Kodi 22 (Piers); this one comes from "
                           "newcomer, and the provider name changed from 'someone' to 'other'")])
        self.assertEqual(self.rows([{"author": {"login": "Newcomer"}}], provider="other"),
                         [("addon.provider-changed",
                           "The provider name changed from 'someone' to 'other'")])
        self.assertEqual(self.rows([{"author": {"login": "Newcomer"}}]), [])

    def test_merged_submissions(self):
        """Merged pull requests name the last submitter when no copy or account does."""
        def merged(number, title, login):
            """Return a merged pull request as GitHub's search lists it."""
            return {"number": number, "title": title, "user": {"login": login},
                    "pull_request": {"merged_at": "2016-02-17T21:13:15Z"}}
        other = merged(400, "[script.test.more] 1.0.0", "other")
        last = merged(357, "[script.test] 2.0.8 mark as broken", "someone")
        self.assertEqual(self.rows({"items": [merged(600, "script.test 3", "later"), other, last]},
                                   base=None),
                         [("addon.new-submitter",
                           "someone submitted it last, in PR 357 on February 17, 2016 "
                           "('[script.test] 2.0.8 mark as broken'); this one comes from "
                           "newcomer")])
        self.assertEqual([rule for rule, _ in self.rows([{"author": None}], {"items": [last]},
                                                        provider="other")],
                         ["addon.new-submitter", "addon.provider-changed"])
        own = merged(300, "script.test 1.0.0", "Newcomer")
        self.assertEqual(self.rows({"items": [last, own]}, base=None), [])
        self.assertEqual(self.rows({"items": [other]}, base=None), [])
        self.assertEqual(self.rows(urllib.error.URLError("down"), base=None), [])


class BrokenMarkTests(unittest.TestCase):
    """A broken mark the served copy has and the new version drops."""

    def messages(self, copy, head):
        """Return the notes for two addon.xml metadata blocks."""
        with tempfile.TemporaryDirectory() as folder:
            for name, inner in (("head", head), ("copy", copy)):
                (Path(folder) / name).write_text('<addon><extension point="xbmc.addon.metadata">'
                                                 f"{inner}</extension></addon>")
            rows = addon.mark_rows(Path(folder) / "head", Path(folder) / "copy", "omega")
        return [r["message"] for r in rows]

    def test_removed(self):
        """Both ways to mark count, the English reason is given, and a kept mark says nothing."""
        old = "<broken>gone</broken>"
        new = ('<lifecyclestate type="broken" lang="de_DE">weg</lifecyclestate>'
               '<lifecyclestate type="broken" lang="en_GB">site\n closed</lifecyclestate>')
        said = "the version on Kodi 21 (Omega) is marked broken ('{}'), this one is not"
        self.assertEqual(self.messages(old, ""), [said.format("gone")])
        self.assertEqual(self.messages(new, ""), [said.format("site closed")])
        self.assertEqual(self.messages(new, old), [])
        self.assertEqual(self.messages("", new), [])
        self.assertEqual(self.messages('<lifecyclestate type="deprecated">x</lifecyclestate>', ""),
                         [])


def kdk_row(rule, severity, message, file="addon.xml"):
    """Return a new row of kdk compare for an add-on."""
    return {"check": "Kodi Repo", "rule": rule, "subject": "", "severity": severity,
            "file": file, "line": 3, "message": message, "muted": False, "reason": "",
            "status": "new", "count": 1}


def facts(**changes):
    """Return add-on check facts with one checked add-on and a title hint, changed as given."""
    po = "resources/language/resource.language.de_de/strings.po"
    rows = [kdk_row("addon.schema", "error", "bad element"),
            kdk_row("lang.orphan-id", "hint", "id 32001 is not in en_gb", po)]
    result = {**ADDON, "folder": "script.test", "release": "omega", "kdk": "3.3.1+abc1234",
              "notices": [], "new": False,
              "head": {"errors": 1, "warnings": 0, "hints": 1, "muted": 0},
              "base": {"errors": 0, "warnings": 0, "hints": 0, "muted": 0},
              "base_facts": ADDON, "rows": rows, "existing": [], "all": rows}
    title = addon.bot_row(addon.PULL_CHECK, "pr.title", "hint",
                          "The pull request title is 'Update', not '[script.test] 1.2.0'")
    return {"key": "sha=" + "a" * 40, "branch": "omega", "checked": "`aaaaaaaaaaaa`",
            "pull": [title], "addons": [result], "rules": addon.BOT_RULES, "run": "https://run",
            **changes}


class RenderTests(unittest.TestCase):
    """The add-on check comment and run summary."""

    def test_comment(self):
        """The comment opens with title and verdict and folds hints and pull request findings."""
        text = addon.addon_text(facts())
        self.assertTrue(text.startswith("**Add-on check** · `script.test` 1.2.0 against the "
                                        "version on Kodi 21 (Omega)\n\n"
                                        "1 new error and 2 new hints."))
        self.assertIn("⚪ <b>2 new hints, 2 kinds</b>", text)
        self.assertIn("<b>Pull request</b> · Pull request title is not \\[&lt;id&gt;\\] "
                      "&lt;version&gt; <code>1</code>\n- `pr.title` · "
                      "`The pull request title is 'Update', not '[script.test] 1.2.0'`", text)
        self.assertTrue(text.endswith("<sub>[kdk 3.3.1+abc1234](https://github.com/MikeSiLVO/kdk/"
                                      "commit/abc1234) · checked `aaaaaaaaaaaa`.<br>"
                                      f"{review.CHECK_FEEDBACK_FOOTER}</sub>"))

    def test_pull_request_alone(self):
        """Without an add-on checked, the comment carries the pull request's findings alone."""
        target = addon.bot_row(addon.PULL_CHECK, "pr.base-branch", "error",
                               "The pull request targets master, not a Kodi release branch")
        text = addon.addon_text(facts(branch="master", addons=[], pull=[target]))
        self.assertTrue(text.startswith("**Add-on check** · the pull request into master\n\n"
                                        "1 error.\n\n> [!CAUTION]\n> **Fix this first.**\n>\n"
                                        "> - The pull request targets master"))
        self.assertIn("no add-on checked", text)

    def test_front_box(self):
        """New errors that stop the submission go in a box, the rest stay; the count holds all."""
        broken = [kdk_row("py.syntax", "error", f"{n}.py does not parse", f"{n}.py")
                  for n in range(5)]
        rows = [*broken, kdk_row("addon.schema", "error", "bad element"),
                kdk_row("deps.unavailable", "error", "'script.x' is not in the repository"),
                kdk_row("py.syntax", "hint", "old.py needs a newer Python"),
                {**kdk_row("addon.missing", "error", "gone"), "status": "fixed"}]
        target = addon.target_rows("master")
        checked = facts(branch="master", pull=target)
        checked["addons"][0].update(rows=rows, new=True)
        text = addon.addon_text(checked)
        head, box, rest = text.split("\n\n", 4)[1], text.split("\n\n")[2], text.split("\n\n", 3)[3]
        self.assertTrue(head.startswith("8 errors and 1 hint."), head)
        self.assertEqual([line.split(" ")[2] for line in box.splitlines()[3:]],
                         ["The", "`addon.xml`"])
        self.assertIn("> - `addon.xml` line 3: `script.x` is not in the repository.", box)
        self.assertIn("targets `master`, which no Kodi release installs from; start again from a "
                      "release branch, `matrix` or newer, and target that branch", box)
        self.assertIn("🔴 <b>6 other errors, 2 kinds</b>", rest)
        self.assertNotIn("script.x", rest)
        self.assertIn("⚪ <b>1 hint, 1 kind</b>", rest)
        self.assertIsNone(re.search("CAUTION", addon.addon_text(facts())))

    def test_reference_follows_the_message(self):
        """A finding's reference sits after its message, outside code, where it gets linked."""
        older = addon.bot_row(addon.PULL_CHECK, "pr.older-branch", "error",
                              "PR 3007 submits it", see="PR 3007")
        text = review.unlinked(addon.addon_text(facts(pull=[older])))
        self.assertIn("- `pr.older-branch` · `PR 3007 submits it` · "
                      "[PR 3007](https://redirect.github.com/", text)

    def test_merge_section(self):
        """Notes for whoever merges share an open section above the findings, out of the counts."""
        rows = [addon.bot_row(addon.PULL_CHECK, "addon.new-submitter", "hint",
                              "someone submitted it last, in PR 357 ('[a] 1'); this one is by b"),
                addon.bot_row(addon.PULL_CHECK, "addon.mark-removed", "hint", "the version is")]
        text = review.unlinked(addon.addon_text(facts(pull=rows)))
        self.assertIn("1 new error and 1 new hint.\n\n<details open><summary>ℹ️ <b>Before merging"
                      "</b></summary>\n\n<dl><dd>\n\n- **New submitter:** someone submitted it "
                      "last, in [PR 357](https://redirect.github.com/", text)
        self.assertIn("(`[a] 1`); this one is by b. Check with the earlier submitter first.\n"
                      "- **Marked broken:** the version is. Check that the reason no longer holds."
                      "\n\n</dd></dl>\n\n</details>\n\n<details open><summary>🔴", text)
        self.assertNotIn("addon.new-submitter", text)
        self.assertNotIn("Before merging", addon.addon_text(facts()))

    def test_not_checked(self):
        """A failed check states its reason."""
        text = addon.addon_text({"key": "run=1", "error": "the pull request targets leia"})
        self.assertEqual(text, "**Add-on check** · not checked: the pull request targets leia.")

    def test_already_there_listed(self):
        """Findings the branch's copy had too get severity sections with places, errors open."""
        old = kdk_row("lang.code-unknown", "error", "no Kodi language is named prs",
                      "resources/language/resource.language.prs")
        new = kdk_row("addon.schema", "error", "bad element")
        result = {**facts()["addons"][0], "rows": [new], "all": [old, new, {**new, "muted": True}]}
        result["there"] = addon.unchanged(result["all"], result["rows"])
        self.assertEqual([r["rule"] for r in result["there"]], ["lang.code-unknown"])
        text = addon.addon_text(facts(addons=[result], pull=[]))
        self.assertIn("1 new error. 1 already there before 1.2.0: 1 error.", text)
        self.assertIn("<details open><summary>🔴 <b>1 error already there, 1 kind</b></summary>",
                      text)
        self.assertIn("- `lang.code-unknown` · `resources/language/resource.language.prs` line 3: "
                      "`no Kodi language is named prs`", text)

    def test_short_warnings_already_there_stay_closed(self):
        """Warnings the branch's copy had too stay closed, however few."""
        old = kdk_row("lang.code-unknown", "warning", "no Kodi language is named prs")
        new = kdk_row("addon.schema", "error", "bad element")
        result = {**facts()["addons"][0], "rows": [new], "all": [old, new]}
        result["there"] = addon.unchanged(result["all"], result["rows"])
        text = addon.addon_text(facts(addons=[result], pull=[]))
        self.assertIn("<details><summary>🟡 <b>1 warning already there, 1 kind</b></summary>",
                      text)

    def test_report(self):
        """The report gives each add-on's counts and the pull request's findings."""
        text = addon.report_text(facts())
        self.assertIn("## script.test 1.2.0\n\nKodi 21 (Omega), kdk 3.3.1+abc1234: "
                      "1 error, 0 warnings, 1 hint, 0 muted.", text)
        self.assertIn("### Pull request (1)", text)


class PostTests(unittest.TestCase):
    """Posting the check: a new comment clearing older ones, or an edit for nothing new."""

    def post(self, checked, earlier_facts, source, key="sha=b@omega", asked=""):
        """Return requests a post makes and whether it cleared the earlier comment, if any."""
        earlier = [{"user": {"type": "Bot"}, "id": 1,
                    "body": f"<!-- kodi-review addon {key} kdk=1 style=1 -->\n"
                            + review.unlinked(addon.addon_text(earlier_facts or {}))}]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(addon, "RUN_DIR", Path(tmp)), \
                mock.patch.object(addon, "pull_comments",
                                  return_value=earlier if earlier_facts else []) as said, \
                mock.patch.object(addon, "addon_build", return_value="kdk=2 style=2"), \
                mock.patch.object(addon, "clear_checks") as clear, \
                mock.patch.object(addon, "show_check") as show, \
                mock.patch.object(addon, "request") as request, \
                mock.patch.dict(addon.os.environ,
                                {"FORK_PR": "7", "SOURCE": source, "COMMENT": asked}):
            Path(tmp, "addon.json").write_text(addon.json.dumps(checked))
            addon.cmd_post()
        show.assert_called_once_with(said.return_value, request.return_value)
        return ([(c.args[0], c.args[1], c.args[2]["body"]) for c in request.call_args_list],
                any(c.args[1] for c in clear.call_args_list))

    def test_push_with_the_same_result_edits_the_last(self):
        """A push differing in footer and run id alone edits the last comment to name the head."""
        earlier = facts(checked="`bbbbbbbbbbbb`", run="https://github.com/a/b/actions/runs/1")
        later = facts(run="https://github.com/a/b/actions/runs/2")
        [(method, path, body)], cleared = self.post(later, earlier, "push")
        self.assertEqual((method, path), ("PATCH", f"/repos/{review.REPO}/issues/comments/1"))
        self.assertTrue(body.startswith("<!-- kodi-review addon sha=" + "a" * 40 + " kdk=2"))
        self.assertTrue(body.endswith(" · checked `aaaaaaaaaaaa`.<br>"
                                      f"{review.CHECK_FEEDBACK_FOOTER}</sub>"))
        self.assertFalse(cleared)
        cut = "Some places are left out; the [run's summary](https://g/a/b/actions/runs/{})"
        self.assertEqual(addon.shown_result(cut.format(1) + "\n\n<sub>one</sub>"),
                         addon.shown_result(cut.format(2) + "\n\n<sub>two</sub>"))

    def test_new_result_or_ask_posts_and_clears(self):
        """A changed push result or any ask posts and clears the last; with none, posts alone."""
        fixed = facts(pull=[])
        for checked, source in ((fixed, "push"), (facts(), "comment")):
            [(method, path, _)], cleared = self.post(checked, facts(), source)
            self.assertEqual((method, path), ("POST", f"/repos/{review.REPO}/issues/7/comments"))
            self.assertTrue(cleared)
        [(method, _, _)], cleared = self.post(facts(), None, "push")
        self.assertEqual((method, cleared), ("POST", False))

    def test_an_unasked_rerun_with_nothing_new_edits_the_last(self):
        """A rerun by hand on the same commit edits when an error went, and posts when one came."""
        clean = facts(addons=[{**facts()["addons"][0], "rows": []}])
        key = facts()["key"]
        for checked, earlier, asked, method in (
                (clean, facts(), "", "PATCH"), (facts(), clean, "", "POST"),
                (clean, facts(), "issue/5", "POST")):
            [(used, _, _)], cleared = self.post(checked, earlier, "", key, asked)
            self.assertEqual((used, cleared), (method, method == "POST"))
        [(used, _, _)], _ = self.post(clean, facts(), "")
        self.assertEqual(used, "POST")


class ResultTests(unittest.TestCase):
    """The head's findings compared with those of the copy on the branch."""

    def result(self, partial):
        """Return the add-on result of a head checked whole or in part; the base had no fanart."""
        fanart = {"rule": "art.no-fanart", "subject": "fanart", "severity": "warning",
                  "file": "addon.xml", "line": 2, "message": "No fanart"}
        head = {"addon_id": "script.test", "addon_version": "1.2.0", "partial": partial}
        base = {"addon_id": "script.test", "addon_version": "1.1.0",
                "categories": {"Artwork": [fanart]}}
        changes = {"rows": [{**fanart, "status": "fixed", "count": 1}]}
        with mock.patch.object(addon, "validate", side_effect=[head, base]), \
                mock.patch.object(addon, "run_kdk", return_value=changes):
            return addon.addon_result(Path("head/script.test"),
                                      addon.Copy(Path("base/script.test"), "b1", None),
                                      "script.test", "omega")

    def test_partial_head_fixes_nothing(self):
        """A head kdk checked only in part lists nothing fixed; a fully checked one does."""
        self.assertEqual(self.result(True)["rows"], [])
        self.assertEqual(rules(self.result(False)["rows"]), ["art.no-fanart"])


def section(path, body="@@ -0,0 +1 @@\n+x\n"):
    """Return one file's section of a git diff."""
    return f"diff --git a/{path} b/{path}\nindex 0..1 100644\n--- a/{path}\n+++ b/{path}\n{body}"


class PrepTests(unittest.TestCase):
    """The AI review's add-on inputs: the filtered diff, the facts and the check's findings."""

    def test_diff_leaves_out_translations_binaries_and_bundled_code(self):
        """PO files, images, binary patches and bundled folders drop out and are listed."""
        diff = "".join([section("script.test/default.py"),
                        section("script.test/my icon.png", "Binary files a/x and b/x differ\n"),
                        section("script.test/resources/language/resource.language.de_de/strings.po"),
                        section("script.test/icon.png"),
                        section("script.test/data.bin", "Binary files a/x and b/x differ\n"),
                        section("script.test/resources/lib/requests/api.py"),
                        section("script.test/resources/lib/main.py")])
        kept, dropped = addon.review_diff(diff, "script.test", ["resources/lib/requests/"])
        self.assertEqual([path for *_, path in addon.diff_sections(kept)],
                         ["script.test/default.py", "script.test/resources/lib/main.py"])
        self.assertEqual(dropped, ["script.test/data.bin", "script.test/icon.png",
                                   "script.test/my icon.png",
                                   "script.test/resources/language/resource.language.de_de/"
                                   "strings.po", "script.test/resources/lib/requests/api.py"])

    def test_facts_name_target_update_and_left_out_files(self):
        """Facts file names target, Python, replaced version, newer copies and extension points."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "script.test").mkdir()
            (tree / "script.test" / "addon.xml").write_text(
                '<addon id="script.test" name="Test" version="1.2.0"><requires>'
                '<import addon="xbmc.python" version="3.0.1"/></requires>'
                '<extension point="xbmc.service" library="service.py"/>'
                '<extension point="xbmc.addon.metadata"/></addon>')
            result = {**ADDON, "folder": "script.test", "bundled": [],
                      "base_facts": {"version": "1.1.0"}}
            text = addon.addon_facts_text(result, "omega", tree, ["script.test/icon.png"],
                                          {"piers": False})
        self.assertIn("- Target: omega, Kodi 21 (Omega), Python 3.8", text)
        self.assertIn("- Kodi's source in kodi/: not fetched", text)
        self.assertIn("- Update of version 1.1.0 on omega", text)
        self.assertIn("- Newer branch piers, Kodi 22 (Piers): has no copy, so its Kodi gets this "
                      "one", text)
        self.assertIn("- xbmc.service: service.py", text)
        self.assertIn("- xbmc.python 3.0.1", text)
        self.assertIn("Left out of full.diff (1):\n- script.test/icon.png", text)

    def test_kodi_source(self):
        """Kodi's branch for the release goes in kodi/ and is named; a failure names nothing."""
        def tree(repo, sha, paths, target, dropped):
            """Stand in for the unpacked tree of Kodi's branch."""
            self.assertEqual((repo, paths, dropped), ("xbmc/xbmc", ["xbmc"], ("xbmc",)))
            (target / "xbmc").mkdir(parents=True)
            (target / "xbmc" / "a.cpp").write_text(sha)
        for release, branch in (("omega", "Omega"), ("q", "master")):
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(addon, "RUN_DIR", Path(tmp) / "run"), \
                    mock.patch.object(addon, "git_tree", side_effect=tree), \
                    mock.patch.object(addon, "request",
                                      return_value={"commit": {"sha": "c" * 40}}) as asked:
                addon.RUN_DIR.mkdir()
                named = addon.fetch_kodi(release, Path(tmp))
                self.assertEqual((addon.RUN_DIR / "kodi/xbmc/a.cpp").read_text(), "c" * 40)
            self.assertEqual(asked.call_args.args[1], f"/repos/xbmc/xbmc/branches/{branch}")
            self.assertEqual(named, f"branch {branch} at {'c' * 12}")
        for error in (urllib.error.URLError("down"), skin.SkinError("too large")):
            with mock.patch.object(addon, "request", side_effect=error):
                self.assertEqual(addon.fetch_kodi("omega", Path("s")), "")

    def test_skin_submissions(self):
        """Open repo-skins pull requests are listed for named skins only; none named, no lookup."""
        def pull(number, title, draft=False):
            return {"number": number, "title": title, "draft": draft, "base": {"ref": "omega"}}

        pulls = mock.Mock(return_value=[pull(516, "[skin.madnox] 21.40.07"),
                                        pull(510, "[skin.keepsake] 0.9.18"),
                                        pull(520, "[skin.aeon.nox] v2.0", draft=True),
                                        pull(521, "Fix skin.madnox")])
        with mock.patch.object(addon, "paged", pulls), mock.patch("builtins.print"):
            self.assertEqual(addon.skin_submissions("A script for some skins."), [])
            pulls.assert_not_called()
            self.assertEqual(addon.skin_submissions("[script.skin.madnox] 1.0\nand skin.aeon.nox."),
                             ["skin.aeon.nox 2.0 to omega, xbmc/repo-skins#520, a draft",
                              "skin.madnox 21.40.07 to omega, xbmc/repo-skins#516"])
            pulls.assert_called_once_with("/repos/xbmc/repo-skins/pulls?state=open")
            self.assertEqual(addon.skin_submissions("resource.images.skin.other/x"), ["none open"])
            pulls.side_effect = addon.urllib.error.URLError("no")
            self.assertEqual(addon.skin_submissions("skin.madnox"), ["not looked up"])

    def test_facts_list_skin_submissions(self):
        """The facts carry the skin lines under their own heading, and no heading without any."""
        result = {**ADDON, "folder": "script.test", "bundled": [], "base_facts": None}
        head = "Open xbmc/repo-skins pull requests for skins this pull request names:"
        with tempfile.TemporaryDirectory() as tmp:
            facts = [addon.addon_facts_text(result, "omega", Path(tmp), [], {}, skins)
                     for skins in (["none open"], [])]
        self.assertIn(f"{head}\n- none open\n", facts[0])
        self.assertNotIn(head, facts[1])

    def test_dependents(self):
        """Add-ons that import one come from its branch and newer; one bad list gives None."""
        def listed(*pairs):
            return gzip.compress(("<addons>" + "".join(
                f'<addon id="{user}"><requires><import addon="{needed}"/></requires></addon>'
                for user, needed in pairs) + "</addons>").encode())

        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp)
            for branch in addon.RELEASES:
                (index / f"{branch}.xml.gz").write_bytes(listed(("weather.b", "script.test")))
            (index / "matrix.xml.gz").write_bytes(listed(("weather.old", "script.test")))
            (index / "piers.xml.gz").write_bytes(listed(("weather.a", "script.test"),
                                                        ("weather.c", "script.other")))
            self.assertEqual(addon.dependents(index, "script.test", "omega"),
                             ["weather.a", "weather.b"])
            self.assertEqual(addon.dependents(index, "script.none", "omega"), [])
            (index / "q.xml.gz").write_bytes(b"cut off")
            self.assertIsNone(addon.dependents(index, "script.test", "omega"))

    def test_facts_list_dependents(self):
        """The facts list who requires the add-on, none or not looked up, and cut a long list."""
        result = {**ADDON, "folder": "script.test", "bundled": [], "base_facts": None}
        many = [f"plugin.{n:02}" for n in range(addon.PATHS_LISTED + 2)]
        cases = ((["weather.a"], "- weather.a\n"), ([], "- none\n"), (None, "- not looked up\n"),
                 (many, f"- {many[addon.PATHS_LISTED - 1]}\n- and 2 more\n"))
        with tempfile.TemporaryDirectory() as tmp:
            for users, rows in cases:
                text = addon.addon_facts_text(result, "omega", Path(tmp), [], {}, (), users)
                self.assertTrue(text.split("Required by, in the Kodi repo:\n")[1].endswith(rows))

    def test_full_review_facts(self):
        """The code quality facts join the rest only for a full review or an answer, all of them."""
        with mock.patch.dict(addon.os.environ, {"FULL_ADDON": "", "MODE": "review"}):
            short = addon.review_facts()
        extra = addon.FULL_FACTS_FILE.read_text()
        self.assertEqual(short, addon.FACTS_FILE.read_text())
        for env in ({"FULL_ADDON": "1", "MODE": "review"}, {"FULL_ADDON": "", "MODE": "answer"}):
            with mock.patch.dict(addon.os.environ, env):
                self.assertEqual(addon.review_facts(), short + "\n" + extra)
        self.assertNotIn("## Weather add-ons", short)

    def test_copy_line(self):
        """The facts name the copy compared with: the branch's own, an older branch's, or none."""
        base = {"base_facts": {"version": "1.1.0"}}
        self.assertEqual(addon.copy_line(base, "piers"), "- Update of version 1.1.0 on piers")
        self.assertEqual(addon.copy_line({**base, "from_branch": "omega"}, "piers"),
                         "- New to piers, so full.diff holds every file; its users get version "
                         "1.1.0 from omega now, which the add-on check compared with")
        self.assertEqual(addon.copy_line({"base_facts": None}, "piers"), "- New to this branch")

    def test_headline_names_an_older_copy(self):
        """A submission new to its branch names the older branch's version it updates."""
        result = {**ADDON, "new": False, "release": "piers", "branch": "piers",
                  "from_branch": "omega", "base_facts": {"version": "1.1.0"}}
        self.assertEqual(skin.headline(result, addon.ADDON_WORDS),
                         "**Add-on check** · `script.test` 1.2.0, updates 1.1.0 from "
                         "Kodi 21 (Omega), new to Kodi 22 (Piers)")

    def test_checks_list_new_and_old_findings_from_the_repo_root(self):
        """The checks file lists new and already-there findings, errors first, one line each."""
        new = kdk_row("addon.schema", "warning", "bad\nelement")
        old = {**kdk_row("lang.code-unknown", "error", "no language prs", "resources/x"),
               "status": "there"}
        text = addon.checks_text({"folder": "script.test", "rows": [new], "there": [old]})
        self.assertIn("- error lang.code-unknown script.test/resources/x:3: no language prs\n"
                      "- warning addon.schema script.test/addon.xml:3: bad element", text)
        empty = addon.checks_text({"folder": "script.test", "rows": [], "there": []})
        self.assertIn("Nothing: the add-on check found no problems.", empty)


if __name__ == "__main__":
    unittest.main()
