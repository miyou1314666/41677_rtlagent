"""Admit bounded host repairs only for source-bound candidate evidence."""

import hashlib

from agent.tools.repair.declarations import (VERSION as DECLARATION_REPAIR_VERSION,
                                             DeclarationRepair, repair_declarations)
from agent.tools.repair.literals import (VERSION as LITERAL_REPAIR_VERSION,
                                         LiteralRepair,
                                         repair_negative_decimal_literals)


def repair_candidate_declarations(source: str, observation: dict, *, top: str) -> DeclarationRepair:
    cause = observation.get('cause', {})
    admitted = (observation.get('outcome') == 'failed'
                and cause.get('owner') == 'candidate'
                and cause.get('actionable') and cause.get('retryable')
                and observation.get('candidate_hash') ==
                'sha256:' + hashlib.sha256(source.encode()).hexdigest()
                and any(stage.get('name') == 'compile' and stage.get('outcome') == 'failed'
                        for stage in observation.get('stages', [])))
    if not admitted:
        return DeclarationRepair(reason='not bound, actionable candidate compilation evidence')
    return repair_declarations(source, observation.get('diagnostic', {}).get('summary', ''), top=top)


def repair_candidate_literals(source: str, observation: dict) -> LiteralRepair:
    """Admit lexical repair only after a hash-bound candidate source failure."""
    cause = observation.get('cause', {})
    failed_gates = [gate for gate in observation.get('gates', [])
                    if gate.get('status') == 'failed']
    has_source_failure = any(
        gate.get('name') == 'slang'
        or gate.get('diagnostic_code') == 'FODEX-STATIC-NEGATIVE-LITERAL-001'
        for gate in failed_gates)
    admitted = (observation.get('status') == 'failed'
                and cause.get('owner') == 'candidate'
                and cause.get('actionable') and cause.get('retryable')
                and observation.get('candidate_hash') ==
                'sha256:' + hashlib.sha256(source.encode()).hexdigest()
                and has_source_failure)
    if not admitted:
        return LiteralRepair(reason='not bound, actionable candidate static evidence')
    return repair_negative_decimal_literals(source)
