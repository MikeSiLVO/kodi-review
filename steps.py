"""Add-on check comment: the errors as steps in the order to fix them, all else in folds."""

import re
import shlex
import textwrap
import urllib.parse
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from review import RELEASES, REPO, plural, small_footer
from skin import (COMMENT_LIMIT, FOLD_NOTES, NAME, SEVERITY_WORDS, code, feedback_line, fold,
                  kdk_link, nice, plain)

BOT_RULES = {
    "pr.one-addon": {"description": "One add-on folder per pull request",
                     "fix": "Keep the pull request to one add-on folder",
                     "why": "Each add-on gets its own pull request."},
    "pr.single-commit": {"description": "One commit per add-on update"},
    "pr.merge-commit": {"description": "Merge commit in the pull request"},
    "pr.commit-subject": {"description": "Commit subject is not [<id>] <version>",
                          "fix": "Name the commit after the release"},
    "pr.title": {"description": "Pull request title is not [<id>] <version>",
                 "fix": "Name the pull request after the release"},
    "pr.base-branch": {"description": "Target is not a Kodi release branch",
                       "fix": "Open the pull request against a Kodi release branch",
                       "why": "Click **Edit** next to the title and choose a release branch, "
                              f"`{next(iter(RELEASES))}` or newer. If **Files changed** then lists "
                              "files outside your add-on's folder, start again from that branch. "
                              "The code review starts after this."},
    "pr.wrong-repo": {"description": "Add-on type belongs in another repository",
                      "fix": "Open the pull request in the add-on's own repository"},
    "pr.two-repos": {"description": "Add-on fits two repositories", "shows": "fact",
                     "fix": "Check that this is the repository you want"},
    "pr.removal": {"description": "Add-on deleted instead of marked broken",
                   "fix": "Mark the add-on broken instead of deleting it", "shows": "fact",
                   "why": "Raise its version and give the reason in "
                          '`<lifecyclestate type="broken">`.'},
    "pr.older-branch": {"description": "Same add-on already submitted to an older branch",
                        "fix": "Compare this with the open pull request to the older branch"},
    "addon.url-broken": {"description": "Metadata link does not open",
                         "fix": "Correct the link in addon.xml"},
    "addon.url-redirect": {"description": "Metadata link redirects elsewhere",
                           "fix": "Link the page's new address"},
    "addon.new-submitter": {"description": "Someone else submitted this add-on before"},
    "addon.provider-changed": {"description": "Provider name changed"},
    "addon.mark-removed": {"description": "Broken mark removed"}}
MERGE_NOTES = {"addon.new-submitter": ("New submitter", " Check with the earlier submitter first."),
               "addon.provider-changed": ("Provider name", ""),
               "addon.mark-removed": ("Marked broken", " Check that the reason no longer holds.")}
# only errors that stop the whole submission, not one part of the add-on
FIX_FIRST = ("pr.base-branch", "pr.wrong-repo", "addon.missing", "addon.parse",
             "addon.version-not-higher", "deps.unavailable", "deps.version-unavailable")
CHANGES_THE_REST = FIX_FIRST[:4]
SQUASH = "pr.single-commit"
SQUASHED = (SQUASH, "pr.merge-commit")
MANIFEST_RULES = ("addon", "deps", "license")
AREAS = (("pr",), MANIFEST_RULES, ("files", "art"), ("lang", "strings"), ("py", "api", "plugin"))
# long lists go from the last of these first when the comment is too long
SECTIONS = ("error", "warning", "hint", "there")
BULLETS_UP_TO = 6
LIBRARIES_SHOWN = 8
LIBRARY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,60}")
PYPI_NAMES = {"bs4": "beautifulsoup4", "Crypto": "pycryptodome", "dateutil": "python-dateutil",
              "websocket": "websocket-client", "yaml": "pyyaml"}
LINES_UP_TO = 12
LISTING_WIDTH = 90
NAMED = re.compile(rf"(?<!\w){NAME.pattern}|(https?://\S+|(?:special|resource)://[^\s;,]+"
                   r"|(?:[\w.]+\(\))+|xbmc\w*(?:\.\w+)+"
                   r"|[\w./-]+\.(?:py|xml|po|txt|json|png|jpe?g)\b)")
