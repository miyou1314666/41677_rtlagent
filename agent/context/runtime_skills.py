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

CONDITIONAL_RULE_PACK_IDS = (
    "combinational",
    "sequential",
    "arithmetic_signedness",
    "counter",
    "packing_mapping",
    "memory_parameter",
    "latch",
    "fsm_handshake",
)
MAX_CONDITIONAL_RULE_PACKS = 2
_CONDITIONAL_RULE_PACK_FEATURES = {
    "combinational": frozenset({"combinational", "mixed"}),
    "sequential": frozenset({"sequential", "pipeline", "mixed"}),
    "arithmetic_signedness": frozenset({
        "arithmetic_signedness", "saturating_arithmetic", "modulo_arithmetic",
        "twos_complement_absolute",
    }),
    # Broad counter/memory labels remain useful for retrieval but are not enough
    # to inject a specialty pack.  The dedicated selectors require behavioral
    # counter evidence or an addressed/configurable memory structure.
    "counter": frozenset({"counter_rollover"}),
    "packing_mapping": frozenset({"vector_packing"}),
    "memory_parameter": frozenset({"memory_parameter", "parameter_edge_cases"}),
    "latch": frozenset({"level_sensitive_storage"}),
    "fsm_handshake": frozenset({"finite_state_machine", "handshake"}),
}

_MODEL_INSTRUCTIONS_TITLE = "Model Instructions"
_CONDITIONAL_INSTRUCTIONS_TITLE = "Conditional Model Instructions"
_MAINTAINER_REFERENCE_TITLE = "Maintainer Reference"


@dataclass(frozen=True)
class RuntimeSkill:
    """One validated runtime Skill identity and its model-facing projection."""

    name: str
    path: Path
    sha256: str
    model_instructions: str
    conditional_rule_packs: tuple[tuple[str, str], ...] = ()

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
        model_instructions, conditional_rule_packs = self._model_sections(name, text)
        skill = RuntimeSkill(
            name, path, hashlib.sha256(data).hexdigest(), model_instructions,
            conditional_rule_packs)
        self._loaded[name] = skill
        return skill

    @staticmethod
    def _model_sections(name: str, text: str) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Project the constant instructions and parse optional feature-gated rules."""
        if name not in MODEL_EXECUTION_SKILL_IDS:
            return "", ()
        headings = [(match.group(1).strip(), match.start()) for match in re.finditer(
            r"(?m)^##[ \t]+(.+?)[ \t]*$", text)]
        model_headings = [(index, position) for index, (title, position) in enumerate(headings)
                          if title == _MODEL_INSTRUCTIONS_TITLE]
        maintainer_headings = [(index, position) for index, (title, position) in enumerate(headings)
                               if title == _MAINTAINER_REFERENCE_TITLE]
        conditional_headings = [
            (index, position) for index, (title, position) in enumerate(headings)
            if title == _CONDITIONAL_INSTRUCTIONS_TITLE]
        if len(model_headings) != 1 or len(maintainer_headings) != 1:
            raise ValueError(
                f"Model-executed Runtime Skill needs one Model Instructions and "
                f"one Maintainer Reference section: {name}")
        model_index, model_position = model_headings[0]
        maintainer_index, maintainer_position = maintainer_headings[0]
        conditional = conditional_headings[0] if conditional_headings else None
        if len(conditional_headings) > 1:
            raise ValueError(f"Runtime Skill has duplicate conditional sections: {name}")
        if conditional and name != "rtl-candidate-generation":
            raise ValueError(f"Runtime Skill does not support conditional rules: {name}")
        expected_maintainer_index = model_index + (2 if conditional else 1)
        start = text.find("\n", model_position)
        model_end = conditional[1] if conditional else maintainer_position
        if (start < 0 or maintainer_index != expected_maintainer_index
                or (conditional and conditional[0] != model_index + 1)):
            raise ValueError(f"Runtime Skill sections are out of order: {name}")
        instructions = text[start + 1:model_end].strip()
        if not instructions:
            raise ValueError(f"Runtime Skill Model Instructions are empty: {name}")
        conditional_rule_packs = ()
        if conditional:
            conditional_start = text.find("\n", conditional[1])
            if conditional_start < 0:
                raise ValueError(f"Runtime Skill conditional section is malformed: {name}")
            body = text[conditional_start + 1:maintainer_position]
            all_rule_headings = list(re.finditer(r"(?m)^###[ \t]+(.+?)[ \t]*$", body))
            rule_headings = list(re.finditer(
                r"(?m)^###[ \t]+([a-z][a-z0-9_]*)[ \t]*$", body))
            if (not rule_headings or len(all_rule_headings) != len(rule_headings)
                    or body[:rule_headings[0].start()].strip()):
                raise ValueError(f"Runtime Skill conditional section is empty: {name}")
            parsed = []
            for index, match in enumerate(rule_headings):
                rule_start = body.find("\n", match.start())
                rule_end = (rule_headings[index + 1].start()
                            if index + 1 < len(rule_headings) else len(body))
                rule = body[rule_start + 1:rule_end].strip()
                if not rule:
                    raise ValueError(f"Runtime Skill conditional rule is empty: {name}")
                parsed.append((match.group(1), rule + "\n"))
            pack_ids = [pack_id for pack_id, _ in parsed]
            if len(set(pack_ids)) != len(parsed):
                raise ValueError(f"Runtime Skill conditional rule pack is duplicated: {name}")
            unknown = set(pack_ids) - set(CONDITIONAL_RULE_PACK_IDS)
            if unknown or "core" in pack_ids:
                raise ValueError(f"Runtime Skill has an unsupported conditional rule pack: {name}")
            conditional_rule_packs = tuple(parsed)
        return instructions + "\n", conditional_rule_packs


def select_conditional_rule_packs(
        packs: tuple[tuple[str, str], ...], features) -> tuple[
            tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]:
    """Return all matched packs in deterministic relevance order and the capped prefix."""
    if (not isinstance(packs, tuple)
            or any(not isinstance(item, tuple) or len(item) != 2
                   or not all(isinstance(value, str) and value.strip() for value in item)
                   for item in packs)):
        raise ValueError("conditional rule packs must be ID/text pairs")
    pack_ids = [pack_id.strip().lower() for pack_id, _ in packs]
    if len(set(pack_ids)) != len(pack_ids):
        raise ValueError("conditional rule pack IDs must be unique")
    if set(pack_ids) - set(CONDITIONAL_RULE_PACK_IDS):
        raise ValueError("conditional rule pack ID is unsupported")
    normalized_features = {
        value.strip().lower() for value in features
        if isinstance(value, str) and value.strip()
    }
    order = {pack_id: index for index, pack_id in enumerate(CONDITIONAL_RULE_PACK_IDS)}
    ranked = []
    for pack_id, text in packs:
        normalized_id = pack_id.strip().lower()
        matched_features = _CONDITIONAL_RULE_PACK_FEATURES[normalized_id] & normalized_features
        if not matched_features:
            continue
        generic = normalized_id in {"combinational", "sequential"}
        ranked.append((generic, -len(matched_features), order[normalized_id],
                       (normalized_id, text)))
    matched = tuple(item[-1] for item in sorted(ranked))
    return matched, matched[:MAX_CONDITIONAL_RULE_PACKS]
