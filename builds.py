"""Find why a pull request's Jenkins build failed, from its platform builds' reports and logs."""

import json
import re
import urllib.request
from pathlib import PurePosixPath
from typing import Any, NamedTuple

PR_BUILD = re.compile(r"https://jenkins\.kodi\.tv/job/buildMulti-PR-pipeline/job/PR-\d+/\d+/?")
PLATFORM_LINE = re.compile(r"^([\w.-]+): (?:started \S.* "
                           r"(https://jenkins\.kodi\.tv/job/[\w.-]+/\d+/)"
                           r"|\S.* finished with ([A-Z_]+))$", re.M)
FAILED = ("FAILURE", "UNSTABLE")
ABORTED = "ABORTED"
FETCH_TIMEOUT = 60
LOG_LIMIT = 96 * 1024 * 1024
ERROR_WINDOW = 2000
STAMP = re.compile(rb"^\[\d{4}-\d\d-\d\dT[\d:.]+Z\] ?", re.M)
ERROR_CONTEXT = 12
EXCERPT_LIMIT = 6000
ERRORS_LIMIT = 12_000
PATCH_WINDOW = 200
END_LINES = 300
HINTS_SHOWN = 60
HINT_WIDTH = 300
LOG_SHOWN_LIMIT = 48_000
CODE_LINES = 2
SHOWN_ABOVE = "Also the errors shown above for {}."
SHOWN_FILES = 3
MESSAGE_LIMIT = 120
TEST_FIELDS = "className,name,status,errorDetails,errorStackTrace"
# Jenkins' stand-in test for a report file the test program never finished
NO_REPORT = "[empty]"
RERUN = ", a rerun may pass"
SHARED = ", also failing on other pull requests"
RECENT_BUILDS = 30
OTHER_PRS = 2
READ_LIMIT = 4
PARAMETERS = "actions[parameters[name,value]]"
TIMED_OUT = re.compile(r"^Cancelling nested steps due to timeout$", re.M)
TIME_LIMIT = re.compile(r"^Timeout set to expire in (.+)$", re.M)
INFRA = ((re.compile(r"No space left on device"), "the build machine ran out of disk space"),
         (re.compile(r"Backing channel '[^']*' is disconnected|ChannelClosedException"),
          "the build machine disconnected"),
         (re.compile(r"^ERROR: Maximum checkout retry attempts reached", re.M),
          "Jenkins couldn't check out the commit"))
STOP = re.compile(r"^(?:g?make(?:\[\d+\])?: \*\*\* \[|ninja: build stopped|\*\* BUILD FAILED \*\*"
                  r"|ERROR: script returned exit code \d)")
DOWNLOAD_STOP = re.compile(r"\*\*\* \[download\] Error")
DOWNLOAD = re.compile(r"\bdownload (\S+?) attempt \d+")
# Samba's IDL compiler prints this error and goes on
COMPILER_ERROR = re.compile(r"^\s*(\S.*?):(\d+)(?::\d+)?: (?:fatal )?error: "
                            r"(?!Unable to determine origin of type)(.+)$")
# C is the compiler, X a shader, RC a resource file; an error on a whole file has no line
MSVC_ERROR = re.compile(r"^\s*(.+?)(?:\((\d+)(?:,\d+(?:-\d+)?)?\)|\s): (?:fatal )?error "
                        r"((?:C|X|RC)\d{4}): (.+?)(?: \[([^\]]+)\])?\s*$")
MSBUILD_ERROR = re.compile(r"^\s*\S.*?\s?: error (MSB\d{4}): (.+?)(?: \[([^\]]+)\])?\s*$")
LINK_ERROR = re.compile(r"undefined reference to|Undefined symbols for architecture"
                        r"|error LNK\d{4}|\bl?ld(?:\.\w+|-link)?: error")
