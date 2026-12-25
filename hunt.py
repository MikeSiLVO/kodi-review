"""Steps of one bug hunt run: prepare the search or the check, and seal what the model returns."""

import json
import os
import shutil
import sys
from fnmatch import fnmatch
from pathlib import Path

import review

BOT = Path(__file__).parent
TEMP = Path(os.environ.get("RUNNER_TEMP", "/tmp"))
TEXT = {"type": "string"}
TEXTS = {"type": "array", "items": TEXT}
SEVERITY = {"type": "string", "enum": ["Serious", "Moderate", "Minor", ""]}
KINDS = ["crash", "hang", "memory", "race", "data loss", "wrong result", "leak", "security"]
WORTH_CHECKING = ("Serious", "Moderate")
SHOWN = ("title", "places", "trigger", "effect", "platforms", "needs")


def record(fields):
    """Describe an object that holds all the given fields and no others."""
    return {"type": "object", "additionalProperties": False, "required": list(fields),
            "properties": fields}


BUG = {"title": TEXT, "severity": SEVERITY, "places": TEXTS, "trigger": TEXT, "path": TEXTS,
       "effect": TEXT, "fix": TEXT, "security": {"type": "boolean"}}
HUNT = record({"bugs": {"type": "array", "items": record({
    **BUG, "kind": {"type": "string", "enum": KINDS}, "guards": TEXT, "needs": TEXT,
    "platforms": TEXT})}, "read": TEXTS, "unread": TEXTS})
CHECKED = {**BUG, "reproduce": TEXT, "why": TEXT}
VERIFY = record({
    "claims": {"type": "array", "items": record({
        "id": {"type": "integer"},
        "verdict": {"type": "string", "enum": ["confirmed", "wrong", "unproven", "duplicate"]},
        **CHECKED})},
    "found": {"type": "array", "items": record(CHECKED)}})


def facts(paths):
    """Return the knowledge files that cover the paths, up to the review's size limit."""
    text, used = [], 0
    for file in review.knowledge_files(BOT / "knowledge"):
        body = review.for_version(file["body"], 23)
        if any(fnmatch(path, glob) for path in paths for glob in file["paths"]) \
                and used + len(body) < review.KNOWLEDGE_LIMIT:
            text.append(f"## {file['name']}\n{file['summary']}\n\n{body}")
            used += len(body)
    return "\n\n".join(text)


def output(name, value):
    """Set a step output."""
    with open(os.environ["GITHUB_OUTPUT"], "a") as file:
        file.write(f"{name}={value}\n")


def prepare(mode, area):
    """Write the instructions, schema and private input files of a search or a check."""
    files = json.loads((BOT / "areas.json").read_text())[area]
    review.RUN_DIR.mkdir(exist_ok=True)
    (review.RUN_DIR / "files.txt").write_text("\n".join(files) + "\n")
    (review.RUN_DIR / "candidates.tsv").write_text("LIST-END\n")
    if mode == "verify":
        found = review.unseal((TEMP / "hunt" / "hunt.enc").read_bytes())
        bugs = found[0]["result"]["bugs"] if found and found[0].get("result") else []
        # an id is the bug's place in the search's own list, Minor ones counted
        worth = [(n, bug) for n, bug in enumerate(bugs, 1) if bug["severity"] in WORTH_CHECKING]
        output("empty", "" if worth else "true")
        (review.RUN_DIR / "claims.json").write_text(json.dumps(
            [{"id": n, **{key: bug[key] for key in SHOWN}} for n, bug in worth],
            indent=1, ensure_ascii=False))
    rules = (BOT / f"{mode.upper()}.md").read_text()
    known = facts([line.split(" ")[0] for line in files])
    (TEMP / "instructions.md").write_text(f"{rules}\n# knowledge.md\n\n{known}\n")
    output("schema", json.dumps(HUNT if mode == "hunt" else VERIFY))


def keep(mode, transcript):
    """Seal the result, running list and token use; exit 1 when the model returned nothing."""
    try:
        messages = json.loads(Path(transcript).read_text())
    except (OSError, json.JSONDecodeError):
        messages = []
    ends = [m for m in messages if isinstance(m, dict) and m.get("type") == "result"]
    result = ends[-1].get("structured_output") if ends else None
    listed = review.RUN_DIR / "candidates.tsv"
    limits = [seen for m in messages if isinstance(m, dict) and (seen := review.limit_windows(m))]
    review.seal([{"mode": mode, "result": result, "list": listed.read_text(),
                  "usage": ends[-1].get("usage") if ends else None,
                  "models": ends[-1].get("modelUsage") if ends else None,
                  "turns": ends[-1].get("num_turns") if ends else None,
                  "limits": [*limits[:1], *limits[-1:]], "spent": review.out_of_usage(messages),
                  "error": str(ends[-1].get("result"))[:500] if ends and not result else ""}],
                f"{mode}.enc")
    shutil.copy(review.RUN_DIR / f"{mode}.enc", TEMP / f"{mode}.enc")
    if not result:
        sys.exit("The model returned no result.")


if __name__ == "__main__":
    {"prepare": prepare, "keep": keep}[sys.argv[1]](*sys.argv[2:])
