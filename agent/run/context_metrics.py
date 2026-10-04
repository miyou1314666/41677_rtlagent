"""Safe, deterministic measurements for exact model-facing prompt sections."""

from __future__ import annotations

import hashlib


class ContextBudgetExceeded(ValueError):
    """The rendered prompt exceeded its configured character budget."""

    def __init__(self, message: str, manifest: dict):
        super().__init__(message)
        self.manifest = manifest


def context_manifest(sections: list[tuple[str, str, str]], *, max_chars: int) -> dict:
    """Measure exact transmitted text without retaining prompt content.

    ``sections`` entries are ``(role, stable_name, rendered_text)``. Their text
    must be the exact strings concatenated into the outgoing messages, including
    labels and separators, so section totals remain directly comparable across
    prompt revisions.
    """
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    names: set[str] = set()
    records = []
    role_totals: dict[str, dict[str, int]] = {}
    for role, name, text in sections:
        if role not in ("system", "user"):
            raise ValueError("context section role must be system or user")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("context section names must be unique nonempty strings")
        if not isinstance(text, str):
            raise ValueError("context section text must be a string")
        names.add(name)
        chars = len(text)
        utf8_bytes = len(text.encode("utf-8"))
        totals = role_totals.setdefault(role, {"chars": 0, "utf8_bytes": 0})
        totals["chars"] += chars
        totals["utf8_bytes"] += utf8_bytes
        records.append({
            "name": name,
            "role": role,
            "chars": chars,
            "utf8_bytes": utf8_bytes,
            "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
    total_chars = sum(item["chars"] for item in records)
    total_utf8_bytes = sum(item["utf8_bytes"] for item in records)
    return {
        "schema_version": 1,
        "measurement": "exact_rendered_message_content",
        "total_chars": total_chars,
        "total_utf8_bytes": total_utf8_bytes,
        "max_chars": max_chars,
        "remaining_chars": max(max_chars - total_chars, 0),
        "over_budget": total_chars > max_chars,
        "roles": role_totals,
        "sections": records,
    }


def enforce_context_budget(manifest: dict, message: str) -> None:
    """Raise with the retained measurement when a prompt is over budget."""
    if manifest.get("over_budget"):
        raise ContextBudgetExceeded(message, manifest)


def with_reported_usage(manifest: dict, *, tokens_in: int | None,
                        tokens_out: int | None) -> dict:
    """Return a copy enriched with provider-reported whole-call token usage."""
    return {
        **manifest,
        "reported_tokens_in": tokens_in,
        "reported_tokens_out": tokens_out,
    }
