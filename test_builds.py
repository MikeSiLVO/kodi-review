"""Offline tests for finding why a pull request's Jenkins build failed."""

import unittest
import urllib.error
from unittest import mock

import builds

PR = "https://jenkins.kodi.tv/job/buildMulti-PR-pipeline/job/PR-7/3/"
OSX = "https://jenkins.kodi.tv/job/OSX-64/49232/"
CLANG = "/Users/Shared/jenkins/workspace/OSX-64/"
FILES = {"xbmc/filesystem/BlurayDirectory.h", "xbmc/utils/Timer.cpp",
         "tools/depends/target/openssl/OPENSSL-VERSION"}


def missing(url, _limit=None):
    """Raise the 404 Jenkins gives for a report or log a build doesn't have."""
    raise urllib.error.HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]


class LogTests(unittest.TestCase):
    """Causes read from a console log."""

    def test_machine_problems_ask_for_a_rerun(self):
        """Disk space, a lost machine and a checkout out of retries are named with a rerun note."""
        full = "LLVM ERROR: IO failure on output stream: No space left on device\n"
        lost = "Caused: java.io.IOException: Backing channel 'OSX-M1' is disconnected.\n"
        retried = ("ERROR: Checkout failed\nstderr: fatal: ambiguous argument '29e8b1a3^{commit}': "
                   "unknown revision or path not in the working tree.\nRetrying after 10 seconds\n")
        unfetched = retried + "ERROR: Maximum checkout retry attempts reached, aborting\n"
        self.assertEqual(builds.log_cause(full, FILES), builds.Cause(
            "the build machine ran out of disk space, a rerun may pass", False))
        self.assertEqual(builds.log_cause(lost, FILES), builds.Cause(
            "the build machine disconnected, a rerun may pass", False))
        self.assertEqual(builds.log_cause(unfetched, FILES), builds.Cause(
            "Jenkins couldn't check out the commit, a rerun may pass", False))
        self.assertEqual(builds.log_cause(retried, FILES).text, "")

    def test_download_of_a_bumped_dependency(self):
        """A failed depends download names its tarball and notes when this PR bumps it."""
        log = ("download openssl-3.5.10.tar.gz attempt 1\nchecking for gcc... yes\n"
               "download openssl-3.5.10.tar.gz attempt 2\nmake[2]: *** [download] Error 1\n")
        self.assertEqual(builds.log_cause(log, FILES), builds.Cause(
            "can't download `openssl-3.5.10.tar.gz`, which this PR bumps; it may not be on the "
            "mirror yet", False))
        self.assertEqual(builds.log_cause(log.replace("openssl", "xz"), FILES),
                         builds.Cause("can't download `xz-3.5.10.tar.gz`, a rerun may pass", False))

    def test_compiler_error_at_a_repository_path(self):
        """The error nearest the first failed target is named at its repo path; repo errors show."""
        log = (f"{CLANG}build/build-exiv2/src/conftest.c:3:1: error: unknown type\n"
               + "[ 50%] Building CXX object\n" * 3
               + f"{CLANG}xbmc/utils/Foo.cpp:12:5: error: use of undeclared identifier 'x'\n"
               "make[2]: *** [build/utils/Foo.cpp.o] Error 1\n"
               f"{CLANG}xbmc/utils/Bar.cpp:3:1: error: later error\n")
        cause = builds.log_cause(log, FILES)
        self.assertEqual(cause[:2], (
            "build error at `xbmc/utils/Foo.cpp:12`: `use of undeclared identifier 'x'`", True))
        self.assertEqual(cause.excerpt, "xbmc/utils/Foo.cpp:12:5: error: use of undeclared "
                         "identifier 'x'\n\nxbmc/utils/Bar.cpp:3:1: error: later error")
        self.assertEqual(len(cause.blocks), 2)

    def test_samba_idl_error_is_no_cause(self):
        """An error Samba's IDL compiler goes on from is not named when another step fails."""
        log = ("source3/librpc/idl/smbXsrv.idl:308: error: Unable to determine origin of type "
               "`struct db_record'\nmake[2]: *** [version.cpp.o] Interrupt: 2\n")
        self.assertEqual(builds.log_cause(log, FILES).text, "")

    def test_each_error_once_with_its_notes(self):
        """Each distinct error shows once, cited one first, with includes, notes and repo code."""
        sdk = "/Applications/Xcode.app/SDKs/MacOSX.sdk/usr/include/c++/v1/__memory/unique_ptr.h"

        def error(header, name):
            return (f"In file included from {CLANG}xbmc/a.cpp:1:\n"
                    f"In file included from {CLANG}xbmc/b.h:2:\n"
                    f"In file included from {CLANG}xbmc/{header}:3:\n"
                    f"{sdk}:66:19: error: incomplete type '{name}'\n"
                    "    static_assert(sizeof(_Tp) >= 0);\n                  ^~~\n"
                    f"In file included from {CLANG}xbmc/a.cpp:1:\n"
                    f"{CLANG}xbmc/{header}:35:3: note: destructor first required here\n"
                    "   35 |   ~CDialog() override = default;\n      |   ^\n"
                    "1 error generated.\n")
        log = (error("Dialog.h", "CItem") + "[ 50%] Building CXX object\n"
               + error("Dialog.h", "CItem") + error("Other.h", "CView")
               + "make[2]: *** [build/Other.cpp.o] Error 1\n")
        cause = builds.log_cause(log, FILES)
        self.assertEqual(cause.blocks, (
            "In file included from xbmc/a.cpp:1:\nIn file included from xbmc/Other.h:3:\n"
            "c++/v1/__memory/unique_ptr.h:66:19: error: incomplete type 'CView'\n"
            "xbmc/Other.h:35:3: note: destructor first required here\n"
            "   35 |   ~CDialog() override = default;\n      |   ^",
            "In file included from xbmc/a.cpp:1:\nIn file included from xbmc/Dialog.h:3:\n"
            "c++/v1/__memory/unique_ptr.h:66:19: error: incomplete type 'CItem'\n"
            "xbmc/Dialog.h:35:3: note: destructor first required here\n"
            "   35 |   ~CDialog() override = default;\n      |   ^"))

    def test_errors_cap(self):
        """Errors past the cap are counted, not shown; the first always shows."""
        with mock.patch.object(builds, "ERRORS_LIMIT", 10):
            self.assertEqual(builds.blocks_text(("a" * 20, "b", "c")),
                             "a" * 20 + "\n\n(2 more errors left out)")
            self.assertEqual(builds.blocks_text(("a", "b")), "a\n\nb")

    def test_system_include_paths_cut(self):
        """System include paths are cut to the header; Windows and repo paths stay."""
        text = ("/opt/ndk/sysroot/usr/include/c++/v1/vector:3: error\n"
                r"C:\Program Files\Windows Kits\10\include\ucrt\stdio.h(1): error" "\n"
                "xbmc/addons/kodi-dev-kit/include/kodi/Filesystem.h:9: note")
        self.assertEqual(builds.excerpt(text), text.replace("/opt/ndk/sysroot/usr/include/", ""))

    def test_msvc_error_in_a_dependency(self):
        """An MSVC error outside the repository names the project it was building."""
        log = (r"C:\Program Files (x86)\Windows Kits\10\include\ucrt\stdio.h(1424): fatal error "
               "C1189: #error:  Macro definition of vsnprintf conflicts "
               r"[C:\jenkws\workspace\WIN-64\kodi-build.x64\build-libdvdread.vcxproj]" "\n")
        cause = builds.log_cause(log, FILES)
        self.assertEqual(cause[:2], (
            "build error in `libdvdread`: `C1189: #error: Macro definition of vsnprintf "
            "conflicts`", True))
        self.assertIn("[kodi-build.x64\\build-libdvdread.vcxproj]", cause.excerpt)

    def test_msvc_error_on_a_whole_file(self):
        """An MSVC error without a line is named at its repo path, or alone without a file."""
        log = (r"C:\jenkws\workspace\WIN-64-pipeline\xbmc\video\test\TestVideoInfoScanner.cpp : "
               "fatal error C1128: number of sections exceeded object file format limit: compile "
               r"with /bigobj [C:\jenkws\workspace\WIN-64-pipeline\kodi-test.vcxproj]" "\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error at `xbmc/video/test/TestVideoInfoScanner.cpp`: `C1128: number of sections "
            "exceeded object file format limit: compile with /bigobj`", True))
        log = "c1xx : fatal error C1083: Cannot open source file: 'a.cpp'\n"
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error: `C1083: Cannot open source file: 'a.cpp'`", True))

    def test_shader_error(self):
        """A Windows shader error with a column range is named at its repo path and line."""
        log = (r"C:\jenkws\workspace\WIN-64\system\shaders\output_d3d.fx(12,5-20): error X3004: "
               r"undeclared identifier 'foo'" "\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error at `system/shaders/output_d3d.fx:12`: "
            "`X3004: undeclared identifier 'foo'`", True))

    def test_msbuild_error(self):
        """An MSBuild error that says why is named; one that only passes a failure on is not."""
        follow = (r"C:\VS\Microsoft.CppCommon.targets(254,5): error MSB8066: Custom build for "
                  r"'x.rule' exited with code 1. [C:\jenkws\workspace\WIN-64\libkodi.vcxproj]" "\n")
        self.assertEqual(builds.log_cause(follow, FILES).text, "")
        missing_project = "MSBUILD : error MSB1009: Project file does not exist.\n"
        self.assertEqual(builds.log_cause(follow + missing_project, FILES)[:2], (
            "build error: `MSB1009: Project file does not exist.`", True))

    def test_projects_that_block_each_others_cmake(self):
        """A lost write to generate.stamp is no fault of the code; any error that says why wins."""
        root = r"C:\jenkws\workspace\WIN-ARM64-pipeline\kodi-build.arm64"
        clash = ('CUSTOMBUILD : CMake error : Cannot restore timestamp "C:/jenkws/workspace/'
                 'WIN-ARM64-pipeline/kodi-build.arm64/CMakeFiles/generate.stamp": Access is denied.'
                 f" [{root}\\build-nlohmann_json.vcxproj]\n")
        denied = ("  CMake Error at cmake/scripts/common/Macros.cmake:251 (file):\n"
                  "    file failed to open for writing (Permission denied):\n")
        stop = "ERROR: script returned exit code 1\n"
        self.assertEqual(builds.log_cause(clash + denied + stop, FILES), builds.Cause(
            "several projects ran CMake at once and blocked each other, a rerun may pass", False))
        self.assertEqual(builds.log_cause(denied + stop, FILES).text, "")
        for error in (r"C:\jenkws\workspace\WIN-64\xbmc\utils\Foo.cpp(12,5): error C2065: 'x': "
                      "undeclared identifier\n", "Foo.obj : error LNK2019: unresolved external\n",
                      "CMake Error at CMakeLists.txt:3 (message):\n  FFmpeg not found\n\n",
                      "MSBUILD : error MSB1009: Project file does not exist.\n"):
            with self.subTest(error=error):
                self.assertTrue(builds.log_cause(clash + error + stop, FILES).code)

    def test_cmake_message(self):
        """A CMake error gives its message; one saying only that a command failed gives none."""
        log = ("CMake Error at CMakeLists.txt:3 (message):\n  FFmpeg not found, please consider "
               "using\n  -DENABLE_INTERNAL_FFMPEG=ON\n\n\n-- Configuring incomplete, errors "
               "occurred!\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error: `FFmpeg not found, please consider using -DENABLE_INTERNAL_FFMPEG=ON`",
            True))
        self.assertEqual(builds.log_cause("CMake Error: The source directory does not exist.\n",
                                          FILES)[:2],
                         ("build error: `The source directory does not exist.`", True))
        failed = "CMake Error at a-build.cmake:49 (message):\n  Command failed: 2\n\n   'make'\n"
        self.assertEqual(builds.log_cause(failed, FILES).text, "")

    def test_patch_that_does_not_apply(self):
        """A failed patch names its file, and the dependency when its step shows in the log."""
        log = ("[  8%] Performing patch step for 'build-udfread'\npatching file src/udfread.c\n"
               "Hunk #1 FAILED at 1.\n"
               "1 out of 1 hunk FAILED -- saving rejects to file src/udfread.c.rej\n"
               "ninja: build stopped: subcommand failed.\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2],
                         ("a patch doesn't apply to `src/udfread.c` in `udfread`", True))
        mac = ("patching file 'libavformat/hls.c'\n"
               "1 out of 1 hunks failed--saving rejects to 'libavformat/hls.c.rej'\n"
               "make[2]: *** [ffmpeg-prefix/src/ffmpeg-stamp/ffmpeg-patch] Error 1\n")
        self.assertEqual(builds.log_cause(mac, FILES)[:2],
                         ("a patch doesn't apply to `libavformat/hls.c`", True))
        self.assertEqual(builds.log_cause("error: patch failed: src/f.c:1\n"
                                          "error: src/f.c: patch does not apply\n", FILES)[:2],
                         ("a patch doesn't apply to `src/f.c`", True))
        gone = ("can't find file to patch at input line 3\n|--- a/gone/f.c\n|+++ b/gone/f.c\n"
                "File to patch:\nSkip this patch? [y]\n1 out of 1 hunk ignored\n")
        self.assertEqual(builds.log_cause(gone, FILES)[:2],
                         ("a patch doesn't apply to `gone/f.c`", True))

    def test_android_packaging(self):
        """A packaging error gives the line that says why; a failed download asks for a rerun."""
        log = ("* What went wrong:\nExecution failed for task ':xbmc:processReleaseResources'.\n"
               "> Android resource linking failed\n"
               "     ERROR: /home/jenkins/workspace/android-arm@2/tools/android/packaging/xbmc/"
               "AndroidManifest.xml:45: AAPT: error: attribute foo not found.\n\n* Try:\n> x\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "Android packaging failed: `ERROR: tools/android/packaging/xbmc/AndroidManifest.xml:45:"
            " AAPT: error: attribute foo not found.`", True))
        down = ("* What went wrong:\n> Could not resolve com.android.tools.build:gradle:9.0.\n"
                "   > Could not GET 'https://dl.google.com/x.pom'. Received status code 503\n")
        self.assertEqual(builds.log_cause(down, FILES), builds.Cause(
            "Android packaging couldn't download a library, a rerun may pass", False))
        java = ("/home/jenkins/workspace/android-arm/xbmc/Main.java:9: error: cannot find symbol\n"
                "* What went wrong:\nExecution failed for task ':xbmc:compileReleaseJava'.\n"
                "> Compilation failed; see the compiler output below.\n* Try:\n")
        self.assertEqual(builds.log_cause(java, FILES)[:2], (
            "build error at `xbmc/Main.java:9`: `cannot find symbol`", True))

    def test_meson_error_names_the_dependency(self):
        """A Meson error is a build error in the dependency whose step failed."""
        log = ("meson.build:108:26: ERROR: Include dir /Library/jre/include does not exist.\n\n"
               "make[2]: *** [build/build-libbluray/src/build-libbluray-stamp/"
               "build-libbluray-configure] Error 1\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error in `libbluray`: `Include dir /Library/jre/include does not exist.`", True))

    def test_tool_missing_on_the_build_machine(self):
        """A missing tool is named only right before the MSBuild step that failed for it."""
        missing = "  ./buildhelpers.sh: line 50: make: command not found\n"
        failed = ("C:\\VC\\v170\\Microsoft.CppCommon.targets(254,5): error MSB8066: Custom build "
                  "for 'x' exited with code 2. [C:\\build\\kodi-build.vcxproj]\n")
        self.assertEqual(builds.log_cause(missing + failed, FILES), builds.Cause(
            "`make` is missing on the build machine", False))
        self.assertEqual(builds.log_cause(missing + "x\n" * 30 + failed, FILES).text, "")

    def test_xcode_error_is_no_link_error(self):
        """An xcodebuild error is a build error; the linkers' own errors are link errors."""
        log = 'xcodebuild: error: SDK "macosx99" cannot be located.\n'
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error: `SDK \"macosx99\" cannot be located.`", True))
        for linker in ("ld", "ld.lld", "lld-link"):
            self.assertEqual(builds.log_cause(f"{linker}: error: no symbol x\n", FILES)[:2],
                             (f"link error: `{linker}: error: no symbol x`", True))

    def test_failed_disk_image(self):
        """A disk image that can't be made is named by its own error and isn't the PR's code."""
        log = ("hdiutil: create failed - No such file or directory\n"
               "hdiutil: convert failed - No such file or directory\n"
               "ninja: build stopped: subcommand failed.\n")
        self.assertEqual(builds.log_cause(log, FILES), builds.Cause(
            "the Mac disk image couldn't be made: `No such file or directory`", False))

    def test_crashed_tests_name_the_running_one(self):
        """A crash names the test running or just ended, the PR's own as code; else no cause."""
        log = ("[ RUN      ] TestUri.Parse\n[       OK ] TestUri.Parse (0 ms)\n"
               "[ RUN      ] Modes/TestTimer.Restart/1\n"
               "run-tests: line 10: 35918 Segmentation fault (core dumped) build/kodi-test\n")
        self.assertEqual(builds.log_cause(log, {"xbmc/Other.cpp"}), builds.Cause(
            "the tests crashed in `Modes/TestTimer.Restart/1`, outside this PR's changes, a rerun "
            "may pass", False))
        cause = builds.log_cause(log, FILES)
        self.assertEqual(cause[:2], ("the tests crashed in `Modes/TestTimer.Restart/1`", True))
        self.assertIn("Segmentation fault", cause.excerpt)
        run, crash = log.splitlines()[2:]
        for end in ("[       OK ] Modes/TestTimer.Restart/1 (1 ms)",
                    "[  FAILED  ] Modes/TestTimer.Restart/1, where GetParam() = 1 (1 ms)"):
            self.assertEqual(builds.log_cause(f"{run}\n{end}\n", FILES).text, "")
            self.assertEqual(builds.log_cause(f"{run}\n{end}\n{crash}\n", FILES).text,
                             "the tests crashed right after `Modes/TestTimer.Restart/1`")

    def test_a_failed_step_the_build_goes_on_past(self):
        """A failed step with no error before it doesn't hide the error of a later one."""
        log = ("ERROR: please set PREFIX\ngmake: *** [../../xbmc-addons.include:79: x] Error 1\n"
               + "[ 50%] Building CXX object\n" * builds.ERROR_WINDOW
               + f"{CLANG}xbmc/utils/Foo.cpp:12:5: error: unknown type\n"
               "gmake[3]: *** [Foo.cpp.o] Error 1\n")
        self.assertEqual(builds.log_cause(log, FILES)[:2], (
            "build error at `xbmc/utils/Foo.cpp:12`: `unknown type`", True))

    def test_unknown_log(self):
        """A log matching no known pattern gives no cause, only the log for the model."""
        log = "ERROR: script returned exit code 1\nFinished: FAILURE\n"
        self.assertEqual(builds.log_cause(log, FILES), builds.Cause("", False, log.strip()))

    def test_log_shown_to_the_model(self):
        """The model gets each early line on an error once, then the log's end, up to a cap."""
        early = ["signing failed: /Users/Shared/jenkins/workspace/OSX-64@2/Kodi.app", "step 1"] * 2
        end = ["[Pipeline] sh"] + [f"line {n}" for n in range(builds.END_LINES)]
        shown = builds.log_shown(early + end)
        self.assertTrue(shown.startswith("signing failed: Kodi.app\n\n[...]\n\nline 0\nline 1\n"))
        self.assertTrue(shown.endswith(f"\nline {builds.END_LINES - 1}"))
        with mock.patch.object(builds, "LOG_SHOWN_LIMIT", 8):
            self.assertEqual(builds.log_shown(early + end), shown[-8:])


