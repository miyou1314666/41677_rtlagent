"""Prompt assembly uses only the structured promoted-guidance path."""

import unittest

from agent.context.prompts import messages


class PromptContextTests(unittest.TestCase):
    def test_structured_guidance_is_the_only_memory_injection_path(self):
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance={"guidance": [{"guidance_id": "DG1", "memory_ids": ["direct"]}]},
        )
        self.assertIn("Bounded stage guidance", result[-1]["content"])
        self.assertIn('\"memory_ids\":[\"direct\"]', result[-1]["content"])
        self.assertNotIn("Verified historical guidance", result[-1]["content"])

    def test_empty_guidance_adds_no_memory_section(self):
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance={"status": "empty", "guidance": []},
        )
        self.assertNotIn("guidance", result[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
