"""Offline tests for the review tiers of Kodi's merge policy."""

import unittest
from datetime import datetime, timezone

import tiers

TEMPLATE = "## Review\n\n**Proposed tier:** A / B / C / D / Release\n\n<!-- Explain the risk. -->"
CODEOWNERS = """# comment
/xbmc/cores/VideoPlayer/ @reardonia @CrystalP
/xbmc/cores/VideoPlayer/DVDInputStreams/InputStreamPVR*.* @ksooo
/xbmc/pvr/ @ksooo  # live TV
/xbmc/utils/EGL* @reardonia
"""


def day(month, number):
    """Return noon UTC on a day of December 2026 or January 2027."""
    return datetime(2026 if month == 12 else 2027, month, number, 12, tzinfo=timezone.utc)


def needs(tier, approvals=0, owner=False, now=None):
    """Return what a tier needs on a pull request opened on December 20, by default a day later."""
    facts = {"opened": "2026-12-20T12:00:00Z", "label": None, "proposed": None, "owner": owner}
    return tiers.tier_needs(tier, facts, approvals, now or day(12, 21))


class ProposalTests(unittest.TestCase):
    """The tier the author or a label names."""

    def test_a_filled_in_line_proposes_its_tier(self):
        """The template's section counts once filled in, in the forms people write it."""
        for line in ("**Proposed tier:** C", "**Proposed tier**: `C`", "Proposed tier: Tier C",
                     "- **Proposed Tier:** C, playback is sensitive", "## Proposed tier\nC",
                     "## Proposed tier\r\n<!--- A: typos -->\r\n\r\n**C** because of playback"):
            self.assertEqual(tiers.proposed_tier(f"Text\n\n{line}\n\nMore"), "C", line)
        self.assertEqual(tiers.proposed_tier("## Proposed tier\nA, only a typo"), "A")

    def test_no_proposal(self):
        """The untouched template, a comment, a release tier and an empty body propose nothing."""
        for body in (TEMPLATE, "<!-- Proposed tier: C -->", "**Proposed tier:** Release", None,
                     "**Proposed tier:**\n\nA fix for the player.",
                     "## Proposed tier\n<!--- A: typos -->\n\n## Checklist:\n- [X] Done"):
            self.assertIsNone(tiers.proposed_tier(body), body)

    def test_what_needs_a_tier(self):
        """Release branches and design documents need none; a Design label covers all of docs/."""
        design, guide, code = "docs/design/plan.md", "docs/README.md", "xbmc/a.cpp"
        for base, labels, paths, needed in (
                ("master", [], [design, code], True), ("Piers", [], [code], False),
                ("master", [], [design], False), ("master", [], [design, guide], True),
                ("master", ["Design"], [design, guide], False),
                ("master", ["Design"], [design, code], True)):
            self.assertIs(tiers.tiered(base, labels, paths), needed, (base, labels, paths))

    def test_the_highest_label_wins(self):
        """Two tier labels hold the pull request to the stricter one; other labels don't count."""
        self.assertEqual(tiers.label_tier(["Tier: B", "Type: Fix", "Tier: D"]), "D")
        self.assertIsNone(tiers.label_tier(["Type: Fix", "Tier: Done"]))