RELEASE_NAME = re.compile(r"[\w.+~-]+")
DESKTOP_GUIDE = ("https://docs.github.com/en/desktop/managing-commits/"
                 "squashing-commits-in-github-desktop")


@dataclass
class Page:
    """A comment being laid out: its facts, rule texts, link base, long lists and those cut."""

    facts: dict
    rules: dict
    at: str
    lists: dict = field(default_factory=dict)
    cut: set = field(default_factory=set)


def fix_order(rule, rows):
    """Return a kind's sort key: first fixes, addon.xml by line, files, texts, code, squash."""
    first = FIX_FIRST.index(rule) if rule in FIX_FIRST else len(FIX_FIRST)
    prefix = rule.split(".")[0]
    area = next((i for i, names in enumerate(AREAS) if prefix in names), len(AREAS))
    line = min(r["line"] for r in rows) if prefix in MANIFEST_RULES else 0
    return rule == SQUASH, first, area, line, rule


def kinds_of(rows, severity):
    """Group a severity's rows by rule in the order to fix them, commit problems as one kind."""
    found = defaultdict(list)
    for row in rows:
        if row["severity"] == severity:
            found[SQUASH if row["rule"] in SQUASHED else row["rule"]].append(row)
    return sorted(found.items(), key=lambda kind: fix_order(*kind))


def new_rows(facts):
    """Return the new findings for the author; a squash covers the commit subject's."""
    rows = facts.get("pull", []) + [r for a in facts.get("addons", []) for r in a["rows"]]
    left = set(MERGE_NOTES)
    if any(r["rule"] in SQUASHED for r in rows):
        left.add("pr.commit-subject")
    return [r for r in rows if r["status"] == "new" and r["rule"] not in left]


def is_update(facts):
    """Whether the add-on checked has a copy users get now."""
    return any(not a["new"] for a in facts.get("addons", []))


def found_mark(facts):
    """Return a hidden line counting the new findings per rule, empty when nothing was checked."""
    if "error" in facts or not (facts.get("addons") or facts.get("pull")):
        return ""
    counts = [f" {severity}/{rule}={len(rows)}" for severity in SEVERITY_WORDS
              for rule, rows in kinds_of(new_rows(facts), severity)]
    return f"<!-- kodi-review found{' new' if is_update(facts) else ''}{''.join(counts)} -->\n"


def prose(message, subject=""):
    """Format a finding's message without its dot; names, paths, calls and its subject as code."""
    text = " ".join(str(message).split()).rstrip(".")
    named = NAMED
    if re.search(r"[^a-z]", subject):
        named = re.compile(rf"(?<![\w.'\"/-]){re.escape(subject)}(?:\(\))?(?![\w'\"/-]|\.\w)"
                           rf"|{NAMED.pattern}")
    parts, pos = [], 0
    for match in named.finditer(text):
        name = next((g for g in match.groups() if g), match[0])
        parts += [plain(text[pos:match.start()]), code(name)]
        pos = match.end()
    return "".join(parts) + plain(text[pos:])


def shown(row, page):
    """Return what a finding says beyond its rule's fix and reason, and whether it's a name."""
    shows = (page.rules.get(row["rule"]) or {}).get("shows")
    message, subject = " ".join(row["message"].split()), " ".join(row["subject"].split())
    if shows == "places":
        return "", False
    if shows == "subject" and subject:
        return subject, True
    return message.partition("; ")[0] if shows == "fact" else message, False


def places_of(rows):
    """Return each file and line some rows were found at with its row, by file, then line."""
    found = []
    for row in rows:
        files = row.get("files") or [row["file"]]
        lines = row.get("lines") or [row["line"]] * len(files)
        found += [(file, line, row) for file, line in zip(files, lines, strict=False)]
    return sorted(found, key=lambda place: place[:2])


def spots(places, page):
    """Format the files of some places with their lines linked at the commit checked."""
    files = defaultdict(list)
    for file, line, _ in places:
        if file.strip("."):
            files[file].append(line)
    found = []
    for file, lines in files.items():
        page_url = f"{page.at}/{urllib.parse.quote(file)}"
        links = ", ".join(f"[{n}]({page_url}#L{n})" for n in sorted(set(lines)) if n)
        found.append(f"{code(file)} {links}".strip())
    return ", ".join(found)


