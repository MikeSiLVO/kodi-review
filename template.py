"""What a pull request's description leaves out of Kodi's pull request template."""

import re

PATH = "docs/PULL_REQUEST_TEMPLATE.md"
LINK = f"https://github.com/xbmc/xbmc/blob/master/{PATH}?plain=1"
LINE = re.compile(r"^- \*\*Template:\*\* (.*)\n", re.M)
NOTICE_LEAD = "\n\n> [!IMPORTANT]\n> **Description incomplete.** "
NOTICE = re.compile(re.escape(NOTICE_LEAD) + r"(.+)\n(?=\n)")
HIDDEN = re.compile(r"<!--.*?-->", re.S)
FENCE = re.compile(r"^(`{3,}|~{3,}).*?^\1", re.S | re.M)
HEADING = re.compile(r"^(#{1,6}) +(.+)$|^\*\*([^*\n]+)\*\*:?[ \t]*$", re.M)
BOX = re.compile(r"^[ \t]*[-*] *\[[ \t]{0,3}([xX]?)[ \t]{0,3}\] *(.+)$", re.M)
LINK_TARGET = re.compile(r"\]\([^)\n]*\)")
FILLER = {"this", "been", "what", "have"}
SAME = {"summ": "desc", "over": "desc"}
TYPES = "Types of change"
OPTIONAL = re.compile(r"\(if |^proposed tier", re.I)
MAY_BE_EMPTY = re.compile(r"\bleave (?:it|this) empty\b", re.I)
CONFIRMED = ("Code Guidelines", "Contributing")


def key_words(text):
    """Return stems of the words that tell a heading or checkbox line apart."""
    stems = {word[:4] for word in re.findall(r"[a-z]{4,}", LINK_TARGET.sub("]", text).lower())
             if word not in FILLER}
    return {SAME.get(stem, stem) for stem in stems}


def alike(asked, given):
    """Whether a line has at least half the key words of the one asked for."""
    wanted = key_words(asked)
    return 2 * len(wanted & key_words(given)) >= len(wanted)


def sections(text):
    """Return each heading with the text under it, subheadings included."""
    heads = [(len(m[1] or "") or 7, (m[2] or m[3]).strip(" #:\t"), m.start(), m.end())
             for m in HEADING.finditer(text)]
    ends = [next((start for level, _, start, _ in heads[i + 1:] if level <= head[0]), len(text))
            for i, head in enumerate(heads)]
    return [(head[1], text[head[3]:end].strip()) for head, end in zip(heads, ends, strict=True)]


def checklist_gaps(asked, boxes):
    """Say how many checklist lines are gone, and which of the two to confirm have no tick."""
    ticks = {line: [tick for tick, text in boxes if alike(line, text)] for line in asked}
    gone = [line for line, found in ticks.items() if not found]
    if len(gone) == len(asked):
        return ["the checklist"], []
    bare = [name for line, found in ticks.items() for name in CONFIRMED
            if name in line and found and not any(found)]
    lines = [f"{len(gone)} checklist line{'s' * (len(gone) > 1)}"] if gone else []
    boxed = "boxes have" if len(bare) > 1 else "box has"
    return lines, [f"The {' and '.join(bare)} {boxed} no tick."] if bare else []


def section_gaps(name, text, own):
    """Say what a description lacks of a template section: what is gone, then what is not filled."""
    asked = [line for _, line in BOX.findall(HIDDEN.sub("", text))]
    boxes = [box for content in own for box in BOX.findall(content)]
    if alike(TYPES, name):
        return [], [] if any(tick for tick, _ in boxes) else ["No type of change is ticked."]
    if asked:
        return checklist_gaps(asked, boxes)
    if OPTIONAL.search(name) or any(own) or own and MAY_BE_EMPTY.search(text):
        return [], []
    return ([], [f'"{name}" is empty.']) if own else ([f'"{name}"'], [])


def gaps(body, template):
    """Say what a description lacks of the template and what to add; empty when it is filled in."""
    given = sections(FENCE.sub("code", HIDDEN.sub("", (body or "").replace("\r", ""))))
    found = [section_gaps(name, text, [own for head, own in given if alike(name, head)])
             for name, text in sections(template.replace("\r", ""))]
    gone = [part for lost, _ in found for part in lost]
    said = [part for _, bare in found for part in bare]
    if gone:
        listed = " and ".join(filter(None, (", ".join(gone[:-1]), gone[-1])))
        them = "them" if len(gone) > 1 or listed.endswith("lines") else "it"
        cut = "; a box that doesn't apply can stay unticked" if "checklist" in listed else ""
        said = [f"Missing from Kodi's template: {listed}.", *said,
                f"Please add {them} from the [template]({LINK}){cut}."]
    return " ".join(said)


def template_line(text):
    """Format the Template line, or nothing when the description is filled in."""
    return f"**Template:** {text}" if text else ""