class ReportTests(unittest.TestCase):
    """Causes read from Jenkins' test and warning reports."""

    def report(self, answers):
        """Return a patch of api answering by URL suffix, 404 for anything else."""
        def answer(url):
            for suffix, value in answers.items():
                if url.startswith(OSX + suffix):
                    return value
            return missing(url)
        return mock.patch.object(builds, "api", side_effect=answer)

    def test_failed_test_outside_the_change(self):
        """A failed test the PR doesn't touch asks for a rerun; one it touches is its code."""
        cases = {"suites": [{"cases": [
            {"className": "TestTimer", "name": "Restart", "status": "FAILED",
             "errorDetails": "Expected: true", "errorStackTrace": "TestTimer.cpp:40"},
            {"className": "TestUri", "name": "Parse", "status": "REGRESSION"},
            {"className": "TestUri", "name": "Ok", "status": "PASSED"}]}]}
        with self.report({"testReport/": cases}):
            cause = builds.tests_cause(OSX, FILES)
            self.assertEqual(cause and cause[:2], ("`TestTimer.Restart` failed with 1 more", True))
            self.assertIn("TestTimer.Restart\nExpected: true\nTestTimer.cpp:40",
                          cause and cause.excerpt or "")
            self.assertEqual(builds.tests_cause(OSX, {"xbmc/Other.cpp"}), builds.Cause(
                "`TestTimer.Restart` failed with 1 more, outside this PR's changes, a rerun "
                "may pass", False))
        with mock.patch.object(builds, "api", side_effect=missing):
            self.assertIsNone(builds.tests_cause(OSX, FILES))

    def test_failed_test_in_a_changed_file(self):
        """A failure in a file the PR changes is its code, whatever the suite is called."""
        case = {"className": "All/TestDisc", "name": "IsFound/1", "status": "FAILED",
                "errorDetails": r"C:\jenkws\workspace\WIN-64\xbmc\utils\Timer.cpp:9" "\nExpected"}
        with self.report({"testReport/": {"suites": [{"cases": [case]}]}}):
            cause = builds.tests_cause(OSX, FILES)
        self.assertEqual(cause and cause[:2], ("`All/TestDisc.IsFound/1` failed", True))

    def test_report_the_tests_never_finished(self):
        """The stand-in test Jenkins gives for an empty report is no failed test."""
        case = {"className": "gtestresults.xml", "name": "[empty]", "status": "FAILED"}
        with self.report({"testReport/": {"suites": [{"cases": [case]}]}}):
            self.assertIsNone(builds.tests_cause(OSX, FILES))

    def test_warning_limit(self):
        """A failed warning limit lists the warnings in the PR's files, by file."""
        issues = {"issues": [
            {"fileName": "xbmc/filesystem/BlurayDirectory.h", "lineStart": 44,
             "category": "-Wdefaulted-function-deleted", "message": "move is deleted"},
            {"fileName": "xbmc/filesystem/BlurayDirectory.h", "lineStart": 45},
            {"fileName": "xbmc/pvr/addons/PVRClients.cpp", "lineStart": 1045}]}
        failed = {"qualityGates": {"overallResult": "FAILED"}}
        answers = {"warnings-ng/": {"tools": [{"id": "clang"}]}, "clang/all/": issues,
                   "clang/api/": failed}
        with self.report(answers):
            cause = builds.warnings_cause(OSX, FILES)
            self.assertEqual(cause and cause[:2], (
                "over the warning limit, with 2 clang warnings in this PR's files: "
                "`xbmc/filesystem/BlurayDirectory.h` lines 44, 45", True))
            self.assertIn("xbmc/filesystem/BlurayDirectory.h:44: -Wdefaulted-function-deleted: "
                          "move is deleted\n", cause and cause.excerpt or "")
            self.assertEqual(builds.warnings_cause(OSX, {"xbmc/Other.cpp"}), builds.Cause(
                "over the warning limit, with no warnings in this PR's files", False))
        with self.report(dict(answers, **{"clang/api/": {"qualityGates": {
                "overallResult": "PASSED"}}})):
            self.assertIsNone(builds.warnings_cause(OSX, FILES))


