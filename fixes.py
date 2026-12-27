"""Fixes: a second look at the fixes a review or an answer suggests, before it is posted."""

import json
import os
import re
import sys
from pathlib import Path

from review import RUN_DIR, load_prior

TEXT_FILE = re.compile(r"\.(?:md|po)$")
TEXT_TITLE = re.compile(r"\b(?:comments?|commit message|description|docs?|documentation|help text"
                        r"|spelling|typos?)\b", re.I)
FINDING_TEXT = re.compile(r"\*\*(\w+): (.*?)\*\*\s*(.*)", re.S)
ASKED, CHANGED = "fixes.json", "changed-fixes.json"


def load(path):
    """Load a JSON object from a file, {} when it is missing or holds something else."""
    try:
        found = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return found if isinstance(found, dict) else {}


def needs_check(finding):
    """Whether a finding's fix gets checked: not on a message, nor a Minor one on a text."""
    return not finding.get("message") and not (finding.get("severity") == "Minor" and (
        TEXT_FILE.search(finding.get("path") or "")
        or TEXT_TITLE.search(finding.get("title") or "")))


def numbered(result):
    """Return a review's findings with an id by place and whether their fix gets checked."""
    return [{"id": number, **finding, "check": needs_check(finding)}
            for number, finding in enumerate(result.get("findings") or [], 1)]


def asked_about():
    """Return the earlier finding the answered comment is about, or {}."""
    comment = load(RUN_DIR / "question.json").get("finding")
    return next((earlier for earlier in load_prior()
                 if comment and earlier.get("comment") == comment), {})


def replied(result):
    """Return an answer's fix as one finding with the text it goes under, or none without a fix."""
    fix, about = (result.get("fix") or "").strip(), asked_about()
    if not fix:
        return []
    text = FINDING_TEXT.match(about.get("finding") or "")
    severity, title, problem = text.groups() if text else ("", "", "")
    finding = {"id": 1, "path": about.get("path") or "conversation", "line": about.get("line"),
               "severity": severity, "title": title, "problem": problem,
               "message": about.get("message", False), "reply": result["reply"], "fix": fix}
    return [{**finding, "check": needs_check(finding)}]


def suggested(result):
    """Return the findings whose fixes a review or an answer suggests, numbered from 1."""
    return replied(result) if "reply" in result else numbered(result)


def still_open(result):
    """Return the earlier findings left open, the one answered aside, each with its fix."""
    if "reply" in result:
        settled, stands = {asked_about().get("id")}, set()
    else:
        settled = {*(result.get("fixed") or []),
                   *(entry.get("id") for entry in result.get("withdrawn") or [])}
        stands = {entry.get("id") for entry in result.get("stands") or []}
    return [{"finding": earlier["finding"], "fix": earlier["fix"]} for earlier in load_prior()
            if earlier["id"] in stands
            or earlier["status"] == "open" and earlier["id"] not in settled]


def answer_schema(ids):
    """Return the schema of the check's result, one entry for each fix to check."""
    entry = {"type": "object", "additionalProperties": False,
             "required": ["finding", "checked", "works"],
             "properties": {"finding": {"type": "integer", "enum": ids},
                            "checked": {"type": "string"}, "works": {"type": "boolean"},
                            "fix": {"type": "string"}}}
    return {"type": "object", "additionalProperties": False, "required": ["fixes"],
            "properties": {"fixes": {"type": "array", "minItems": len(ids), "maxItems": len(ids),
                                     "items": entry},
                           "next_step": {"type": "string"}}}


def cmd_ask():
    """Write fixes.json and the check's schema as a step output, if a fix is to be checked."""
    result = load(RUN_DIR / "result.json")
    findings = suggested(result)
    ids = [finding["id"] for finding in findings if finding["check"]]
    if not ids:
        return
    (RUN_DIR / ASKED).write_text(json.dumps(
        {"findings": findings, "earlier": still_open(result),
         "set_aside": result.get("set_aside") or [], "next_step": result.get("next_step") or ""},
        ensure_ascii=False, indent=1))
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"fixes={json.dumps(answer_schema(ids))}\n")


def cmd_settle():
    """Write any changed fixes and the next step, with a step output, and print the counts."""
    asked = {finding["id"]: finding for finding in load(RUN_DIR / ASKED).get("findings") or []
             if finding["check"]}
    answer = load(RUN_DIR / "result.json")
    checked = {entry["finding"]: entry for entry in answer.get("fixes") or []
               if entry["finding"] in asked}
    changed = {number: entry["fix"].strip() for number, entry in checked.items()
               if not entry["works"] and (entry.get("fix") or "").strip()}
    places = ", ".join(f"{asked[number]['path']}:{asked[number]['line']}" for number in changed)
    print(f"Fixes to check: {len(asked)}, checked: {len(checked)}, changed: {places or 'none'}")
    if not changed:
        return
    (RUN_DIR / CHANGED).write_text(json.dumps(
        {"fixes": changed, "next_step": (answer.get("next_step") or "").strip()},
        ensure_ascii=False))
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write("changed=true\n")


def cmd_apply():
    """Put the changed fixes, and the next step that goes with them, into the run's result."""
    path, change = RUN_DIR / "result.json", load(RUN_DIR / CHANGED)
    result, fixes = load(path), change.get("fixes") or {}
    findings = {str(finding["id"]) for finding in suggested(result) if finding["check"]}
    if not fixes or not findings.issuperset(fixes):
        return
    for number, fix in fixes.items():
        part = result if "reply" in result else result["findings"][int(number) - 1]
        part["fix"] = fix
    if change.get("next_step"):
        result["next_step"] = change["next_step"]
    path.write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    {"ask": cmd_ask, "settle": cmd_settle, "apply": cmd_apply}[sys.argv[1]]()