class OwnerTests(unittest.TestCase):
    """Who owns a change under CODEOWNERS."""

    def setUp(self):
        """Parse the sample rules."""
        self.rules = tiers.owner_rules(CODEOWNERS)

    def test_the_last_matching_rule_wins(self):
        """A later file rule takes a path from its folder's owners; a glob stays in its folder."""
        player = "xbmc/cores/VideoPlayer/"
        for path, owners in ((player + "VideoPlayer.cpp", {"reardonia", "crystalp"}),
                             (player + "DVDInputStreams/InputStreamPVRBase.cpp", {"ksooo"}),
                             ("xbmc/utils/EGLImage.cpp", {"reardonia"}),
                             ("xbmc/utils/StringUtils.cpp", set())):
            self.assertEqual(tiers.path_owners(path, self.rules), owners, path)

    def test_an_owner_needs_no_other_owner(self):
        """Files nobody owns are fine beside one's own; a file only others own is not."""
        pvr, player = "xbmc/pvr/PVRManager.cpp", "xbmc/cores/VideoPlayer/VideoPlayer.cpp"
        for paths, owns in (([pvr], True), ([pvr, "xbmc/utils/StringUtils.cpp"], True),
                            ([pvr, player], False), (["xbmc/utils/StringUtils.cpp"], False)):
            self.assertIs(tiers.owns_change("KSooo", paths, self.rules), owns, paths)

    def test_who_owns_an_area(self):
        """Each area names its owners as CODEOWNERS spells them, the author left out."""
        rules = f"/addons/skin.estuary/ @jjd-uk @Hitcher\n/{tiers.KIT} @garbear"
        owners = tiers.area_owners(rules, "Someone")
        self.assertEqual(owners["skin"], ["Hitcher", "jjd-uk"])
        self.assertEqual((owners["binary"], owners["json-rpc"]), (["garbear"], []))
        self.assertEqual(tiers.area_owners(rules, "hitcher")["skin"], ["jjd-uk"])

    def test_a_pattern_without_a_folder_matches_anywhere(self):
        """A bare name matches at any depth, folders with that name included."""
        rules = tiers.owner_rules("*.po @lang\ndocs @writer")
        self.assertEqual(tiers.path_owners("addons/x/strings.po", rules), {"lang"})
        self.assertEqual(tiers.path_owners("xbmc/docs/a.md", rules), {"writer"})


class NeedsTests(unittest.TestCase):
    """What each tier still asks for."""

    def test_routine_changes_need_nothing(self):
        """Tier A never waits."""
        self.assertEqual(needs("A"), ("Needs no approval or wait.", []))

    def test_small_changes(self):
        """Tier B takes an approval or a week, two days for the code's owner."""
        self.assertEqual(needs("B"), ("Needs 1 approval, or no objection by December 27.",
                                      [tiers.EITHER]))
        self.assertEqual(needs("B", owner=True),
                         ("Needs 1 approval, or no objection by December 22.", [tiers.EITHER]))
        self.assertEqual(needs("B", approvals=1), ("Approved, needs no wait.", []))
        self.assertEqual(needs("B", now=day(12, 28)),
                         ("Open long enough to need no approval.", []))

    def test_usual_changes(self):
        """Tier C takes an approval and a week, in either order."""
        asks = "Needs 1 approval from an area reviewer"
        self.assertEqual(needs("C"), (f"{asks}, and stays open until December 27.",
                                      [tiers.APPROVAL]))
        self.assertEqual(needs("C", now=day(12, 28)), (f"{asks}.", [tiers.APPROVAL]))
        self.assertEqual(needs("C", approvals=1),
                         ("Approved. Stays open until December 27.", [tiers.TIME]))
        self.assertEqual(needs("C", approvals=1, now=day(12, 28)),
                         ("Has the approval and time it needs.", []))

    def test_usual_changes_by_their_owner(self):
        """An owner's tier C change can go without an approval after two weeks."""
        asks = "Needs 1 approval from an area reviewer"
        self.assertEqual(needs("C", owner=True),
                         (f"{asks}, and stays open until December 27, or until January 3 without "
                          "an approval.", [tiers.APPROVAL]))
        self.assertEqual(needs("C", owner=True, now=day(12, 28)),
                         (f"{asks}. Its code owner can merge without one from January 3.",
                          [tiers.APPROVAL]))
        self.assertEqual(needs("C", owner=True, now=day(1, 4)),
                         ("Open long enough for its code owner to merge without an approval.", []))

    def test_design_changes(self):
        """Tier D asks for two approvals and two weeks, and always for its design."""
        self.assertEqual(needs("D"), (
            "Needs an agreed design and 2 approvals, one from an area reviewer. Stays open until "
            "January 3.", [tiers.DESIGN, tiers.APPROVAL]))
        self.assertEqual(needs("D", approvals=1), (
            "Needs an agreed design and 1 more approval. Stays open until January 3.",
            [tiers.DESIGN, tiers.APPROVAL]))
        self.assertEqual(needs("D", approvals=3, now=day(1, 4)),
                         ("Needs an agreed design.", [tiers.DESIGN]))


