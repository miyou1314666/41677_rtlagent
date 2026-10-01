"""Read-only runtime lesson eligibility and curated catalog coverage."""

import json
from pathlib import Path
import tempfile
import unittest

from agent.context import prompts


class LessonRetrievalTests(unittest.TestCase):
    def test_curated_lessons_have_evidence_and_are_retrievable(self):
        catalog = prompts.DEFAULT_CATALOG
        before = catalog.read_bytes()
        lessons = json.loads(before)["lessons"]
        self.assertEqual(len(lessons), 8)
        for lesson in lessons:
            with self.subTest(lesson=lesson["id"]):
                self.assertEqual(lesson["verification"]["status"], "verified")
                self.assertTrue(lesson["verification"]["basis"])
                keyword = next(word for word in lesson["keywords"] if len(word) >= 8)
                matches = prompts.matched_lessons(keyword.upper(), catalog)
                self.assertIn(lesson["id"], [match["id"] for match in matches])
                self.assertTrue(all(set(match) == {"id", "cause", "actions"} for match in matches))
        self.assertEqual(catalog.read_bytes(), before)

    def test_only_explicitly_verified_evidence_is_retrieved(self):
        lessons = []
        for number, verification in enumerate((None, True, "legacy evidence",
                {"status": "unreviewed", "basis": "not confirmed"},
                {"status": "verified", "basis": ""},
                {"status": "verified", "basis": "confirmed by a rerun"})):
            lesson = {"id": str(number), "keywords": ["syntax error"],
                      "cause": "test cause", "actions": ["test action"]}
            if verification is not None:
                lesson["verification"] = verification
            lessons.append(lesson)
        with tempfile.TemporaryDirectory() as directory:
            catalog = Path(directory) / "lessons.json"
            catalog.write_text(json.dumps({"lessons": lessons}))
            self.assertEqual(prompts.matched_lessons("syntax error", catalog),
                             [{"id": "5", "cause": "test cause", "actions": ["test action"]}])


if __name__ == "__main__":
    unittest.main()
