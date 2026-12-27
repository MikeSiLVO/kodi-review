"""Fixes: a second look at the fixes a review suggests, before the review is posted."""

import json
import os
import re
import sys
from pathlib import Path

from review import RUN_DIR, load_prior

TEXT_FILE = re.compile(r"\.(?:md|po)$")
TEXT_TITLE = re.compile(r"\b(?:comments?|commit message|description|docs?|documentation|help text"
                        r"|spelling|typos?)\b", re.I)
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


def still_open(result):
    """Return the earlier findings a review leaves open, each with the fix it suggested."""
    settled = {*(result.get("fixed") or []),
               *(entry.get("id") for entry in result.get("withdrawn") or [])}
    stands = {entry.get("id") for entry in result.get("stands") or []}
    return [{"finding": earlier["finding"], "fix": earlier["fix"]} for earlier in load_prior()
            if earlier["id"] in stands
            or earlier["status"] == "open" and earlier["id"] not in settled]


def answer_schema(ids):
    """Return the schema of the check's answer, one entry for each fix to check."""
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
    """Write fixes.json and the answer's schema as a step output, if a fix is to be checked."""
    result = load(RUN_DIR / "result.json")
    findings = numbered(result)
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
    """Put the changed fixes, and the next step that goes with them, into the review's result."""
    path, change = RUN_DIR / "result.json", load(RUN_DIR / CHANGED)
    result, fixes = load(path), change.get("fixes") or {}
    findings = {str(finding["id"]) for finding in numbered(result) if finding["check"]}
    if not fixes or not findings.issuperset(fixes):
        return
    for number, fix in fixes.items():
        result["findings"][int(number) - 1]["fix"] = fix
    result["next_step"] = change.get("next_step") or result.get("next_step")
    path.write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    {"ask": cmd_ask, "settle": cmd_settle, "apply": cmd_apply}[sys.argv[1]]()
