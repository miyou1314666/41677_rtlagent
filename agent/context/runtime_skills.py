"""Load phase instructions and retrieve only relevant competition domain Skills."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re


RUNTIME_SKILL_IDS = (
    "rtl-solving-workflow", "rtl-run-initialization", "rtl-problem-decomposition",
    "rtl-design-memory-retrieval", "rtl-candidate-generation", "rtl-static-check",
    "rtl-vivado-verification", "rtl-error-memory-retrieval", "rtl-candidate-repair",
    "rtl-candidate-selection", "rtl-experience-extraction", "rtl-experience-promotion",
)
MODEL_EXECUTION_SKILL_IDS = frozenset({
    "rtl-candidate-generation", "rtl-candidate-repair",
})
_NAME = re.compile(r"rtl-[a-z0-9]+(?:-[a-z0-9]+)*")
_RULE_ID = re.compile(r"[a-z][a-z0-9_]*")
_PHASES = frozenset({"generation", "repair"})


@dataclass(frozen=True)
class RuntimeSkill:
    """An immutable full-file identity and its model-facing instructions."""

    name: str
    path: Path
    sha256: str
    model_instructions: str

    def identity(self) -> dict[str, str]:
        return {"name": self.name, "sha256": self.sha256,
                "path": f"skill/{self.name}/SKILL.md"}


@dataclass(frozen=True)
class DomainRuleMetadata:
    """Small, content-free routing data; reading this never reads a Skill body."""

    id: str
    skill: str
    any_features: tuple[str, ...]
    all_features: tuple[str, ...]
    none_features: tuple[str, ...]
    requires: tuple[str, ...]
    phases: tuple[str, ...]
    priority: int
    required: bool

    def matches(self, features: frozenset[str], phase: str) -> bool:
        return (phase in self.phases
                and (not self.any_features or bool(features.intersection(self.any_features)))
                and features.issuperset(self.all_features)
                and not features.intersection(self.none_features))


@dataclass(frozen=True)
class DomainRule:
    metadata: DomainRuleMetadata
    skill: RuntimeSkill


@dataclass(frozen=True)
class DomainRuleSelection:
    """Retrieved bodies and ranked roots, shared unchanged by prompt packing.

    Dependencies render before their consumers. Dropping a root drops only its
    now-unused dependencies; a dependency still needed by another root survives.
    """

    catalog_sha256: str
    features: tuple[str, ...]
    phase: str
    roots: tuple[str, ...]
    required_ids: tuple[str, ...]
    rules: tuple[DomainRule, ...]

    def closure(self, roots: tuple[str, ...]) -> frozenset[str]:
        by_id = {rule.metadata.id: rule for rule in self.rules}
        included = set()

        def include(identifier):
            if identifier in included:
                return
            if identifier not in by_id:
                raise ValueError("Domain Skill selection has an unavailable dependency")
            included.add(identifier)
            for dependency in by_id[identifier].metadata.requires:
                include(dependency)

        for identifier in roots:
            include(identifier)
        return frozenset(included)

    def project(self, roots: tuple[str, ...] | None = None):
        roots = self.roots if roots is None else roots
        if len(set(roots)) != len(roots) or not set(roots).issubset(self.roots):
            raise ValueError("Domain Skill roots do not belong to this retrieval")
        required = self.closure(self.required_ids)
        included = required | self.closure(roots)
        pairs = tuple((rule.metadata.id, rule.skill.model_instructions)
                      for rule in self.rules if rule.metadata.id in included)
        return (tuple(pair for pair in pairs if pair[0] in required),
                tuple(pair for pair in pairs if pair[0] not in required))

    def audit(self, roots: tuple[str, ...]) -> dict:
        required, selected = self.project(roots)
        projected = {identifier for identifier, _ in (*required, *selected)}
        matched = frozenset((*self.required_ids, *self.roots))
        return {
            "catalog_sha256": self.catalog_sha256,
            "query_features": list(self.features),
            "phase": self.phase,
            "matched_ids": [*self.required_ids, *self.roots],
            "loaded_ids": [rule.metadata.id for rule in self.rules],
            "projected_ids": [identifier for identifier, _ in (*required, *selected)],
            "omitted": [{"id": rule.metadata.id, "reason": "context_budget"}
                        for rule in self.rules if rule.metadata.id not in projected],
            "sources": [{"id": rule.metadata.id, **rule.skill.identity(),
                         "relevance": "feature_match" if rule.metadata.id in matched else "dependency",
                         "requires": list(rule.metadata.requires)} for rule in self.rules],
        }


def select_model_instructions(skill: RuntimeSkill, problem: dict, *,
                              prompt: str, interface: str,
                              observation: dict | None = None) -> tuple[str, dict]:
    """Project the phase contract; conditional knowledge has its own retrieval."""
    text = skill.model_instructions
    return text, {"policy": "phase-core-v2", "reason": "phase_contract",
                  "omitted_rules": [], "full_chars": len(text),
                  "selected_chars": len(text),
                  "selected_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


class RuntimeSkillCatalog:
    """Explicit phase allowlist and a versioned, fixed domain routing catalog."""

    def __init__(self, root: Path | None = None):
        self.root = (Path(root) if root else
                     Path(__file__).resolve().parents[2] / "skill").resolve()
        self._loaded: dict[str, RuntimeSkill] = {}
        self._domain_metadata: tuple[DomainRuleMetadata, ...] | None = None
        self._catalog_sha256 = ""

    def _path(self, name: str) -> Path:
        path = (self.root / name / "SKILL.md").resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise ValueError(f"Runtime Skill is missing or outside its root: {name}")
        return path

    def domain_metadata(self) -> tuple[DomainRuleMetadata, ...]:
        """Read only the JSON routing index, never any domain Skill body."""
        if self._domain_metadata is not None:
            return self._domain_metadata
        path = (self.root / "domain-skills.json").resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Domain Skill catalog is outside its root")
        try:
            data = path.read_bytes()
        except OSError as error:
            raise ValueError("Domain Skill catalog is missing or unreadable") from error
        if len(data) > 128_000:
            raise ValueError("Domain Skill catalog is unexpectedly large")
        try:
            catalog = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Domain Skill catalog is not valid UTF-8 JSON") from error
        if (not isinstance(catalog, dict) or set(catalog) != {"schema_version", "rules"}
                or type(catalog["schema_version"]) is not int
                or catalog["schema_version"] != 1 or not isinstance(catalog["rules"], list)):
            raise ValueError("Invalid domain Skill catalog")
        rules = []
        allowed = {"id", "skill", "any_features", "all_features", "none_features",
                   "requires", "phases", "priority", "required"}

        def strings(item, key, default=()):
            values = item.get(key, list(default))
            if (not isinstance(values, list)
                    or any(not isinstance(value, str) or not _RULE_ID.fullmatch(value)
                           for value in values)
                    or len(set(values)) != len(values)):
                raise ValueError(f"Invalid domain Skill metadata list: {key}")
            return tuple(values)

        for item in catalog["rules"]:
            if not isinstance(item, dict) or set(item) - allowed:
                raise ValueError("Unsupported domain Skill metadata")
            identifier, name = item.get("id"), item.get("skill")
            if (not isinstance(identifier, str) or not _RULE_ID.fullmatch(identifier)
                    or not isinstance(name, str) or not _NAME.fullmatch(name)
                    or len(name) >= 64 or name in RUNTIME_SKILL_IDS):
                raise ValueError("Invalid domain Skill identity")
            priority = item.get("priority", 100)
            required = item.get("required", False)
            if type(priority) is not int or priority < 0 or not isinstance(required, bool):
                raise ValueError("Invalid domain Skill priority or required flag")
            any_features, all_features = strings(item, "any_features"), strings(item, "all_features")
            if not (any_features or all_features):
                raise ValueError("Domain Skills need an explicit relevance condition")
            phases = strings(item, "phases", ("generation", "repair"))
            if not phases or not set(phases).issubset(_PHASES):
                raise ValueError("Unsupported domain Skill phase")
            rules.append(DomainRuleMetadata(
                identifier, name, any_features, all_features, strings(item, "none_features"),
                strings(item, "requires"), phases, priority, required))
        if (len({rule.id for rule in rules}) != len(rules)
                or len({rule.skill for rule in rules}) != len(rules)):
            raise ValueError("Domain Skill identities must be unique")
        by_id = {rule.id: rule for rule in rules}
        visiting, visited = set(), set()

        def visit(identifier):
            if identifier not in by_id:
                raise ValueError("Unknown domain Skill dependency")
            if identifier in visiting:
                raise ValueError("Cyclic domain Skill dependency")
            if identifier in visited:
                return
            visiting.add(identifier)
            for dependency in by_id[identifier].requires:
                if not set(by_id[identifier].phases).issubset(
                        by_id[dependency].phases if dependency in by_id else ()):
                    raise ValueError("Domain Skill dependency has incompatible phases")
                visit(dependency)
            visiting.remove(identifier)
            visited.add(identifier)

        for rule in rules:
            visit(rule.id)
        self._domain_metadata = tuple(rules)
        self._catalog_sha256 = hashlib.sha256(data).hexdigest()
        return self._domain_metadata

    def load(self, name: str) -> RuntimeSkill:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError(f"Unknown competition runtime Skill: {name}")
        domain = name not in RUNTIME_SKILL_IDS
        if domain and name not in {rule.skill for rule in self.domain_metadata()}:
            raise ValueError(f"Unknown competition runtime Skill: {name}")
        if name in self._loaded:
            return self._loaded[name]
        path = self._path(name)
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
        instructions = (self._model_sections(name, text)
                        if domain or name in MODEL_EXECUTION_SKILL_IDS else "")
        skill = RuntimeSkill(name, path, hashlib.sha256(data).hexdigest(), instructions)
        self._loaded[name] = skill
        return skill

    @staticmethod
    def _model_sections(name: str, text: str) -> str:
        headings = [(match.group(1).strip(), match.start()) for match in re.finditer(
            r"(?m)^##[ \t]+(.+?)[ \t]*$", text)]
        models = [(i, pos) for i, (title, pos) in enumerate(headings)
                  if title == "Model Instructions"]
        maintenance = [(i, pos) for i, (title, pos) in enumerate(headings)
                       if title == "Maintainer Reference"]
        if (len(models) != 1 or len(maintenance) != 1
                or maintenance[0][0] != models[0][0] + 1):
            raise ValueError(f"Runtime Skill needs ordered Model Instructions and Maintainer Reference: {name}")
        start = text.find("\n", models[0][1])
        instructions = text[start + 1:maintenance[0][1]].strip()
        if start < 0 or not instructions:
            raise ValueError(f"Runtime Skill Model Instructions are empty: {name}")
        return instructions + "\n"

    def retrieve(self, features, *, phase: str) -> DomainRuleSelection:
        """Match cheap metadata first, then read each relevant body at most once."""
        if phase not in _PHASES:
            raise ValueError("Unsupported domain Skill retrieval phase")
        if (not isinstance(features, (list, tuple, set, frozenset))
                or any(not isinstance(value, str) or not value.strip() for value in features)):
            raise ValueError("Domain Skill retrieval features must be nonempty strings")
        normalized = frozenset(value.strip().lower() for value in features)
        metadata = self.domain_metadata()
        by_id = {rule.id: rule for rule in metadata}
        ranked = sorted(
            ((rule.priority, -len(normalized.intersection((*rule.any_features, *rule.all_features))),
              index, rule) for index, rule in enumerate(metadata)
             if rule.matches(normalized, phase)),
            key=lambda entry: entry[:3])
        matched = [entry[3] for entry in ranked]
        required = tuple(rule.id for rule in matched if rule.required)
        roots = tuple(rule.id for rule in matched if not rule.required)
        ordered, visited = [], set()

        def include(identifier):
            if identifier in visited:
                return
            rule = by_id[identifier]
            if phase not in rule.phases or normalized.intersection(rule.none_features):
                raise ValueError("Matched domain Skill has an inapplicable dependency")
            for dependency in rule.requires:
                include(dependency)
            visited.add(identifier)
            ordered.append(DomainRule(rule, self.load(rule.skill)))

        for identifier in (*required, *roots):
            include(identifier)
        return DomainRuleSelection(self._catalog_sha256, tuple(sorted(normalized)), phase,
                                   roots, required, tuple(ordered))
