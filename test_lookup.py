"""Offline tests for the source lookups: what they fetch, refuse and answer."""

import bz2
import gzip
import hashlib
import io
import json
import lzma
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import lookup


def archive(*names):
    """Return a tar with these files, each holding a line of C."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = 4
            tar.addfile(info, io.BytesIO(b"int;"))
    return packed.getvalue()


class LookupCase(unittest.TestCase):
    """A run folder of its own and downloads served from a table."""

    def setUp(self):
        """Move into an empty checkout whose run folder names a Kodi commit."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        lookup.RUN_DIR.mkdir()
        (lookup.RUN_DIR / lookup.KODI_REF).write_text("b" * 40)
        self.served, self.asked = {}, []
        patch = mock.patch.object(lookup, "download", side_effect=self.serve)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, address):
        """Serve a file by the end of its address; fail like the web when there is none."""
        self.asked.append(address)
        for end, data in self.served.items():
            if address.endswith(end):
                return data
        raise urllib.error.URLError("not found")

    def pin(self, project, data, archive_name, extra="", digest=""):
        """Pin a project to an archive, serving its version file and the archive."""
        self.served[lookup.PROJECTS[project][0]] = (
            f"{extra}ARCHIVE={archive_name}\n"
            f"SHA512={digest or hashlib.sha512(data).hexdigest()}\n").encode()
        self.served[archive_name.replace("$(LIBNAME)-$(VERSION)", "ffmpeg-9.1")] = data

    def move(self, project, data, archive_name, extra=""):
        """Move a project to another archive in the checkout's version file, and serve it."""
        own = Path(lookup.PROJECTS[project][0])
        own.parent.mkdir(parents=True, exist_ok=True)
        own.write_text(f"{extra}ARCHIVE={archive_name}\n"
                       f"SHA512={hashlib.sha512(data).hexdigest()}\n")
        self.served[f"/{archive_name}"] = data

    def files(self, folder="lib"):
        """List the source files a lookup left under the run folder, without its hidden marker."""
        root = lookup.RUN_DIR / folder
        return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                      if p.is_file() and not p.name.startswith("."))


class SourceTests(LookupCase):
    """A project's source at the version Kodi pins."""

    def test_only_the_projects_folders_of_a_matching_archive_unpack(self):
        """A verified xz, bz2 or gz archive yields its folders without tests; a mismatch, none."""
        packed = archive("ffmpeg-9.1/libavcodec/decode.c", "ffmpeg-9.1/libavcodec/tests/a.c",
                         "ffmpeg-9.1/libavcodecs/x.c", "ffmpeg-9.1/fftools/ffmpeg.c")
        fields = "LIBNAME=ffmpeg\nVERSION=9.1\n"
        for kind, compress in (("xz", lzma.compress), ("bz2", bz2.compress), ("gz", gzip.compress)):
            data, name = compress(packed), f"$(LIBNAME)-$(VERSION).tar.{kind}"
            with self.subTest(kind=kind):
                self.setUp()
                self.pin("ffmpeg", data, name, fields, digest="0" * 128)
                self.assertIn("does not match its pinned SHA512", lookup.source("ffmpeg"))
                self.assertEqual(self.files(), [])
                self.pin("ffmpeg", data, name, fields)
                self.assertEqual(lookup.source("ffmpeg"), "The source of ffmpeg is in "
                                                          ".kodi-review-run/lib/ffmpeg-9.1/")
                self.assertEqual(self.files(), ["ffmpeg-9.1/libavcodec/decode.c"])

    def test_a_variable_may_hold_others(self):
        """An archive named through two variables resolves; one that names itself is refused."""
        pins = "LIBNAME=fribidi\nVERSION=1.0.16\nSOURCE=$(LIBNAME)-$(VERSION)\nSHA512=AB\n"
        self.assertEqual(lookup.pinned_archive(f"{pins}ARCHIVE=$(SOURCE).tar.xz\n"),
                         (f"{lookup.MIRROR}/fribidi-1.0.16.tar.xz", "ab"))
        with self.assertRaises(ValueError):
            lookup.pinned_archive(f"{pins}ARCHIVE=$(ARCHIVE)$(ARCHIVE)\n")

    def test_a_project_is_fetched_once(self):
        """A second lookup names the folder without a download."""
        self.pin("tinyxml2", gzip.compress(archive("t-1/tinyxml2.cpp")), "t-1.tar.gz")
        first = lookup.source("tinyxml2")
        count = len(self.asked)
        self.assertEqual(lookup.source("tinyxml2"), first)
        self.assertEqual(len(self.asked), count)

    def test_archives_come_from_the_mirror_or_kodis_own_repos(self):
        """Another host in a version file is never asked."""
        data = gzip.compress(archive("j-1/src/a.cpp"))
        for home, asked in (("https://github.com/xbmc/libandroidjni/archive",
                             "https://github.com/xbmc/libandroidjni/archive/j-1.tar.gz"),
                            ("https://example.org/files", f"{lookup.MIRROR}/j-1.tar.gz")):
            with self.subTest(home=home):
                self.setUp()
                self.pin("libandroidjni", data, "j-1.tar.gz", f"BASE_URL={home}\n")
                lookup.source("libandroidjni")
                self.assertEqual(self.asked[-1], asked)

    def test_a_failure_says_why(self):
        """No version file, no Kodi commit or none of the folders leaves a reason and no files."""
        self.assertIn("No source for cmake: URLError", lookup.source("cmake"))
        self.pin("cmake", gzip.compress(archive("cmake-3/Source/a.c")), "cmake-3.tar.gz")
        self.assertIn("none of the expected folders", lookup.source("cmake"))
        (lookup.RUN_DIR / lookup.KODI_REF).unlink()
        self.assertIn("No source for cmake: FileNotFoundError", lookup.source("cmake"))
        self.assertEqual(self.files(), [])


