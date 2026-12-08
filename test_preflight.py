"""Offline tests for the local add-on check and review run."""

import re
import unittest

import preflight


class WorkflowTests(unittest.TestCase):
    """The review job's schema, model and effort, as the local run asks for them."""

    def test_schema_drops(self):
        """The add-on schema leaves out the fields the review job deletes for an add-on review."""
        text = (preflight.BOT / ".github" / "workflows" / "review.yml").read_text()
        deleted = re.search(r"del\((\.properties\.[^)]*)\)", text)
        assert deleted
        self.assertEqual(set(re.findall(r"\.properties\.(\w+)", deleted[1])),
                         set(preflight.ADDON_SCHEMA_DROPS))
        schema = preflight.addon_schema()
        self.assertFalse(set(preflight.ADDON_SCHEMA_DROPS) & set(schema["properties"]))
        self.assertFalse({"kodi22", "kodi22_reason"} & set(schema["required"]))

    def test_model_and_effort(self):
        """Command takes the job's model and the given effort; the job's default effort is valid."""
        command = preflight.review_command("low")
        self.assertEqual(command[command.index("--effort") + 1], "low")
        self.assertTrue(command[command.index("--model") + 1].startswith("claude-"))
        self.assertIn(preflight.workflow_value(preflight.EFFORT),
                      ("low", "medium", "high", "xhigh", "max"))


if __name__ == "__main__":
    unittest.main()