class BuildTests(unittest.TestCase):
    """A PR build's failed platforms, grouped by cause."""

    def log(self, *platforms, end=""):
        """Return a patch of fetch answering a PR build's log with these platforms' results."""
        lines = ["Timeout set to expire in 5 hr 0 min"]
        for number, (name, result) in enumerate(platforms, 1):
            job = f"{name} #{number}"
            lines.append(f"{name}: started {job} https://jenkins.kodi.tv/job/{name}/{number}/")
            if result:
                lines.append(f"{name}: {name} xbmc-PR7-ab12cd3-#{number} finished with {result}")
        text = "\n".join([*lines, end, "Finished: FAILURE"])
        return mock.patch.object(builds, "fetch", return_value=text.encode())

    def test_a_retried_platform_counts_its_last_try(self):
        """A platform started again after a known failure is judged on the later build alone."""
        log = ("OSX-64: started OSX-64 #1 https://jenkins.kodi.tv/job/OSX-64/1/\n[Pipeline] echo\n"
               "OSX-64: OSX-64 xbmc-PR7-ab12cd3-#1 finished with FAILURE\n"
               "OSX-64: known failure, retrying (1 of 2)\n"
               "OSX-64: started OSX-64 #2 https://jenkins.kodi.tv/job/OSX-64/2/\n"
               "TVOS: started TVOS #5 https://jenkins.kodi.tv/job/TVOS/5/\n"
               "OSX-64: OSX-64 xbmc-PR7-ab12cd3-#2 finished with SUCCESS\n")
        self.assertEqual(builds.platform_builds(log), {
            "OSX-64": ("https://jenkins.kodi.tv/job/OSX-64/2/", "SUCCESS"),
            "TVOS": ("https://jenkins.kodi.tv/job/TVOS/5/", "")})

    def test_times_before_the_lines_are_cut(self):
        """A log reads the same with Jenkins' time before each line, one inside a line stays."""
        log = "OSX-64: started OSX-64 #1\n\nat [2026-12-25T21:50:55.594Z] é"
        stamped = "\n".join(f"[2026-12-25T21:50:55.594Z] {line}" for line in log.split("\n"))
        for text in (log, stamped):
            with mock.patch.object(builds, "fetch", return_value=text.encode()) as fetch:
                self.assertEqual(builds.build_log(OSX), log)
            fetch.assert_called_once_with(f"{OSX}consoleText", builds.LOG_LIMIT)

    def test_platforms_group_by_cause(self):
        """Platforms with one cause share a group; passed ones are left out."""
        warned = builds.Cause("over the warning limit, with 1 clang warning in this PR's files",
                              True, "x.h:1: warning")
        causes = {"OSX": warned, "WIN": builds.Cause("", False)}
        with self.log(("OSX-64", "FAILURE"), ("OSX-ARM64", "FAILURE"), ("WIN-64", "FAILURE"),
                      ("LINUX", "SUCCESS")), \
                mock.patch.object(builds, "mark_shared"), \
                mock.patch.object(builds, "platform_cause",
                                  side_effect=lambda url, _files: causes[url.split("/")[4][:3]]):
            self.assertEqual(builds.failure_causes(PR, FILES), [
                {"platforms": [["OSX-64", "https://jenkins.kodi.tv/job/OSX-64/1/"],
                               ["OSX-ARM64", "https://jenkins.kodi.tv/job/OSX-ARM64/2/"]],
                 "text": warned.text, "code": True, "excerpt": "x.h:1: warning"},
                {"platforms": [["WIN-64", "https://jenkins.kodi.tv/job/WIN-64/3/"]],
                 "text": "", "code": False, "excerpt": ""}])

    def test_unnamed_failures_keep_their_logs(self):
        """Platforms with no cause found share one entry holding each one's log."""
        with self.log(("OSX-64", "FAILURE"), ("WIN-64", "FAILURE"), ("TVOS", "FAILURE")), \
                mock.patch.object(builds, "platform_cause", side_effect=[
                    builds.Cause("", False, "a"), builds.Cause("", False, "b"),
                    builds.Cause("", False)]):
            cause, = builds.failure_causes(PR, FILES)
        self.assertEqual([name for name, _ in cause["platforms"]], ["OSX-64", "WIN-64", "TVOS"])
        self.assertEqual((cause["excerpt"], cause["logs"]), ("", {"OSX-64": "a", "WIN-64": "b"}))

    def test_with_names(self):
        """A named platform leaves the unnamed entry; platforms with one name share an entry."""
        spots = [["OSX-64", "u1"], ["TVOS", "u2"], ["WIN-64", "u3"]]
        known = {"platforms": [["FreeBSD", "u4"]], "text": "timed out", "code": True, "excerpt": ""}
        unnamed = {"platforms": spots, "text": "", "code": False, "excerpt": ""}
        named = {"platforms": spots[:2], "text": "no signing", "code": False, "excerpt": ""}
        names = {"u1": "no signing", "u2": "no signing", "u4": "another"}
        self.assertEqual(builds.with_names([unnamed, known], names),
                         [known, named, unnamed | {"platforms": spots[2:]}])
        self.assertEqual(builds.with_names([unnamed], names | {"u3": "no signing"}),
                         [named | {"platforms": spots}])
        self.assertEqual(builds.with_names([known, unnamed], {}), [known, unnamed])

    def test_errors_show_once_across_groups(self):
        """An error shows under its first group; a later group with it names those platforms."""
        one, two = "xbmc/x.h:1:1: error: one", "xbmc/y.h:2:1: error: two"
        causes = {"OSX": builds.Cause("a", True, one, (one,)),
                  "LIN": builds.Cause("b", True, two, (two, one.replace("xbmc/", "xbmc\\"))),
                  "TVO": builds.Cause("c", True, one, (one,))}
        shown = "Also the errors shown above for OSX-64, OSX-ARM64."
        with self.log(*((name, "FAILURE") for name in ("OSX-64", "OSX-ARM64", "LINUX", "TVOS"))), \
                mock.patch.object(builds, "mark_shared"), \
                mock.patch.object(builds, "platform_cause",
                                  side_effect=lambda url, _files: causes[url.split("/")[4][:3]]):
            self.assertEqual([cause["excerpt"] for cause in builds.failure_causes(PR, FILES)],
                             [one, f"{two}\n\n{shown}", shown])

    def test_a_cause_other_authors_share_is_not_this_prs(self):
        """A code cause another author's recent build to the branch shares is marked, not code."""
        def params(pr, branch="master", author="dev"):
            return [{"parameters": [{"name": "ghprbPullId", "value": pr},
                                    {"name": "ghprbTargetBranch", "value": branch},
                                    {"name": "ghprbPullAuthorLogin", "value": author}]}]
        actions = {6: params("6"), 5: params("5"), 4: params("4"), 3: params("3", branch="Piers"),
                   2: params("2", author="me"), 1: params("1", author="me")}
        recent = {"builds": [{"url": f"https://jenkins.kodi.tv/job/OSX-64/{number}/",
                              "result": "SUCCESS" if number == 6 else "FAILURE", "actions": found}
                             for number, found in actions.items()]}
        broke = builds.Cause("build error at `a.cpp:1`: `x`", True, "log")
        for later, shared in ((broke, True), (builds.Cause("other", True), False)):
            by_build = [broke, builds.Cause("", False), later]
            with self.log(("OSX-64", "FAILURE")), \
                    mock.patch.object(builds, "api", return_value=recent) as api, \
                    mock.patch.object(builds, "platform_cause", side_effect=by_build) as read:
                cause = builds.failure_causes(PR, FILES)[0]
            self.assertEqual((cause["text"], cause["code"]),
                             (broke.text + builds.SHARED, False) if shared else (broke.text, True))
            read_builds = [call.args[0].split("/")[-2] for call in read.call_args_list]
            self.assertEqual(read_builds, ["1", "5", "4"])
            self.assertIn("https://jenkins.kodi.tv/job/OSX-64/api/json?", api.call_args.args[0])
        with self.log(("OSX-64", "FAILURE")), \
                mock.patch.object(builds, "api", side_effect=OSError("down")), \
                mock.patch.object(builds, "platform_cause", return_value=broke):
            self.assertTrue(builds.failure_causes(PR, FILES)[0]["code"])

    def test_timed_out_build(self):
        """A build its timeout cut off names the platforms still running; a stopped one doesn't."""
        platforms = (("TVOS", "SUCCESS"), ("WIN-UWP-64", ""))
        with self.log(*platforms, end="Cancelling nested steps due to timeout"):
            self.assertEqual(builds.failure_causes(PR, FILES), [
                {"platforms": [["WIN-UWP-64", "https://jenkins.kodi.tv/job/WIN-UWP-64/2/"]],
                 "text": "timed out after 5 hr 0 min, a rerun may pass", "code": False,
                 "excerpt": ""}])
        with self.log(*platforms, end="Aborted by a user"):
            self.assertEqual(builds.failure_causes(PR, FILES), [])

    def test_a_build_cancelled_in_the_queue_never_started(self):
        """A build aborted before a platform started has None for causes, a later abort doesn't."""
        queue = "Already running 1 builds across all nodes\nQueue task was cancelled\n"
        ended = "Finished: ABORTED\n"
        started = "TVOS: started TVOS #5 https://jenkins.kodi.tv/job/TVOS/5/\n"
        for log, causes in ((queue + ended, None), (started + queue + ended, []),
                            (queue + "Finished: FAILURE\n", [])):
            with self.subTest(log), \
                    mock.patch.object(builds, "fetch", return_value=log.encode()):
                self.assertEqual(builds.failure_causes(PR, FILES), causes)

    def test_an_aborted_platform_says_who_ended_it(self):
        """An aborted platform tells a person's stop from any other, with how long it ran."""
        by_hand = {"_class": "jenkins.model.CauseOfInterruption$UserInterruption"}
        upstream = {"_class": "hudson.model.Cause$UpstreamCause"}
        for facts, text in (
                ({"duration": 12_785_164, "actions": [{}, None, {"causes": [upstream]},
                                                      {"causes": [by_hand]}]},
                 "stopped by hand after 213 minutes, a rerun may pass"),
                ({"duration": 20_000, "actions": [{"causes": [upstream]}]},
                 "aborted after 1 minute, a rerun may pass"),
                (OSError("gone"), "aborted, a rerun may pass")):
            with self.subTest(text), self.log(("TVOS", "ABORTED"), ("WIN-64", "SUCCESS")), \
                    mock.patch.object(builds, "api", side_effect=[facts]):
                self.assertEqual(builds.failure_causes(PR, FILES), [
                    {"platforms": [["TVOS", "https://jenkins.kodi.tv/job/TVOS/1/"]],
                     "text": text, "code": False, "excerpt": ""}])

    def test_only_jenkins_pr_builds(self):
        """A status link anywhere but a Jenkins PR build is never fetched."""
        with mock.patch.object(builds, "fetch") as fetch:
            self.assertEqual(builds.failure_causes("https://example.com/job/1/", FILES), [])
        fetch.assert_not_called()

    def test_unreadable_platform_has_no_cause(self):
        """A platform whose log is gone gives no cause rather than failing the rest."""
        with mock.patch.object(builds, "api", side_effect=missing), \
                mock.patch.object(builds, "fetch", side_effect=missing):
            self.assertEqual(builds.platform_cause(OSX, FILES), builds.Cause("", False))


if __name__ == "__main__":
    unittest.main()
