"""Commits check: clang-format and the commit rules on an xbmc/xbmc pull request, with no model."""

import json
import os
import sys
import time
import urllib.parse
import urllib.request

from review import (CHECK_FEEDBACK_FOOTER, COMMITS_CLEAN, COMMITS_RULES, COMMITS_TITLE, CREDENTIAL,
                    FORMAT_MARKER, FORMATTING_CHECK, MARKER, REPO, WITHHELD, capped, code_unchanged,
                    comment_anchor, commits_errors, commits_findings, findings_mark,
                    finished_summary, format_comments, format_folds, format_marker, hide_summaries,
                    load_format, moved_summary, plural, push_format_due, refreshed_commits, request,
                    unlinked)

JENKINS_NOTE = ("Jenkins checks formatting with clang-format 11, which formats some lines in this "
                "pull request differently from clang-format {}.")
RELAY = "https://kodi-review.silvo.cc"
RECORD_TRIES = 3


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
        checked = f"<sub>Checked up to {head[:12]}.<br>{CHECK_FEEDBACK_FOOTER}</sub>"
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
        print("Nothing to post: no problems, or none checked, and none reported before.")
    else:
        withheld, comment = post_check(facts, head, earlier, os.environ.get("SOURCE") == "push")
    refresh_summary(dict(facts, posted=comment_anchor(comment)) if comment else facts, head)
    if withheld:
        sys.exit(1)


def actions_token():
    """Return a GitHub Actions OIDC token addressed to the relay."""
    url = (f"{os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']}"
           f"&audience={urllib.parse.quote(RELAY, safe='')}")
    ask = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"})
    with urllib.request.urlopen(ask, timeout=30) as reply:
        return json.load(reply)["value"]


def cmd_record():
    """Tell the relay the head's commits are checked, for its sweep; exit 1 if every try fails."""
    if "rows" not in load_format():
        print("Nothing to record: the commits were not checked.")
        return
    report = json.dumps({"repo": REPO, "pr": int(os.environ["FORK_PR"]),
                         "head": os.environ["HEAD_SHA"], "rules": COMMITS_RULES}).encode()
    for attempt in range(1, RECORD_TRIES + 1):
        try:
            ask = urllib.request.Request(f"{RELAY}/checked", data=report, method="POST", headers={
                "Authorization": f"Bearer {actions_token()}", "User-Agent": "kodi-review",
                "Content-Type": "application/json"})
            with urllib.request.urlopen(ask, timeout=30):
                return
        except OSError as err:
            print(f"Recording try {attempt} failed: {err}")
            if attempt < RECORD_TRIES:
                time.sleep(10 * attempt)
    sys.exit("The relay did not record the check, so its sweep checks this head again.")


COMMANDS = {"render": cmd_render, "post": cmd_post, "record": cmd_record}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]]()
