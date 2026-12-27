"""Add-on check: kdk's add-on checker on a repo-scripts or repo-plugins PR, plus the bot's rules."""

import base64
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

from review import (CREDENTIAL, RELEASES, REPO, RUN_DIR, WITHHELD, addon_build, addon_comments,
                    bot_row, clear_checks, diff_sections, joined, paged, pull_comments, pull_mark,
                    request, show_check, unlinked)
from skin import (ADDON_XML_LIMIT, COMMENT_LIMIT, INDEX_RETRY_PAUSES, REPORT_LIMIT,
                  SECTION_ICONS, SEVERITY_WORDS, USER_AGENT, OutOfScope, SkinError, check_public,
                  check_sandbox, code, commits_checked, compared, existing, feedback_line,
                  fetch_index, findings, fold, git_tree, kdk_link, new_sections, nice, plain,
                  plural, problems, report_rows, rerun_edits, run_kdk, run_link, sandbox_command,
                  skin_part, spot, verdict)

# what a pull request to a branch of no release is checked for
CURRENT_RELEASE = "omega"
ADDON_WORDS = {"title": "Add-on check", "noun": "add-on", "releases": RELEASES, "listed": True}
BOT_RULES = {"pr.one-addon": "One add-on folder per pull request",
             "pr.single-commit": "One commit per add-on update",
             "pr.merge-commit": "Merge commit in the pull request",
             "pr.commit-subject": "Commit subject is not [<id>] <version>",
             "pr.title": "Pull request title is not [<id>] <version>",
             "pr.base-branch": "Target is not a Kodi release branch",
             "pr.wrong-repo": "Add-on type belongs in another repository",
             "pr.two-repos": "Add-on fits two repositories",
             "pr.removal": "Add-on deleted instead of marked broken",
             "pr.older-branch": "Same add-on already submitted to an older branch",
             "addon.url-broken": "Metadata link does not open",
             "addon.url-redirect": "Metadata link redirects elsewhere",
             "addon.new-submitter": "Someone else submitted this add-on before",
             "addon.provider-changed": "Provider name changed",
             "addon.mark-removed": "Broken mark removed"}
MERGE_NOTES = {"addon.new-submitter": ("New submitter", " Check with the earlier submitter first."),
               "addon.provider-changed": ("Provider name", ""),
               "addon.mark-removed": ("Marked broken", " Check that the reason no longer holds.")}
# only errors that stop the whole submission, not one part of the add-on
FRONT_RULES = ("pr.base-branch", "pr.wrong-repo", "addon.missing", "addon.parse",
               "addon.version-not-higher", "deps.unavailable", "deps.version-unavailable")
OLD_RELEASES = ("gotham", "helix", "isengard", "jarvis", "krypton", "leia")
PREFIX_REPOS = {"plugin": "repo-plugins", "script": "repo-scripts", "service": "repo-scripts",
                "context": "repo-scripts", "screensaver": "repo-scripts",
                "weather": "repo-scripts", "resource": "repo-resources",
                "metadata": "repo-scrapers", "skin": "repo-skins",
                "webinterface": "repo-webinterfaces"}
# types only their own repo takes; repo-scripts and repo-plugins accept some of each other's
DEDICATED_REPOS = ("repo-resources", "repo-scrapers", "repo-skins", "repo-webinterfaces")
# first points only one type lists; script, service and plugin add-ons list each other's
POINT_KINDS = {"xbmc.python.weather": "weather", "xbmc.gui.skin": "skin",
               "xbmc.webinterface": "webinterface", "kodi.resource": "resource",
               "xbmc.metadata.scraper": "metadata"}
PLUGIN_POINT = "xbmc.python.pluginsource"
# Kodi 23 (Q) reads the piers mirror until its own exists
INDEX_STAND_INS = {"q": "piers"}
RELEASED_RULES = ("addon.version-not-higher",)
DEPENDENCY_RULES = ("deps.unavailable", "deps.version-unavailable")
METADATA_POINTS = ("xbmc.addon.metadata", "kodi.addon.metadata")
LINK_TAGS = ("forum", "source", "website")
WEB_SCHEMES = ("https", "http")
QUIET_HOSTS = ("forum.kodi.tv", "kodi.wiki")
LINK_TIMEOUT = 10
LINK_PAUSE = 10
RETRY_STATUSES = (403, 405, 429)
CHALLENGE_HEADERS = ("cf-mitigated", "x-vercel-mitigated")
BROWSER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                 "Chrome/130.0 Safari/537.36")
RELEASE_TITLE = re.compile(r"\[([^\]\s@]+)(?:@([a-z]+))?\] v?(\S+)")
SKINS_REPO = "xbmc/repo-skins"
KODI_REPO = "xbmc/xbmc"
SKIN_ID = re.compile(r"\bskin\.[a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)*")
PULL_CHECK = "Pull request"
LINK_CHECK = "Links"
PYTHONS = {"matrix": "3.8", "nexus": "3.8", "omega": "3.8",
           "piers": "3.14 in Kodi's own builds; Linux distro builds use the distro's Python",
           "q": "3.15 in Kodi's own builds; Linux distro builds use the distro's Python"}
LEFT_OUT = re.compile(r"\.(po|pot|png|jpe?g|gif|webp|bmp|ico|tiff?|svg|ttf|otf|woff2?|zip|gz|7z|"
                      r"rar|mp3|mp4|mkv|ogg|wav|flac|db|sqlite|so|dll|dylib|exe|pyc|pyo|xbt)$",
                      re.I)
PATHS_LISTED = 40
VERSION_ORDER = ("import sys; from kdk.addoncheck.versions import parse; "
                 "a, b = (parse(v) for v in sys.argv[1:]); "
                 "print('' if a is None or b is None else int(a > b))")
FACTS_FILE = Path(__file__).resolve().parent / "ADDON_FACTS.md"
FULL_FACTS_FILE = FACTS_FILE.with_name("ADDON_FACTS_FULL.md")
FOOTER = re.compile(r"\n\n<sub>[^\n]*</sub>\Z")
RUN_ID = re.compile(r"/actions/runs/\d+")