def listing(places, page):
    """List every place with its text in a code block, by file; texts all alike are left out."""
    texts = [shown(row, page)[0] for *_, row in places]
    alike = len(set(texts)) == 1
    files = defaultdict(list)
    for (file, line, _), text in zip(places, texts, strict=True):
        files[file].append((line, "" if alike else text))
    lines = []
    for file, found in files.items():
        width = max(len(str(line)) for line, _ in found)
        if alike and any(line for line, _ in found):
            numbers = ", ".join(str(n) for n in sorted({n for n, _ in found}) if n)
            lines += [file, *textwrap.wrap(numbers, LISTING_WIDTH, initial_indent="  ",
                                           subsequent_indent="  ")]
        elif len(found) == 1 and not found[0][0]:
            lines.append(f"{file}  {found[0][1]}".rstrip())
        else:
            lines += [file, *(f"  {str(n or ''):>{width}}  {text}".rstrip() for n, text in found)]
    return "```text\n" + "\n".join(lines).replace("`", "'") + "\n```"


def long_list(places, page, section, rule):
    """Format a kind's places as a fold and record its length, or where to find them once cut."""
    named = plural(len(places), "place")
    if (section, rule) in page.cut:
        return f"{named}, listed in the [run's summary]({page.facts.get('run', '')})."
    listed = listing(places, page)
    page.lists[section, rule] = len(listed)
    return fold(named, listed)


def padded(text, pad):
    """Indent text to belong to a list item, blank lines left empty."""
    return "\n".join(f"{pad}{line}" if line else "" for line in text.split("\n"))


def few(places):
    """Whether places with one text between them fit a line."""
    return len(places) <= LINES_UP_TO and len({file for file, *_ in places}) <= BULLETS_UP_TO


def dotted(*parts):
    """Join the parts that say something with middle dots."""
    return " · ".join(filter(None, parts))


def pending(rows):
    """Return the notes on open pull requests that submit what some rows miss, with its id."""
    return list(dict.fromkeys((r["note"], r["subject"]) for r in rows if r.get("note")))


def entry(mark, kind, page, section, extra=""):
    """Format a kind of finding: the fix, what was found, why, then its places and rule id."""
    rule, rows = kind
    texts = page.rules.get(rule) or {}
    places, tag, pad = places_of(rows), code(rule), " " * len(mark)
    groups = defaultdict(list)
    for place in places:
        groups[shown(place[2], page)].append(place)
    (text, name), one = next(iter(groups)), len(groups) == 1
    said = [f"{mark}**{texts.get('fix') or plain(texts.get('description') or rule)}.**",
            f"{prose(text, rows[0]['subject'])}." if one and text and not name else "",
            texts.get("why", ""),
            *(f"{prose(note, dep)}." for note, dep in pending(rows) if note not in text), extra]
    head = f"{' '.join(filter(None, said))}<br>"
    if one and few(places):
        return head + dotted(code(text) if name else "", spots(places, page), tag)
    if one or len(places) > BULLETS_UP_TO:
        return f"{head}{tag}\n\n{padded(long_list(places, page, section, rule), pad)}\n"
    for (what, named), found in groups.items():
        shown_as = code(what) if named else prose(what, found[0][2]["subject"])
        tag += f"\n{pad}- {dotted(shown_as, spots(found, page))}"
    return head + tag


def release_name(addon):
    """Return the commit subject for an add-on's release, placeholders for odd ids or versions."""
    names = [addon["id"], addon["version"]]
    if not all(RELEASE_NAME.fullmatch(name) for name in names):
        names = ["<id>", "<version>"]
    return "[{}] {}".format(*names)