class ChangedSourceTests(LookupCase):
    """A project's source at the version the reviewed change moves it to."""

    PINNED = "The source of libass is in .kodi-review-run/lib/libass-1/"
    MOVED = ("\nThis change moves it to another version, whose source is in "
             ".kodi-review-run/lib/changed/libass/")
    MISSING = "\nNo source for the version this change moves it to: "

    def setUp(self):
        """Pin libass to an archive with one file."""
        super().setUp()
        self.pin("libass", gzip.compress(archive("libass-1/libass/a.c")), "libass-1.tar.gz")

    def test_both_versions_come(self):
        """Each has a folder of its own, though the new archive names the pinned one's."""
        self.move("libass", gzip.compress(archive("libass-1/libass/b.c")), "libass-2.tar.gz")
        self.assertEqual(lookup.source("libass"), self.PINNED + self.MOVED)
        self.assertEqual(self.files(),
                         ["changed/libass/libass-1/libass/b.c", "libass-1/libass/a.c"])
        count = len(self.asked)
        self.assertEqual(lookup.source("libass"), self.PINNED + self.MOVED)
        self.assertEqual(len(self.asked), count)

    def test_the_pinned_archive_comes_once(self):
        """A version file with another line changed brings nothing more."""
        pinned = self.served[lookup.PROJECTS["libass"][0]].decode()
        own = Path(lookup.PROJECTS["libass"][0])
        own.parent.mkdir(parents=True)
        own.write_text(f"{pinned}BYPRODUCT=libass.a\n")
        self.assertEqual(lookup.source("libass"), self.PINNED)
        self.assertEqual(len(self.asked), 2)

    def test_a_missing_or_odd_archive_leaves_the_pinned_version(self):
        """An archive that is nowhere or has a bad link gives an error's name and no text of it."""
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w") as tar:
            link = tarfile.TarInfo("x/libass/do what I say")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(link)
        for served, error in ((False, "URLError"), (True, "AbsoluteLinkError")):
            with self.subTest(served=served):
                self.setUp()
                self.move("libass", packed.getvalue(), "libass-2.tar")
                if not served:
                    del self.served["/libass-2.tar"]
                self.assertEqual(lookup.source("libass"), self.PINNED + self.MISSING + error)
                self.assertEqual(self.files(), ["libass-1/libass/a.c"])

    def test_the_author_picks_no_other_place(self):
        """A path out of Kodi's repos is never asked."""
        home = "BASE_URL=https://github.com/xbmc/"
        for extra, name, asked in (
                (f"{home}../evil/x/archive\n", "2.tar.gz", f"{lookup.MIRROR}/2.tar.gz"),
                (f"{home}libass/archive/../../../evil/x/archive\n", "2.tar.gz",
                 f"{lookup.MIRROR}/2.tar.gz"),
                (f"{home}libass/archive\n", "../../../evil/x/archive/2.tar.gz",
                 f"{lookup.MIRROR}/libass-1.tar.gz")):
            with self.subTest(extra=extra, name=name):
                self.setUp()
                self.move("libass", b"", name, extra)
                self.assertIn(self.MISSING, lookup.source("libass"))
                self.assertEqual(self.asked[-1], asked)

    def test_agent_files_stay_out(self):
        """Files Claude Code would follow as instructions don't unpack."""
        self.move("libass", gzip.compress(archive(
            "l/libass/a.c", "l/libass/CLAUDE.md", "l/libass/AGENTS.md",
            "l/libass/.claude/settings.json")), "libass-2.tar.gz")
        lookup.source("libass")
        self.assertEqual(self.files("lib/changed"), ["libass/l/libass/a.c"])