CMAKE_ERROR = re.compile(r"^CMake Error(?: at (\S+?):(\d+)[^:]*)?:\s*(.*)$")
# every Visual Studio project replaces this file when it checks whether CMake has to run again
STAMP_CLASH = re.compile(r"CMake error : Cannot restore timestamp \"[^\"]*/generate\.stamp\"")
MESON_ERROR = re.compile(r"^(\S*meson\.build):(\d+):\d+: ERROR: (.+)$")
MISSING_TOOL = re.compile(r": line \d+: (\S+): command not found$")
XCODE_ERROR = re.compile(r"^xcodebuild: error: (.+)$")
DISK_IMAGE_ERROR = re.compile(r"^hdiutil: create failed - (.+)$")
PATCH_ERROR = re.compile(r"^(?:\d+ out of \d+ hunks? (?:FAILED -- saving rejects to file"
                         r"|failed--saving rejects to) (.+)\.rej'?"
                         r"|error: (.+): patch does not apply"
                         r"|can't find file to patch at input line \d+)$")
PATCH_TARGET = re.compile(r"^\|\+\+\+ (?:b/)?(\S+)")
PATCH_STEP = re.compile(r"Performing patch step for '(?:build-)?([\w.+-]+)'")
GRADLE_ERROR = "* What went wrong:"
GRADLE_FETCH = re.compile(r"Could not (?:GET|HEAD) |Connection (?:refused|reset|timed out)")
# says a step failed, never why
FOLLOW_ON = re.compile(r"Command failed|exited (?:with code|prematurely)"
                       r"|Compilation (?:failed|error)")
CRASH = re.compile(r": line \d+: +\d+ (?:Segmentation fault|Bus error|Abort|Illegal instruction|"
                   r"Trace/BPT trap|Floating point exception).*kodi-test")
HINT = re.compile(r"\b(?:error|fatal|failed|failure|cannot|can't|unable|denied|not found|exception"
                  r"|killed)\b(?!\.)", re.I)
RUNNING_TEST = re.compile(r"\[ RUN      \] (\S+)")
ENDED_TEST = re.compile(r"\[\s+(?:OK|FAILED|SKIPPED)\s+\] ([^\s,]+)")
INCLUDED = re.compile(r"^(?:In file included from |\s+from \S|\S.*: In (?:\w+ )*?(?:function|"
                      r"constructor|destructor|instantiation of)\b)")
NOTE = re.compile(r"^\s*\S.*?:\d+(?::\d+)?:\s+(?:note:|required (?:from|by)\b)")
BLOCK_END = re.compile(r"^(?:\d+ errors? generated\.|\[\s*\d+%\] |.*: warning[: ])")
SYSTEM_INCLUDE = re.compile(r"(?<![\w.@-])/[^\s'\"`()]*?/include/")
PATH_DIRS = re.compile(r"(?:[A-Za-z]:)?(?:[^\s:'\"`()]*[/\\])+")
PROJECT = re.compile(r"\s*\[[^\]]*\]$")
WORKSPACE = re.compile(r"^.*?workspace[/\\][^/\\]+[/\\]")
WORKSPACE_ANY = re.compile(r"(?:[A-Za-z]:)?[/\\][^\s\[\]()]*?workspace[/\\][^/\\\s]+[/\\]")
REPO_PATH = re.compile(r"^(?:xbmc|cmake|addons|system|lib|tools/(?!depends/(?:target|native)/"
                       r"[^/]+/[^/]+/))/")
DEPENDENCY = re.compile(r"(?:^|[/\\])(?:build-([\w.+-]+?)(?:\.vcxproj)?|tools[/\\]depends[/\\]"
                        r"(?:target|native)[/\\]([\w.+-]+))(?:[/\\]|$)")
TARBALL = re.compile(r"^(.+?)-\d")


class Cause(NamedTuple):
    """Why one platform failed, whether this PR's code caused it, its log text and error blocks."""

    text: str
    code: bool
    excerpt: str = ""
    blocks: tuple[str, ...] = ()


def fetch(url, limit=None) -> bytes:
    """Fetch a Jenkins page's body, up to an optional byte cap."""
    request = urllib.request.Request(url, headers={"User-Agent": "kodi-review"})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as reply:
        return reply.read(limit) if limit else reply.read()


def api(url) -> Any:
    """Fetch a Jenkins JSON API answer."""
    return json.loads(fetch(url))


def build_log(build) -> str:
    """Fetch a Jenkins build's log up to the size limit, without the time before each line."""
    log = fetch(build.rstrip("/") + "/consoleText", LOG_LIMIT)
    return STAMP.sub(b"", log).decode(errors="replace")


