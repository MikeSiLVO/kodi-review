"""Find why a pull request's Jenkins build failed, from its platform builds' reports and logs."""

import json
import re
import urllib.request
from pathlib import PurePosixPath
from typing import Any, NamedTuple

JENKINS = "https://jenkins.kodi.tv/"
PR_BUILD = re.compile(r"https://jenkins\.kodi\.tv/job/BuildMulti-PR/\d+/?")
PLATFORM_BUILD = re.compile(r"job/[\w.-]+/\d+/")
FETCH_TIMEOUT = 60
LOG_LIMIT = 96 * 1024 * 1024
ERROR_WINDOW = 2000
ERROR_CONTEXT = 12
EXCERPT_LIMIT = 6000
ERRORS_LIMIT = 12_000
CODE_LINES = 2
SHOWN_ABOVE = "Also the errors shown above for {}."
SHOWN_FILES = 3
MESSAGE_LIMIT = 120
TEST_FIELDS = "className,name,status,errorDetails,errorStackTrace"
RERUN = ", a rerun may pass"
SHARED = ", also failing on other pull requests"
RECENT_BUILDS = 30
OTHER_PRS = 2
READ_LIMIT = 4
PARAMETERS = "actions[parameters[name,value]]"
TIMED_OUT = re.compile(r"^Build timed out \(after (\d+) minutes\)", re.M)
INFRA = ((re.compile(r"No space left on device"), "the build machine ran out of disk space"),
         (re.compile(r"Backing channel '[^']*' is disconnected|ChannelClosedException"),
          "the build machine disconnected"))
STOP = re.compile(r"^(?:g?make(?:\[\d+\])?: \*\*\* \[|ninja: build stopped|\*\* BUILD FAILED \*\*"
                  r"|Build step 'Execute shell' marked build as failure)")
DOWNLOAD_STOP = re.compile(r"\*\*\* \[download\] Error")
DOWNLOAD = re.compile(r"\bdownload (\S+?) attempt \d+")
COMPILER_ERROR = re.compile(r"^\s*(\S.*?):(\d+)(?::\d+)?: (?:fatal )?error: (.+)$")
MSVC_ERROR = re.compile(r"^\s*(.+?)\((\d+)(?:,\d+)?\): (?:fatal )?error (C\d{4}): (.+?)"
                        r"(?: \[([^\]]+)\])?\s*$")
LINK_ERROR = re.compile(r"undefined reference to|Undefined symbols for architecture"
                        r"|error LNK\d{4}|ld: error")
CMAKE_ERROR = re.compile(r"^CMake Error at (\S+?):(\d+)")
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


def failure_causes(url, files):
    """Say why each failed platform of a PR build failed, grouped by cause, shared ones not code."""
    if not PR_BUILD.fullmatch(url):
        return []
    url = url.rstrip("/") + "/"
    build = api(url + f"api/json?tree=result,{PARAMETERS},subBuilds[jobName,result,url]")
    timed_out = None
    if build.get("result") == "ABORTED":
        timed_out = TIMED_OUT.search(fetch(url + "consoleText", LOG_LIMIT).decode(errors="replace"))
    groups: dict[tuple[str, bool], dict[str, str]] = {}
    excerpts: dict[tuple[str, bool], str] = {}
    errors: dict[tuple[str, bool], list[str]] = {}
    for sub in build.get("subBuilds") or []:
        if (cause := job_cause(sub, files, timed_out)) is None:
            continue
        groups.setdefault(cause[:2], {}).setdefault(sub["jobName"], JENKINS + sub["url"])
        excerpts.setdefault(cause[:2], cause.excerpt)
        if cause.blocks:
            errors.setdefault(cause[:2], []).extend(cause.blocks)
    excerpts.update(group_errors(errors, groups))
    causes = [{"platforms": [[name, link] for name, link in names.items()], "text": text,
               "code": code, "excerpt": excerpts[text, code]}
              for (text, code), names in groups.items()]
    if any(cause["code"] for cause in causes):
        mark_shared(causes, build, files)
    return causes


def job_cause(sub, files, timed_out):
    """Return why one platform job failed or timed out; None for any other job or result."""
    if not PLATFORM_BUILD.fullmatch(sub.get("url") or ""):
        return None
    if sub["result"] in ("FAILURE", "UNSTABLE"):
        return platform_cause(JENKINS + sub["url"], files)
    if sub["result"] == "ABORTED" and timed_out:
        return Cause(f"timed out after {timed_out[1]} minutes{RERUN}", False)
    return None


def mark_shared(causes, build, files):
    """Mark causes another author's recent PR build failed with too as shared, not code."""
    try:
        others = other_failures(build)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"No other PR builds: {err!r}")
        return
    for cause in causes:
        if cause["code"] and shared(cause, others, files):
            cause["text"] += SHARED
            cause["code"] = False


