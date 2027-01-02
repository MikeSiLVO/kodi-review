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
AREA = re.compile(r"([A-Z][^:*]{2,40}): ")
PLAIN_WORD = re.compile(r"(?:Skins|Users?|Add-ons|Binary|Scripts|Clients)\b")
BREAK_BOX = re.compile(r"\n\n> \[!CAUTION\]\n((?:>.*\n)+)")
BUMP_BOX = re.compile(r"\n\n> \[!WARNING\]\n(> \*\*API change.*\n(?:>.*\n)*)")
ONE_CHANGE = re.compile(r"\*\*(?:Breaking|API) change(?: for ([^*]+))?:\*\* (.+)")
GROUPED_CHANGE = re.compile(r"^(?:  - (.+)|- (?:\*\*([^*]+):\*\* ?)?(.*))$", re.M)
CONTACT = "**Please contact:**"
AREA_NAMES = {"skin": "skins", "python": "Python add-ons", "json-rpc": "JSON-RPC",
              "pvr": "PVR add-ons", "binary": "binary add-ons",
              "inputstream": "inputstream add-ons"}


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
    """Format the Breaking change line: the ask to describe it, unless done, and who to contact."""
    if not breaks or contacts is None:
        return ""
    lacks, add = (("this out as a breaking change", "add it") if len(breaks) == 1
                  else ("these out as breaking changes", "list them"))
    asks = [contact_ask(breaks, contacts["owners"])]
    if not contacts["told"]:
        asks.insert(0, f"The description doesn't call {lacks}. Please {add} at the top under a "
                       '"Breaking changes" heading.')
    ask = " ".join(filter(None, asks))
    return ask and f"**Breaking change:** {ask}"


def contact_ask(breaks, owners):
    """Ask to contact the code owners of what breaks, by area; empty when it has none."""
    areas, people = {}, {}
    for word, names in owners.items():
        if any(word in item.partition(":")[0].lower() or f"instance.{word}" in item
               for item in breaks):
            for name in names:
                areas.setdefault(name, []).append(AREA_NAMES[word])
    for name, hit in areas.items():
        people.setdefault(joined(hit), []).append(name)
    listed = ", ".join(f"{joined(names)} ({hit})" for hit, names in people.items())
    return listed and f"{CONTACT} {listed}"


def split_change(item):
    """Split a change into who it hits, empty when it names nobody, and what changes."""
    area = AREA.match(item)
    return (area[1], item[area.end():]) if area else ("", item)


def grouped_changes(changes):
    """List changes by who they hit, several for one group nested under its name."""
    groups = {}
    for who, text in map(split_change, changes):
        groups.setdefault(who, []).append(text)
    lines = []
    for who, texts in groups.items():
        if who and len(texts) > 1:
            lines += [f"- **{who}:**", *(f"  - {text}" for text in texts)]
        else:
            lines += [f"- **{who}:** {text}" if who else f"- {text}" for text in texts]
    return lines


def titled(title, changes):
    """List changes under a title, a single one in its line."""
    if len(changes) > 1:
        return [f"**{title}s**", *grouped_changes(changes)]
    who, text = split_change(changes[0])
    hit = who[0].lower() + who[1:] if PLAIN_WORD.match(who) else who
    return [f"**{title}{hit and f' for {hit}'}:** {text}"]


def break_box(breaks, ask):
    """Format the red box of breaks, with what is asked of the author under them."""
    lines = titled("Breaking change", breaks)
    if ask:
        lines += ["", *ask.replace(f" {CONTACT}", f"\n\n{CONTACT}").split("\n")]
    return "\n\n> [!CAUTION]\n" + "".join(f"> {line}\n" if line else ">\n" for line in lines)


def bump_box(bumps):
    """Format the yellow box of raised interface versions that break nothing."""
    return "\n\n> [!WARNING]\n" + "".join(f"> {line}\n" for line in titled("API change", bumps))


def boxed_changes(box):
    """Return the changes a box lists, opening with who they hit if named, and what it asks."""
    listed, _, ask = "\n".join(line[2:] for line in box.splitlines()).partition("\n\n")
    ask = ask.replace("\n\n", " ")
    if one := ONE_CHANGE.fullmatch(listed):
        who = one[1] and f"{one[1][0].upper()}{one[1][1:]}: "
        return [f"{who or ''}{one[2]}"], ask
    changes, group = [], ""
    for nested, who, text in GROUPED_CHANGE.findall(listed):
        group = group if nested else who
        if said := nested or text:
            changes.append(f"{group}: {said}" if group else said)
    return changes, ask