def failure_causes(url, files) -> Any:
    """Say why each platform of a PR build failed, by cause; None if cancelled before any ran."""
    if not PR_BUILD.fullmatch(url):
        return []
    log = build_log(url)
    if cancelled_early(log):
        return None
    limit = TIME_LIMIT.search(log) if TIMED_OUT.search(log) else None
    groups: dict[tuple[str, bool], dict[str, str]] = {}
    excerpts: dict[tuple[str, bool], str] = {}
    errors: dict[tuple[str, bool], list[str]] = {}
    logs = {}
    for name, (link, result) in platform_builds(log).items():
        if (cause := job_cause(link, result, files, limit)) is None:
            continue
        groups.setdefault(cause[:2], {})[name] = link
        excerpts.setdefault(cause[:2], cause.excerpt if cause.text else "")
        if not cause.text and cause.excerpt:
            logs[name] = cause.excerpt
        if cause.blocks:
            errors.setdefault(cause[:2], []).extend(cause.blocks)
    excerpts.update(group_errors(errors, groups))
    causes = [{"platforms": [[name, link] for name, link in names.items()], "text": text,
               "code": code, "excerpt": excerpts[text, code]}
              | ({"logs": logs} if logs and not text else {})
              for (text, code), names in groups.items()]
    mark_shared(causes, files)
    return causes


def cancelled_early(log):
    """Whether a PR build was cancelled before any platform started, such as in Jenkins' queue."""
    return log.rstrip().endswith("Finished: ABORTED") and not platform_builds(log)


def with_names(causes, names):
    """Return the causes with each unnamed platform given the cause found for its build link."""
    known = [cause for cause in causes if cause["text"]]
    unnamed = [cause for cause in causes if not cause["text"]]
    found: dict[str, list[list[str]]] = {}
    left = []
    for cause in unnamed:
        for name, link in cause["platforms"]:
            if text := names.get(link):
                found.setdefault(text, []).append([name, link])
        rest = [spot for spot in cause["platforms"] if not names.get(spot[1])]
        left += [cause | {"platforms": rest}] if rest else []
    return known + [{"platforms": spots, "text": text, "code": False, "excerpt": ""}
                    for text, spots in found.items()] + left


def platform_builds(log) -> dict[str, tuple[str, str]]:
    """Map each platform a PR build started to last try's link and result, empty if unfinished."""
    found = {}
    for name, link, result in PLATFORM_LINE.findall(log):
        if link:
            found[name] = (link, "")
        elif name in found:
            found[name] = (found[name][0], result)
    return found


def job_cause(link, result, files, limit):
    """Return why one platform build failed, was aborted or timed out; None for any other result."""
    if result in FAILED:
        return platform_cause(link, files)
    if result == ABORTED:
        return aborted_cause(link)
    if limit and not result:
        return Cause(f"timed out after {limit[1]}{RERUN}", False)
    return None


def aborted_cause(build):
    """Say that a platform build was aborted, by hand or not and after how long if Jenkins says."""
    try:
        facts = api(f"{build}api/json?tree=duration,actions[causes[_class]]")
        minutes = max(1, round(facts["duration"] / 60_000))
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"No abort details for {build}: {err!r}")
        return Cause(f"aborted{RERUN}", False)
    stopped = any((cause.get("_class") or "").endswith("UserInterruption")
                  for action in facts.get("actions") or [] if action
                  for cause in action.get("causes") or [])
    return Cause(f"{'stopped by hand' if stopped else 'aborted'} after {minutes} "
                 f"minute{'s' if minutes != 1 else ''}{RERUN}", False)


def mark_shared(causes, files):
    """Mark causes another author's recent PR build failed with too as shared, not code."""
    for cause in causes:
        if not cause["code"]:
            continue
        try:
            also = shared(cause, files)
        except (OSError, ValueError, KeyError, TypeError) as err:
            print(f"No other PR builds: {err!r}")
            return
        if also:
            cause["text"] += SHARED
            cause["code"] = False


