"""Verify that the coding-skill registry protects its coordinator too."""

from contextlib import redirect_stdout
import importlib.util
from io import StringIO
from pathlib import Path
import shutil
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[2]
CHECKER = (REPOSITORY / ".agents" / "skills" / "rtl-development-workflow"
           / "scripts" / "check_skill_sync.py")


def load_checker():
    spec = importlib.util.spec_from_file_location("fodex_check_skill_sync", CHECKER)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load skill checker: {CHECKER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SkillSyncTests(unittest.TestCase):
    def test_workflow_skill_hash_is_enforced(self):
        checker = load_checker()
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory) / "repository"
            skill_root = repository / ".agents" / "skills"
            shutil.copytree(REPOSITORY / ".agents" / "skills", skill_root)
            shutil.copytree(REPOSITORY / "docs", repository / "docs")
            shutil.copytree(REPOSITORY / "examples", repository / "examples")
            shutil.copytree(REPOSITORY / "skill", repository / "skill")
            shutil.copyfile(REPOSITORY / "AGENTS.md", repository / "AGENTS.md")
            workflow_dir = skill_root / "rtl-development-workflow"
            setattr(checker, "SKILL_ROOT", skill_root)
            setattr(checker, "WORKFLOW_DIR", workflow_dir)
            setattr(checker, "WORKFLOW_SKILL", workflow_dir / "SKILL.md")
            setattr(checker, "REGISTRY", workflow_dir / "references" / "project-skill-registry.json")

            with redirect_stdout(StringIO()):
                self.assertEqual(checker.main(), 0)

            checker.WORKFLOW_SKILL.write_text(
                checker.WORKFLOW_SKILL.read_text(encoding="utf-8")
                + "\n<!-- unreviewed coordinator change -->\n",
                encoding="utf-8",
            )
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(checker.main(), 1)
            self.assertIn("rtl-development-workflow/SKILL.md", output.getvalue())


if __name__ == "__main__":
    unittest.main()
