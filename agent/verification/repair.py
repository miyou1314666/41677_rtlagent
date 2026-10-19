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
    # The bounded primary message is not the complete compiler inventory.
    # Reuse retained, source-bound issues without reopening mutable log files.
    source_hash = hashlib.sha256(source.encode()).hexdigest()
    diagnostics = [observation.get('diagnostic', {}).get('summary', '')]
    for issue in observation.get('issues', []):
        if (isinstance(issue, dict) and issue.get('owner') == 'candidate'
                and issue.get('kind') == 'rtl_diagnostic'
                and issue.get('source_sha256') == source_hash
                and isinstance(issue.get('summary'), str)):
            diagnostics.append(issue['summary'])
    return repair_declarations(source, '\n'.join(dict.fromkeys(diagnostics)), top=top)
