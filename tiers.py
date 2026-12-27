"""Review tiers of Kodi's merge policy: the tier a pull request is in and what it still needs."""

import re
from datetime import datetime, timedelta

NO_TIER = "none"
LABEL = re.compile(r"Tier: ([A-D])")
# the answer is on the same line or below the template's heading; "A" there may open a sentence
PROPOSED = re.compile(r"^[^\w\n]*(?i:proposed tier)\W*(?:(?i:tier) )?(A(?! [a-z])|[B-D])\b(?! */)",
                      re.M)
HIDDEN = re.compile(r"<!--.*?-->", re.S)
LINE = re.compile(r"^- \*\*Tier:\*\* (.*)\n(?:  - .*\n)*", re.M)
SAID = re.compile(r"(?:[A-D] (?:set|proposed), |[A-D], set by a team member\. I recommend )?"
                  r"([A-D])(?: recommended)?\. (.+)")
DESIGNS = "docs/design/"
KIT = "xbmc/addons/kodi-dev-kit/include/kodi/"
# a word for each area a change can break, and a file its code owners have
AREA_FILES = {"skin": "addons/skin.estuary/addon.xml", "python": "xbmc/interfaces/legacy/Addon.cpp",
              "json-rpc": "xbmc/interfaces/json-rpc/JSONRPC.cpp",
              "pvr": f"{KIT}c-api/addon-instance/pvr.h", "binary": f"{KIT}versions.h",
              "inputstream": f"{KIT}c-api/addon-instance/inputstream.h"}
AREA = "from an area reviewer"
PROPOSE = "Add a proposed tier (A, B, C or D) to the description."
MISSING = re.compile(r"^- \*\*Tier missing:\*\* (.*)\n", re.M)
POLICY = ("https://github.com/xbmc/xbmc/blob/master/docs/design/process/merge-policy.md"
          "#merge-and-review-tiers")
WAITS = DESIGN, APPROVAL, EITHER, TIME = (
    "the design is agreed", "it's approved", "it's approved or its wait is over",
    "its wait is over")


def tiered(base, labels, paths):
    """Whether a change needs a tier: to master, beyond design documents or Design-labeled docs."""
    folder = "docs/" if "Design" in labels else DESIGNS
    return base == "master" and not all(path.startswith(folder) for path in paths)


def proposed_tier(body):
    """Return the tier the description proposes, or None."""
    found = PROPOSED.search(HIDDEN.sub("", body or ""))
    return found[1] if found else None


def label_tier(labels):
    """Return the highest tier the labels set, or None."""
    return max((found[1] for name in labels if (found := LABEL.fullmatch(name))), default=None)


def owner_rules(text):
    """Parse CODEOWNERS text into a pattern and its owners' logins per rule, in file order."""
    rules = []
    for line in text.splitlines():
        pattern, *owners = line.split("#", 1)[0].split() or [""]
        if pattern:
            glob = re.escape(pattern.lstrip("/")).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
            start = "" if "/" in pattern.rstrip("/") else "(?:.*/)?"
            end = "" if pattern.endswith("/") else "(?:/|$)"
            rules.append((re.compile(start + glob + end), {o.lstrip("@").lower() for o in owners}))
    return rules


def path_owners(path, rules):
    """Return the logins that own a path; the last matching rule wins."""
    return next((owners for pattern, owners in reversed(rules) if pattern.match(path)), set())


def area_owners(text, author):
    """Return the code owners of each area a change can break, except whoever made it."""
    rules, spelled = owner_rules(text), {n.lower(): n for n in re.findall(r"@([\w-]+)", text)}
    return {word: sorted((spelled[login] for login in path_owners(path, rules) & spelled.keys()
                          if login != author.lower()), key=str.lower)
            for word, path in AREA_FILES.items()}


def owns_change(login, paths, rules):
    """Whether a person owns a changed file, with no other changed file only others own."""
    owned = [owners for path in paths if (owners := path_owners(path, rules))]
    return bool(owned) and all(login.lower() in owners for owners in owned)


def day_after(opened, days, now):
    """Return the day a review time ends, or empty once it is over."""
    ends = opened + timedelta(days=days)
    return f"{ends:%B} {ends.day}" if ends > now else ""


