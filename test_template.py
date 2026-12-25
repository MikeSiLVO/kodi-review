"""Offline tests for what a description leaves out of Kodi's pull request template."""

import unittest

import template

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


if __name__ == "__main__":
    unittest.main()
