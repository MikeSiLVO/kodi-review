"""Offline tests for what a description leaves out of Kodi's pull request template."""

import unittest

import template
import tiers

MISSING = "Missing from Kodi's template: "
GUIDELINES = "My code follows the **[Code Guidelines](https://x.org/CODE_GUIDELINES.md)**"
READ = "I have read the **[Contributing](https://x.org/CONTRIBUTING.md)** document"
TEMPLATE = f"""## Description
<!--- Describe your change in detail here. -->

## Motivation and context
<!--- Why is this change required? -->

## How has this been tested?
<!--- Please describe in detail how you tested your change. -->

## What is the effect on users?
<!--- If the PR does not have a noticeable impact, just leave it empty. -->

## Screenshots (if appropriate):

## Types of change
- [ ] **Bug fix** (non-breaking change which fixes an issue)
- [ ] **New feature** (non-breaking change which adds functionality)

## Proposed tier
<!--- Replace this comment with A, B, C or D and a short reason. -->

## Checklist:
<!--- Put an `X` in all the boxes that apply like this: [X] -->
- [ ] {GUIDELINES} of this project
- [ ] My change requires a change to the documentation, either Doxygen or wiki
- [ ] I have added tests to cover my change
- [ ] {READ}
"""
FILLED = f"""## Description
It fixes a crash.
## Motivation and context
### Cause
A null pointer.
## How has this been tested?
### On Linux
Built and ran it.
## What is the effect on users?
## Types of change
- [ X] **Bug fix** (non-breaking change which fixes an issue)
## Checklist
- [x] {GUIDELINES} of this project
- [ ] My change requires a change to the documentation, either Doxygen or wiki
- [ ] I have added tests to cover my change
- [x] {READ}
"""


