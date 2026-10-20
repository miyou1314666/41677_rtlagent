"""Safe exact prompt measurements plus a conservative whole-call token estimate."""

from __future__ import annotations

import hashlib
import json


TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE = 128
TOKEN_ESTIMATOR = "utf8_bytes_plus_128_per_rendered_message"


class ContextBudgetExceeded(ValueError):
    """The rendered prompt exceeded a configured context budget."""

    def __init__(self, message: str, manifest: dict):
        super().__init__(message)
        self.manifest = manifest


def context_manifest(sections: list[tuple[str, str, str]], *, max_chars: int,
                     max_estimated_tokens: int | None = None,
                     reusable_prefix_sections: int = 0, token_counter=None) -> dict:
    """Measure exact transmitted text without retaining prompt content.

    ``sections`` entries are ``(role, stable_name, rendered_text)``. Their text
    must be the exact strings concatenated into the outgoing messages, including
    labels and separators, so section totals remain directly comparable across
    prompt revisions. An injected local counter measures the complete chat template;
    otherwise UTF-8 bytes plus message allowances remain a conservative fallback.
    ``reusable_prefix_sections`` identifies an
    exact leading section prefix; its content-free fingerprint measures structural
    reuse potential but never claims a provider cache hit.
    """
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if (max_estimated_tokens is not None
            and (not isinstance(max_estimated_tokens, int)
                 or isinstance(max_estimated_tokens, bool)
                 or max_estimated_tokens < 1)):
        raise ValueError("max_estimated_tokens must be a positive integer or None")
    if (not isinstance(reusable_prefix_sections, int)
            or isinstance(reusable_prefix_sections, bool)
            or reusable_prefix_sections < 0):
        raise ValueError("reusable_prefix_sections must be a nonnegative integer")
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
    if reusable_prefix_sections > len(records):
        raise ValueError("reusable_prefix_sections exceeds the section count")
    reusable_prefix = None
    if reusable_prefix_sections:
        prefix_entries = sections[:reusable_prefix_sections]
        prefix_messages = []
        for role in dict.fromkeys(role for role, _, _ in prefix_entries):
            prefix_messages.append({
                "role": role,
                "content": "".join(
                    text for entry_role, _, text in prefix_entries if entry_role == role),
            })
        encoded_prefix = json.dumps(
            prefix_messages, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        prefix_utf8_bytes = sum(
            len(text.encode("utf-8")) for _, _, text in prefix_entries)
        reusable_prefix = {
            "section_count": reusable_prefix_sections,
            "section_names": [name for _, name, _ in prefix_entries],
            "message_count": len(prefix_messages),
            "chars": sum(len(text) for _, _, text in prefix_entries),
            "utf8_bytes": prefix_utf8_bytes,
            "estimated_input_tokens": (
                prefix_utf8_bytes
                + TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE * len(prefix_messages)),
            "token_estimator": TOKEN_ESTIMATOR,
            "sha256": "sha256:" + hashlib.sha256(encoded_prefix).hexdigest(),
        }
    estimated_input_tokens = (total_utf8_bytes
                              + TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE * len(role_totals))
    token_measurement = None
    if token_counter is not None:
        rendered_messages = [
            {"role": role, "content": "".join(
                text for section_role, _, text in sections if section_role == role)}
            for role in role_totals]
        counted = token_counter.count(rendered_messages)
        if type(counted) is not int or counted < 1:
            raise ValueError("Tokenizer must return a positive integer")
        token_measurement = {**token_counter.metadata, "input_tokens": counted}
        estimated_input_tokens = counted + token_measurement["safety_margin_tokens"]
    over_char_budget = total_chars > max_chars
    over_token_budget = (max_estimated_tokens is not None
                         and estimated_input_tokens > max_estimated_tokens)
    return {
        "schema_version": 1,
        "measurement": "exact_rendered_message_content",
        "total_chars": total_chars,
        "total_utf8_bytes": total_utf8_bytes,
        "max_chars": max_chars,
        "remaining_chars": max(max_chars - total_chars, 0),
        "estimated_input_tokens": estimated_input_tokens,
        "token_estimator": (TOKEN_ESTIMATOR if token_counter is None
                            else "local_chat_template_plus_margin"),
        "token_measurement": token_measurement,
        "max_estimated_input_tokens": max_estimated_tokens,
        "remaining_estimated_input_tokens": (
            None if max_estimated_tokens is None else
            max(max_estimated_tokens - estimated_input_tokens, 0)),
        "over_char_budget": over_char_budget,
        "over_token_budget": over_token_budget,
        "over_budget": over_char_budget or over_token_budget,
        "reusable_prefix": reusable_prefix,
        "roles": role_totals,
        "sections": records,
    }


def enforce_context_budget(manifest: dict, message: str) -> None:
    """Raise with the retained measurement when a prompt is over budget."""
    if manifest.get("over_budget"):
        raise ContextBudgetExceeded(message, manifest)


def with_reported_usage(manifest: dict, *, tokens_in: int | None,
                        tokens_out: int | None,
                        cached_tokens_in: int | None = None,
                        cache_write_tokens_in: int | None = None) -> dict:
    """Return a copy enriched with provider-reported whole-call token usage."""
    estimate = manifest.get("estimated_input_tokens")
    return {
        **manifest,
        "reported_tokens_in": tokens_in,
        "reported_tokens_out": tokens_out,
        "reported_cached_tokens_in": cached_tokens_in,
        "reported_cache_write_tokens_in": cache_write_tokens_in,
        "reported_input_exceeds_estimate": (
            None if tokens_in is None or not isinstance(estimate, int)
            else tokens_in > estimate),
    }