def shared(cause, others, files):
    """Whether another PR failed a platform of this cause the same way; a few builds are read."""
    compared, reads = set(), 0
    for name, _ in cause["platforms"]:
        for pr, link in others.get(name, []):
            if pr in compared or len(compared) >= OTHER_PRS or reads >= READ_LIMIT:
                continue
            reads += 1
            text = platform_cause(link, files).text
            if text == cause["text"]:
                return True
            if text:
                compared.add(pr)
    return False


def other_failures(build):
    """Map each platform to failed builds of recent PRs by other authors to the same branch."""
    pr, branch, author = (parameter(build, name) for name in
                          ("ghprbPullId", "ghprbTargetBranch", "ghprbPullAuthorLogin"))
    tree = f"builds[{PARAMETERS},subBuilds[jobName,result,url]]%7B0,{RECENT_BUILDS}%7D"
    recent = api(f"{JENKINS}job/BuildMulti-PR/api/json?tree={tree}")
    found: dict[str, list[tuple[str, str]]] = {}
    for other in recent.get("builds") or []:
        if (parameter(other, "ghprbPullId") in ("", pr)
                or parameter(other, "ghprbTargetBranch") != branch
                or parameter(other, "ghprbPullAuthorLogin") == author):
            continue
        for sub in other.get("subBuilds") or []:
            if (sub.get("result") in ("FAILURE", "UNSTABLE")
                    and PLATFORM_BUILD.fullmatch(sub.get("url") or "")):
                found.setdefault(sub["jobName"], []).append(
                    (parameter(other, "ghprbPullId"), JENKINS + sub["url"]))
    return found


def parameter(build, name):
    """Return a Jenkins build's last non-empty value for a parameter, or an empty string."""
    values = [p.get("value") for action in build.get("actions") or [] if action
              for p in action.get("parameters") or [] if p.get("name") == name]
    return next((str(v) for v in reversed(values) if v), "")


def platform_cause(build, files):
    """Say why one platform build failed and whether this PR's code caused it; empty if unknown."""
    try:
        return (tests_cause(build, files) or warnings_cause(build, files)
                or log_cause(fetch(build + "consoleText", LOG_LIMIT).decode(errors="replace"),
                             files))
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
              if case["status"] in ("FAILED", "REGRESSION")]
    if not failed:
        return None
    names = [(case["className"].rpartition(".")[2], case["name"]) for case in failed]
    stems = {PurePosixPath(path).stem for path in files}
    touched = any(name in stems or name.removeprefix("Test") in stems for name, _ in names)
    text = f"`{names[0][0]}.{names[0][1]}` failed"
    if len(failed) > 1:
        text += f" with {len(failed) - 1} more"
    if not touched:
        return Cause(f"{text}, outside this PR's changes{RERUN}", False)
    shown = "\n\n".join(f"{suite}.{name}\n{case.get('errorDetails') or ''}\n"
                        f"{case.get('errorStackTrace') or ''}"
                        for (suite, name), case in zip(names, failed, strict=True))
    return Cause(text, True, excerpt(shown))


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
    """Say why a build failed from its console log, or empty when no known pattern fits."""
    for pattern, cause in INFRA:
        if pattern.search(text):
            return Cause(cause + RERUN, False)
    lines = text.splitlines()
    stop = next((n for n, line in enumerate(lines) if STOP.match(line)), len(lines))
    if stop < len(lines) and DOWNLOAD_STOP.search(lines[stop]):
        return download_cause(lines[:stop], files)
    return error_cause(lines, stop)


def error_cause(lines, stop):
    """Name the first MSVC error, else the build error nearest the first failed target."""
    for n, line in enumerate(lines):
        if found := MSVC_ERROR.match(line):
            blocks = error_blocks(lines, 0, n)
            return Cause(error_text(found[1], found[2], f"{found[3]}: {found[4]}", found[5]),
                         True, blocks_text(blocks), blocks)
    start = max(0, stop - ERROR_WINDOW)
    for n in range(stop - 1, start - 1, -1):
        if found := COMPILER_ERROR.match(lines[n]):
            blocks = error_blocks(lines, start, n)
            return Cause(error_text(found[1], found[2], found[3]), True, blocks_text(blocks),
                         blocks)
        if found := CMAKE_ERROR.match(lines[n]):
            return Cause(error_text(found[1], found[2], "CMake error"), True, around(lines, n))
        if LINK_ERROR.search(lines[n]):
            return Cause(f"link error: {code_span(lines[n])}", True, around(lines, n))
    return Cause("", False)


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
    return SYSTEM_INCLUDE.sub("", WORKSPACE_ANY.sub("", text))[:EXCERPT_LIMIT]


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
        return f"build error at `{relative}:{line}`: {code_span(message)}"
    found = DEPENDENCY.search(project or "") or DEPENDENCY.search(relative)
    where = f" in `{found[1] or found[2]}`" if found else ""
    return f"build error{where}: {code_span(message)}"


def code_span(message):
    """Return a log message as a short code span."""
    message = " ".join(message.replace("`", "'").split())
    if len(message) > MESSAGE_LIMIT:
        message = message[:MESSAGE_LIMIT - 3].rstrip() + "..."
    return f"`{message}`"