def pull_request():
    """Return the open pull request, its merge base, its files and its commits."""
    pr = os.environ["FORK_PR"]
    meta = request("GET", f"/repos/{REPO}/pulls/{pr}")
    if meta["state"] != "open":
        raise OutOfScope("the pull request is closed")
    base = request("GET", f"/repos/{REPO}/compare/{meta['base']['ref']}...{meta['head']['sha']}")
    files = list(paged(f"/repos/{REPO}/pulls/{pr}/files"))
    commits = list(paged(f"/repos/{REPO}/pulls/{pr}/commits"))
    return meta, base["merge_base_commit"]["sha"], files, commits


def changed_places(files):
    """Return the top-level folders the changed files are in, and the files at the repo root."""
    names = [f["filename"] for f in files]
    return sorted({n.split("/")[0] for n in names if "/" in n}), sorted(n for n in names
                                                                         if "/" not in n)


def checked_release(target):
    """Return the release a target branch's add-ons are checked for, the current one if none."""
    return target if target in RELEASES else CURRENT_RELEASE


def target_rows(target):
    """Flag a target branch that no Kodi release installs add-ons from."""
    if target in RELEASES:
        return []
    return [bot_row(PULL_CHECK, "pr.base-branch", "error",
                    f"The pull request targets '{target}', which no Kodi release installs from; "
                    f"start again from a release branch, '{next(iter(RELEASES))}' or newer, and "
                    f"target that branch; the code review starts then")]


def names_release(text, addon, branch):
    """Whether subject or title reads [<id>] <version> for the add-on, v and @<target> allowed."""
    match = RELEASE_TITLE.fullmatch(text.strip())
    return (bool(match) and match[1] == addon["id"] and match[2] in (None, branch)
            and match[3] == addon["version"])


def commit_rows(commits, folders, loose):
    """Check what the pull request changes, its commit count and any merge commit."""
    rows = []
    if len(folders) > 1 or loose:
        places = ", ".join([*folders, *loose][:5])
        rows.append(bot_row(PULL_CHECK, "pr.one-addon", "error",
                            f"The pull request changes more than one add-on folder or files "
                            f"outside one: {places}"))
    if len(commits) > 1:
        rows.append(bot_row(PULL_CHECK, "pr.single-commit", "error",
                            f"The pull request has {len(commits)} commits; an add-on update is "
                            f"one commit"))
    if any(len(c.get("parents") or []) > 1 for c in commits):
        rows.append(bot_row(PULL_CHECK, "pr.merge-commit", "error",
                            "A commit in the pull request is a merge commit"))
    return rows


def wrong_repo(folder, kind, shown=""):
    """Flag an add-on of a type this repository does not take, an error for a repo of its own."""
    home = PREFIX_REPOS.get(kind)
    if not home or home == REPO.split("/")[-1]:
        return []
    severity = "error" if home in DEDICATED_REPOS else "warning"
    return [bot_row(PULL_CHECK, "pr.wrong-repo", severity,
                    f"{code(folder)} is a {kind} add-on{shown}, which goes to xbmc/{home}")]


def repo_rows(folders):
    """Check each add-on folder's id prefix against the add-on types this repository takes."""
    return [row for folder in folders for row in wrong_repo(folder, folder.split(".")[0])]


def point_rows(folder, xml, pull):
    """Return the rows with the first extension point's type judging the repo over the id prefix."""
    info = manifest(xml)
    point = info["points"][0][0] if info and info["points"] else ""
    kind = next((k for p, k in POINT_KINDS.items() if point == p or point.startswith(p + ".")), "")
    prefix = folder.split(".")[0]
    if not kind or kind == prefix:
        return pull
    by_prefix = wrong_repo(folder, prefix)
    return [row for row in pull if row not in by_prefix] + wrong_repo(folder, kind,
                                                                      f" ({code(point)})")


def plugin_rows(folder, xml, pull, known):
    """Return the rows with the prefix warning on a plugin a hint, or gone if the repo has it."""
    prefix, home = folder.split(".")[0], PREFIX_REPOS["plugin"]
    info = manifest(xml)
    points = [point for point, _ in info["points"]] if info else []
    if REPO.split("/")[-1] != home or PLUGIN_POINT not in points:
        return pull
    misfit = [row for row in wrong_repo(folder, prefix) if row["severity"] == "warning"]
    rows = [row for row in pull if row not in misfit]
    if known or rows == pull:
        return rows
    return [*rows, bot_row(PULL_CHECK, "pr.two-repos", "hint",
                           f"{code(folder)} is named as a {prefix} add-on and also has a plugin "
                           f"entry point; check that xbmc/{home} is where you want it")]


def title_rows(meta, commits, addon):
    """Check the last commit's subject and the pull request's title name the add-on release."""
    wanted = f"[{addon['id']}] {addon['version']}"
    subject = (commits[-1]["commit"]["message"] or "").split("\n", 1)[0] if commits else ""
    title, branch = meta.get("title") or "", meta["base"]["ref"]
    rows = []
    if not names_release(subject, addon, branch):
        rows.append(bot_row(PULL_CHECK, "pr.commit-subject", "warning",
                            f"The commit subject is '{subject.strip()}', not '{wanted}'"))
    if not names_release(title, addon, branch):
        rows.append(bot_row(PULL_CHECK, "pr.title", "hint",
                            f"The pull request title is '{title.strip()}', not '{wanted}'"))
    return rows


def folder_tree(sha, folder):
    """Return the git tree id of a top-level folder at a commit, or None when it has none."""
    entries = request("GET", f"/repos/{REPO}/git/trees/{sha}")["tree"]
    return next((e["sha"] for e in entries if e["path"] == folder and e["type"] == "tree"), None)


