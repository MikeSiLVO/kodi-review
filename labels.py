"""Labels: the type and components a Kodi pull request lacks, from past merges or a model."""

import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from review import (AREA_LABEL, HTML_COMMENT, REPO, RUN_DIR, TYPE_LABEL, UPSTREAM, changed_files,
                    find_original, finished_summary, graphql, load_picks, paged, plural, request,
                    suggested_labels)

NONE = "none"
KINDS = {"type": TYPE_LABEL, "areas": AREA_LABEL}
AREA_PATHS = 10
AREA_LEAST = 5
AREA_SHARE = 2 / 3
AREA_LIMIT = 3
AREA_SINCE = timedelta(days=3 * 365)
AREA_FIELD = ("p%d: history(path: $p%d, first: 30, since: $since) { nodes { "
              "associatedPullRequests(first: 1) { nodes { number merged labels(first: 30) { nodes "
              "{ name } } } } } }")
AREA_QUERY = ("query($owner: String!, $name: String!, $ref: String!, $since: GitTimestamp!, %s) { "
              "repository(owner: $owner, name: $name) { object(expression: $ref) { ... on Commit "
              "{ %s } } } }")
# types only the team can tell: a student's work, and polish of one version's features
TEAM_TYPE = re.compile(r"^Type: (Student submission$|.* \(v\d+ )")
BODY_LIMIT = 4_000
FILES_LIMIT = 100
PATCH_LIMIT = 4_000
DIFF_LIMIT = 40_000


def past_areas(pr, files):
    """Count component labels on the merges behind a change's top files, and the labeled merges."""
    top = sorted((f for f in files if f["status"] != "added"),
                 key=lambda f: -(f["additions"] + f["deletions"]))
    paths = [f.get("previous_filename") or f["filename"] for f in top[:AREA_PATHS]]
    if not paths:
        return Counter(), 0
    owner, name = UPSTREAM.split("/")
    query = AREA_QUERY % (", ".join(f"$p{i}: String!" for i in range(len(paths))),
                          " ".join(AREA_FIELD % (i, i) for i in range(len(paths))))
    since = (datetime.now(timezone.utc) - AREA_SINCE).strftime("%Y-%m-%dT%H:%M:%SZ")
    commit = graphql(query, owner=owner, name=name, ref=pr["base"]["ref"], since=since,
                     **{f"p{i}": path for i, path in enumerate(paths)})["repository"]["object"]
    areas = {past["number"]: {label["name"] for label in past["labels"]["nodes"]
                              if AREA_LABEL.match(label["name"])}
             for history in commit.values() for node in history["nodes"]
             for past in node["associatedPullRequests"]["nodes"] if past["merged"]}
    labeled = [names for names in areas.values() if names]
    return Counter(name for names in labeled for name in names), len(labeled)


def agreed_areas(tally, merges):
    """Return the labels two-thirds of the merges carry, none while there are too few merges."""
    if merges < AREA_LEAST:
        return []
    return [name for name, count in tally.most_common() if count >= AREA_SHARE * merges]


def lacking(pr):
    """Return which kinds of label the pull request has none of."""
    return [kind for kind, pattern in KINDS.items()
            if not any(pattern.match(label["name"]) for label in pr["labels"])]


def earlier_picks(lacks):
    """Return what the last summary suggested of each kind the pull request lacks."""
    names = suggested_labels((finished_summary() or {"body": ""})["body"])
    return {kind: list(filter(KINDS[kind].match, names)) for kind in lacks}


def original_labels(pr, lacks):
    """Return labels of the kinds a Piers backport lacks that its original has, bar team types."""
    original = find_original(pr) if pr["base"]["ref"] == "Piers" else None
    names = [label["name"] for label in (original or {"labels": []})["labels"]
             if not TEAM_TYPE.match(label["name"])]
    return {kind: found for kind in lacks if (found := list(filter(KINDS[kind].match, names)))}


def options_text(heading, options):
    """List labels to pick from under a heading, each with its description."""
    rows = [f"- `{label['name']}`" + (f": {label['description']}" if label["description"] else "")
            for label in options]
    return "\n".join([f"## {heading}", "", *rows, ""])