def shared(cause, files):
    """Whether another PR failed a platform of this cause the same way; a few builds are read."""
    compared, reads = set(), 0
    for _, link in cause["platforms"][:READ_LIMIT]:
        for pr, other in other_failures(link):
            if pr in compared or len(compared) >= OTHER_PRS or reads >= READ_LIMIT:
                continue
            reads += 1
            text = platform_cause(other, files).text
            if text == cause["text"]:
                return True
            if text:
                compared.add(pr)
    return False


def other_failures(link):
    """List a platform's recent failed builds of other authors' PRs to the build's branch."""
    tree = f"builds[url,result,{PARAMETERS}]%7B0,{RECENT_BUILDS}%7D"
    recent = api(f"{link.rstrip('/').rpartition('/')[0]}/api/json?tree={tree}").get("builds") or []
    ours = next((build for build in recent if build["url"] == link), {})
    pr, branch, author = (parameter(ours, name) for name in
                          ("ghprbPullId", "ghprbTargetBranch", "ghprbPullAuthorLogin"))
    return [(parameter(other, "ghprbPullId"), other["url"]) for other in recent
            if other["result"] in FAILED and parameter(other, "ghprbPullId") not in ("", pr)
            and parameter(other, "ghprbTargetBranch") == branch
            and parameter(other, "ghprbPullAuthorLogin") != author]


def parameter(build, name):
    """Return a Jenkins build's last non-empty value for a parameter, or an empty string."""
    values = [p.get("value") for action in build.get("actions") or [] if action
              for p in action.get("parameters") or [] if p.get("name") == name]
    return next((str(v) for v in reversed(values) if v), "")


def platform_cause(build, files):
    """Say why one platform build failed and if this PR's code caused it; no text if unknown."""
    try:
        return (tests_cause(build, files) or warnings_cause(build, files)
                or log_cause(build_log(build), files))
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"No cause for {build}: {err!r}")
        return Cause("", False)


def tests_cause(build, files):
    """Name the failed tests from the build's test report, or None without a report or failures."""
    try:
        report = api(f"{build}testReport/api/json?tree=suites[cases[{TEST_FIELDS}]]")
    except OSError:
        return None
    failed = [case for suite in report.get("suites") or [] for case in suite.get("cases") or []
              if case["status"] in ("FAILED", "REGRESSION") and case["name"] != NO_REPORT]
    if not failed:
        return None
    names = [(case["className"].rpartition(".")[2], case["name"]) for case in failed]
    text = f"`{names[0][0]}.{names[0][1]}` failed"
    if len(failed) > 1:
        text += f" with {len(failed) - 1} more"
    shown = "\n\n".join(f"{suite}.{name}\n{case.get('errorDetails') or ''}\n"
                        f"{case.get('errorStackTrace') or ''}"
                        for (suite, name), case in zip(names, failed, strict=True))
    if not tests_touched([suite for suite, _ in names], shown, files):
        return Cause(f"{text}, outside this PR's changes{RERUN}", False)
    return Cause(text, True, excerpt(shown))


def tests_touched(suites, told, files):
    """Whether a changed file is named for a test suite, or by path in the test output."""
    stems = {PurePosixPath(path).stem for path in files}
    told = told.replace("\\", "/")
    return (any(name in stems or name.removeprefix("Test") in stems
                for suite in suites for name in suite.split("/"))
            or any(path in told for path in files))


def crash_cause(lines, files):
    """Name the test the test program died in or right after, or None when it didn't."""
    runs = [(n, found[1]) for n, line in enumerate(lines) if (found := RUNNING_TEST.search(line))]
    if not runs:
        return None
    start, name = runs[-1]
    after = "\n".join(lines[start:])
    ended = name in ENDED_TEST.findall(after)
    if ended and not CRASH.search(after):
        return None
    text = f"the tests crashed {'right after' if ended else 'in'} `{name}`"
    if not tests_touched([name.rpartition(".")[0]], after, files):
        return Cause(f"{text}, outside this PR's changes{RERUN}", False)
    return Cause(text, True, excerpt(after))