class LineTests(unittest.TestCase):
    """The summary's Tier line and what a refresh reads back from it."""

    def line(self, letter, approvals=0, /, label=None, proposed=None):
        """Return the Tier line for a recommended tier, its needs rows included."""
        facts = {"opened": "2026-12-20T12:00:00Z", "label": label, "proposed": proposed,
                 "owner": False}
        return tiers.tier_line(letter, "It changes\nplayback.", facts, approvals, day(12, 21))[0]

    def test_the_tier_in_force_opens_the_line(self):
        """A label comes before the description's tier; one the review agrees with stands alone."""
        for given, said in (({}, "C recommended"), ({"proposed": "C"}, "C"),
                            ({"proposed": "B"}, "B proposed, C recommended"),
                            ({"proposed": "B", "label": "C"}, "C"),
                            ({"proposed": "C", "label": "D"},
                             "D, set by a team member. I recommend C")):
            text = self.line("C", **given)
            self.assertEqual(text.split("\n")[0], f"**Tier:** {said}. It changes playback.")
            self.assertEqual(tiers.said_tier(f"x\n- {text}\n- **Next:** y\n"),
                             ("C", "It changes playback."))
        # deprecated
        self.assertEqual(tiers.said_tier("- **Tier:** D set, C recommended. It is C.\n"),
                         ("C", "It is C."))

    def test_a_differing_proposal_lists_the_needs_of_both(self):
        """Each tier's needs get a row until a label settles it; an agreed tier's has no letter."""
        small = "B: needs 1 approval, or no objection by December 27."
        usual = "eeds 1 approval from an area reviewer, and stays open until December 27."
        for given, approvals, rows in (
                ({"proposed": "B"}, 0, [small, f"C: n{usual}"]),
                ({"proposed": "B"}, 1, ["B: approved, needs no wait.",
                                        "C: approved, stays open until December 27."]),
                ({"proposed": "D", "label": "B"}, 0, [small]),
                ({"proposed": "C"}, 0, [f"N{usual}"])):
            text = self.line("C", approvals, **given)
            self.assertEqual(text.split("\n  - ")[1:], rows)
            self.assertEqual(tiers.LINE.sub("", f"- {text}\n- **Next:** y\n"), "- **Next:** y\n")

    def test_an_author_without_access_is_asked_for_a_tier(self):
        """The ask gets the last row until a tier is proposed or set; others don't get it."""
        facts = {"opened": "2026-12-20T12:00:00Z", "label": None, "proposed": None, "owner": False}
        for given, asked in (({"by_team": True}, True), ({}, False),
                             ({"by_team": True, "proposed": "B"}, False),
                             ({"by_team": True, "label": "C"}, False)):
            text = tiers.tier_line("C", "Why.", facts | given, 0, day(12, 21))[0]
            self.assertIs(text.endswith(f"\n  - {tiers.PROPOSE}"), asked, given)
            self.assertEqual(tiers.LINE.sub("", f"- {text}\n- **Next:** y\n"), "- **Next:** y\n")

    def test_a_missing_label_names_the_tiers_and_who_acts(self):
        """The ask goes to whoever can answer it: author for a proposal, team for the label."""
        needs = f"Every pull request to master needs a [tier]({tiers.POLICY})"
        given = f"The description proposes [tier]({tiers.POLICY})"
        for letter, proposed, by_team, expected in (
                ("C", None, True, f"{needs}, and I recommend C here. Add the one you propose to "
                                  "the description, and a team member sets the label."),
                ("C", None, False, f"{needs}, and I recommend C here. Please set the label."),
                (None, None, False, f"{needs}. Please set the label."),
                ("C", "B", True, f"{given} B and I recommend C, but the label isn't set yet. "
                                 "A team member sets it."),
                ("C", "C", False, f"{given} C, but the label isn't set yet. Please set it."),
                (None, "B", True, f"{given} B, but the label isn't set yet. A team member sets "
                                  "it.")):
            line = tiers.missing_line(letter, proposed, by_team)
            self.assertEqual(line, f"**Tier missing:** {expected}")
            self.assertTrue(tiers.MISSING.fullmatch(f"- {line}\n"))

    def test_the_wait_follows_the_tier_in_force(self):
        """An approval ends the wait of a proposed tier B, though the review recommends C."""
        facts = {"opened": "2026-12-20T12:00:00Z", "label": None, "proposed": "B", "owner": False}
        for label, waits in ((None, []), ("C", [tiers.TIME])):
            line = tiers.tier_line("C", "Why.", dict(facts, label=label), 1, day(12, 21))
            self.assertEqual(line[1], waits)
        self.assertIsNone(tiers.said_tier("- **Size:** small, 3 lines\n"))
