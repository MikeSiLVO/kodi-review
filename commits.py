"""Commits check: clang-format and the commit rules on an xbmc/xbmc pull request, with no model."""

import os
import sys

from review import (CHECK_FEEDBACK_FOOTER, COMMITS_CLEAN, COMMITS_TITLE, CREDENTIAL, FORMAT_MARKER,
                    FORMATTING_CHECK, MARKER, REPO, WITHHELD, capped, code_unchanged,
                    commits_findings, findings_mark, finished_summary, format_comments,
                    format_folds, format_marker, hide_summaries, load_format, moved_summary,
                    plural, push_format_due, refreshed_commits, request, unlinked)

JENKINS_NOTE = ("Jenkins checks formatting with clang-format 11, which formats some lines in this "
                "pull request differently from clang-format {}.")


def commits_text(facts, head):
    """Format the commits check: findings, formatting, any Jenkins note, a feedback ask if found."""
    checked = f"<sub>Checked up to {head[:12]}.</sub>"
    if "rows" not in facts:
        return f"**{COMMITS_TITLE}** · not checked.\n\n{checked}"
    rows = facts["rows"]
    found = commits_findings([r for r in rows if r["check"] != FORMATTING_CHECK])
    formatting = formatting_text([r for r in rows if r["check"] == FORMATTING_CHECK], facts)
    body = "\n\n---\n\n".join(part for part in (found, formatting) if part) or COMMITS_CLEAN
    if facts.get("jenkins"):
        body += "\n\n" + JENKINS_NOTE.format(facts["version"])
    if rows:
        checked = f"<sub>Checked up to {head[:12]}. {CHECK_FEEDBACK_FOOTER}</sub>"
    return f"**{COMMITS_TITLE}** · {plural(facts['checked'], 'commit')}\n\n{body}\n\n{checked}"


def formatting_text(rows, facts):
    """Format the formatting findings as the format check shows them, any patch folded below."""
    if not rows:
        return ""
    line = ("**Formatting:** " + rows[0]["message"] if len(rows) == 1
            else "**Formatting:**\n" + "\n".join(capped(rows)))
    return "\n\n".join(part for part in (line, format_folds(facts)) if part)


def refresh_summary(facts, head):
    """Refresh newest finished summary with head's code: move to head, commits line, wait, Next."""
    summary = finished_summary() if "rows" in facts else None
    if not summary or not (marker := MARKER.match(summary["body"])) or not marker[1]:
        return
    if marker[1] != head and not code_unchanged(marker[1]):
        return
    body = refreshed_commits(moved_summary(summary["body"], head), facts)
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