def warnings_cause(build, files):
    """Say which warnings in this PR's files broke the warning limit, or None if it held."""
    try:
        tools = api(build + "warnings-ng/api/json").get("tools") or []
    except OSError:
        return None
    for tool in tools:
        report = api(f"{build}{tool['id']}/api/json")
        if (report.get("qualityGates") or {}).get("overallResult") != "FAILED":
            continue
        issues = api(f"{build}{tool['id']}/all/api/json").get("issues") or []
        ours = [(path, issue) for issue in issues
                if (path := WORKSPACE.sub("", issue["fileName"]).replace("\\", "/")) in files]
        if not ours:
            return Cause("over the warning limit, with no warnings in this PR's files", False)
        noun = f"{tool['id']} warning" + ("s" if len(ours) != 1 else "")
        shown = "\n".join(f"{path}:{issue['lineStart']}: {issue.get('category') or ''}: "
                          f"{issue.get('message') or ''}" for path, issue in ours)
        return Cause(f"over the warning limit, with {len(ours)} {noun} in this PR's files: "
                     f"{spots_text([(path, issue['lineStart']) for path, issue in ours])}",
                     True, excerpt(shown))
    return None


def spots_text(spots):
    """List warning spots by file, a few files at most."""
    lines: dict[str, list[str]] = {}
    for path, line in spots:
        lines.setdefault(path, []).append(str(line))
    shown = [f"`{path}` line{'s' if len(nums) > 1 else ''} {', '.join(nums)}"
             for path, nums in list(lines.items())[:SHOWN_FILES]]
    more = len(lines) - SHOWN_FILES
    return "; ".join(shown) + (f"; {more} more file{'s' if more > 1 else ''}" if more > 0 else "")


def log_cause(text, files):
    """Say why a build failed from its console log; no text, only the log, when nothing fits."""
    for pattern, cause in INFRA:
        if pattern.search(text):
            return Cause(cause + RERUN, False)
    lines = text.splitlines()
    if cause := crash_cause(lines, files) or msvc_cause(lines):
        return cause
    # a build goes on past some failed steps, a cleanup one for instance
    for stop in [n for n, line in enumerate(lines) if STOP.match(line)] + [len(lines)]:
        if DOWNLOAD_STOP.search("".join(lines[stop:stop + 1])):
            return download_cause(lines[:stop], files)
        if cause := error_cause(lines, stop):
            return cause
    if cause := msbuild_cause(lines):
        return cause
    if STAMP_CLASH.search(text):
        return Cause(f"several projects ran CMake at once and blocked each other{RERUN}", False)
    return Cause("", False, log_shown(lines))


def log_shown(lines):
    """Return the part of a log a model gets: earlier lines that mention an error, then the end."""
    lines = [line for line in lines if not line.startswith("[Pipeline]")]
    early, end = lines[:-END_LINES], lines[-END_LINES:]
    hints = list(dict.fromkeys(line[:HINT_WIDTH] for line in early if HINT.search(line)))
    parts = ["\n".join(part) for part in (hints[-HINTS_SHOWN:], end) if part]
    return paths_cut("\n\n[...]\n\n".join(parts))[-LOG_SHOWN_LIMIT:]


def msvc_cause(lines):
    """Name the first MSVC error, or None without one."""
    for n, line in enumerate(lines):
        if found := MSVC_ERROR.match(line):
            blocks = error_blocks(lines, 0, n)
            return Cause(error_text(found[1], found[2], f"{found[3]}: {found[4]}", found[5]),
                         True, blocks_text(blocks), blocks)
    return None


def error_cause(lines, stop):
    """Name the build error nearest before a failed step, or None without one."""
    start = max(0, stop - ERROR_WINDOW)
    for n in range(stop - 1, start - 1, -1):
        if found := COMPILER_ERROR.match(lines[n]):
            blocks = error_blocks(lines, start, n)
            return Cause(error_text(found[1], found[2], found[3]), True, blocks_text(blocks),
                         blocks)
        if cause := step_cause(lines, n):
            return cause
    return None