class GapTests(unittest.TestCase):
    """What the Template line says of a description."""

    def said(self, body):
        """Return what a description lacks, without the closing ask."""
        return template.gaps(body, TEMPLATE).split(" Please add ")[0]

    def test_a_filled_in_description_lacks_nothing(self):
        """Subheadings count as text, and unticked, reworded or shortened lines count as kept."""
        for body in (FILLED, FILLED.replace("\n", "\r\n"),
                     FILLED.replace("## Types of change", "### Type of change"),
                     FILLED.replace("## Description", "**Summary**"),
                     FILLED.replace("How has this been tested?", "Testing"),
                     FILLED.replace(" (non-breaking change which fixes an issue)", ""),
                     FILLED.replace(READ, "I have read the contributing guide")):
            self.assertEqual(template.gaps(body, TEMPLATE), "", body)

    def test_each_kind_of_gap(self):
        """Lost sections, empty ones, no type and cut or bare checklist lines are each named."""
        tests = "- [ ] I have added tests to cover my change\n"
        wiki = "- [ ] My change requires a change to the documentation, either Doxygen or wiki\n"
        effect, checklist = "## What is the effect on users?\n", FILLED.index("## Checklist")
        for body, expected in (
                (FILLED.replace(effect, ""), f'{MISSING}"What is the effect on users?".'),
                (FILLED.replace("Built and ran it.\n", "").replace("### On Linux\n", ""),
                 '"How has this been tested?" is empty.'),
                (FILLED.replace("[ X]", "[ ]"), "No type of change is ticked."),
                (FILLED.replace(tests, ""), f"{MISSING}1 checklist line."),
                (FILLED.replace(tests, "").replace(wiki, ""), f"{MISSING}2 checklist lines."),
                (FILLED[:checklist], f"{MISSING}the checklist."),
                (FILLED.replace(f"[x] {READ}", f"[ ] {READ}"),
                 "The Contributing box has no tick."),
                (FILLED.replace("[x]", "[ ]"),
                 "The Code Guidelines and Contributing boxes have no tick.")):
            self.assertEqual(self.said(body), expected)

    def test_an_unused_template(self):
        """Free text, no text and the untouched template name everything that is left out."""
        free = (f'{MISSING}"Description", "Motivation and context", "How has this been tested?", '
                '"What is the effect on users?" and the checklist. No type of change is ticked.')
        for body in ("It fixes a crash.", "", None, "<!-- ## Description\ntext -->",
                     "```\n## Description\n```"):
            self.assertEqual(self.said(body), free, body)
        self.assertEqual(self.said(TEMPLATE), (
            '"Description" is empty. "Motivation and context" is empty. "How has this been '
            'tested?" is empty. No type of change is ticked. The Code Guidelines and '
            "Contributing boxes have no tick."))

    def test_a_box_elsewhere_is_no_checklist_line(self):
        """Boxes of a test plan don't stand in for the checklist."""
        body = FILLED[:FILLED.index("## Checklist")] + "## Test plan\n- [x] All tests cover it\n"
        self.assertEqual(self.said(body), f"{MISSING}the checklist.")

    def test_a_breaking_changes_section_is_its_own(self):
        """A section on breaking changes isn't taken for the types of change, in either text."""
        section = "## Breaking changes\n{}\n## Types of change\n"
        asked = TEMPLATE.replace("## Types of change\n", section.format("<!--- What breaks? -->"))
        filled = FILLED.replace("## Types of change\n", section.format("Skins need 5.20.0."))
        self.assertEqual(template.gaps(filled, asked), "")
        self.assertIn(f'{MISSING}"Breaking changes".', template.gaps(FILLED, asked))
        self.assertEqual(self.said(filled), "")

    def test_the_ask(self):
        """Only a removed part is asked for, and only a cut checklist brings up unticked boxes."""
        effect = FILLED.replace("## What is the effect on users?\n", "")
        self.assertTrue(template.gaps(effect, TEMPLATE).endswith(
            f". Please add it from the [template]({template.LINK})."))
        cut = template.gaps(FILLED[:FILLED.index("## Checklist")], TEMPLATE)
        self.assertTrue(cut.endswith("; a box that doesn't apply can stay unticked."))
        self.assertNotIn("Please", template.gaps(FILLED.replace("[x]", "[ ]"), TEMPLATE))

    def test_the_line(self):
        """The line opens with its name, and nothing left out gives no line."""
        line = template.template_line(template.gaps("", TEMPLATE))
        self.assertTrue(template.LINE.fullmatch(f"- {line}\n"))
        self.assertEqual(template.template_line(""), "")