def squash_help(facts, subject, merged):
    """Format the fold on squashing in GitHub Desktop, or after using only the website."""
    commits, source = plural(facts["commits"], "commit"), facts["source"]
    desktop = ("it can't squash when one of the commits is a merge. Open the repository in a "
               "terminal from the **Repository** menu and run the lines above."
               if merged else
               "click **Fetch origin**, then **Pull origin** if it appears. In **History**, select "
               f"your {commits} with Shift, right-click one and choose **Squash {commits}…**. "
               f"Enter {code(subject)} as the summary, click **Squash {commits}**, then **Force "
               f"push origin**. [GitHub's guide]({DESKTOP_GUIDE})")
    lines = [f"- **GitHub Desktop:** {desktop}"]
    if source["fork"]:
        branch = shlex.quote(source["branch"])
        lines += ["- **Only the website:** it can't squash. Install [Git]"
                  "(https://git-scm.com/downloads), put your name and email in these lines and run "
                  "them, then run the lines above.", "", "  ```bash",
                  '  git config --global user.name "Your name"',
                  '  git config --global user.email "you@example.com"',
                  f"  git clone --single-branch --branch {branch} "
                  f"https://github.com/{source['fork']}.git",
                  f"  cd {source['fork'].split('/')[-1]}", "  ```"]
    return fold("With GitHub Desktop, or if you only used the website", "\n".join(lines))


def squash_commands(facts, subject, raised):
    """Return the lines that squash the author's branch onto the commit it started from."""
    branch = facts["source"]["branch"]
    first = "Commit your other fixes first, "
    if raised:
        first += "put your new version number in the third line, "
    return (f"{first}then run this on your branch{f', {code(branch)}' if branch else ''}:\n\n"
            "```bash\n"
            "git pull --no-rebase --no-edit\n"
            f"git reset --soft {facts['base'][:12]}\n"
            f'git commit -m "{subject}"\n'
            "git push --force-with-lease\n"
            "```\n\n"
            "If you add commits later, run the same lines again.")


def squash_step(mark, kind, page, errors):
    """Format the squash as one step, with its commands once the branch and repo are right."""
    facts, rules = page.facts, [r["rule"] for r in kind[1]]
    merged, stops = SQUASHED[1] in rules, [rule for rule, _ in errors]
    tag = " · ".join(code(rule) for rule in rules)
    pad = " " * len(mark)
    if SQUASH in rules:
        text = (f"{mark}**Squash the commits into one{', last' if mark else ''}.** The pull "
                f"request has {facts['commits']} commits{', one of them a merge' * merged}; an "
                "add-on update is one commit.")
    else:
        text = f"{mark}**Replace the merge commit{', last' if mark else ''}.** An add-on update " \
               "is one commit of its own."
    if "pr.base-branch" in stops:
        text += " The commands depend on the branch, so they show here once step 1 is done."
    if not facts.get("addons") or {"pr.base-branch", "pr.wrong-repo"} & set(stops):
        return f"{text}<br>{tag}"
    subject = release_name(facts["addons"][0])
    raised = any(rule.startswith("addon.version") for rule in stops)
    how = f"{text} {squash_commands(facts, subject, raised)}<br>{tag}"
    helped = f"{how}\n\n{squash_help(facts, subject, merged)}"
    first, _, rest = helped.partition("\n")
    return f"{first}\n{padded(rest, pad)}\n"


def extra_line(rule, errors):
    """Return the sentence a step needs beside the others: what can go on, or fixes it too."""
    if rule in FIX_FIRST[5:] and len(errors) > 1:
        return "You can do the other steps meanwhile."
    if rule != "addon.lang-en-gb":
        return ""
    schema = next(((n, rows) for n, (other, rows) in enumerate(errors, 1)
                   if other == "addon.schema"), None)
    lines = {r["line"] for r in dict(errors)[rule]}
    if schema and lines <= {r["line"] for r in schema[1]}:
        return f"Writing `en_GB` in step {schema[0]} fixes this too."
    return ""


def steps(errors, page):
    """Format the errors as numbered steps, a single one without its number."""
    done = []
    for n, kind in enumerate(errors, 1):
        mark = f"{n}. " if len(errors) > 1 else ""
        done.append(squash_step(mark, kind, page, errors) if kind[0] == SQUASH
                    else entry(mark, kind, page, "error", extra_line(kind[0], errors)))
    return "\n".join(done).rstrip("\n")


def first_box(errors):
    """Format the red box that points at what to fix before the rest, empty without any."""
    first = [rule for rule, _ in errors if rule in FIX_FIRST]
    if not first:
        return ""
    which = {1: "step 1", 2: "steps 1 and 2"}.get(len(first), f"steps 1 to {len(first)}")
    if len(errors) == 1:
        text = "**Kodi users can't get this version until this is done.**"
    else:
        text = (f"**Start with {which}.** Kodi users can't get this version until "
                f"{'it is' if len(first) == 1 else 'they are'} done.")
        if first[0] in CHANGES_THE_REST:
            text += " Step 1 can also change the rest of this list."
    return f"> [!CAUTION]\n> {text}"