def step_cause(lines, n):
    """Name the CMake, Meson, patch, Android, Xcode, disk image or link error in a line, or None."""
    if (found := CMAKE_ERROR.match(lines[n])) and (said := cmake_message(lines, n, found[3])):
        return Cause(error_text(found[1] or "", found[2], said), True, around(lines, n))
    if found := MESON_ERROR.match(lines[n]):
        step = next(filter(STOP.match, lines[n:]), None)
        return Cause(error_text(found[1], found[2], found[3], step), True, around(lines, n))
    if found := PATCH_ERROR.match(lines[n]):
        return Cause(patch_text(lines, n, found[1] or found[2]), True, around(lines, n))
    if lines[n] == GRADLE_ERROR:
        return gradle_cause(lines, n)
    if found := XCODE_ERROR.match(lines[n]):
        return Cause(f"build error: {code_span(found[1])}", True, around(lines, n))
    if found := DISK_IMAGE_ERROR.match(lines[n]):
        return Cause(f"the Mac disk image couldn't be made: {code_span(found[1])}", False)
    if LINK_ERROR.search(lines[n]):
        return Cause(f"link error: {code_span(lines[n])}", True, around(lines, n))
    return None


def msbuild_cause(lines):
    """Name the first MSBuild error that says why, or the missing tool behind one, or None."""
    for n, line in enumerate(lines):
        if not (found := MSBUILD_ERROR.match(line)):
            continue
        if not FOLLOW_ON.search(found[2]):
            return Cause(error_text("", 0, f"{found[1]}: {found[2]}", found[3]), True,
                         around(lines, n))
        near = lines[max(0, n - ERROR_CONTEXT):n]
        if tool := next(filter(None, map(MISSING_TOOL.search, near)), None):
            return Cause(f"{code_span(tool[1])} is missing on the build machine", False)
    return None


def cmake_message(lines, n, said):
    """Return a CMake error's message, empty when it only says a command failed."""
    if not said:
        block = []
        for line in lines[n + 1:n + 1 + ERROR_CONTEXT]:
            if line.strip() and line.startswith("  "):
                block.append(line)
            elif block or line.strip():
                break
        said = " ".join(line.strip() for line in block)
    return "" if FOLLOW_ON.match(said) else said


def patch_text(lines, n, file):
    """Say which file a dependency's patch doesn't fit, and the dependency when its step shows."""
    if not file:
        file = next((found[1] for line in lines[n:n + ERROR_CONTEXT]
                     if (found := PATCH_TARGET.match(line))), "")
    file = file.strip("'")
    step = next((found[1] for line in reversed(lines[max(0, n - PATCH_WINDOW):n])
                 if (found := PATCH_STEP.search(line))), "")
    return ("a patch doesn't apply" + (f" to `{file}`" if file else "")
            + (f" in `{step}`" if step else ""))


def gradle_cause(lines, n):
    """Name an Android packaging error, or None when it only says a step failed."""
    block = []
    for line in lines[n + 1:n + 1 + ERROR_WINDOW]:
        if line.startswith("* "):
            break
        if line.strip():
            block.append(line.strip().removeprefix("> "))
    text = " ".join(block)
    if GRADLE_FETCH.search(text):
        return Cause(f"Android packaging couldn't download a library{RERUN}", False)
    if not block or FOLLOW_ON.search(text):
        return None
    said = next((line for line in block if "error:" in line.lower()), block[-1])
    said = WORKSPACE_ANY.sub("", said)
    return Cause(f"Android packaging failed: {code_span(said)}", True, around(lines, n))


def around(lines, n):
    """Return the log lines around one, as an excerpt."""
    return excerpt("\n".join(lines[max(0, n - ERROR_CONTEXT):n + ERROR_CONTEXT + 1]))


def is_error(line):
    """Whether a log line is a compiler error."""
    return bool(COMPILER_ERROR.match(line) or MSVC_ERROR.match(line))


def in_repo(line):
    """Whether a log line starts with a path in the repository."""
    return bool(REPO_PATH.match(WORKSPACE_ANY.sub("", line).lstrip().replace("\\", "/")))


def error_blocks(lines, first, n):
    """Return the given error's block, then each other distinct one that names a repo file."""
    blocks = [error_block(lines, n)]
    keys = {block_key(blocks[0])}
    for m in range(first, len(lines)):
        if m == n or not is_error(lines[m]):
            continue
        block = error_block(lines, m)
        key = block_key(block)
        if key not in keys and any(in_repo(line) for line in block.splitlines()):
            keys.add(key)
            blocks.append(block)
    return tuple(blocks)