class BreakTests(unittest.TestCase):
    """What the Breaking change line asks for."""

    def test_a_description_that_names_the_break(self):
        """A filled heading, a line or a reworded tick names it; a bare tick or a denial doesn't."""
        tick = "- [{}] **Breaking change** ({})"
        for body, told in (
                ("## Breaking changes\nSkins need 5.20.0.", True),
                ("## Breaking changes\nNone", False), ("**Breaking:** skins", True),
                ("## Breaking changes\n\n## Testing\nRan it.", False),
                ("This is a breaking change for skins.", True), ("No breaking changes.", False),
                ("This is not a breaking change.", False), (None, False),
                (tick.format("x", "iOS 14 is dropped"), True),
                (tick.format(" ", "iOS 14 is dropped"), False),
                (tick.format("x", f"fix or feature that {template.TICK_TEXT}"), False),
                ("- [x] **Bug fix** (non-breaking change which fixes an issue)", False),
                ("<!-- Breaking changes: skins -->", False)):
            self.assertIs(template.tells_break(body), told, body)

    def test_who_is_named(self):
        """Owners are named with the areas they have, described or not; no owners, no contact."""
        owners = {"skin": ["Hitcher", "jjd-uk"], "pvr": ["ksooo"], "binary": ["garbear"],
                  "inputstream": ["garbear"], "json-rpc": []}
        one = "this out as a breaking change. Please add it"
        more = "these out as breaking changes. Please list them"
        for breaks, ask, people in (
                (["Skins: x", "Skins: y"], more, "Hitcher and jjd-uk (skins)"),
                (["JSON-RPC clients: x"], one, ""),
                (["Users: a", "PVR add-ons: b", "Skins: c"], more,
                 "Hitcher and jjd-uk (skins), ksooo (PVR add-ons)"),
                (["Binary add-ons: Every `kodi.binary.instance.pvr` add-on needs a rebuild"],
                 one, "ksooo (PVR add-ons), garbear (binary add-ons)"),
                (["Binary add-ons: a", "Inputstream add-ons: b"], more,
                 "garbear (binary add-ons and inputstream add-ons)"),
                (["ListItem.Foo is gone"], one, "")):
            contact = people and f"**Please contact:** {people}"
            asked = (f"The description doesn't call {ask} at the top under a "
                     '"Breaking changes" heading.')
            for told, parts in ((False, [asked, contact]), (True, [contact])):
                line = template.break_line(breaks, {"owners": owners, "told": told})
                text = " ".join(filter(None, parts))
                self.assertEqual(line, text and f"**Breaking change:** {text}")
                self.assertTrue(not line or template.BREAK_LINE.fullmatch(f"- {line}\n"))
        self.assertEqual(template.break_line([], {"owners": owners, "told": False}), "")
        self.assertEqual(template.break_line(["Skins: x"], None), "")
        self.assertEqual(template.AREA_NAMES.keys(), tiers.AREA_FILES.keys())

    def test_the_red_box(self):
        """One break is named in the title, more are grouped by who they hit; all read back."""
        for breaks, lines in (
                (["Skins: a `B:c` is gone"], ["**Breaking change for skins:** a `B:c` is gone"]),
                (["JSON-RPC clients: x"], ["**Breaking change for JSON-RPC clients:** x"]),
                (["x is gone"], ["**Breaking change:** x is gone"]),
                (["Skins: a", "Skins: b", "User settings: c", "d"],
                 ["**Breaking changes**", "- **Skins:**", "  - a", "  - b",
                  "- **User settings:** c", "- d"])):
            contact = "**Please contact:** ksooo (PVR add-ons)"
            for asks in ([], ["Please list them."], [contact], ["Please list them.", contact]):
                ask = " ".join(asks)
                box = template.break_box(breaks, ask)
                text = "\n\n".join(["\n".join(lines), *asks])
                self.assertEqual(box, "\n\n> [!CAUTION]\n" + "".join(
                    f"> {line}".rstrip() + "\n" for line in text.split("\n")))
                self.assertEqual([template.boxed_changes(found) for found in
                                  template.BREAK_BOX.findall(box)], [(breaks, ask)])
        mixed = template.break_box(["Skins: a", "Users: b", "Skins: c"], "")
        self.assertLess(mixed.index("- c"), mixed.index("**Users:** b"))

    def test_the_yellow_box(self):
        """One raised version is named in the title, more are grouped; all read back."""
        game, pvr = "Binary add-ons: `game` goes up.", "Binary add-ons: `pvr` goes up."
        for bumps, lines in (
                ([pvr], ["**API change for binary add-ons:** `pvr` goes up."]),
                (["Python add-ons: x"], ["**API change for Python add-ons:** x"]),
                ([game, pvr, "JSON-RPC clients: y"],
                 ["**API changes**", "- **Binary add-ons:**", "  - `game` goes up.",
                  "  - `pvr` goes up.", "- **JSON-RPC clients:** y"])):
            box = template.bump_box(bumps)
            self.assertEqual(box, "\n\n> [!WARNING]\n" + "".join(f"> {x}\n" for x in lines))
            found = template.BUMP_BOX.findall(f"{box}\n\n> [!WARNING]\n> **Test builds failing**\n")
            self.assertEqual([template.boxed_changes(text) for text in found], [(bumps, "")])


if __name__ == "__main__":
    unittest.main()
