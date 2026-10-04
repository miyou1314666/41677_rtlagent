"""Load only the competition runtime Skill selected for the current stage."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re


RUNTIME_SKILL_IDS = (
    "rtl-solving-workflow",
    "rtl-run-initialization",
    "rtl-problem-decomposition",
    "rtl-design-memory-retrieval",
    "rtl-candidate-generation",
    "rtl-static-check",
    "rtl-vivado-verification",
    "rtl-error-memory-retrieval",
    "rtl-candidate-repair",
    "rtl-candidate-selection",
    "rtl-experience-extraction",
    "rtl-experience-promotion",
)

MODEL_EXECUTION_SKILL_IDS = frozenset({
    "rtl-candidate-generation",
    "rtl-candidate-repair",
})

_MODEL_INSTRUCTIONS_TITLE = "Model Instructions"
_MAINTAINER_REFERENCE_TITLE = "Maintainer Reference"


@dataclass(frozen=True)
class RuntimeSkill:
    """One validated runtime Skill identity and its model-facing projection."""

    name: str
    path: Path
    sha256: str
    model_instructions: str

    def identity(self) -> dict[str, str]:
        return {"name": self.name, "sha256": self.sha256,
                "path": f"skill/{self.name}/SKILL.md"}


class RuntimeSkillCatalog:
    """Fixed allow-list loader; this is not a general plugin discovery system."""

    def __init__(self, root: Path | None = None):
        self.root = (Path(root) if root else
                     Path(__file__).resolve().parents[2] / "skill").resolve()
        self._loaded: dict[str, RuntimeSkill] = {}

    def load(self, name: str) -> RuntimeSkill:
        if name not in RUNTIME_SKILL_IDS:
            raise ValueError(f"Unknown competition runtime Skill: {name}")
        if name in self._loaded:
            return self._loaded[name]
        path = (self.root / name / "SKILL.md").resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise ValueError(f"Runtime Skill is missing: {name}")
        data = path.read_bytes()
        if len(data) > 128_000:
            raise ValueError(f"Runtime Skill is unexpectedly large: {name}")
        text = data.decode("utf-8")
        declared = re.search(r"(?m)^name:\s*([^\s]+)\s*$", text)
        if not declared or declared.group(1) != name:
            raise ValueError(f"Runtime Skill name does not match its directory: {name}")
        runtime_audience = "Audience: the competition RTL agent" in text
        curator_audience = (name == "rtl-experience-promotion" and
                            "Audience: an explicitly authorized runtime-knowledge curator" in text)
        if not (runtime_audience or curator_audience):
            raise ValueError(f"Runtime Skill has the wrong audience: {name}")
        model_instructions = self._model_instructions(name, text)
        skill = RuntimeSkill(
            name, path, hashlib.sha256(data).hexdigest(), model_instructions)
        self._loaded[name] = skill
        return skill

    @staticmethod
    def _model_instructions(name: str, text: str) -> str:
        """Project only the explicit execution section of model-run Skills."""
        if name not in MODEL_EXECUTION_SKILL_IDS:
            return ""
        headings = [(match.group(1).strip(), match.start()) for match in re.finditer(
            r"(?m)^##[ \t]+(.+?)[ \t]*$", text)]
        model_headings = [(index, position) for index, (title, position) in enumerate(headings)
                          if title == _MODEL_INSTRUCTIONS_TITLE]
        maintainer_headings = [(index, position) for index, (title, position) in enumerate(headings)
                               if title == _MAINTAINER_REFERENCE_TITLE]
        if len(model_headings) != 1 or len(maintainer_headings) != 1:
            raise ValueError(
                f"Model-executed Runtime Skill needs one Model Instructions and "
                f"one Maintainer Reference section: {name}")
        model_index, model_position = model_headings[0]
        maintainer_index, end = maintainer_headings[0]
        start = text.find("\n", model_position)
        if start < 0 or maintainer_index != model_index + 1:
            raise ValueError(f"Runtime Skill sections are out of order: {name}")
        instructions = text[start + 1:end].strip()
        if not instructions:
            raise ValueError(f"Runtime Skill Model Instructions are empty: {name}")
        return instructions + "\n"