def error_block(lines, n):
    """Excerpt an error with first and last include lines and notes, code only under repo files."""
    start = n
    while start > 0 and INCLUDED.match(lines[start - 1]):
        start -= 1
    included = lines[start:n] if n - start <= 2 else [lines[start], lines[n - 1]]
    kept, ours, after = [lines[n]], in_repo(lines[n]), 0
    for m in range(n + 1, len(lines)):
        line = lines[m]
        if is_error(line) or STOP.match(line) or BLOCK_END.match(line):
            break
        if INCLUDED.match(line):
            continue
        if NOTE.match(line):
            kept.append(line)
            ours, after = in_repo(line), 0
            continue
        after += 1
        if after > CODE_LINES:
            break
        if ours:
            kept.append(line)
    return excerpt("\n".join(included + kept))


def block_key(block):
    """Key an error block by its error and note lines, cut to file names, no MSVC project."""
    return "\n".join(PATH_DIRS.sub("", PROJECT.sub("", line)) for line in block.splitlines()
                     if is_error(line) or NOTE.match(line))


def group_errors(errors, groups):
    """Error text per group, each error under its first group; later groups name its platforms."""
    owners: dict[str, tuple[str, bool]] = {}
    texts = {}
    for group, blocks in errors.items():
        new, earlier = [], {}
        for block in blocks:
            key = block_key(block)
            if key not in owners:
                owners[key] = group
                new.append(block)
            elif owners[key] != group:
                earlier[owners[key]] = None
        names = ", ".join(name for owner in earlier for name in groups[owner])
        texts[group] = "\n\n".join(([blocks_text(new)] if new else [])
                                   + ([SHOWN_ABOVE.format(names)] if names else []))
    return texts


def blocks_text(blocks):
    """Join error blocks up to the errors cap, saying how many were left out."""
    kept, size = [], 0
    for block in blocks:
        if kept and size + len(block) > ERRORS_LIMIT:
            break
        kept.append(block)
        size += len(block)
    left = len(blocks) - len(kept)
    note = f"\n\n({left} more error{'s' if left > 1 else ''} left out)" if left else ""
    return "\n\n".join(kept) + note


def excerpt(text):
    """Excerpt log text for the model up to a size cap, workspace and system include paths cut."""
    return paths_cut(text)[:EXCERPT_LIMIT]


def paths_cut(text):
    """Return log text with the workspace and system include folders cut from its paths."""
    return SYSTEM_INCLUDE.sub("", WORKSPACE_ANY.sub("", text))


def download_cause(lines, files):
    """Name the depends tarball that failed to download, noting when this PR bumps it."""
    tarball = next((found[1] for line in reversed(lines) if (found := DOWNLOAD.search(line))), "")
    if not tarball:
        return Cause(f"a depends download failed{RERUN}", False)
    name = (TARBALL.match(tarball) or [tarball, tarball])[1]
    bumps = any(re.match(rf"tools/depends/(?:target|native)/(?:[\w.+-]+-)?{re.escape(name)}/",
                         path, re.I) for path in files)
    if bumps:
        return Cause(f"can't download `{tarball}`, which this PR bumps; it may not be on the "
                     "mirror yet", False)
    return Cause(f"can't download `{tarball}`{RERUN}", False)


def error_text(path, line, message, project=None):
    """Format a build error at a repository path, or in the dependency it was building."""
    relative = WORKSPACE.sub("", path).replace("\\", "/")
    if relative != path.replace("\\", "/") and REPO_PATH.match(relative):
        spot = f"{relative}:{line}" if line else relative
        return f"build error at `{spot}`: {code_span(message)}"
    found = DEPENDENCY.search(project or "") or DEPENDENCY.search(relative)
    where = f" in `{found[1] or found[2]}`" if found else ""
    return f"build error{where}: {code_span(message)}"


def code_span(message):
    """Return a log message as a short code span."""
    message = " ".join(message.replace("`", "'").split())
    if len(message) > MESSAGE_LIMIT:
        message = message[:MESSAGE_LIMIT - 3].rstrip() + "..."
    return f"`{message}`"
