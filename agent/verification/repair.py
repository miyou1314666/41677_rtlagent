"""Admit a pure declaration repair only for bound candidate compilation evidence."""

import hashlib

from agent.tools.repair.declarations import (VERSION as DECLARATION_REPAIR_VERSION,
                                             DeclarationRepair, repair_declarations)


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