def needs_small(approvals, owner, opened, now):
    """Say what tier B still needs, and what a merge waits on, if anything."""
    if approvals:
        return "Approved, needs no wait.", ""
    if until := day_after(opened, 2 if owner else 7, now):
        return f"Needs 1 approval, or no objection by {until}.", EITHER
    return "Open long enough to need no approval.", ""


def needs_usual(approvals, owner, opened, now):
    """Say what tier C still needs, and what a merge waits on, if anything."""
    until, alone = day_after(opened, 7, now), day_after(opened, 14, now)
    if approvals:
        return ((f"Approved. Stays open until {until}.", TIME) if until
                else ("Has the approval and time it needs.", ""))
    if owner and not alone:
        return "Open long enough for its code owner to merge without an approval.", ""
    needs = f"Needs 1 approval {AREA}"
    if not until:
        lone = f" Its code owner can merge without one from {alone}." if owner else ""
        return f"{needs}.{lone}", APPROVAL
    lone = f", or until {alone} without an approval" if owner else ""
    return f"{needs}, and stays open until {until}{lone}.", APPROVAL


def needs_design(approvals, opened, now):
    """Say what tier D still needs; nothing here can tell that its design is agreed."""
    asks = {0: f" and 2 approvals, one {AREA}", 1: " and 1 more approval"}.get(approvals, "")
    until = day_after(opened, 14, now)
    return f"Needs an agreed design{asks}." + (f" Stays open until {until}." if until else "")


def tier_needs(tier, facts, approvals, now):
    """Say what a tier still needs from people, and list what a merge waits on."""
    opened, owner = datetime.fromisoformat(facts["opened"]), facts["owner"]
    if tier == "D":
        return needs_design(approvals, opened, now), [DESIGN] + [APPROVAL] * (approvals < 2)
    if tier == "A":
        return "Needs no approval or wait.", []
    needs, wait = (needs_small if tier == "B" else needs_usual)(approvals, owner, opened, now)
    return needs, [wait] if wait else []


def needs_row(tier, needs):
    """Row of needs opening with their tier's letter, the sentences joined into one."""
    parts = needs.rstrip(".").split(". ")
    return f"{tier}: {', '.join(part[0].lower() + part[1:] for part in parts)}."


def tier_line(letter, reason, facts, approvals, now):
    """Format the Tier line, a differing set or proposed tier first, and say what it waits on."""
    given = facts["label"] or facts["proposed"]
    said = f"{letter} recommended" if given != letter else letter
    needs, waits = tier_needs(given or letter, facts, approvals, now)
    if given not in (None, letter):
        said = (f"{given}, set by a team member. I recommend {letter}" if facts["label"]
                else f"{given} proposed, {said}")
        needs = needs_row(given, needs)
        if not facts["label"]:
            other = needs_row(letter, tier_needs(letter, facts, approvals, now)[0])
            needs = f"{needs}\n  - {other}"
    if not given and facts.get("by_team"):
        needs = f"{needs}\n  - {PROPOSE}"
    reason = " ".join(reason.split()).rstrip(".")
    return f"**Tier:** {said}. {reason}.\n  - {needs}", waits


def given_line(facts, approvals, now):
    """Format the Tier line of a given tier no review judged, and say what it waits on."""
    tier = facts["label"] or facts["proposed"]
    needs, waits = tier_needs(tier, facts, approvals, now)
    return f"**Tier:** {tier} {'set' if facts['label'] else 'proposed'}.\n  - {needs}", waits


def missing_line(letter, proposed, by_team):
    """Format the Tier missing line: the tiers recommended and proposed, and who acts next."""
    if proposed:
        also = f" and I recommend {letter}" if letter not in (None, proposed) else ""
        ask = "A team member sets it." if by_team else "Please set it."
        return (f"**Tier missing:** The description proposes [tier]({POLICY}) {proposed}{also}, "
                f"but the label isn't set yet. {ask}")
    also = f", and I recommend {letter} here" if letter else ""
    ask = ("Add the one you propose to the description, and a team member sets the label."
           if by_team else "Please set the label.")
    return f"**Tier missing:** Every pull request to master needs a [tier]({POLICY}){also}. {ask}"


def said_tier(body):
    """Return the recommended tier and its reason from a summary's Tier line, or None."""
    line = LINE.search(body)
    said = SAID.fullmatch(line[1]) if line else None
    return (said[1], said[2]) if said else None
