"""Commits check: clang-format and the commit rules on an xbmc/xbmc pull request, with no model."""

import os
import sys

from review import (AFTER_COMMITS, CHECK_FEEDBACK_FOOTER, COMMITS_CLEAN, COMMITS_LINE,
                    COMMITS_RULES, COMMITS_TITLE, CREDENTIAL, FORMAT_MARKER, FORMATTING_CHECK,
                    MARKER, REPO, WAITING_BOX, WITHHELD, code_unchanged, comment_anchor,
                    commits_errors, commits_findings, commits_line, edit_summary, findings_mark,
                    finished_summary, format_comments, format_folds, format_marker, hide_summaries,
                    led, left_unread, load_format, messages_due, moved_summary, plural,
                    push_format_due, refreshed_commits, request, rule_blocks, tell_relay, unlinked,
                    with_status_line)


def commits_text(facts, head):
    """Format the commits check: findings, then formatting, a feedback ask if anything is found."""
    checked = f"<sub>Checked up to {head[:12]}.</sub>"
    if "rows" not in facts:
        return f"**{COMMITS_TITLE}** · not checked.\n\n{checked}"
    rows = facts["rows"]
    found = commits_findings([r for r in rows if r["check"] != FORMATTING_CHECK])
    formatting = formatting_text([r for r in rows if r["check"] == FORMATTING_CHECK], facts)
    body = "\n\n---\n\n".join(part for part in (found, formatting) if part) or COMMITS_CLEAN
    if rows:
        checked = f"<sub>Checked up to {head[:12]}.<br>{CHECK_FEEDBACK_FOOTER}</sub>"
    return f"**{COMMITS_TITLE}** · {plural(facts['checked'], 'commit')}\n\n{body}\n\n{checked}"


def formatting_text(rows, facts):
    """Format the formatting findings under their own lead, any patch folded below."""
    if not rows:
        return ""
    line = ("**Formatting:** " + rows[0]["message"] if len(rows) == 1
            else led("**Formatting:**", rule_blocks(rows)))
    return "\n\n".join(part for part in (line, format_folds(facts)) if part)


def refresh_summary(facts, head):
    """Refresh summary if code is kept and no review is due, else commits line under a wait box."""
    summary = finished_summary() if "rows" in facts else None
    if not summary or not (marker := MARKER.match(summary["body"])) or not marker[1]:
        return
    body = summary["body"]
    if marker[1] == head or (code_unchanged(marker[1]) and not left_unread([summary])
                             and not messages_due(marker[1])):
        body = refreshed_commits(moved_summary(body, head), facts)
    elif WAITING_BOX.search(body):
        body = with_status_line(body, COMMITS_LINE, AFTER_COMMITS, commits_line(facts))
    edit_summary(summary, body)


def post_check(facts, head, earlier, push):
    """Post the check, hiding earlier ones; a push edits the last for the same problems or none."""
    text = unlinked(commits_text(facts, head))
    withheld = bool(CREDENTIAL.search(text))
    body = f"{format_marker(head, facts)}\n{WITHHELD if withheld else text}"
    last = FORMAT_MARKER.match(earlier[-1]["body"]) if earlier else None
    if push and earlier and (not facts["rows"] or last and last[2] == findings_mark(facts)):
        comment = earlier[-1]
        if body != comment["body"]:
            request("PATCH", f"/repos/{REPO}/issues/comments/{comment['id']}", {"body": body})
    else:
        comment = request("POST", f"/repos/{REPO}/issues/{os.environ['FORK_PR']}/comments",
                          {"body": body})
        if earlier:
            hide_summaries(earlier)
    return withheld, comment


def cmd_render():
    """Render the commits check comment without posting it."""
    print(unlinked(commits_text(load_format(), os.environ["HEAD_SHA"])))


def sweep_quiet(facts, earlier):
    """Whether a sweep's recheck stays silent: it found no error and has no comment to update."""
    return (os.environ.get("SOURCE") == "push" and os.environ.get("FORCE") == "1"
            and not earlier and not commits_errors(facts))


def cmd_post():
    """Post check, refresh summary, fail on credential; quiet push skips post, quiet sweep both."""
    head = os.environ["HEAD_SHA"]
    earlier = format_comments()
    facts = load_format()
    if sweep_quiet(facts, earlier):
        print("Nothing to post: a sweep posts a first check only for an error.")
        return
    withheld, comment = False, None
    if os.environ.get("SOURCE") == "push" and not push_format_due(facts, earlier):
        print("Nothing to post: none checked, or no problems and no earlier check comment.")
    else:
        withheld, comment = post_check(facts, head, earlier, os.environ.get("SOURCE") == "push")
    refresh_summary(dict(facts, posted=comment_anchor(comment)) if comment else facts, head)
    if withheld:
        sys.exit(1)


def cmd_record():
    """Tell the relay the head's commits are checked, for its sweep; exit 1 if every try fails."""
    if "rows" not in load_format():
        print("Nothing to record: the commits were not checked.")
        return
    if not tell_relay("checked", {"repo": REPO, "pr": int(os.environ["FORK_PR"]),
                                  "head": os.environ["HEAD_SHA"], "rules": COMMITS_RULES}):
        sys.exit("The relay did not record the check, so its sweep checks this head again.")


COMMANDS = {"render": cmd_render, "post": cmd_post, "record": cmd_record}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]]()