def change_text(files):
    """List the changed files, then their patches, long ones cut and the last ones left out."""
    rows, patches, room = [], [], DIFF_LIMIT
    for file in files:
        rows.append(f"- {file['filename']} ({file['status']}, +{file['additions']} "
                    f"-{file['deletions']})")
        patch = (file.get("patch") or "")[:min(PATCH_LIMIT, room)]
        room -= len(patch)
        if patch:
            patches.append(f"### {file['filename']}\n\n{patch}")
    if len(rows) > FILES_LIMIT:
        rows[FILES_LIMIT:] = [f"- and {plural(len(rows) - FILES_LIMIT, 'more file')}"]
    return "\n".join(["## Files", "", *rows, "", "## Diff", "", "\n\n".join(patches), ""])


def past_text(tally, merges):
    """Say how many merges that changed the same files carry each of the most common labels."""
    if not merges:
        return "## Past merges\n\nNone with a component label changed these files.\n"
    counts = ", ".join(f"`{name}` on {count}" for name, count in tally.most_common(8))
    return f"## Past merges\n\nOf {merges} merges that changed these files: {counts}.\n"


def cmd_ask():
    """Write the known picks to labels.json and what a model still has to pick to labels.md."""
    pr = request("GET", f"/repos/{REPO}/pulls/{os.environ['FORK_PR']}")
    lacks = lacking(pr)
    if not lacks:
        print("The pull request has its type and component labels.")
        return
    picks, past = earlier_picks(lacks) | original_labels(pr, lacks), (Counter(), 0)
    if all(picks.values()):
        write_picks(picks)
        return
    files, listed = list(changed_files()), list(paged(f"/repos/{UPSTREAM}/labels"))
    if picks.get("areas") == []:
        past = past_areas(pr, files)
        picks["areas"] = agreed_areas(*past)
    asks, options = {}, []
    if picks.get("type") == []:
        types = [label for label in listed if TYPE_LABEL.match(label["name"])
                 and not TEAM_TYPE.match(label["name"])]
        asks["type"] = {"type": "string", "enum": [label["name"] for label in types] + [NONE]}
        options.append(options_text("Types", types))
    if picks.get("areas") == []:
        areas = [label for label in listed if AREA_LABEL.match(label["name"])]
        asks["areas"] = {"type": "array", "maxItems": AREA_LIMIT, "items": {
            "type": "string", "enum": [label["name"] for label in areas]}}
        options += [options_text("Components and platforms", areas), past_text(*past)]
    write_picks(picks)
    if asks:
        write_question(pr, asks, options, files)


def write_picks(picks):
    """Write labels.json, the labels the summary will suggest."""
    RUN_DIR.mkdir(exist_ok=True)
    (RUN_DIR / "labels.json").write_text(json.dumps(picks))
    print("Picked:", ", ".join([*picks.get("type", []), *picks.get("areas", [])]) or "nothing yet")


def write_question(pr, asks, options, files):
    """Write labels.md, and the answer's schema as a step output."""
    body = HTML_COMMENT.sub("", pr["body"] or "").strip()[:BODY_LIMIT]
    (RUN_DIR / "labels.md").write_text("\n".join([
        f"# Pull request {pr['number']} to {pr['base']['ref']}", "", *options, "## Title", "",
        pr["title"], "", "## Description", "", body, "", change_text(files)]))
    schema = {"type": "object", "additionalProperties": False, "required": list(asks),
              "properties": asks}
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"schema={json.dumps(schema)}\n")


def cmd_settle():
    """Add the model's picks to labels.json, a declined type left out."""
    try:
        result = json.loads((RUN_DIR / "result.json").read_text())
    except (OSError, json.JSONDecodeError):
        result = None
    picked, picks = result if isinstance(result, dict) else {}, load_picks()
    if picked.get("type", NONE) != NONE:
        picks["type"] = [picked["type"]]
    if picked.get("areas"):
        picks["areas"] = list(dict.fromkeys(picked["areas"]))
    write_picks(picks)


if __name__ == "__main__":
    {"ask": cmd_ask, "settle": cmd_settle}[sys.argv[1]]()
