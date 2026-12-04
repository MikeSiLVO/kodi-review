"""Commits check: clang-format and the commit rules on an xbmc/xbmc pull request, with no model."""

import os
import sys

from review import (COMMITS_CLEAN, COMMITS_TITLE, CREDENTIAL, FORMAT_MARKER, MARKER, REPO,
                    WITHHELD, commits_findings, findings_mark, finished_summary, format_comments,
                    format_folds, format_marker, hide_summaries, load_format, plural,
                    push_format_due, refreshed_commits, request, unlinked)


def commits_text(facts, head):
    """Format the commits check comment: findings, errors first, then any patch and the commit."""
    checked = f"<sub>Checked up to {head[:12]}.</sub>"
    if "rows" not in facts:
        return f"**{COMMITS_TITLE}** · not checked.\n\n{checked}"
    parts = [f"**{COMMITS_TITLE}** · {plural(facts['checked'], 'commit')}",
             commits_findings(facts["rows"]) or COMMITS_CLEAN, format_folds(facts), checked]
    return "\n\n".join(part for part in parts if part)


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
