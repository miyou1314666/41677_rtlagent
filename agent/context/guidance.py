"""Compact model-facing views of archived runtime guidance."""

from __future__ import annotations

import json


def slang_diagnostic_key(record: dict) -> str:
    """Identify a diagnostic in its immutable candidate source, without display IDs."""
    return json.dumps([record.get(field) for field in
                       ("source_sha256", "code", "offset", "message")],
                      ensure_ascii=False, separators=(",", ":"))


def vivado_diagnostic_key(record: dict) -> str:
    """Keep the native diagnostic identity through projection and display ordering."""
    return json.dumps([record.get(field) for field in
                       ("source_sha256", "stage", "diagnostic_codes", "message", "location")],
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))


DEFAULT_GUIDANCE_CONTEXT_CHARS = 4_000

_DESIGN_FIELDS = (
    "applies_to_requirement_ids",
    "design_decision",
    "invariants",
    "preconditions",
    "avoid_when",
    "limitations",
)
_ERROR_FIELDS = (
    "applies_to_requirement_ids",
    "preservation_scope",
    "supported_cause",
    "corrective_actions",
    "applicability",
    "counterindications",
    "limitations",
)


def _project_item(item: dict) -> dict:
    if "design_decision" in item:
        fields = _DESIGN_FIELDS
    elif "supported_cause" in item:
        fields = _ERROR_FIELDS
    else:
        raise ValueError("Guidance item has no design decision or supported cause")
    return {field: item[field] for field in fields
            if field in item and item[field] not in (None, "", [])}


def model_guidance_items(items: list[dict]) -> list[dict]:
    """Return only the task-facing decisions needed by generation or repair."""
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("guidance items must be a list of objects")
    return [_project_item(item) for item in items]


def model_guidance_view(guidance: dict) -> list[dict]:
    """Project a full archived guidance record into its compact prompt payload."""
    if not isinstance(guidance, dict):
        raise ValueError("guidance must be an object")
    return model_guidance_items(guidance.get("guidance", []))


def model_guidance_chars(items: list[dict]) -> int:
    """Measure the exact compact JSON payload used in the model prompt."""
    return len(json.dumps(model_guidance_items(items), ensure_ascii=False,
                          separators=(",", ":")))


def select_guidance_prefix(items: list[dict], *, max_items: int,
                           max_context_chars: int) -> list[dict]:
    """Keep the highest-ranked prefix that fits both retrieval budgets."""
    if max_items < 0:
        raise ValueError("max_items must not be negative")
    if max_context_chars < 1:
        raise ValueError("max_context_chars must be positive")
    selected = []
    for item in items:
        if len(selected) >= max_items:
            break
        candidate = [*selected, item]
        if model_guidance_chars(candidate) > max_context_chars:
            break
        selected.append(item)
    return selected
