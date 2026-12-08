"""Test-only domain text inspection and explicit prompt-packing fixtures."""

import hashlib
import json
from pathlib import Path

from agent.context.runtime_skills import (DomainRule, DomainRuleMetadata,
                                          DomainRuleSelection, RuntimeSkill,
                                          RuntimeSkillCatalog)


def all_domain_texts(catalog=None):
    """Inspect every source for content audits; never used by the solver."""
    catalog = catalog or RuntimeSkillCatalog()
    return tuple((rule.id, catalog.load(rule.skill).model_instructions)
                 for rule in catalog.domain_metadata())


def selected_domain_texts(features, *, phase="generation", catalog=None):
    return (catalog or RuntimeSkillCatalog()).retrieve(features, phase=phase).project()[1]


def rule_selection(pairs, features, *, required=(), dependencies=None, phase="generation"):
    """State a retrieval result independently of production routing for packing tests."""
    rules = []
    for identifier, text in pairs:
        name = "rtl-fixture-" + identifier.replace("_", "-")
        metadata = DomainRuleMetadata(identifier, name, ("test_fixture",), (), (),
                                      tuple((dependencies or {}).get(identifier, ())),
                                      ("generation", "repair"), 0, identifier in required)
        skill = RuntimeSkill(name, Path("test-fixtures") / name / "SKILL.md",
                             hashlib.sha256(text.encode()).hexdigest(), text)
        rules.append(DomainRule(metadata, skill))
    return DomainRuleSelection(
        hashlib.sha256(json.dumps(pairs).encode()).hexdigest(), tuple(sorted(set(features))), phase,
        tuple(identifier for identifier, _ in pairs if identifier not in required),
        tuple(required), tuple(rules))