def next_line(errors, warnings, facts):
    """Format what the author does next, empty without errors."""
    if not errors:
        return ""
    squash = errors[-1][0] == SQUASH
    look = f"look through the {'warnings' if len(warnings) > 1 else 'warning'}" if warnings else ""
    if len(errors) > 1:
        do = "Do the steps in order"
        if squash:
            do += ", squash the commits last" if look else " and squash the commits last"
    elif squash:
        commits = facts["commits"]
        do = (f"Squash the {commits} commits into one" if commits > 1
              else "Replace the merge commit")
    else:
        do = "Fix the error below"
    return f"**Next:** {do}{f', then {look}' if look else ''}."


def heading(facts, errors):
    """Format the title with what the check comes to, then the add-on or pull request checked."""
    new = "new " if is_update(facts) else ""
    if not facts.get("addons"):
        into = RELEASES.get(facts["branch"], code(facts["branch"]))
        found = f": {plural(len(errors), 'error')} to fix" if errors else ": no add-on checked"
        return f"### Add-on check{found}\n\nThe pull request into {into}"
    title = f": {plural(len(errors), f'{new}error')} to fix" if errors else " passed"
    addon = facts["addons"][0]
    release = RELEASES.get(addon["release"], plain(addon["release"]))
    held = plain((addon.get("base_facts") or {}).get("version") or "")
    if older := addon.get("from_branch"):
        about = (f"updates {held or 'the copy'} from {RELEASES.get(older, plain(older))}, new to "
                 f"{release}")
    elif addon["new"]:
        about = f"a new add-on · {release}"
    else:
        about = f"an update{f' from {held}' if held else ''} · {release}"
    return (f"### Add-on check{title}\n\n{code(addon['id'])} {plain(addon['version'])}, {about}")


def merge_box(facts):
    """Format the notes only whoever merges can act on as one box, empty without any."""
    rows = [r for r in facts.get("pull", []) + facts["addons"][0]["rows"]
            if r["rule"] in MERGE_NOTES] if facts.get("addons") else []
    lines = []
    for row in rows:
        label, ask = MERGE_NOTES[row["rule"]]
        lines.append(f"> - **{label}:** {nice(row['message'])}.{ask}")
    return "\n".join(["> [!NOTE]", "> **Before merging**", *lines]) if lines else ""


def library_link(name):
    """Link a library's import name to its known security problems, plain when it can't be one."""
    if not LIBRARY_NAME.fullmatch(name):
        return code(name)
    return f"[{name}](https://osv.dev/list?q={PYPI_NAMES.get(name, name)}&ecosystem=PyPI)"


def library_box(result):
    """Format the box that names bundled third-party code nobody reviewed, empty without any."""
    found = result.get("libraries") or []
    if not found:
        return ""
    names = sorted({name for entry in found for name in entry["names"]}, key=str.lower)
    folders = [f"{code(entry['folder'])} ({plural(entry['files'], 'file')})"
               for entry in found[:LIBRARIES_SHOWN]]
    folders += [f"{len(found) - LIBRARIES_SHOWN} more"] * (len(found) > LIBRARIES_SHOWN)
    where = " and ".join([", ".join(folders[:-1]), folders[-1]] if folders[1:] else folders)
    look, them = ("looks", "it") if len(found) == 1 else ("look", "them")
    one = len(names) == 1
    lines = ["> [!WARNING]", f"> **Bundled {'library' if one else 'libraries'}, not reviewed**",
             ">", f"> {where} {look} like third-party code, so I didn't review {them}. Libraries "
             "are usually submitted as their own `script.module` add-ons, which this one then "
             f"imports. A maintainer decides whether {'it' if one else 'these'} can stay."]
    if names:
        links = [library_link(name) for name in names[:LIBRARIES_SHOWN]]
        links += [f"{len(names) - LIBRARIES_SHOWN} more"] * (len(names) > LIBRARIES_SHOWN)
        lines += [">", f"> Look up known security problems: {' · '.join(links)}"]
    return "\n".join(lines)


