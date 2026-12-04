"""Commits check: clang-format and the commit rules on an xbmc/xbmc pull request, with no model."""

import os
import sys

from review import (COMMIT_RULES, COMMITS_CLEAN, COMMITS_TITLE, CREDENTIAL, FORMAT_MARKER, MARKER,
                    REPO, WITHHELD, findings_mark, finished_summary, format_comments,
                    format_folds, format_marker, hide_summaries, joined, load_format, plural,
                    push_format_due, refreshed_commits, request, severity_counts, unlinked)
from skin import SEVERITY_WORDS, problems, severity_section


def commits_text(facts, head):
    """Format the commits check comment: counts, findings by severity, any patch, the commit."""
    checked = f"<sub>Checked up to {head[:12]}.</sub>"
    if "rows" not in facts:
        return f"**{COMMITS_TITLE}** · not checked.\n\n{checked}"
    rows = facts["rows"]
    found = joined(severity_counts(rows))
    parts = [f"**{COMMITS_TITLE}** · {plural(facts['checked'], 'commit')}, "
             f"clang-format {facts['version']}",
             f"{found[0].upper()}{found[1:]}." if found else COMMITS_CLEAN]
    kinds = problems(rows)
    parts += [part for severity in SEVERITY_WORDS
              if (part := severity_section(kinds, severity, COMMIT_RULES, None, set()))]
    if folds := format_folds(facts):
        parts.append(folds)
    parts.append(checked)
    return "\n\n".join(parts)


def refresh_summary(facts, head):
    """Refresh newest finished summary's commits check line, wait, Next if its commit is head."""
    summary = finished_summary() if "rows" in facts else None
    if not summary or not (marker := MARKER.match(summary["body"])) or marker[1] != head:
        return
    body = refreshed_commits(summary["body"], facts)
    if body != summary["body"]:
        request("PATCH", f"/repos/{REPO}/issues/comments/{summary['id']}", {"body": body})


def post_check(facts, head, earlier, push):
    """Post the check, hiding earlier ones; a push edits the last for same problems or a fix."""
    text = unlinked(commits_text(facts, head))
    withheld = bool(CREDENTIAL.search(text))
    body = f"{format_marker(head, facts)}\n{WITHHELD if withheld else text}"
    last = FORMAT_MARKER.match(earlier[-1]["body"]) if earlier else None
    if push and earlier and (not facts["rows"] or last and last[2] == findings_mark(facts)):
        request("PATCH", f"/repos/{REPO}/issues/comments/{earlier[-1]['id']}", {"body": body})
    else:
        request("POST", f"/repos/{REPO}/issues/{os.environ['FORK_PR']}/comments", {"body": body})
        if earlier:
            hide_summaries(earlier)
    return withheld


def cmd_render():
    """Render the commits check comment without posting it."""
    print(unlinked(commits_text(load_format(), os.environ["HEAD_SHA"])))


def cmd_post():
    """Post the check, a push quiet with nothing new; refresh summary; exit 1 on a credential."""
    head = os.environ["HEAD_SHA"]
    earlier = format_comments()
    facts = load_format()
    withheld = False
    if os.environ.get("SOURCE") == "push" and not push_format_due(facts, earlier):
        print("Nothing to post: no problems, or none checked, and none reported before.")
    else:
        withheld = post_check(facts, head, earlier, os.environ.get("SOURCE") == "push")
    refresh_summary(facts, head)
    if withheld:
        sys.exit(1)


COMMANDS = {"render": cmd_render, "post": cmd_post}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]]()