def head_folder_tree(scratch, sha, folder):
    """Return the folder's git tree id at the head commit, from the clone the check unpacked."""
    done = subprocess.run(["git", "-C", str(scratch / "head" / f".git-{sha[:12]}"), "rev-parse",
                           f"{sha}:{folder}"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def addon_version(sha, folder, repo=REPO):
    """Return the version a folder's addon.xml gives at a commit, or None."""
    path = f"/repos/{repo}/contents/{urllib.parse.quote(folder)}/addon.xml?ref={sha}"
    try:
        root = addon_root(base64.b64decode(request("GET", path)["content"]))
    except (urllib.error.HTTPError, KeyError, TypeError, ValueError):
        return None
    return None if root is None else root.get("version")


def version_above(version, other, scratch):
    """Whether a version is above another as kdk orders them, or None when unknown."""
    try:
        command = sandbox_command(scratch, scratch, "-c", VERSION_ORDER, version, other)
        done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except (OSError, KeyError, subprocess.TimeoutExpired):
        return None
    return {"1": True, "0": False}.get(done.stdout.strip())


def older_branch_rows(meta, folder, version, scratch, pulls):
    """Flag open pull requests to older branches with the same folder tree or version not below."""
    names = list(RELEASES)
    branch = checked_release(meta["base"]["ref"])
    older = names[:names.index(branch)]
    others = [p for p in pulls
              if p["base"]["ref"] in older and p["number"] != meta["number"]
              and (m := RELEASE_TITLE.fullmatch((p["title"] or "").strip())) and m[1] == folder]
    own = head_folder_tree(scratch, meta["head"]["sha"], folder) if others else None
    rows = []
    for other in others:
        number, where, sha = other["number"], other["base"]["ref"], other["head"]["sha"]
        if own and folder_tree(sha, folder) == own:
            rows.append(bot_row(PULL_CHECK, "pr.older-branch", "error",
                                f"PR {number} submits the same {folder} to {where}, which "
                                f"{RELEASES[branch]} installs also get; submit to {branch} only "
                                f"when the code differs", see=f"PR {number}"))
        elif (held := addon_version(sha, folder)) and version_above(version, held,
                                                                    scratch) is False:
            rows.append(bot_row(PULL_CHECK, "pr.older-branch", "warning",
                                f"PR {number} submits version {held} to {where}, not below this "
                                f"{version}, so users moving to {RELEASES[branch]} with that "
                                f"build keep it", see=f"PR {number}"))
    return rows


def pending_submission(dep, needed, branch, pulls, scratch):
    """Return a note naming an open pull request that submits a needed version the branch gets."""
    repo = PREFIX_REPOS.get(dep.partition(".")[0])
    if not repo:
        return None
    repo = f"xbmc/{repo}"
    names = list(RELEASES)
    reach = names[:names.index(branch) + 1]
    listed = pulls if repo == REPO else paged(f"/repos/{repo}/pulls?state=open")
    name = "PR " if repo == REPO else f"{repo}#"
    submits = [p for p in listed if not p.get("draft") and p["base"]["ref"] in reach
               and (m := RELEASE_TITLE.fullmatch((p["title"] or "").strip())) and m[1] == dep]
    for pull in sorted(submits, key=lambda p: reach.index(p["base"]["ref"]), reverse=True):
        where = pull["base"]["ref"]
        held = addon_version(pull["head"]["sha"], dep, repo)
        if not held or (needed and version_above(needed, held, scratch) is not False):
            continue
        # a newer branch's own copy shadows the older branch's for the target's users
        if all(holds_folder(dep, newer, repo) is False
               for newer in reach[reach.index(where) + 1:]):
            return f"{name}{pull['number']} submits {held} to {where}"
    return None


def note_pending(result, xml, branch, pulls, scratch):
    """Add to each missing dependency finding the open pull request that submits the dependency."""
    rows = {id(r): r for r in result["rows"] + result["there"] + result["all"]
            if r["rule"] in DEPENDENCY_RULES and r.get("status") != "fixed"}
    if not rows:
        return
    root = addon_root(xml.read_bytes())
    needed = {} if root is None else {i.get("addon"): i.get("version")
                                      for i in root.iterfind("requires/import")}
    notes = {}
    for dep in {r["subject"] for r in rows.values()}:
        try:
            notes[dep] = pending_submission(dep, needed.get(dep), branch, pulls, scratch)
        except urllib.error.URLError as err:
            print(f"No open submission of {dep} looked up: {err!r}")
    for row in rows.values():
        if note := notes.get(row["subject"]):
            row["message"] += f"; {note}"


def addon_root(data):
    """Parse addon.xml bytes up to the size limit; None when they hold a DTD or don't parse."""
    data = data[:ADDON_XML_LIMIT]
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def metadata_links(path):
    """Return (tag, link) for each forum, source and website an addon.xml gives."""
    try:
        root = addon_root(path.read_bytes())
    except OSError:
        return []
    if root is None:
        return []
    return [(tag, e.text.strip()) for ext in root.iter("extension")
            if ext.get("point") in METADATA_POINTS
            for tag in LINK_TAGS for e in ext.findall(tag) if e.text and e.text.strip()]


class PublicLinks(urllib.request.HTTPRedirectHandler):
    """Redirect handler for metadata links: every hop must be http or https at a public address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Redirect to the new location only once it passes the public check."""
        check_public(newurl, WEB_SCHEMES)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def quiet(url):
    """Whether a link is on a host that refuses automated requests."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith(f".{h}") for h in QUIET_HOSTS)


def open_link(url):
    """Open a link with HEAD, then GET as a browser where HEAD is refused; return the final URL."""
    check_public(url, WEB_SCHEMES)
    opener = urllib.request.build_opener(PublicLinks())
    head = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(head, timeout=LINK_TIMEOUT) as resp:
            return resp.geturl()
    except urllib.error.HTTPError as err:
        if err.code not in RETRY_STATUSES:
            raise
    get = urllib.request.Request(url, headers={"User-Agent": BROWSER_AGENT})
    with opener.open(get, timeout=LINK_TIMEOUT) as resp:
        return resp.geturl()


def reach_link(url):
    """Reach a link, retrying once after a pause if the connection fails; return the final URL."""
    try:
        return open_link(url)
    except (SkinError, OSError) as err:
        # a failed name lookup arrives as a SkinError raised from the OSError
        lost = isinstance(err.__cause__ or err, OSError)
        if isinstance(err, urllib.error.HTTPError) or not lost:
            raise
    time.sleep(LINK_PAUSE)
    return open_link(url)


def challenged(err):
    """Whether an error reply is a rate limit or bot check, which a browser gets past."""
    headers = err.headers or {}
    return err.code == 429 or any(headers.get(h) == "challenge" for h in CHALLENGE_HEADERS)


def same_place(given, final):
    """Whether a redirect changed only the scheme, a www. prefix or a trailing slash."""
    def place(url):
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
        return host, parts.path.rstrip("/"), parts.query
    return place(given) == place(final)


def failure(err):
    """Say in a few words why a link did not open."""
    if isinstance(err, urllib.error.HTTPError):
        return f"HTTP {err.code}"
    if isinstance(err, TimeoutError):
        return f"no answer in {LINK_TIMEOUT} s"
    reason = err.reason if isinstance(err, urllib.error.URLError) else err
    return str(reason)[:120]


def link_rows(tag, link):
    """Check one metadata link: a warning when it does not open, a hint when it lands elsewhere."""
    tried = [link] if "://" in link else [f"https://{link}", f"http://{link}"]
    why = ""
    for url in tried:
        if quiet(url):
            return []
        try:
            final = reach_link(url)
        except (SkinError, urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
            if isinstance(err, urllib.error.HTTPError) and (quiet(err.url or "")
                                                            or challenged(err)):
                return []
            why = failure(err)
            continue
        if quiet(final) or same_place(url, final):
            return []
        return [bot_row(LINK_CHECK, "addon.url-redirect", "hint",
                        f"<{tag}> {link} redirects to {final}", "addon.xml")]
    return [bot_row(LINK_CHECK, "addon.url-broken", "warning",
                    f"<{tag}> {link} does not open: {why}", "addon.xml")]


def login_of(item):
    """Return the login of a pull request's or commit's account, empty when GitHub names none."""
    return (item.get("user") or item.get("author") or {}).get("login") or ""


def returning_rows(meta, folder):
    """Name an add-on's last submitter from merged pull requests when all of them are others'."""
    q = urllib.parse.quote(f'repo:{REPO} is:pr is:merged in:title "{folder}"')
    try:
        found = request("GET", f"/search/issues?q={q}&sort=created&order=desc&per_page=50")["items"]
    except urllib.error.URLError as err:
        print(f"No earlier pull requests for {folder} looked up: {err!r}")
        return []
    named = re.compile(rf"(?<![\w.-]){re.escape(folder)}(?![\w-]|\.\w)", re.I)
    earlier = [p for p in found if p["number"] < meta["number"] and named.search(p["title"])]
    submitter = login_of(meta)
    if not earlier or submitter.lower() in {login_of(p).lower() for p in earlier}:
        return []
    last = earlier[0]
    merged = date.fromisoformat(last["pull_request"]["merged_at"][:10])
    return [bot_row(PULL_CHECK, "addon.new-submitter", "hint",
                    f"{login_of(last)} submitted it last, in PR {last['number']} on "
                    f"{merged:%B} {merged.day}, {merged.year} ('{last['title']}'); this one comes "
                    f"from {submitter}")]


def provider_rows(meta, addon, base_addon, folder, branch):
    """Check provider name against the served copy, submitter against it or merged submissions."""
    if not base_addon:
        return returning_rows(meta, folder)
    old, new = base_addon.get("provider", ""), addon.get("provider", "")
    renamed = f"provider name changed from '{old}' to '{new}'" if old != new else ""
    path = urllib.parse.quote(folder)
    last = request("GET", f"/repos/{REPO}/commits?sha={urllib.parse.quote(branch)}&path={path}"
                          "&per_page=1")
    before, submitter = login_of(last[0]) if last else "", login_of(meta)
    if before and submitter and before.lower() != submitter.lower():
        return [bot_row(PULL_CHECK, "addon.new-submitter", "hint",
                        f"{before} submitted the version on {RELEASES[branch]}; this one comes "
                        f"from {submitter}" + (f", and the {renamed}" if renamed else ""))]
    rows = [] if before else returning_rows(meta, folder)
    if renamed:
        rows.append(bot_row(PULL_CHECK, "addon.provider-changed", "hint", f"The {renamed}",
                            "addon.xml"))
    return rows


def broken_reason(path):
    """Return why an addon.xml marks its add-on broken, in English when it can; None unmarked."""
    try:
        root = addon_root(path.read_bytes())
    except OSError:
        root = None
    marks = [] if root is None else [
        e for ext in root.iter("extension") if ext.get("point") in METADATA_POINTS
        for e in ext if e.tag == "broken" or (e.tag, e.get("type")) == ("lifecyclestate", "broken")]
    marks.sort(key=lambda e: e.get("lang", "en_GB") != "en_GB")
    return " ".join((marks[0].text or "").split()) if marks else None


def mark_rows(head, copy, branch):
    """Name the served copy's reason for its broken mark when the new version has no mark."""
    reason = broken_reason(copy)
    if reason is None or broken_reason(head) is not None:
        return []
    given = f" ('{textwrap.shorten(reason, 118, placeholder='...')}')" if reason else ""
    return [bot_row(PULL_CHECK, "addon.mark-removed", "hint",
                    f"the version on {RELEASES[branch]} is marked broken{given}, this one is not")]


def fetch_indexes(folder):
    """Fetch each add-on index a folder lacks, retrying twice, or once then its stand-in's copy."""
    folder.mkdir(parents=True, exist_ok=True)
    for branch in (*OLD_RELEASES, *RELEASES):
        target = folder / f"{branch}.xml.gz"
        stand_in = folder / f"{INDEX_STAND_INS.get(branch, branch)}.xml.gz"
        fetch_index(branch, target, () if stand_in != target else INDEX_RETRY_PAUSES)
        if not target.exists() and stand_in.exists() and stand_in.stat().st_size:
            shutil.copyfile(stand_in, target)


def dependents(index, addon_id, branch):
    """Return ids of add-ons that import one, on a branch or newer; None if a list won't read."""
    names, found = list(RELEASES), set()
    for release in names[names.index(branch):]:
        try:
            with gzip.open(index / f"{release}.xml.gz", "rb") as stream:
                for _, node in ET.iterparse(stream):
                    if node.tag != "addon":
                        continue
                    if any(i.get("addon") == addon_id for i in node.iterfind("requires/import")):
                        found.add(node.get("id"))
                    node.clear()
        except (OSError, EOFError, ET.ParseError):
            return None
    return sorted(found)


def dependents_lines(users):
    """Format add-ons that require this one as addon.md rows and count any past the limit."""
    if users is None:
        return ["- not looked up"]
    more = [f"- and {len(users) - PATHS_LISTED} more"] * (len(users) > PATHS_LISTED)
    return [f"- {user}" for user in users[:PATHS_LISTED] or ["none"]] + more


def holds_folder(folder, ref, repo=REPO):
    """Whether a branch or commit has the top-level folder; None on a non-404 HTTP error."""
    try:
        request("GET", f"/repos/{repo}/contents/{urllib.parse.quote(folder)}?ref={ref}")
    except urllib.error.HTTPError as err:
        return False if err.code == 404 else None
    return True


def own_copies(folder, branch):
    """Return whether each newer branch holds its own add-on copy; non-404 HTTP errors left out."""
    names = list(RELEASES)
    return {newer: held for newer in names[names.index(branch) + 1:]
            if (held := holds_folder(folder, newer)) is not None}


class Copy(NamedTuple):
    """An unpacked add-on copy, its commit, and the older branch it came from if not the target."""
    tree: Path
    sha: str
    older: str | None


def base_copy(base, folder, branch, scratch, index):
    """Unpack the copy the branch's users get now: its own, else the newest older branch's."""
    if addon_tree(base, folder, scratch / "base" / folder, index):
        return Copy(scratch / "base" / folder, base, None)
    names = list(RELEASES)
    try:
        for older in reversed(names[:names.index(branch)] if branch in names else []):
            sha = held_copy(folder, older)
            if sha and addon_tree(sha, folder, scratch / older / folder, index):
                return Copy(scratch / older / folder, sha, older)
    except urllib.error.URLError as err:
        print(f"No older copy of {folder} looked up: {err!r}")
    return None


def release_base(base, folder, target):
    """Return the commit to read the released copy at: the base, or the current release's head."""
    return base if target in RELEASES else held_copy(folder, CURRENT_RELEASE) or base


def held_copy(folder, branch):
    """Return the branch's head commit when it holds the add-on folder, else None."""
    try:
        head = request("GET", f"/repos/{REPO}/branches/{urllib.parse.quote(branch)}")
        sha = head["commit"]["sha"]
        request("GET", f"/repos/{REPO}/contents/{urllib.parse.quote(folder)}?ref={sha}")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise
    return sha


def addon_tree(sha, folder, tree, index):
    """Unpack an add-on folder at a commit, with its git file list and the indexes beside it."""
    if not git_tree(REPO, sha, [folder], tree):
        return False
    work = tree.parent / f".git-{sha[:12]}"
    listing = subprocess.run(["git", "-C", str(work), "ls-tree", "-r", sha, "--", folder],
                             capture_output=True, text=True, check=True).stdout
    (tree / ".tree").write_text(listing)
    shutil.copytree(index, tree / ".index", copy_function=os.link)
    return True


def validate(tree, folder, release, out):
    """Run kdk addon validate on one folder of a tree; return its report."""
    return run_kdk(tree, out, "addon", "validate", "--isolated", "--release", release,
                   "--index", "/check/.index", "--tree", "/check/.tree", f"/check/{folder}")


def totals(run):
    """Return the error, warning, hint and muted counts of an add-on report."""
    return {key: run.get(key, 0) for key in ("errors", "warnings", "hints", "muted")}


def report_facts(run, folder):
    """Return the id, version and provider name an add-on report gives."""
    return {"id": run.get("addon_id") or folder, "version": run.get("addon_version", ""),
            "provider": run.get("provider_name", "")}


def unchanged(head_rows, rows):
    """Return the unmuted head findings no new row stands for, which the branch's copy had too."""
    new = Counter()
    for row in rows:
        if row["status"] == "new":
            places = zip(row["files"], row.get("lines") or [0] * len(row["files"]), strict=False) \
                if row.get("files") else [(row["file"], row["line"])]
            new.update((row["rule"], row["subject"], file, line) for file, line in places)
    there = []
    for row in head_rows:
        key = (row["rule"], row["subject"], row["file"], row["line"])
        if row["muted"]:
            continue
        if new[key]:
            new[key] -= 1
        else:
            there.append({**row, "status": "there", "count": 1})
    return there


def addon_result(head_tree, copy, folder, release):
    """Run the add-on check on the head and any base copy; return facts for the comment."""
    out = head_tree.parent.parent / f"out-{folder}"
    head_run = validate(head_tree, folder, release, out / "head")
    base_run = validate(copy.tree, folder, release, out / "base") if copy else None
    sides = ["/check/base/kdk.json"] * bool(base_run) + ["/check/head/kdk.json"]
    changes = run_kdk(out, out, "compare", *sides)
    # a partial head run skips checks; base findings it lacks are not fixes
    partial = head_run.get("partial")
    rows = [r for r in compared(changes, (head_run, base_run))
            if not (r["status"] == "fixed" and (partial or r["rule"] in RELEASED_RULES))]
    head_rows = findings(head_run)
    return {**report_facts(head_run, folder), "folder": folder, "release": release,
            "bundled": head_run.get("bundled") or [], "kdk": head_run.get("kdk_version", ""),
            "notices": head_run.get("notices") or [], "new": base_run is None,
            "from_branch": copy.older if copy else None,
            "head": totals(head_run), "base": totals(base_run) if base_run else None,
            "base_facts": report_facts(base_run, folder) if base_run else None,
            "rows": rows, "existing": existing(head_rows, rows) if base_run else [],
            "there": unchanged(head_rows, rows) if base_run else [],
            "all": head_rows}


def check_addon_pr(scratch):
    """Check the run's open pull request as GitHub reports it."""
    return check_pull(scratch, *pull_request())


def check_pull(scratch, meta, base, files, commits):
    """Check a pull request and the first add-on it changes, against the copy users get now."""
    head, target = meta["head"]["sha"], meta["base"]["ref"]
    if target in OLD_RELEASES:
        raise OutOfScope(f"the pull request targets {target}; the add-on check covers "
                         + joined(list(RELEASES.values())))
    branch = checked_release(target)
    folders, loose = changed_places(files)
    facts: dict[str, Any] = {"key": f"sha={pull_mark(head, target)}", "head": head, "base": base,
                             "branch": target,
                             "pull": target_rows(target) + commit_rows(commits, folders, loose)
                                     + repo_rows(folders),
                             "addons": []}
    index = scratch / "index"
    fetch_indexes(index)
    against = base
    for folder in [f for f in folders if not f.startswith(".")][:1]:
        (index / "copies.json").write_text(json.dumps(own_copies(folder, branch)))
        copy = base_copy(release_base(base, folder, target), folder, branch, scratch, index)
        head_tree = scratch / "head" / folder
        if not addon_tree(head, folder, head_tree, index):
            if copy and not copy.older:
                facts["pull"].append(bot_row(PULL_CHECK, "pr.removal", "warning",
                                             f"The pull request deletes {folder}; mark it broken "
                                             "in a version bump instead"))
            continue
        manifest_path = head_tree / folder / "addon.xml"
        facts["pull"] = plugin_rows(folder, manifest_path,
                                    point_rows(folder, manifest_path, facts["pull"]), bool(copy))
        result = addon_result(head_tree, copy, folder, branch)
        against = copy.sha if copy else base
        extra = [r for tag, link in metadata_links(head_tree / folder / "addon.xml")
                 for r in link_rows(tag, link)]
        extra += provider_rows(meta, result, result["base_facts"], folder,
                               result["from_branch"] or branch)
        if copy:
            extra += mark_rows(head_tree / folder / "addon.xml",
                               copy.tree / folder / "addon.xml", copy.older or branch)
        result["rows"] += extra
        result["all"] += extra
        facts["pull"] += title_rows(meta, commits, result)
        pulls = list(paged(f"/repos/{REPO}/pulls?state=open"))
        facts["pull"] += older_branch_rows(meta, folder, result["version"], scratch, pulls)
        note_pending(result, head_tree / folder / "addon.xml", branch, pulls, scratch)
        facts["addons"].append(result)
    checked = [a["folder"] for a in facts["addons"]]
    based = any(not a["new"] for a in facts["addons"])
    facts["checked"] = commits_checked(head, against, checked, based)
    return facts


def addon_rules(scratch):
    """Return the rule descriptions by id: kdk's add-on rules over the bot's own."""
    out = scratch / "rules"
    out.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(sandbox_command(out, out, "-m", "kdk", "rules", "--json"),
                              capture_output=True, text=True, timeout=60)
        listed = json.loads(done.stdout)["addon_rules"]
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, KeyError, TypeError):
        listed = []
    return {**BOT_RULES, **{r["id"]: r.get("description", "") for r in listed if r.get("id")}}


def cmd_check():
    """Check the run's pull request; write addon.json for the post job and the summary report."""
    scratch = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "addon"
    RUN_DIR.mkdir(exist_ok=True)
    facts: dict[str, Any]
    try:
        if os.environ["UPSTREAM"] not in os.environ.get("ALLOWED_REPOS", "").split():
            raise SkinError(f"{os.environ['UPSTREAM']} is not a repository the bot checks")
        check_sandbox(scratch / "probe")
        facts = check_addon_pr(scratch)
        facts["rules"] = addon_rules(scratch)
    except (SkinError, subprocess.CalledProcessError, urllib.error.URLError, OSError,
            ET.ParseError, KeyError, ValueError) as err:
        print(f"Add-on check failed: {err!r}")
        reason = str(err) if isinstance(err, SkinError) else "the check failed"
        facts = {"key": f"run={os.environ.get('GITHUB_RUN_ID', '')}", "error": reason,
                 "quiet": isinstance(err, OutOfScope) and os.environ.get("SOURCE") == "push"}
    facts["run"] = run_link()
    report = report_text(facts)
    for result in facts.get("addons", []):
        del result["all"]
    (RUN_DIR / "addon.json").write_text(json.dumps(facts, indent=1) + "\n")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(report)


def pull_part(facts, rules):
    """Format the pull request's own findings when no add-on folder was checked."""
    rows = facts["pull"]
    result = with_front_box({"new": True, "version": "", "rows": rows})
    into = RELEASES.get(facts["branch"], plain(facts["branch"]))
    return "\n\n".join([
        f"**{ADDON_WORDS['title']}** · the pull request into {into}",
        verdict(result, rows, [], [], 0, ADDON_WORDS["noun"]), *result.get("sections", []),
        *new_sections(problems(result["rows"]), result, rules, None, set())])


def footer(facts):
    """Name the kdk versions that checked and the commits checked; ask for feedback on findings."""
    addons = facts.get("addons", [])
    names = ", ".join(kdk_link(kdk) for kdk in sorted({a["kdk"] for a in addons if a["kdk"]}))
    rows = facts.get("pull", []) + [r for a in addons for r in a["rows"] + a.get("there", [])]
    return (f"<sub>{names or 'no add-on checked'} · checked {facts.get('checked', '')}."
            f"{feedback_line(rows)}</sub>")


def front_rows(rows):
    """Return the new errors to fix before any other, in the order of their rules."""
    found = [r for r in rows if r["rule"] in FRONT_RULES
             and r["status"] == "new" and r["severity"] == "error"]
    return sorted(found, key=lambda r: FRONT_RULES.index(r["rule"]))


def with_front_box(result):
    """Move the errors to fix before any other out of the findings into a red box."""
    if not (front := front_rows(result["rows"])):
        return result
    lines = [f"> - {f'{place}: ' if (place := spot(r)) else ''}{nice(r['message'])}."
             for r in front]
    lead = f"> **Fix {'these' if len(front) > 1 else 'this'} first.**"
    return {**result, "front": front, "rows": [r for r in result["rows"] if r not in front],
            "sections": ["\n".join(["> [!CAUTION]", lead, ">", *lines])]}


def with_merge_section(result):
    """Move what only whoever merges can act on out of the findings into one open section."""
    moved = [r for r in result["rows"] if r["rule"] in MERGE_NOTES]
    if not moved:
        return result
    notes = [(MERGE_NOTES[r["rule"]], nice(r["message"])) for r in moved]
    lines = "\n".join(f"- **{label}:** {message}.{ask}" for (label, ask), message in notes)
    return {**result, "rows": [r for r in result["rows"] if r not in moved],
            "sections": [*result.get("sections", []),
                         fold(f"{SECTION_ICONS['info']} <b>Before merging</b>", lines, True, True)]}


def addon_text(facts):
    """Format the add-on check comment from addon.json."""
    title = ADDON_WORDS["title"]
    if "error" in facts:
        return f"**{title}** · not checked: {facts['error']}."
    rules = facts.get("rules") or BOT_RULES
    if not facts.get("addons"):
        if not facts.get("pull"):
            return f"**{title}** · not checked: the pull request changes no add-on folder."
        return f"{pull_part(facts, rules)}\n\n{footer(facts)}"
    room = COMMENT_LIMIT // len(facts["addons"])
    parts = [skin_part(with_merge_section(with_front_box(
                           {**result, "branch": checked_release(facts["branch"]),
                            "rows": result["rows"] + (facts["pull"] if i == 0 else [])})),
                       rules, room, facts.get("run", ""), ADDON_WORDS)
             for i, result in enumerate(facts["addons"])]
    return "\n\n".join([*parts, footer(facts)])


def report_text(facts):
    """Format the run summary report: every finding on the head side, new ones marked."""
    lines = [f"# {ADDON_WORDS['title']}", ""]
    if "error" in facts:
        return "\n".join([*lines, f"Not checked: {facts['error']}.", ""])
    if facts.get("pull"):
        lines += report_rows({"rows": facts["pull"], "all": facts["pull"]})
    for result in facts.get("addons", []):
        head = result["head"]
        counts = ", ".join(plural(head[f"{s}s"], s) for s in SEVERITY_WORDS)
        lines += [f"## {result['id']} {result['version']}".rstrip(), "",
                  f"{RELEASES.get(result['release'], result['release'])}, kdk {result['kdk']}: "
                  f"{counts}, {head['muted']} muted.", ""]
        lines += report_rows(result)
    text = "\n".join(lines) + "\n"
    if len(text) > REPORT_LIMIT:
        text = text[:REPORT_LIMIT].rsplit("\n", 1)[0] + "\n\nThe rest does not fit the summary.\n"
    return text


def load_facts():
    """Load addon.json, or the facts of a check that left none."""
    try:
        return json.loads((RUN_DIR / "addon.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {"key": "missing", "error": "the check left no result"}


def cmd_render():
    """Render the add-on check comment without posting it."""
    print(unlinked(addon_text(load_facts())))


def shown_result(text):
    """Return a check's text without the footer and run ids, which every run changes."""
    return RUN_ID.sub("/actions/runs/", FOOTER.sub("", text))


def cmd_post():
    """Post check and clear older ones, or edit last; show it in summary; exit 1 on credential."""
    facts = load_facts()
    if facts.get("quiet"):
        print(f"Not posting: {facts['error']}")
        return
    said = pull_comments()
    earlier = addon_comments(said)
    text = unlinked(addon_text(facts))
    withheld = bool(CREDENTIAL.search(text))
    body = (f"<!-- kodi-review addon {facts['key']} {addon_build()} -->\n"
            f"{WITHHELD if withheld else text}")
    last = earlier[-1]["body"] if earlier else ""
    same = (os.environ.get("SOURCE") == "push"
            and shown_result(last.partition("\n")[2]) == shown_result(text))
    edits = last and (same or rerun_edits(facts, text, last))
    if edits:
        check = request("PATCH", f"/repos/{REPO}/issues/comments/{earlier[-1]['id']}",
                        {"body": body})
    else:
        check = request("POST", f"/repos/{REPO}/issues/{os.environ['FORK_PR']}/comments",
                        {"body": body})
    show_check(said, check)
    if not edits:
        clear_checks(said, earlier)
    if withheld:
        sys.exit(1)


def left_out(path, bundled):
    """Whether the review diff leaves a file out: translations, binaries and bundled code."""
    return bool(LEFT_OUT.search(path)) or any(path.startswith(root) for root in bundled)


def review_diff(diff, folder, bundled):
    """Split a diff into the sections the model reads and the paths left out of it."""
    roots = [f"{folder}/{root}" for root in bundled]
    kept, dropped = [], []
    for start, end, path in diff_sections(diff):
        section = diff[start:end]
        binary = "\nBinary files " in section or "\nGIT binary patch" in section
        (dropped if binary or left_out(path, roots) else kept).append((path, section))
    return "".join(s for _, s in kept), sorted(p for p, _ in dropped)


def manifest(path):
    """Return an addon.xml's name, extension points with their files and imports, or none."""
    try:
        root = addon_root(path.read_bytes())
    except OSError:
        return None
    if root is None:
        return None
    points = [(e.get("point", ""), e.get("library", "")) for e in root.iter("extension")
              if e.get("point") not in METADATA_POINTS]
    imports = [(i.get("addon", ""), i.get("version", ""), i.get("optional") == "true")
               for i in root.iter("import")]
    return {"name": root.get("name", ""), "points": points, "imports": imports}


def copy_line(result, branch):
    """Name the copy the check compared with: the branch's own, an older branch's, or none."""
    base = result.get("base_facts")
    if not base:
        return "- New to this branch"
    version = base.get("version") or "?"
    if result.get("from_branch"):
        return (f"- New to {branch}, so full.diff holds every file; its users get version "
                f"{version} from {result['from_branch']} now, which the add-on check compared with")
    return f"- Update of version {version} on {branch}"


def skin_submissions(text):
    """List open repo-skins pull requests for named skins, or why none; empty if no skin named."""
    named = set(SKIN_ID.findall(text))
    if not named:
        return []
    try:
        pulls = list(paged(f"/repos/{SKINS_REPO}/pulls?state=open"))
    except urllib.error.URLError as err:
        print(f"No open skin submissions looked up: {err!r}")
        return ["not looked up"]
    found = []
    for pull in pulls:
        title = RELEASE_TITLE.fullmatch((pull["title"] or "").strip())
        if title and title[1] in named:
            draft = ", a draft" if pull.get("draft") else ""
            found.append(f"{title[1]} {title[3]} to {pull['base']['ref']}, "
                         f"{SKINS_REPO}#{pull['number']}{draft}")
    return sorted(found) or ["none open"]


def pull_words():
    """Return the pull request's title and description, or empty when they were not prepared."""
    try:
        facts = json.loads((RUN_DIR / "pr.json").read_text())
    except (OSError, json.JSONDecodeError):
        return ""
    return f"{facts.get('title') or ''}\n{facts.get('body') or ''}"


def addon_facts_text(result, branch, head_tree, dropped, copies, skins=(), users=None):
    """Format addon.md: the add-on's facts, open skin submissions and what full.diff leaves out."""
    folder = result["folder"]
    info = manifest(head_tree / folder / "addon.xml") or {"name": "", "points": [], "imports": []}
    target = f"{branch}, {RELEASES.get(branch, branch)}, Python {PYTHONS.get(branch, '?')}"
    lines = [f"# {info['name'] or folder} ({result['id']}) {result['version']}", "",
             f"- Target: {target}",
             f"- Provider: {result.get('provider') or 'not given'}",
             f"- Kodi's source in kodi/: {result.get('kodi') or 'not fetched'}",
             copy_line(result, branch)]
    lines += [f"- Newer branch {name}, {RELEASES.get(name, name)}: " + (
              "has its own copy" if own else "has no copy, so its Kodi gets this one")
              for name, own in copies.items()]
    lines += ["", "Extension points:"]
    lines += [f"- {point}" + (f": {library}" if library else "")
              for point, library in info["points"]]
    lines += ["", "Imports:"]
    lines += [f"- {name} {version}" + (" (optional)" if optional else "")
              for name, version, optional in info["imports"]]
    lines += ["", "Required by, in the Kodi repo:", *dependents_lines(users)]
    if skins:
        lines += ["", f"Open {SKINS_REPO} pull requests for skins this pull request names:"]
        lines += [f"- {skin}" for skin in skins]
    if result.get("bundled"):
        lines += ["", "Bundled third-party code, left out of full.diff:"]
        lines += [f"- {folder}/{root}" for root in result["bundled"]]
    if dropped:
        lines += ["", f"Left out of full.diff ({len(dropped)}):"]
        lines += [f"- {path}" for path in dropped[:PATHS_LISTED]]
        if len(dropped) > PATHS_LISTED:
            lines.append(f"- and {len(dropped) - PATHS_LISTED} more")
    return "\n".join(lines) + "\n"


def checks_text(result):
    """Format checks.md: every finding the add-on check reports on the head, new or not."""
    rows = [r for r in result["rows"] if r["status"] == "new"] + result.get("there", [])
    lines = ["# What the add-on check reports", "",
             "Posted in its own comment. Never report these again.", ""]
    for row in sorted(rows, key=lambda r: (list(SEVERITY_WORDS).index(r["severity"])
                                           if r["severity"] in SEVERITY_WORDS else 9,
                                           r["file"], r["line"])):
        where = "/".join(p for p in (result["folder"], row["file"]) if p)
        where += f":{row['line']}" if row["line"] else ""
        message = " ".join(row["message"].split())
        lines.append(f"- {row['severity']} {row['rule']} {where}: {message}")
    if len(lines) == 4:
        lines.append("Nothing: the add-on check found no problems.")
    return "\n".join(lines) + "\n"


def fetch_kodi(release, scratch):
    """Fetch Kodi's xbmc/ folder for a release into kodi/; name its commit, empty on a failure."""
    branch = "master" if release == "q" else release.capitalize()
    try:
        sha = request("GET", f"/repos/{KODI_REPO}/branches/{branch}")["commit"]["sha"]
        git_tree(KODI_REPO, sha, ["xbmc"], scratch / "kodi", ("xbmc",))
        shutil.move(scratch / "kodi", RUN_DIR / "kodi")
    except (SkinError, subprocess.CalledProcessError, OSError) as err:
        print(f"No Kodi source: {err!r}")
        return ""
    return f"branch {branch} at {sha[:12]}"


def review_facts():
    """Return the add-on facts a run reads; full reviews and answers get the code quality ones."""
    text = FACTS_FILE.read_text()
    if os.environ.get("FULL_ADDON") or os.environ.get("MODE") == "answer":
        text += "\n" + FULL_FACTS_FILE.read_text()
    return text


def cmd_prep():
    """Write add-on review inputs: addon.md, full.diff, checks.md, new errors, knowledge, kodi/."""
    folder, target = os.environ["ADDON_FOLDER"], os.environ["BASE_REF"]
    head, branch = os.environ["HEAD_SHA"], checked_release(target)
    base = release_base(os.environ["BASE_SHA"], folder, target)
    scratch = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "addon"
    RUN_DIR.mkdir(exist_ok=True)
    (RUN_DIR / "knowledge.md").write_text(review_facts())
    index = scratch / "index"
    fetch_indexes(index)
    copies = own_copies(folder, branch)
    (index / "copies.json").write_text(json.dumps(copies))
    copy = base_copy(base, folder, branch, scratch, index)
    head_tree = scratch / "head" / folder
    if not addon_tree(head, folder, head_tree, index):
        raise SystemExit(f"{folder} is not in the head commit")
    try:
        check_sandbox(scratch / "probe")
        result = addon_result(head_tree, copy, folder, branch)
        (RUN_DIR / "checks.md").write_text(checks_text(result))
        rules = Counter(r["rule"] for r in result["rows"]
                        if r["status"] == "new" and r["severity"] == "error")
        (RUN_DIR / "addon-check.json").write_text(
            json.dumps({"errors": rules.total(), "rules": rules}) + "\n")
    except (SkinError, subprocess.CalledProcessError, OSError, ValueError) as err:
        print(f"The add-on check did not run: {err!r}")
        result = {**report_facts({}, folder), "folder": folder, "bundled": [],
                  "base_facts": {"version": ""} if copy else None,
                  "from_branch": copy.older if copy else None}
        (RUN_DIR / "checks.md").write_text("# What the add-on check reports\n\nIt could not run "
                                           "here; its own comment on the pull request has it.\n")
    raw = RUN_DIR / "raw.diff"
    diff, dropped = review_diff(raw.read_text(errors="replace"), folder, result["bundled"])
    raw.unlink()
    (RUN_DIR / "full.diff").write_text(diff)
    skins = skin_submissions(f"{pull_words()}\n{diff}")
    result["kodi"] = fetch_kodi(branch, scratch)
    (RUN_DIR / "addon.md").write_text(
        addon_facts_text(result, branch, head_tree, dropped, copies, skins,
                         dependents(index, result["id"], branch)))


COMMANDS = {"check": cmd_check, "render": cmd_render, "post": cmd_post, "prep": cmd_prep}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]]()
