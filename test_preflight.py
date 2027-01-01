"""Offline tests for the local add-on check and review run."""

import json
import re
import unittest

import preflight


class WorkflowTests(unittest.TestCase):
    """The review job's schema, model and effort, as the local run asks for them."""

    def test_schema_drops(self):
        """Add-on schema matches the job's: same drops, tip and severities, reasons once."""
        text = (preflight.BOT / ".github" / "workflows" / "review.yml").read_text()
        deleted = re.search(r"del\((\.properties\.kodi22[^)]*)\)", text)
        assert deleted
        parts = {"set_aside": preflight.ADDON_ASIDE_DROPS,
                 "findings": preflight.ADDON_FINDING_DROPS}
        self.assertEqual({path.strip() for path in deleted[1].split(",")},
                         {f".properties.{name}" for name in preflight.ADDON_SCHEMA_DROPS}
                         | {f".properties.{part}.items.properties.{name}"
                            for part, names in parts.items() for name in names})
        schema = preflight.addon_schema()
        for part, names in parts.items():
            self.assertFalse(set(names) & set(schema["properties"][part]["items"]["properties"]))
        self.assertFalse(set(preflight.ADDON_SCHEMA_DROPS) & set(schema["properties"]))
        dropped = re.search(r"\.required -= (\[\"kodi22\"[^\]]*\])", text)
        assert dropped
        self.assertEqual(set(schema["required"]), set(json.loads(
            (preflight.BOT / "schema.json").read_text())["required"]) - set(json.loads(dropped[1])))
        self.assertIn('--slurpfile tip "$BOT/tip.json"', text)
        self.assertIn("| .properties.tip = $tip[0]\n", text)
        self.assertEqual(set(schema["properties"]["tip"]["required"]), {"title", "why"})
        self.assertNotIn("tip", schema["required"])
        self.assertNotIn("reason.enum +=", text)
        reasons = schema["properties"]["dropped"]["items"]["properties"]["reason"]["enum"]
        self.assertEqual(len(reasons), len(set(reasons)))
        self.assertTrue({"limit", "excepted"} <= set(reasons))
        for field, severities in (("findings", preflight.FINDING_SEVERITIES),
                                  ("set_aside", preflight.ASIDE_SEVERITIES)):
            self.assertIn(f".properties.{field}.items.properties.severity.enum = "
                          f"{json.dumps(severities)}", text)

    def test_model_and_effort(self):
        """Command takes the job's model and the values given; the job's default effort is valid."""
        command = preflight.review_command("low", "rules.md")
        self.assertEqual(command[command.index("--effort") + 1], "low")
        self.assertEqual(command[command.index("--append-system-prompt-file") + 1], "rules.md")
        self.assertTrue(command[command.index("--model") + 1].startswith("claude-"))
        self.assertIn(preflight.workflow_value(preflight.EFFORT),
                      ("low", "medium", "high", "xhigh", "max"))


if __name__ == "__main__":
    unittest.main()