def severity_fold(severity, kinds, page, opened):
    """Format a severity's new kinds as one fold, a list item each."""
    if not kinds:
        return ""
    new = "new " if is_update(page.facts) else ""
    items = "\n".join(entry("- ", kind, page, severity) for kind in kinds)
    return fold(f"<b>{plural(len(kinds), new + severity)}</b> · {FOLD_NOTES[severity]}", items,
                opened)


def brief_fold(title, rows, page):
    """List the kinds in some rows by description, rule id and any mute reason as a closed fold."""
    counts = Counter()
    for row in rows:
        counts[row["rule"], row["reason"]] += row["count"]
    lines = []
    for (rule, reason), n in counts.items():
        named = plain((page.rules.get(rule) or {}).get("description") or rule)
        lines.append(dotted(f"- {named}", f"{n} places" if n > 1 else "",
                            f"muted as {code(reason)}" if reason else "", code(rule)))
    return fold(f"<b>{len({rule for rule, _ in counts})} {title}</b>", "\n".join(lines))


def older_fold(result, page):
    """Format what the copy users get now had too as one closed fold, by severity."""
    found = {severity: kinds for severity in SEVERITY_WORDS
             if (kinds := kinds_of(result.get("there") or [], severity))}
    groups = [f"**{SEVERITY_WORDS[severity]}s**\n\n"
              + "\n".join(entry("- ", kind, page, "there") for kind in kinds)
              for severity, kinds in found.items()]
    total = plural(sum(map(len, found.values())), "older problem")
    return fold(f"<b>{total}</b> · there before {plain(result['version'] or 'this version')}",
                "\n\n".join(groups)) if found else ""


def later_folds(result, page):
    """Format what was fixed, what the add-on muted and what was there before as closed folds."""
    fixed = [r for r in result["rows"] if r["status"] == "fixed" and not r["muted"]]
    muted = [r for r in result["rows"] if r["status"] == "muted"]
    return [brief_fold("fixed", fixed, page) if fixed else "",
            brief_fold("muted by the add-on", muted, page) if muted else "",
            older_fold(result, page)]


def footer(facts):
    """Name the kdk version that checked and the commit checked; ask for feedback on findings."""
    addons = facts.get("addons", [])
    names = ", ".join(kdk_link(kdk) for kdk in sorted({a["kdk"] for a in addons if a["kdk"]}))
    rows = facts.get("pull", []) + [r for a in addons for r in a["rows"] + a.get("there", [])]
    return small_footer(f"{names or 'no add-on checked'} · checked {facts.get('checked', '')}."
                        f"{feedback_line(rows)}")


def composed(page):
    """Format the whole comment, without the long lists cut so far."""
    facts, rows = page.facts, new_rows(page.facts)
    errors, warnings, hints = (kinds_of(rows, severity) for severity in SEVERITY_WORDS)
    result = next(iter(facts.get("addons", [])), {"rows": [], "notices": [], "version": ""})
    parts = [heading(facts, errors), first_box(errors), next_line(errors, warnings, facts),
             library_box(result),
             *(f"> {nice(notice)}" for notice in result["notices"]), merge_box(facts),
             steps(errors, page), severity_fold("warning", warnings, page, not errors),
             severity_fold("hint", hints, page, False), *later_folds(result, page), footer(facts)]
    return "\n\n".join(part for part in parts if part)


def addon_text(facts):
    """Format the add-on check comment, cutting long lists from the end until it fits."""
    if "error" in facts:
        return f"### Add-on check: not checked\n\n{facts['error'][:1].upper()}{facts['error'][1:]}."
    if not facts.get("addons") and not facts.get("pull"):
        return "### Add-on check: not checked\n\nThe pull request changes no add-on folder."
    folder = facts["addons"][0]["folder"] if facts.get("addons") else ""
    page = Page(facts, {**BOT_RULES, **facts.get("rules", {})},
                f"https://github.com/{REPO}/blob/{facts.get('head', '')}/{folder}")
    text = composed(page)
    while len(text) > COMMENT_LIMIT and (left := [k for k in page.lists if k not in page.cut]):
        page.cut.add(max(left, key=lambda k: (SECTIONS.index(k[0]), page.lists[k])))
        text = composed(page)
    return text[:COMMENT_LIMIT]
