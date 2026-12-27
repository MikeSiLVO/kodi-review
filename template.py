"""What a description leaves out: parts of Kodi's template, and what the change breaks."""

import re

PATH = "docs/PULL_REQUEST_TEMPLATE.md"
LINK = f"https://github.com/xbmc/xbmc/blob/master/{PATH}?plain=1"
LINE = re.compile(r"^- \*\*Template:\*\* (.*)\n", re.M)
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
BREAK_LINE = re.compile(r"^- \*\*Breaking change:\*\* (.*)\n", re.M)
BREAKING = re.compile(r"(?<!\bno )(?<!\bnot a )(?<!without )(?<!non-)"
                      r"\bbreaking(?:[- ]changes?\b|:)", re.I)
TICK_TEXT = "will cause existing functionality to change"
NOTHING = re.compile(r"\W*(?:no|none|nothing|n/?a)?\W*", re.I)
# who a break hits, in the words the Compatibility line opens an item with
AREA = re.compile(r"([A-Z][^:]{2,40}): ")
PLAIN_WORD = re.compile(r"(?:Skins|Users?|Add-ons|Binary|Scripts|Clients)\b")


def key_words(text):
    """Return stems of the words that tell a heading or checkbox line apart."""
    stems = {word[:4] for word in re.findall(r"[a-z]{4,}", LINK_TARGET.sub("]", text).lower())
             if word not in FILLER}
    return {SAME.get(stem, stem) for stem in stems}


def alike(asked, given):
    """Whether a line has at least half the key words of the one asked for."""
    wanted = key_words(asked)
    return 2 * len(wanted & key_words(given)) >= len(wanted)


def same_section(asked, given):
    """Whether two headings are alike in more than the word "change"."""
    return alike(*(re.sub(r"(?i)\bchanges?\b", "", heading) for heading in (asked, given)))


def sections(text):
    """Return each heading with the text under it, subheadings included."""
    heads = [(len(m[1] or "") or 7, (m[2] or m[3]).strip(" #:\t"), m.start(), m.end())
             for m in HEADING.finditer(text)]
    ends = [next((start for level, _, start, _ in heads[i + 1:] if level <= head[0]), len(text))
            for i, head in enumerate(heads)]
    return [(head[1], text[head[3]:end].strip()) for head, end in zip(heads, ends, strict=True)]


def joined(phrases):
    """Join text with commas and a last "and"."""
    listed = list(phrases)
    return " and ".join(filter(None, (", ".join(listed[:-1]), *listed[-1:])))


def visible(body):
    """Return a description's text as shown, code blocks cut to a word."""
    return FENCE.sub("code", HIDDEN.sub("", (body or "").replace("\r", "")))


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
    if same_section(TYPES, name):
        return [], [] if any(tick for tick, _ in boxes) else ["No type of change is ticked."]
    if asked:
        return checklist_gaps(asked, boxes)
    if OPTIONAL.search(name) or any(own) or own and MAY_BE_EMPTY.search(text):
        return [], []
    return ([], [f'"{name}" is empty.']) if own else ([f'"{name}"'], [])


def gaps(body, template):
    """Say what a description leaves out and what to add; empty when it is filled in."""
    given = sections(visible(body))
    found = [section_gaps(name, text, [own for head, own in given if same_section(name, head)])
             for name, text in sections(template.replace("\r", ""))]
    gone = [part for lost, _ in found for part in lost]
    said = [part for _, bare in found for part in bare]
    if gone:
        listed = joined(gone)
        them = "them" if len(gone) > 1 or listed.endswith("lines") else "it"
        cut = "; a box that doesn't apply can stay unticked" if "checklist" in listed else ""
        said = [f"Missing from Kodi's template: {listed}.", *said,
                f"Please add {them} from the [template]({LINK}){cut}."]
    return " ".join(said)


def template_line(text):
    """Format the Template line, or nothing when the description is filled in."""
    return f"**Template:** {text}" if text else ""


def tells_break(body):
    """Whether a description tells of a breaking change in a heading, a line or a reworded tick."""
    text = visible(body)
    if any(name.lower().startswith("breaking") and not NOTHING.fullmatch(own)
           for name, own in sections(text)):
        return True
    if any(tick and BREAKING.search(line) and TICK_TEXT not in line
           for tick, line in BOX.findall(text)):
        return True
    return any(BREAKING.search(line) for line in text.splitlines()
               if not HEADING.match(line) and not BOX.match(line))


def break_line(breaks, contacts):
    """Format the Breaking change line, with who to tell; empty where nothing is asked."""
    if not breaks or contacts is None:
        return ""
    areas = [area[1] for item in breaks if (area := AREA.match(item))]
    names = [name for item in breaks for word, owners in contacts.items()
             if word in item.partition(":")[0].lower() or f"instance.{word}" in item
             for name in owners]
    hit = [area[0].lower() + area[1:] if PLAIN_WORD.match(area) else area for area in areas]
    whom = f" for {joined(dict.fromkeys(hit))}" if hit else ""
    tell = f", and let {joined(dict.fromkeys(names))} know" if names else ""
    return (f"**Breaking change:** This pull request has breaking changes{whom}, listed under "
            "Compatibility below. Please put them at the top of the description under a "
            f'"Breaking changes" heading{tell}.')
