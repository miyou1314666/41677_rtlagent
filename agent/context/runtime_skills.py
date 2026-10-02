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


@dataclass(frozen=True)
class RuntimeSkill:
    """One validated, immutable view of a runtime Skill file."""

    name: str
    path: Path
    sha256: str
    instructions: str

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
        skill = RuntimeSkill(name, path, hashlib.sha256(data).hexdigest(), text)
        self._loaded[name] = skill
        return skill