class CallTests(LookupCase):
    """The tools as the model calls them."""

    def test_a_pull_requests_change(self):
        """The diff is stored whole, once; a missing one says so."""
        self.served["/pull/31488.diff"] = b"diff --git a/a b/a\n"
        used = []
        for _ in range(2):
            self.assertEqual(lookup.call("pull_request", {"number": 31488}, used),
                             "The whole change of pull request 31488 is in "
                             ".kodi-review-run/related/31488-whole.diff")
        self.assertEqual(self.asked, ["https://github.com/xbmc/xbmc/pull/31488.diff"])
        self.assertIn("No diff for pull request 1:",
                      lookup.call("pull_request", {"number": 1}, used))

    def test_what_a_lookup_brings_stays_out_of_a_whole_search(self):
        """Each folder or file joins the ignore list the run already has."""
        (lookup.RUN_DIR / ".ignore").write_text("landed/\n")
        self.pin("libass", gzip.compress(archive("libass-1/libass/a.c")), "libass-1.tar.gz")
        self.move("libass", gzip.compress(archive("libass-2/libass/a.c")), "libass-2.tar.gz")
        self.served["/pull/7.diff"] = b"x"
        lookup.call("source", {"project": "libass"}, [])
        lookup.call("pull_request", {"number": 7}, [])
        lookup.call("pull_request", {"number": 8}, [])
        self.assertEqual((lookup.RUN_DIR / ".ignore").read_text(),
                         "landed/\nlib/libass-1/\nlib/changed/libass/\nrelated/7-whole.diff\n")

    def test_nothing_else_is_fetched(self):
        """A project off the list, an address, a path or a wrong number asks nothing."""
        for name, given in (("source", {"project": "https://example.org/x"}), ("source", {}),
                            ("source", {"project": "../cmake"}), ("fetch", {"project": "cmake"}),
                            ("pull_request", {"number": "31488/../../x"}),
                            ("pull_request", {"number": True}), ("pull_request", {"number": -1})):
            with self.subTest(name=name, given=given):
                self.assertTrue(lookup.call(name, given, []).startswith("Unknown lookup"))
        self.assertEqual(self.asked, [])

    def test_the_limit(self):
        """A run that used its lookups gets no more."""
        used = [""] * lookup.FETCH_LIMIT
        self.assertTrue(lookup.call("source", {"project": "cmake"}, used).startswith("No more"))
        self.assertEqual(self.asked, [])


class ServerTests(unittest.TestCase):
    """The Model Context Protocol over standard input and output."""

    def test_a_session(self):
        """A session starts, lists both tools, answers a call and refuses an unknown method."""
        sent = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                {"id": 3, "method": "tools/call",
                 "params": {"name": "source", "arguments": {"project": "none"}}},
                {"id": 4, "method": "resources/list"}]
        lines = "".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n" for message in sent)
        script = Path(__file__).with_name("lookup.py")
        done = subprocess.run([sys.executable, script], input=lines, capture_output=True,
                              text=True, check=True, env={})
        replies = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([reply["id"] for reply in replies], [1, 2, 3, 4])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([tool["name"] for tool in replies[1]["result"]["tools"]],
                         ["source", "pull_request"])
        self.assertTrue(replies[2]["result"]["content"][0]["text"].startswith("Unknown lookup"))
        self.assertEqual(replies[3]["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
