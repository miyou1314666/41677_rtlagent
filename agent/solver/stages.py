"""Structured handoffs for the competition runtime Skill stages."""

import hashlib
import json
import re

from agent.context.guidance import (DEFAULT_GUIDANCE_CONTEXT_CHARS,
                                    select_guidance_prefix, slang_diagnostic_key,
                                    vivado_diagnostic_key)
from agent.context.problem import focused_requirement_ids
from agent.solver.requirements import source_requirements
from agent.verification.rtl import code_tokens, interface_ports


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


_IDENT = r"[A-Za-z_][A-Za-z0-9_$]*"
_NAMED_MODULE_PREFIX = (
    r"\b(?:module\s+named|"
    r"(?:implement|design|write)\s+(?:(?:a|the)\s+)?module(?:\s+named)?)"
)


def _named_module(source: str, clean: str) -> str | None:
    """Read one prose top name without losing a quoted identifier."""
    inferred = None
    for prefix in re.finditer(_NAMED_MODULE_PREFIX, clean, re.I):
        suffix = source[prefix.end():]
        explicit = bool(re.search(r"\bnamed$", prefix[0], re.I))
        if not explicit:
            # A lifetime on an inline declaration is not the declared name.
            suffix = re.sub(r"^\s+(?:automatic|static)\b", "", suffix, count=1)
        match = re.match(
            rf"\s+(?:\"({_IDENT})\"|'({_IDENT})'|`({_IDENT})`?|({_IDENT}))",
            suffix,
        )
        if match is None:
            continue
        name = next(value for value in match.groups() if value is not None)
        if explicit or any(match[index] is not None for index in (1, 2, 3)):
            return name
        # A bare name in an imperative needs its own sentence/header boundary.
        # In "implement a module with the following interface", 'with' has no
        # such boundary and cannot become the top merely by following 'module'.
        if inferred is None and re.match(
                r"\s*(?:[.,:;(#]|$|(?:with|that)\b)", suffix[match.end():], re.I):
            inferred = name
    return inferred


def _interface(prompt: str, interface: str) -> tuple[
        str | None, str, list[dict], bool]:
    source = interface if interface.strip() else prompt
    basis = "explicit" if interface.strip() else "inferred"
    clean = code_tokens(source)
    named = _named_module(source, clean)
    declared = re.findall(
        r"\bmodule\s+(?:(?:automatic|static)\s+)?(?!named\b)"
        r"([A-Za-z_][A-Za-z0-9_$]*)\s*(?=[;#(])", clean, re.I)
    candidates = list(dict.fromkeys([
        *([named] if named else []), *declared,
    ]))
    if not candidates:
        return None, "missing", [], False
    # Interface support cannot change an explicitly named or first declared top.
    # A parseable helper is never a fallback for an unsupported top declaration.
    top = candidates[0]
    parsed = interface_ports(source, top)
    if parsed is None:
        return top, basis, [], False
    ports = []
    for name, port in parsed.items():
        role = ("clock" if name in ("clk", "clock") else
                "reset" if "reset" in name or name.startswith("rst") else "data")
        width = ("1" if port.packed_range is None else
                 f"[{port.packed_range[0]}:{port.packed_range[1]}]")
        ports.append({"name": name, "direction": port.direction,
                      "width": width, "signed": port.signed,
                      "role": role, "basis": basis})
    return top, basis, ports, True


_NEGATION_WORDS = {"no", "not", "without", "avoid", "avoids", "avoiding", "never",
                   "neither"}
_NEGATION_SCOPE_WORDS = {
    "a", "an", "the", "any", "all", "and", "or", "nor", "to", "be", "with",
    "clock", "clocked", "clocks", "reset", "resets", "state", "states", "cycle",
    "cycles", "latency", "latencies", "pipeline", "pipelined", "pipelining",
    "latch", "latches", "storage", "logic", "sequential", "combinational",
    "use", "uses", "using", "used", "add", "adds", "adding", "port", "ports",
    "infer", "infers", "inferred", "include",
    "includes", "included", "require", "requires", "required", "need", "needs",
    "implement", "implements", "implemented", "implementing",
    "needed", "have", "has", "having", "is", "are",
    "registered", "register", "registers", "rising", "falling", "edge", "edges",
    "bitwise", "logical", "logical-and", "logical-or", "concatenation",
    "concatenate", "concatenated", "packing", "bit", "vector", "operators",
    "operator", "operation", "operations", "counter", "counters", "count",
    "memory", "memories", "ram", "rom", "fifo", "fsm", "machine",
    "parameter", "parameters", "parameterized", "saturating", "saturated",
    "modulo", "modulus", "remainder", "absolute", "value", "handshake",
    "serial", "transmitter", "retry", "retries", "controller", "temporal",
    "sequence", "detector", "detectors", "handshakes", "fifos", "payload",
    "transform", "transforms", "of", "signed", "unsigned",
}
_LINE_CONTINUATION_WORDS = _NEGATION_WORDS | {
    "use", "uses", "using", "infer", "include", "require", "need", "be",
    "a", "an", "the", "any", "all", "and", "or", "nor", "to", "with",
}


def _negated_feature_occurrence(text: str, start: int, end: int) -> bool:
    """Recognize bounded natural-language denial without masking later clauses."""
    prefix = text[:start]
    clause = re.split(r"[.;:!?]|\b(?:but|however|except|instead)\b", prefix)[-1]
    # “不要使用”后面即使换行，接着列出的操作也可能仍然是被禁止的。
    # 但下一行如果开始讲另一条需求，就不能继续套用前面的“不要”。
    # 下面只处理能识别的续句写法，不能理解所有句式。
    lines = clause.splitlines(keepends=True)
    if clause.endswith(("\r", "\n")):
        lines.append("")
    clause = ""
    for line in lines:
        words_before = re.findall(r"[a-z]+(?:-[a-z]+)?", clause)
        continues = (not clause or clause.rstrip().endswith(",")
                     or (words_before and words_before[-1] in _LINE_CONTINUATION_WORDS)
                     or re.match(r"\s*(?:and|or|nor)\b", line))
        clause = clause + line if continues else line
    words = re.findall(r"[a-z]+(?:-[a-z]+)?", clause)
    for index in range(len(words) - 1, -1, -1):
        if words[index] not in _NEGATION_WORDS:
            continue
        intervening = words[index + 1:]
        if len(intervening) <= 12 and all(
                word in _NEGATION_SCOPE_WORDS for word in intervening):
            return True
        break
    if prefix.endswith("non-"):
        return True
    suffix = text[end:end + 80]
    return bool(re.match(
        r"\s*(?:-|\bis\s+|\bare\s+|\bshould\s+be\s+|\bmust\s+be\s+)"
        r"(?:not\s+)?(?:free|unused|unneeded|unnecessary|absent|not\s+required)\b",
        suffix))


def _has_affirmed_feature(text: str, *patterns: str) -> bool:
    return any(
        not _negated_feature_occurrence(text, match.start(), match.end())
        for pattern in patterns
        for match in re.finditer(pattern, text)
    )


_LATCH_INTENT = r"(?:implement|design|infer|require|use)\s+(?:(?:a|an)\s+)?"
_LATCH_WIDTH = (r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|"
                r"sixteen|thirty-two|sixty-four)[ -]bits?")
_LATCH_MODIFIERS = r"(?:(?:active[- ](?:high|low)|" + _LATCH_WIDTH + r")\s+){0,2}"
_LATCH_BODY = (r"(?:(?:transparent\s+)?(?:d|sr|jk|transparent|level[- ]sensitive)\s+"
               r"(?:" + _LATCH_WIDTH + r"\s+)?latch(?:es)?|"
               r"level[- ]sensitive\s+storage)")
_LATCH_REQUIREMENT = (r"\b(?:" + _LATCH_INTENT + _LATCH_MODIFIERS
                      + r"(?:" + _LATCH_BODY + r"|latch(?:es)?)|"
                      + _LATCH_MODIFIERS + _LATCH_BODY + r")\b")


_SAMPLE_WINDOW_PATTERNS = (
    r"\b(?:moving|sliding)(?:\s+|-)window\b",
    r"\b(?:maintain|retain|keep|stor)\w*\b[^.;:!?]{0,100}"
    r"\b(?:most\s+recent|last)\b[^.;:!?]{0,100}\b(?:samples?|values?)\b",
)


# 拆题和查经验使用同一套判断规则，例如都不能把“不要时钟”当成“需要时钟”。
_FEATURE_PATTERNS = {
    "sequential": (r"\bposedge\b", r"\bnegedge\b", r"\bclock(?:s|ed|ing)?\b",
                   r"\bclk\b", r"\balways_ff\b", r"\bsequential\b",
                   r"\b(?:rising|falling)(?:\s+|-)edge\b",
                   r"\bregister(?:s|ed)?\b",
                   r"\b(?:synchronous|asynchronous)(?:\s+|-)\b(?:reset|rst)\b"),
    "combinational": (r"\bassign\b", r"\bcombinational(?:ly)?\b", r"\balways_comb\b",
                      r"\btruth\s+table\b", r"\bbitwise\b", r"\blogical(?:\s+|-)(?:or|and)\b",
                      r"\bcomputes?\b", r"\binverse\s*\(not\)"),
    "reset": (r"\breset\b", r"\brst\b"),
    "counter": (r"\b(?:counter|count)\b",),
    "pipeline": (r"\bpipeline(?:d|s|ing)?\b", r"\blatenc(?:y|ies)\b"),
    "handshake": (
        r"\bvalid\b[^.;:!?]{0,80}\bready\b",
        r"\bready\b[^.;:!?]{0,80}\bvalid\b",
        r"\b(?:valid|ready)\s+handshake\b",
        r"\bhandshake\b", r"\bbackpressure\b"),
    "elastic_buffer": (
        r"\belastic(?:\s+|-)buffer\b",
        r"\bone(?:\s+|-)entry\b[^.;:!?]{0,100}\b(?:ready|valid)\b",
        r"\bready\s*/\s*valid\b[^.;:!?]{0,100}\bone(?:\s+|-)entry\b"),
    "two_entry_fifo": (
        r"\btwo(?:\s+|-)entry\b[^.;:!?]{0,120}\bfifo\b",
        r"\bfifo\b[^.;:!?]{0,120}\btwo(?:\s+|-)entry\b"),
    "fifo_storage": (r"\bfifo\b", r"\bfirst(?:\s+|-)in(?:\s+|-)first(?:\s+|-)out\b"),
    "sample_window": _SAMPLE_WINDOW_PATTERNS,
    "sample_history": (*_SAMPLE_WINDOW_PATTERNS, r"\bfir\b",
                       r"\bfinite(?:\s+|-)impulse(?:\s+|-)response\b",
                       r"\b(?:sample|tap)\s+history\b"),
    "vector_bitwise_logic": (r"\bbitwise\b",),
    "scalar_logical_logic": (r"\blogical(?:\s+|-)(?:or|and)\b",),
    "vector_packing": (r"\bconcatenat\w*\b", r"\bupper\s+half\b",
                       r"\blower\s+half\b", r"\bbit\s+packing\b",
                       r"\bappend(?:s|ed|ing)?\s+(?:(?:one|a|another|the|current|input|new)\s+){0,2}(?:nibble|byte|field|symbol)s?\b",
                       r"\b(?:pack|unpack)(?:ed|ing|s)?\s+"
                       r"(?:(?:the|each|all|sorted|ranked|signed|unsigned|output|result)\s+){0,3}"
                       r"(?:bits?|fields?|values?|lanes?|indices|indexes|results?)\b"),
    "bit_permutation": (r"\brotat(?:e|es|ed|ing|ion|ions)\b",),
    "indexed_bit_roles": (
        r"\b[a-z][a-z0-9_]*\[\s*\d+\s*\]\s+"
        r"(?:sticks?\s+on|indicates?|reports?|is\s+(?:set|asserted)\s+(?:when|on))\b",),
    "serial_capture": (
        r"\bcaptur(?:e|es|ed|ing)\s+"
        r"(?:(?:an?|the|one|current|incoming|accepted|sampled|complete)\s+|"
        r"(?:\d+|[a-z]+(?:-[a-z]+)*)[ -]?bits?\s+|"
        r"(?:msb|lsb)(?:\s+|-)first\s+){0,5}"
        r"serial\s+(?:bits?|words?|inputs?|data|streams?)\b",
        r"\b(?:receiv|collect|assembl)\w*\b[^.;:!?]{0,80}"
        r"\bserial\s+(?:bits?|words?|inputs?|data|streams?)\b",
        r"\bserial(?:\s+|-)to(?:\s+|-)parallel\b",
        # Ordered bit acquisition also describes a receiver without naming a
        # protocol or saying "serial". Keep acquisition and order in one clause;
        # parallel word capture followed by transmission is not this operation.
        r"\b(?:captur|sampl|receiv)(?:e|es|ing)\s+"
        r"(?!(?:parallel|simultaneous)\b)"
        r"(?:\d+|[a-z][a-z0-9_]*)\s+"
        r"(?:(?!(?:parallel|simultaneous)\b)[a-z][a-z0-9_]*\s+){0,2}"
        r"bits?\s*,?\s*(?:in\s+)?"
        r"(?:msb|lsb|(?:most|least)[ -]significant[ -]bit)[ -]first\b",
        # The pronoun binds the appended value to this single-bit sample,
        # rather than combining unrelated capture and storage descriptions.
        r"\b(?:captur|sampl|receiv)(?:e|es|ing)\s+(?:one|a|single)\s+"
        r"(?:[a-z][a-z0-9_]*\s+)?bit\s+"
        r"(?:from\s+[a-z][a-z0-9_]*\s+)?"
        r"(?:on\s+(?:each|every)\s+(?:(?:enabled|rising|falling|clock)\s+){0,3}"
        r"(?:edge|cycle)\s+)?"
        r"and\s+append\s+(?:it|that\s+bit|the\s+sample)\s+to\s+"
        r"(?:the\s+)?(?:(?:pending|partial|received|assembled)\s+)?word\b"),
    "integer_division": (
        r"\b(?:signed|unsigned)\s+(?:integer\s+)?div(?:ision|ider)\b",
        r"\binteger\s+div(?:ision|ider)\b", r"\bdivision\s+engine\b",
        r"\bquotient\s*(?:/|and)\s*remainder\b"),
    "nearest_even_rounding": (
        r"\bnearest(?:\s+|-)even(?:\s+rounding)?\b",
        r"\bties?(?:\s+|-)to(?:\s+|-)even\b"),
    "level_sensitive_storage": (_LATCH_REQUIREMENT,),
    "arithmetic_signedness": (
        r"\bsigned\b", r"\bunsigned\b", r"\barithmetic\b",
        r"\b(?:sign|zero)(?:\s+|-)exten(?:d|ds|ded|sion)\b",
        r"\b(?:overflow|underflow|truncat(?:e|es|ed|ion)|operand\s+width)\b"),
    "saturating_arithmetic": (r"\bsaturat(?:e|es|ed|ing|ion)\b",
                              r"\bclamp(?:s|ed|ing)?\b"),
    "modulo_arithmetic": (r"\bmodulo\b", r"\bmodulus\b", r"\bremainder\b",
                          r"\bmod\d+(?:_|-|\b)"),
    "twos_complement_absolute": (
        r"\babsolute(?:\s+value)?\b",
        r"\btwo(?:'s|s)?(?:\s+|-)complement\b.{0,80}\bmagnitude\b",
        r"\bmagnitude\b.{0,80}\btwo(?:'s|s)?(?:\s+|-)complement\b"),
    "counter_rollover": (
        r"\b(?:implement|design|create|make|build)\b[^.;:!?]{0,120}\bcounters?\b",
        r"\b(?:contains?|consists?\s+of)\b[^.;:!?]{0,120}\bcounters?\b",
        r"\bcounters?\b[^.;:!?]{0,160}"
        r"\b(?:increment(?:s|ed|ing)?|decrement(?:s|ed|ing)?|wrap(?:s|ped|ping)?|"
        r"roll(?:s|ed|ing)?(?:\s+over)?|terminal(?:\s+count)?|"
        r"maximum|minimum|saturat(?:e|es|ed|ing|ion))\b",
        r"\b(?:increment(?:s|ed|ing)?|decrement(?:s|ed|ing)?|wrap(?:s|ped|ping)?|"
        r"roll(?:s|ed|ing)?(?:\s+over)?|terminal(?:\s+count)?|"
        r"maximum|minimum|saturat(?:e|es|ed|ing|ion))\b[^.;:!?]{0,160}\bcounters?\b",
        r"\b(?:up|down)\s+counters?\b",
        r"\bterminal\s+count\b",
        r"\broll(?:s|ed|ing)?(?:\s+over|over)\b",
        r"\b(?:increment|decrement)(?:s|ed|ing)?\s+(?:the\s+)?count\b",
        r"\bcount\s+(?:is\s+)?(?:incremented|decremented)\b",
        r"\bcount(?:s|ed|ing)?\s+(?:up|down)\b",
        r"\bcount(?:s|ed|ing)?\s+(?:from|through|to)\s+"
        r"(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"(?:\d+)?'[s]?[bdho][0-9a-f_xz]+)\b",
        r"\bcount(?:s|ed|ing)?\s+for\s+(?:exactly\s+)?"
        r"[^.;!?]{0,160}\b(?:clock\s+)?cycles?\b",
        r"计数器", r"回卷"),
    "memory": (r"\bmemor(?:y|ies)\b", r"\bram\b", r"\brom\b",
               r"\bregister(?:\s+|-)file\b", r"\bfifo\b"),
    "memory_parameter": (
        r"\b(?:ram|rom|register(?:\s+|-)file)\b",
        r"\b\d+\s*[x×]\s*\d+(?:\s*-\s*)?(?:bit\s+)?memor(?:y|ies)\b",
        r"\bmemor(?:y|ies)\b[^.;!?]{0,120}"
        r"\b(?:address(?:es|ed|ing)?|read(?:s|ing)?|writ(?:e|es|ing|ten)|"
        r"depth|collision|ports?|\d+\s+(?:words?|locations?|entries))\b",
        r"\b(?:address(?:es|ed|ing)?|read(?:s|ing)?|writ(?:e|es|ing|ten)|"
        r"depth|collision|ports?)\b[^.;!?]{0,120}\bmemor(?:y|ies)\b"),
    "finite_state_machine": (r"\bfsm\b", r"\bfinite(?:\s+|-)state(?:\s+|-)machine\b",
                             r"\bstate(?:\s+|-)machine\b",
                             r"\bmachine\s+with\s+(?:named\s+)?states\s+"
                             r"[a-z][a-z0-9_]*\s*(?:\.\.|,|through\b|to\b)\s*[a-z][a-z0-9_]*\b"),
    "sequence_detector": (
        # Symbol patterns require an explicit temporal input relationship, not
        # just a symbol decoder, parallel comparator or transmitted pattern.
        r"\b(?:recognize|recognise|detect|match)\s+"
        r"(?:(?:a|the|two|multiple|target|specified|fixed|\d+)\s+){0,3}"
        r"symbol\s+patterns?\s+(?:on\s+accepted\s+(?:events|symbols)|"
        r"(?:in|within)\s+(?:a\s+|the\s+)?(?:input\s+)?symbol\s+stream)\b",
        r"\b(?:recognize|recognise|detect|match)\s+"
        r"(?:(?:a|the|two|multiple|target|specified|fixed|\d+)\s+){0,3}"
        r"patterns?\s+(?:in|within)\s+(?:a\s+|the\s+)?"
        r"(?:input\s+)?(?:symbol\s+stream|stream\s+of\s+symbols)\b",
        r"\baccepted\s+(?:input\s+)?symbols\s+match(?:es)?\s+"
        r"(?:(?:a|the|target|specified|fixed|symbol)\s+){0,3}patterns?\b",
        r"\bdetect(?:s|ed|ing|or)?\b[^.;:!?]{0,100}\bsequence\b",
        r"\bsequence\b[^.;:!?]{0,100}\b(?:detect|match|overlap)\w*\b",
        r"\baccepted(?:\s+|-)bits?\s+sequence\b",
        # Keep the action, serial input and target in one explicit relationship.
        # Bare mentions of patterns (e.g. a transmitter payload) are insufficient.
        r"\b(?:classify|match|detect)\s+(?:a\s+|the\s+)?"
        r"serial\s+(?:bit\s+)?stream\s+(?:using|against|for)\s+"
        r"(?:(?:a|the|two|multiple|target|bit)\s+){0,3}patterns?\b",
        r"\b(?:accepted\s+(?:input\s+)?bits|serial\s+(?:bit\s+)?stream|"
        r"accepted\s+input\s+history)\s+match(?:es)?\s+"
        r"(?:(?:a|the|target|specified|bit)\s+){0,3}patterns?\b",
        r"\b(?:detect|match)\s+(?:(?:a|the|target|specified|bit)\s+){0,3}"
        r"patterns?\s+(?:in|within)\s+(?:a\s+|the\s+)?"
        r"serial\s+(?:bit\s+)?stream\b"),
    "retry_controller": (r"\bretr(?:y|ies|ied|ying)\b", r"\bmax_retries\b"),
    "packed_bcd_increment": (
        r"\b(?:packed\s+)?bcd\s+increment(?:er)?\b",
        r"\bincrement(?:s|ed|ing)?\s+(?:the\s+)?(?:packed\s+)?bcd\b",
        r"\bdecimal\s+00\s*(?:through|to|\.\.)\s*99\b"),
    "serial_transmitter": (
        r"\bserial\s+transmitter\b",
        r"\bpresent\s+one\s+captured\s+bit\s+per\s+cycle\s+in\s+lsb-first\s+order\b"),
    "handshake_timeout": (
        r"\b(?:(?:compare\s+(?:the\s+)?|complete\s+when\s+(?:the\s+)?))?"
        r"next\s+elapsed\s+value\s*(?:==\s*|"
        r"(?:would\s+|will\s+)?(?:equals?|reaches?)\s+(?:the\s+)?)timeout_limit\b",),
    "arbitration": (r"\bpriority\s+(?:encoder|selection|select|arbiter|arbitration)\b",
                    r"\bone(?:\s+|-)hot\s+(?:result|grant|encod\w*)\b",
                    r"\bround(?:\s+|-)robin\s+arbitrat\w*\b",
                    r"\barbitrat(?:e|es|ed|ing|ion)\b", r"\barbiters?\b",
                    r"\bscan(?:s|ning)?\s+cyclically\b[^.;:!?]{0,100}"
                    r"\bselect(?:s|ing)?\b"),
    "event_sampling": (r"\b(?:accept|sample)\w*\b[^.;:!?]{0,80}\bhigh\b",
                       r"\b(?:rising|falling)(?:\s+|-)edge\s+detect\w*\b",
                       r"\bprevious\s+(?:input|sample|value)\b"),
    "first_sample_initialization": (r"\bfirst\s+(?:accepted|valid|enabled)\s+(?:sample|value)\b",),
    "pulse": (r"\bpulses?\b",
              r"\bon\s+(?:every|each)\s+(?:non-reset\s+)?"
              r"(?:(?:rising|falling|clock)\s+)?edge\s*,\s*"
              r"(?P<pulse_output>[a-z][a-z0-9_]*)\s+defaults?\s+to\s+(?:zero|0)\b"
              r"(?=[\s\S]{0,1000}?\bset\s+(?P=pulse_output)\s*=\s*1\b)"),
    "signed_arithmetic": (r"\bsigned\b", r"\barithmetic\s+right\s+shift\b", r">>>",
                          r"\bnegative\s+(?:sized\s+)?literal\b"),
    "write_first_memory": (r"\bwrite(?:\s+|-)first\b",),
    "asynchronous_reset": (r"\basynchronous(?:\s+active(?:\s+|-)(?:high|low))?\s+reset\b",),
    "fifo_unmodified_payload": (
        r"\b(?:store|stores|enqueue|enqueues|capture|captures)\b"
        r"[^.;:!?]{0,80}\bin_data\b[^.;:!?]{0,40}\b(?:unchanged|unmodified)\b",),
    "payload_transform": (r"\b(?:payload|data|in_data)\s+transform\w*\b",
                          r"\btransform\w*\b[^.;:!?]{0,60}\b(?:payload|in_data|data)\b"),
    "bit_sequence_input": (r"\b(?:serial\s+)?bit\s+(?:stream|input)\b",
                           r"\b(?:accepted|input|incoming)\s+bits\b", r"\bbit_in\b",
                           r"\baccepted(?:\s+|-)bits?\b"),
    "symbol_sequence_input": (r"\b(?:[a-z]|\d+)(?:\s+|-)bit\s+(?:input\s+)?symbols?\b",
                              r"\bsymbols?\s+(?:are|is)\s+(?:an?\s+)?"
                              r"(?:(?:un)?signed\s+)?"
                              r"(?:[a-z]|\d+)(?:\s+|-)bit\s+(?:values?|inputs?)\b",
                              r"\bsymbol\s+stream\b", r"\bstream\s+of\s+symbols\b",
                              r"\baccepted\s+(?:input\s+)?symbols\b"),
    "sequence_1011": (r"(?:\b|[bB])1011\b",),
    "retry_gap": (r"\bretry(?:\s+|-)gap\b", r"\bgap\s+(?:phase|state)\b",
                  r"\bwait\s*/\s*gap\b"),
    "completed_response": (r"\bcompleted\s+(?:success|failure|response)\b",
                           r"\b(?:attempt|response)\s+(?:completes?|completed|completion)\b",
                           r"\battempt_done\b"),
    "captured_limits": (r"\b(?:latch(?:es|ed|ing)?|captur(?:e|es|ed|ing)|saved|fixed)\b"
                        r"[^.;:!?]{0,100}\b(?:limits?|max_retries|timeout_limit)\b",
                        r"\blimits?\b[^.;:!?]{0,100}\b(?:latched|captured|fixed)\b"),
    "parameter_edge_cases": (r"\bparameters?\b", r"\bparameteri[sz](?:e|ed|ation)\b",
                             r"\bnon(?:\s+|-)power(?:\s+|-)of(?:\s+|-)two\b"),
}


_UNSIGNED_PORT_DEFAULT = re.compile(
    r"(?im)(?:^[ \t]*|(?<=[.!?])[ \t]+)(?:all\s+)?(?:input\s+and\s+output\s+)?ports\s+"
    r"(?:are\s+unsigned(?:\s+bit\s+vectors?)?\s+"
    r"(?:unless\s+(?:explicitly\s+(?:stated|specified)\s+otherwise|"
    r"otherwise\s+(?:stated|specified)|"
    r"signed\s+interpretation\s+is\s+(?:explicitly\s+)?(?:stated|specified))|by\s+default)|"
    r"default\s+to\s+unsigned)[ \t]*(?=\.(?:\s|$)|[\r\n]|$)"
)


_ARITHMETIC_STORAGE_DEFAULT = re.compile(
    r"\barithmetic\s+stored\s+in\s+(?:an?\s+)?"
    r"(?:[a-z0-9_]+[ -]bit\s+)?quantity\s+wraps\s+modulo\s+"
    r"[^,.;:!?]{1,40}?\s+"
    r"(?P<exception>unless\s+saturation(?:\s+or\s+(?:a\s+)?different\s+modulus)?"
    r"\s+is\s+(?:explicitly\s+)?(?:stated|specified))(?=\s*(?:[.;!?]|$))"
)

_RUNTIME_NUMERIC_SELECTION = re.compile(
    r"\b(?:mode|config(?:uration)?|opcode|instruction|request)\b[^.;!?]{0,160}"
    r"\b(?:selects?|specif(?:y|ies)|controls?|determines?)\b[^.;!?]{0,100}"
    r"\b(?:overflow|arithmetic|interpret\w*|operation|signedness)\b"
)


def _feature_source(text: str, feature: str) -> str:
    """Mask non-evidence without moving source requirement offsets."""
    if feature == "pulse":
        # A per-edge zero default implies a pulse only with an affirmative set
        # of that same signal. Preserve offsets for requirement attribution.
        return re.sub(
            r"\bset\s+[a-z][a-z0-9_]*\s*=\s*1\b",
            lambda match: " " * len(match[0]) if _negated_feature_occurrence(
                text, match.start(), match.end()) else match[0], text)
    if feature not in {"arithmetic_signedness", "signed_arithmetic", "saturating_arithmetic"}:
        return text

    def mask_default(match):
        # A preceding runtime selector makes even convention-like wording
        # ambiguous. Preserve evidence rather than disable a required check.
        context = ".".join(re.split(r"[.;!?]", text[:match.start()])[-2:])
        if _RUNTIME_NUMERIC_SELECTION.search(context):
            return match[0]
        group = "exception" if feature == "saturating_arithmetic" else 0
        start, end = match.start(group) - match.start(), match.end(group) - match.start()
        return match[0][:start] + " " * (end - start) + match[0][end:]

    # Only explicit port/storage conventions establish document-level defaults.
    pattern = _ARITHMETIC_STORAGE_DEFAULT if feature == "saturating_arithmetic" else _UNSIGNED_PORT_DEFAULT
    return pattern.sub(mask_default, text)


def _feature_matches(text: str, feature: str, patterns):
    """Share affirmative evidence between selection and requirement binding."""
    source = _feature_source(text, feature)
    for pattern in patterns:
        for match in re.finditer(pattern, source):
            if _negated_feature_occurrence(source, match.start(), match.end()):
                continue
            if feature == "serial_capture":
                prefix = re.split(r"[.;:!?]", source[:match.start()])[-1]
                suffix = re.split(r"[.;:!?]|\b(?:and|but|while|then)\b",
                                  source[match.end():], maxsplit=1)[0]
                # An adverb does not turn an explicitly prohibited action into
                # a requirement. Scope this to acquisition, not other features.
                if re.search(
                        r"\b(?:(?:do|does|must|should)\s+not|never)\s+"
                        r"(?:(?:[a-z]+ly|ever)\s+){0,3}$", prefix):
                    continue
                if re.match(r"\s*,?\s*(?:is|are)\s+(?:not\s+(?:required|needed|necessary)|unnecessary|unneeded)\b",
                            suffix):
                    continue
                if (re.search(r"\b(?:in\s+parallel|simultaneously|at\s+once)\b", match[0] + suffix)
                        or re.search(r"\b(?:in\s+parallel|simultaneously)\s*,?\s*$", prefix)):
                    continue
            yield match


def decompose_problem(prompt: str, interface: str) -> dict:
    """Conservative, traceable decomposition without inventing observable behavior."""
    top, basis, ports, ports_complete = _interface(prompt, interface)
    lowered = prompt.lower()
    affirmed = [feature for feature, patterns in _FEATURE_PATTERNS.items()
                if next(_feature_matches(lowered, feature, patterns), None) is not None]
    fifo_ports = {"clk", "in_valid", "in_ready", "in_data", "out_valid", "out_ready", "out_data", "level"}
    if (ports_complete and fifo_ports.issubset({port["name"] for port in ports})
            and re.search(r"\boutput\s+logic\s*\[\s*1\s*:\s*0\s*\]\s+level\b",
                          interface if interface.strip() else prompt)):
        affirmed.append("fifo_public_level")
    sequential = "sequential" in affirmed
    combinational = "combinational" in affirmed
    classification = "mixed" if sequential and combinational else "sequential" if sequential else "combinational" if combinational else "ambiguous"
    if ("packed_bcd_increment" in affirmed
            and (classification != "combinational"
                 or not _has_affirmed_feature(lowered, r"\bbcd\b")
                 or not _has_affirmed_feature(lowered, r"\bincrement(?:s|ed|ing|er)?\b"))):
        affirmed.remove("packed_bcd_increment")
    requirements = source_requirements(prompt)
    ambiguities = []
    status = "ready"
    if top is None:
        status = "blocked"
        ambiguities.append({"id": "A1", "severity": "blocking",
                            "issue": "The required top module cannot be determined",
                            "impact": "A compatible public module cannot be generated",
                            "assumption": None, "confidence": "high"})
    elif not interface.strip():
        status = "ready_with_assumptions"
        ambiguities.append({"id": "A1", "severity": "nonblocking",
                            "issue": "No separate explicit interface file was supplied",
                            "impact": "The public interface is inferred only from the problem text",
                            "assumption": "Use only module and port declarations stated in the problem",
                            "confidence": "medium"})
    features = [classification, *(feature for feature in affirmed
                                  if feature not in ("sequential", "combinational"))]
    obligations = [{"requirement_ids": [item["id"]],
                    "observable": item["requirement"], "basis": ["problem"],
                    "scope": "interface" if item["category"] == "interface" else "behavioral"}
                   for item in requirements]
    return {"schema_version": 1, "status": status,
            "sources": {"problem": "present", "interface": "present" if interface.strip() else "absent",
                        "behavioral_evidence": []},
            "design_top": {"name": top, "basis": basis,
                           "source": "interface" if interface.strip() and top else "problem" if top else None},
            "ports": ports,
            "port_list": {
                "completeness": "complete" if ports_complete else "unconfirmed",
                "source": "interface" if interface.strip() else "problem",
                "basis": "interface_declaration_parser" if ports_complete else "not_established",
            },
            "classification": classification,
            "behavioral_evidence": [], "requirements": requirements,
            "ambiguities": ambiguities, "retrieval_features": features,
            "verification_obligations": obligations}


def _normalized_terms(values) -> set[str]:
    return {str(value).strip().lower() for value in values
            if isinstance(value, str) and value.strip()}


def affected_requirement_ids(observation: dict, problem: dict) -> list[str]:
    """Map only diagnostic-owned requirement IDs that exist in this problem."""
    if not isinstance(problem.get("requirements"), list):
        return []
    known = {
        item.get("id") for item in problem.get("requirements", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    diagnostic = observation.get("diagnostic", {})
    diagnostic = diagnostic if isinstance(diagnostic, dict) else {}
    candidates = diagnostic.get("requirement_ids", [])
    candidates = candidates if isinstance(candidates, list) else []
    gates = observation.get("gates", [])
    if isinstance(gates, list):
        candidates = [*candidates, *(
            requirement_id for gate in gates if isinstance(gate, dict)
            and gate.get("status") == "failed"
            for requirement_id in (gate.get("requirement_ids", [])
                                   if isinstance(gate.get("requirement_ids", []), list)
                                   else []))]
    mapped = list(dict.fromkeys(
        value for value in candidates if isinstance(value, str) and value in known))
    return focused_requirement_ids(problem, mapped, discard_unknown=True)


def _requirement_ids_for_features(problem: dict, features: set[str]) -> list[str]:
    # 把需求行连起来读，避免漏掉上一行的“不要”；找到符合条件的描述后，记下需求编号。
    # 这样能说明选用某条经验是根据题目的哪句话。
    rows = problem.get("requirements", [])
    text = "\n".join(str(item.get("requirement", "")) for item in rows).lower()
    spans = []
    for feature in features:
        patterns = _FEATURE_PATTERNS.get(feature, tuple(
            r"(?<!\w)" + re.escape(term) + r"(?!\w)" for term in
            (feature, feature.replace("_", " "), feature.replace("-", " "))))
        spans.extend(match.span() for match in _feature_matches(text, feature, patterns))
    identifiers, offset = [], 0
    for item in rows:
        end = offset + len(str(item.get("requirement", "")))
        if any(start < end and finish > offset for start, finish in spans):
            identifiers.append(item["id"])
        offset = end + 1
    return identifiers


def _merge_design_guidance(items: list[dict]) -> list[dict]:
    merged = []
    by_decision = {}
    for item in items:
        # Guidance can contain case-sensitive RTL identifiers. Similar prose
        # is not sufficient evidence that two decisions are interchangeable.
        key = (item["design_decision"].strip(),
               tuple(sorted(_normalized_terms(item["preconditions"]))),
               tuple(sorted(value.strip() for value in item["applicability"])),
               tuple(sorted(value.strip() for value in item["avoid_when"])),
               tuple(sorted(value.strip() for value in item["invariants"])))
        existing = by_decision.get(key)
        if existing is None:
            by_decision[key] = item
            merged.append(item)
            continue
        for field in ("memory_ids", "applies_to_requirement_ids", "matched_features",
                      "applicability", "invariants", "alternatives", "tradeoffs",
                      "avoid_when", "limitations", "verification_scope", "selection_basis"):
            existing[field] = list(dict.fromkeys([*existing[field], *item[field]]))
    for number, item in enumerate(merged, 1):
        item["guidance_id"] = f"DG{number}"
    return merged


def _rtl_constructs(source: str, diagnostic: str) -> list[str]:
    """Return conservative normalized RTL facts for error-lesson filtering."""
    facts = set()
    lowered_source = code_tokens(source).lower()
    lowered_diagnostic = diagnostic.lower()
    source_patterns = {
        "module_declaration": r"\bmodule\b",
        "net_or_variable_declaration": r"\b(?:input|output|inout|wire|reg|logic)\b",
        "continuous_assignment": r"\bassign\b",
        "procedural_assignment": r"\balways(?:_comb|_ff|_latch)?\b",
        "sequential_logic": r"\b(?:always_ff|posedge|negedge)\b",
        "combinational_logic": r"\b(?:assign|always_comb)\b",
        "signed_arithmetic": r"\bsigned\b",
        "vector_width": r"\[[^\]\r\n]+:[^\]\r\n]+\]",
        "packed_concatenation": r"\{[^{}\r\n]+\}",
    }
    facts.update(name for name, pattern in source_patterns.items()
                 if re.search(pattern, lowered_source))
    diagnostic_patterns = {
        "module_interface": r"\b(?:required module|top module|ports?|black box|binding)\b",
        "external_dependency": (
            r"\b(?:external (?:files?|dependenc(?:y|ies))|host operations?"
            r"|include|readmem)\b"),
        "declaration_or_syntax": r"\b(?:syntax|declar(?:ation|ed)|not declared)\b",
        "width_or_signedness": r"\b(?:width|signed|unsigned|operand|shift)\b",
        "procedural_driver": r"\b(?:multiple drivers?|multi-driven|driver conflict)\b",
        "combinational_assignment": r"\b(?:latch|incomplete assignment)\b",
        "memory_or_index": r"\b(?:memory|array|index|address)\b",
    }
    facts.update(name for name, pattern in diagnostic_patterns.items()
                 if re.search(pattern, lowered_diagnostic))
    return sorted(facts)


def design_guidance(problem: dict, catalog: dict, snapshot: dict, limit: int = 2,
                    max_context_chars: int = DEFAULT_GUIDANCE_CONTEXT_CHARS) -> dict:
    features = _normalized_terms(problem.get("retrieval_features", []))
    problem_text = "\n".join(item.get("requirement", "")
                              for item in problem.get("requirements", [])).lower()
    eligible = []
    rejected = {"wrong_kind_or_trust": 0, "precondition_mismatch": 0,
                "excluded_or_conflicting": 0, "outside_budget": 0}
    for lesson in catalog.get("lessons", []):
        if lesson.get("kind") != "design_pattern" or lesson.get("trust_state") != "promoted":
            rejected["wrong_kind_or_trust"] += 1
            continue
        required = _normalized_terms(lesson.get("preconditions", []))
        if not required.issubset(features):
            rejected["precondition_mismatch"] += 1
            continue
        patterns = lesson.get("required_patterns", [])
        if any(not any(_has_affirmed_feature(row.get("requirement", "").lower(), pattern)
                       for row in problem.get("requirements", [])) for pattern in patterns):
            rejected["precondition_mismatch"] += 1
            continue
        lesson_features = _normalized_terms(lesson.get("features", []))
        matched_features = features & lesson_features
        if not matched_features:
            rejected["precondition_mismatch"] += 1
            continue
        avoid_when = _normalized_terms(lesson.get("avoid_when", []))
        if any(item in features or (item and item in problem_text) for item in avoid_when):
            rejected["excluded_or_conflicting"] += 1
            continue
        requirement_ids = _requirement_ids_for_features(problem, matched_features)
        # 经验要求的每个条件，都要在题目中找到依据。
        # 例如经验仅适用于组合逻辑，不能只看到“拼接”一词就把它用于时序电路。
        if not requirement_ids or any(
                not _requirement_ids_for_features(problem, {feature}) for feature in required):
            rejected["precondition_mismatch"] += 1
            continue
        item = {"guidance_id": "",
                "memory_ids": [lesson["id"]],
                "applies_to_requirement_ids": requirement_ids,
                "matched_features": sorted(matched_features),
                "applicability": lesson.get("applicability", []),
                "preconditions": lesson.get("preconditions", []),
                "design_decision": lesson.get("design_decision", ""),
                "rationale": lesson.get("rationale", ""),
                "invariants": lesson.get("invariants", []),
                "alternatives": lesson.get("alternatives", []),
                "tradeoffs": lesson.get("tradeoffs", []),
                "avoid_when": lesson.get("avoid_when", []),
                "limitations": lesson.get("limitations", []),
                "verification_scope": lesson.get("verification_scope", []),
                "selection_basis": [
                    "promoted entry",
                    "satisfied preconditions",
                    "matched features: " + ", ".join(sorted(matched_features)),
                ]}
        eligible.append((len(matched_features), len(requirement_ids), lesson["id"], item))
    eligible.sort(key=lambda candidate: (-candidate[0], -candidate[1], candidate[2]))
    merged = _merge_design_guidance([item for _, _, _, item in eligible])
    selected = select_guidance_prefix(
        merged, max_items=limit, max_context_chars=max_context_chars)
    rejected["outside_budget"] = max(len(merged) - len(selected), 0)
    return {"schema_version": 1, "status": "matched" if selected else "empty",
            "snapshot": snapshot, "query": {"features": sorted(features),
            "requirement_ids": [item["id"] for item in problem.get("requirements", [])],
            "ambiguity_ids": [item["id"] for item in problem.get("ambiguities", [])]},
            "limits": {"max_items": limit,
                       "max_context": {"value": max_context_chars,
                                       "unit": "characters"}},
            "guidance": selected,
            "rejection_summary": rejected, "failure": None}


def static_observation(attempt_id: str, candidate_hash: str, standalone, interface_result,
                       *, arithmetic_result=None, counter_result=None,
                       semantic_results=(), source: str = "") -> dict:
    results = (("source_support", standalone), ("interface", interface_result),
               ("saturating_add_width", arithmetic_result),
               ("counter_transition_pulse", counter_result),
               *tuple(semantic_results or ()))
    gates = []
    statuses = []
    for name, result in results:
        if result is None:
            continue
        statuses.append(result.status)
        evidence = result.evidence if isinstance(result.evidence, dict) else {}
        gates.append({"name": name, "status": result.status,
                      "diagnostic_code": evidence.get("diagnostic_code"),
                      "summary": result.summary,
                      "source_ref": attempt_id, "location": evidence.get("location"),
                      "requirement_ids": [], "evidence": evidence})
    status = "failed" if "failed" in statuses else "unavailable" if "unavailable" in statuses else "unknown" if "unknown" in statuses else "passed"
    owner = "candidate" if status == "failed" else "tool" if status in ("unknown", "unavailable") else "none"
    interface_evidence = (interface_result.evidence
                          if interface_result is not None
                          and isinstance(interface_result.evidence, dict) else {})
    if status == "unknown" and (interface_evidence.get("expected_supported") is False
                               or interface_evidence.get("diagnostic_code") == "advisory_interface_mismatch"):
        owner = "input"
    diagnostic_eligible = bool(
        status == "unknown" and standalone.status == "passed"
        and interface_result is not None and interface_result.status == "unknown"
        and interface_evidence.get("requires_candidate_diagnostics") is True
        and all(result is None or result.status == "passed"
                for result in (arithmetic_result, counter_result)))
    retryable = status == "failed" and any(getattr(result, "retryable", False) for _, result in results if result)
    failed_gates = [gate for gate in gates if gate["status"] == "failed"]
    diagnostic = "\n".join(gate["summary"] for gate in failed_gates)
    rtl_constructs = set(_rtl_constructs(source, diagnostic))
    if any(gate["name"] == "interface" for gate in failed_gates):
        rtl_constructs.add("module_interface")
    if any(gate["name"] == "source_support" for gate in failed_gates):
        rtl_constructs.add("external_dependency")
    return {"schema_version": 1, "attempt_id": attempt_id,
            "candidate_hash": f"sha256:{candidate_hash}", "status": status,
            "eligible_for_vivado": status == "passed",
            "eligible_for_diagnostics": diagnostic_eligible,
            "producer": {"tool": "fodex-static", "version": "1",
                         "language": "systemverilog"},
            "rtl_constructs": sorted(rtl_constructs),
            "cause": {"owner": owner, "kind": "static_" + status,
                      "retryable": retryable, "actionable": retryable},
            "gates": gates,
            "scope": {"established": ["source_support", "public_interface"] if status == "passed" else [],
                      "not_established": ["functional_behavior", "vivado_compile", "simulation", "synthesis"]},
            "evidence_refs": []}


def verification_observation(attempt_id: str, candidate_hash: str, result,
                             *, plan_id: str | None = None, source: str = "") -> dict:
    report = result.evidence.get("report") or {}
    status_message = result.summary or report.get("error", "")
    structured = result.evidence.get("diagnostic") or report.get("diagnostic") or {}
    structured = structured if isinstance(structured, dict) else {}
    primary = structured.get("primary")
    primary = primary if isinstance(primary, dict) and primary.get("summary") else None
    repair_diagnostic = primary if primary is not None else structured
    diagnostic = repair_diagnostic.get("summary") or status_message
    # Process metadata remains reliable when tool output is empty or truncated.
    records = report.get("stages", [])
    stopped = any(item.get("timed_out") for item in records)
    cleanup_failed = any(item.get("cleanup_error") for item in records)
    deadline_messages = {"wall clock timeout", "total verification wall clock timeout",
                         "verification deadline exhausted"}
    stopped = stopped or any(text.strip().lower() in deadline_messages
                             for text in (status_message, diagnostic, report.get("error", "")))
    classification = structured.get("classification")
    classification = classification if isinstance(classification, dict) else {}
    category = classification.get("category")
    issues = classification.get("issues", [])
    issues = issues if isinstance(issues, list) else []
    issues = [item for item in issues if isinstance(item, dict)]
    if result.status == "passed":
        owner = "none"
    elif stopped:
        owner = "cancellation"
    elif cleanup_failed:
        owner = "environment"
    elif category == "execution":
        owner = "license" if any(item.get("kind") == "license" for item in issues) else "environment"
    elif category == "unknown":
        owner = "tool"
    elif category == "rtl" and result.status == "failed":
        owner = "candidate"
    elif (result.status == "unknown"
          and structured.get("failure_kind") == "unexplained_command_failure"):
        owner = "tool"
    elif result.status == "failed":
        owner = "candidate"
    elif result.status == "unavailable":
        owner = "license" if re.search(
            r"\blicense (?:checkout (?:failed|denied)|expired|missing)\b"
            r"|\bflexnet licensing error\b|\bunable to obtain a license\b"
            r"|\ba valid license was not found\b", status_message, re.I) else "environment"
    else:
        owner = "tool"
    actionable = owner == "candidate" and bool(result.retryable)
    structured_codes = repair_diagnostic.get("diagnostic_codes", [])
    structured_codes = structured_codes if isinstance(structured_codes, list) else []
    diagnostic_codes = list(dict.fromkeys([
        *[code for code in structured_codes if isinstance(code, str) and code],
        *(re.findall(r"\[[A-Za-z][A-Za-z0-9_ ]*\d+-\d+\]", diagnostic)
          if primary is None else []),
    ]))
    stages = []
    for item in report.get("stages", []):
        outcome = "passed" if item.get("success") else "unavailable" if item.get("timed_out") or item.get("cleanup_error") else "failed"
        if not item.get("success") and item is records[-1] and result.status in ("unknown", "unavailable"):
            outcome = result.status
        stages.append({"name": item.get("name"), "outcome": outcome,
                       "diagnostic_codes": diagnostic_codes if outcome == "failed" else [],
                       "stable_phrases": [],
                       "duration": item.get("duration_seconds", item.get("elapsed_s")),
                       "evidence_refs": [item.get("log")] if item.get("log") else []})
    established = []
    if result.status == "passed":
        established = [name for name in ("compile", "elaborate", "simulate", "synthesize")
                       if any(stage.get("name") == name and stage.get("success") for stage in report.get("stages", []))]
    if plan_id is None:
        plan = {"top": report.get("top"), "part": report.get("part"),
                "stages": [item.get("name") for item in report.get("stages", [])]}
        plan_id = "sha256:" + hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
    return {"schema_version": 1, "attempt_id": attempt_id,
            "candidate_hash": f"sha256:{candidate_hash}",
            "plan_id": plan_id, "outcome": result.status,
            "producer": {"tool": "vivado",
                         "version": str(report.get("vivado_version") or "unknown"),
                         "language": "systemverilog"},
            "rtl_constructs": _rtl_constructs(source, diagnostic),
            "cause": {"owner": owner, "kind": f"{owner}_{result.status}",
                      "retryable": actionable, "actionable": actionable},
            "execution_state": ("timed_out" if stopped else "cleanup_failed" if cleanup_failed else
                                classification.get("execution_state", "completed")),
            "issues": issues,
            "vivado_diagnostics": report.get("diagnostics", []),
            "stages": stages,
            "diagnostic": {"summary": diagnostic,
                           "source_ref": structured.get("source_ref"),
                           **({"source_sha256": repair_diagnostic["source_sha256"]}
                              if "source_sha256" in repair_diagnostic else {}),
                           **({"repair_detail": repair_diagnostic["repair_detail"]}
                              if "repair_detail" in repair_diagnostic else {}),
                           **({"log_lines": primary.get("log_lines", [])}
                              if primary is not None else {}),
                           "location": repair_diagnostic.get("location"),
                           "requirement_ids": structured.get("requirement_ids", []),
                           "expected": repair_diagnostic.get("expected"),
                           "actual": repair_diagnostic.get("actual")},
            "scope": {"established": established,
                      "not_established": [item for item in ("functional_behavior", "timing_closure", "bitstream", "hardware")
                                          if item not in established],
                      "coverage_status": result.evidence.get("coverage", "absent"),
                      "timing_closure": report.get("timing_closure", "not_verified"),
                      "bitstream_ready": bool(report.get("bitstream_ready", False))},
            "artifact_manifest_ref": result.evidence.get("result_file")}


def _error_rejection_summary() -> dict:
    return {"wrong_kind_or_trust": 0, "stage_mismatch": 0, "tool_mismatch": 0,
            "version_mismatch": 0, "language_mismatch": 0,
            "rtl_construct_mismatch": 0, "diagnostic_mismatch": 0,
            "counterindicated_or_conflicting": 0, "outside_budget": 0}


def _merge_error_guidance(items: list[dict]) -> list[dict]:
    merged = []
    by_cause_action_and_conditions = {}
    for item in items:
        key = (
            item["supported_cause"].strip(),
            tuple(value.strip() for value in item["corrective_actions"]),
            tuple(sorted(value.strip() for value in item["applicability"])),
            tuple(sorted(value.strip() for value in item["counterindications"])),
            tuple((field, tuple(values)) for field, values in
                  sorted(item["match_conditions"].items())),
        )
        existing = by_cause_action_and_conditions.get(key)
        if existing is None:
            by_cause_action_and_conditions[key] = item
            merged.append(item)
            continue
        for field in ("memory_ids", "match_basis", "applies_to_requirement_ids",
                      "limitations", "verification_scope"):
            existing[field] = list(dict.fromkeys([*existing[field], *item[field]]))
        for field in ("slang_diagnostic_keys", "vivado_diagnostic_keys"):
            if field in existing or field in item:
                existing[field] = list(dict.fromkeys([
                    *existing.get(field, []), *item.get(field, [])]))
    for number, item in enumerate(merged, 1):
        item["guidance_id"] = f"EG{number}"
        item.pop("match_conditions", None)
    return merged


def error_guidance(observation: dict, problem: dict, catalog: dict,
                   snapshot: dict, limit: int = 2,
                   max_context_chars: int = DEFAULT_GUIDANCE_CONTEXT_CHARS) -> dict:
    cause = observation.get("cause", {})
    diagnostic = observation.get("diagnostic", {}).get("summary", "")
    if not diagnostic:
        diagnostic = "\n".join(gate.get("summary", "")
                               for gate in observation.get("gates", [])
                               if gate.get("status") == "failed")
    failed_stages = [item for item in observation.get("stages", [])
                     if item.get("outcome") == "failed"]
    stage = next((item.get("name") for item in failed_stages
                  if item.get("name")),
                 "static" if observation.get("gates") else "unknown")
    diagnostic_code_values = {
        str(code).strip() for code in (
            [code for item in failed_stages for code in item.get("diagnostic_codes", [])]
            + [gate.get("diagnostic_code") for gate in observation.get("gates", [])
               if gate.get("status") == "failed"])
        if isinstance(code, str) and code.strip()}
    diagnostic_code_lookup = {code.lower(): code for code in diagnostic_code_values}
    diagnostic_codes = set(diagnostic_code_lookup)
    producer = observation.get("producer", {})
    tool = str(producer.get("tool", "unknown")).strip().lower()
    version = str(producer.get("version", "unknown")).strip().lower()
    language = str(producer.get("language", "unknown")).strip().lower()
    rtl_constructs = _normalized_terms(observation.get("rtl_constructs", []))
    query = {"stage": stage, "diagnostic_codes": sorted(diagnostic_code_values),
             "stable_phrases": [diagnostic[:200]],
             "producer": {"tool": tool, "version": version,
                          "language": language},
             "rtl_constructs": sorted(rtl_constructs),
             "features": problem.get("retrieval_features", []),
             "requirement_ids": [item["id"] for item in problem.get("requirements", [])]}
    if cause.get("owner") != "candidate" or not cause.get("actionable"):
        return {"schema_version": 1, "status": "skipped",
                "attempt_id": observation.get("attempt_id"), "observation_ref": None,
                "snapshot": snapshot, "query": query,
                "limits": {"max_items": limit,
                           "max_context": {"value": max_context_chars,
                                           "unit": "characters"}},
                "guidance": [], "rejection_summary": _error_rejection_summary(),
                "failure": None}
    eligible = []
    rejected = _error_rejection_summary()
    diagnostic_lowered = diagnostic.lower()
    features = _normalized_terms(problem.get("retrieval_features", []))
    affected_ids = affected_requirement_ids(observation, problem)
    for lesson in catalog.get("lessons", []):
        if lesson.get("kind") != "error_lesson" or lesson.get("trust_state") != "promoted":
            rejected["wrong_kind_or_trust"] += 1
            continue
        conditions = lesson.get("match_conditions", {})
        if stage.lower() not in _normalized_terms(conditions.get("stages", [])):
            rejected["stage_mismatch"] += 1
            continue
        if tool not in _normalized_terms(conditions.get("tools", [])):
            rejected["tool_mismatch"] += 1
            continue
        required_versions = _normalized_terms(conditions.get("tool_versions", []))
        if required_versions and version not in required_versions:
            rejected["version_mismatch"] += 1
            continue
        if language not in _normalized_terms(conditions.get("languages", [])):
            rejected["language_mismatch"] += 1
            continue
        required_constructs = _normalized_terms(conditions.get("rtl_constructs", []))
        if not required_constructs.issubset(rtl_constructs):
            rejected["rtl_construct_mismatch"] += 1
            continue
        matching_codes = sorted(
            diagnostic_codes & _normalized_terms(lesson.get("diagnostic_codes", [])))
        matching_phrases = sorted(
            (phrase for phrase in lesson.get("stable_phrases", [])
             if len(phrase) >= 8 and phrase.lower() in diagnostic_lowered),
            key=lambda phrase: (-len(phrase), phrase.lower()))
        if not matching_codes and not matching_phrases:
            rejected["diagnostic_mismatch"] += 1
            continue
        counterindications = [str(item).lower()
                              for item in lesson.get("counterindications", [])]
        if any(item in features or (item and item in diagnostic_lowered)
               for item in counterindications):
            rejected["counterindicated_or_conflicting"] += 1
            continue
        diagnostic_basis = ([f"diagnostic code: {diagnostic_code_lookup[code]}"
                             for code in matching_codes]
                            if matching_codes else
                            [f"stable phrase: {phrase}" for phrase in matching_phrases])
        match_basis = [*diagnostic_basis, f"stage: {stage}", f"tool: {tool}",
                       f"language: {language}"]
        if required_versions:
            match_basis.append(f"tool version: {version}")
        match_basis.extend(f"rtl construct: {item}"
                           for item in sorted(required_constructs))
        item = {"guidance_id": "", "memory_ids": [lesson["id"]],
                "match_basis": match_basis,
                "supported_cause": lesson.get("cause", ""),
                "corrective_actions": lesson.get("actions", []),
                "applicability": lesson.get("applicability", []),
                "counterindications": lesson.get("counterindications", []),
                "applies_to_requirement_ids": affected_ids,
                "preservation_scope": (
                    None if affected_ids else "Preserve all other requirements."),
                "limitations": lesson.get("limitations", []),
                "verification_scope": lesson.get("verification_scope", []),
                "match_conditions": {
                    field: sorted(_normalized_terms(conditions.get(field, [])))
                    for field in ("stages", "tools", "tool_versions", "languages",
                                  "rtl_constructs")}}
        if stage == "static":
            keys = []
            for gate in observation.get("gates", []):
                evidence = gate.get("evidence") or {}
                if (gate.get("status") != "failed"
                        or evidence.get("diagnostic_code") != "FODEX-STATIC-SLANG-001"):
                    continue
                for error in evidence.get("repair_errors", []):
                    if not isinstance(error, dict):
                        continue
                    native_text = (str(error.get("compiler_diagnostic", "")) + "\n"
                                   + f"pyslang {error.get('code', '')}: {error.get('message', '')}")
                    if (str(error.get("code", "")).lower() in matching_codes
                            or any(phrase.lower() in native_text.lower()
                                   for phrase in matching_phrases)):
                        keys.append(slang_diagnostic_key(error))
            if keys:
                item["slang_diagnostic_keys"] = list(dict.fromkeys(keys))
        elif tool == "vivado":
            digest = str(observation.get("candidate_hash", "")).removeprefix("sha256:")
            keys = []
            for record in observation.get("vivado_diagnostics", []):
                if (not isinstance(record, dict) or record.get("stage") != stage
                        or record.get("severity") not in ("error", "fatal")
                        or not digest or record.get("source_sha256") != digest):
                    continue
                codes = _normalized_terms(record.get("diagnostic_codes", []))
                message = str(record.get("message", "")).lower()
                if (codes.intersection(matching_codes)
                        or any(phrase.lower() in message for phrase in matching_phrases)):
                    keys.append(vivado_diagnostic_key(record))
            if keys:
                item["vivado_diagnostic_keys"] = list(dict.fromkeys(keys))
        diagnostic_rank = 2 if matching_codes else 1
        phrase_specificity = max((len(phrase) for phrase in matching_phrases), default=0)
        scope_specificity = len(required_constructs) + bool(required_versions)
        eligible.append((diagnostic_rank, scope_specificity, phrase_specificity,
                         lesson["id"], item))
    eligible.sort(key=lambda candidate: (-candidate[0], -candidate[1],
                                         -candidate[2], candidate[3]))
    merged = _merge_error_guidance([item for *_, item in eligible])
    selected = select_guidance_prefix(
        merged, max_items=limit, max_context_chars=max_context_chars)
    rejected["outside_budget"] = max(len(merged) - len(selected), 0)
    return {"schema_version": 1, "status": "matched" if selected else "empty",
            "attempt_id": observation.get("attempt_id"), "observation_ref": None,
            "snapshot": snapshot, "query": query,
            "limits": {"max_items": limit,
                       "max_context": {"value": max_context_chars,
                                       "unit": "characters"}},
            "guidance": selected,
            "rejection_summary": rejected, "failure": None}


def _stable_static_diagnostic(gate: dict) -> str | None:
    """Generalize a retained static summary without leaking task identifiers."""
    summary = str(gate.get("summary", "")).strip().lower()
    if summary.startswith("required module ") and summary.endswith(" is missing"):
        return "required top module is missing"
    if summary.startswith("expected ports ") and "; observed " in summary:
        return "public interface does not match the explicit contract"
    if "host operations or external files" in summary:
        return "generated RTL uses a forbidden host operation or external dependency"
    if gate.get("name") == "interface":
        if re.match(r"ansi port '[a-z_][a-z0-9_$]*' declared at line \d+ "
                    r"is redeclared in the module body at line \d+;", summary):
            return "ANSI port is redeclared in the module body"
        if re.match(r"duplicate module definition '[a-z_][a-z0-9_$]*' "
                    r"at lines \d+ and \d+;", summary):
            return "duplicate module definition in candidate RTL"
    return None


def _repair_failure_context(static_observations: dict[int, dict],
                            verification_observations: dict[int, dict],
                            parent_number: int) -> dict | None:
    """Return one normalized candidate-owned failure for experience extraction."""
    verification = verification_observations.get(parent_number, {})
    if (verification.get("outcome") == "failed"
            and verification.get("cause", {}).get("owner") == "candidate"
            and verification.get("cause", {}).get("actionable")
            and verification.get("archive_ref")):
        failed_stages = [stage for stage in verification.get("stages", [])
                         if stage.get("outcome") == "failed"]
        diagnostics = list(dict.fromkeys(
            value for stage in failed_stages
            for field in ("diagnostic_codes", "stable_phrases")
            for value in stage.get(field, [])
            if isinstance(value, str) and value.strip()))
        if not diagnostics:
            return None
        return {
            "stage": next((stage.get("name") for stage in failed_stages
                           if stage.get("name")), "verification"),
            "diagnostics": diagnostics,
            "diagnostic_kind": "diagnostic code or stable phrase",
            "archive_ref": verification["archive_ref"],
            "limitations": [],
        }

    static = static_observations.get(parent_number, {})
    if (static.get("status") != "failed"
            or static.get("cause", {}).get("owner") != "candidate"
            or not static.get("cause", {}).get("actionable")
            or not static.get("archive_ref")):
        return None
    failed_gates = [gate for gate in static.get("gates", [])
                    if gate.get("status") == "failed"]
    if not failed_gates:
        return None
    codes = list(dict.fromkeys(
        code for gate in failed_gates
        for code in [gate.get("diagnostic_code")]
        if isinstance(code, str) and code.strip()))
    phrases = list(dict.fromkeys(
        phrase for gate in failed_gates
        for phrase in [_stable_static_diagnostic(gate)]
        if phrase))
    diagnostics = [*codes, *phrases]
    if not diagnostics:
        return None
    gate_names = list(dict.fromkeys(
        str(gate.get("name", "unknown")) for gate in failed_gates))
    return {
        "stage": "static " + "/".join(gate_names),
        "diagnostics": diagnostics,
        "diagnostic_kind": ("diagnostic code or stable phrase" if codes
                            else "stable diagnostic phrase"),
        "archive_ref": static["archive_ref"],
        "limitations": [
            "The static diagnostic phrase was generalized from a retained gate summary; "
            "a curator must confirm the exact cause before promotion",
        ],
    }


def _error_experience_candidate(problem: dict, attempts: list[dict],
                                static_observations: dict[int, dict],
                                verification_observations: dict[int, dict],
                                selected_number: int,
                                retrieved_memory_ids: list[str]) -> dict | None:
    """Extract one focused repair lesson when the retained chain supports causality."""
    child = attempts[selected_number - 1]
    parent_id = child.get("parent_attempt_id")
    repair = child.get("repair") or {}
    if not parent_id or not re.fullmatch(r"attempt_\d{3}", parent_id):
        return None
    parent_number = int(parent_id.rsplit("_", 1)[1])
    if parent_number < 1 or parent_number > len(attempts):
        return None
    parent = attempts[parent_number - 1]
    failure = _repair_failure_context(
        static_observations, verification_observations, parent_number)
    success = verification_observations.get(selected_number, {})
    if (failure is None
            or success.get("outcome") != "passed"
            or not success.get("scope", {}).get("established")
            or not success.get("archive_ref")):
        return None
    change_summary = repair.get("change_summary", "")
    changed_lines = [line for line in change_summary.splitlines()
                     if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
    if not changed_lines or len(changed_lines) > 20 or repair.get("change_summary_truncated"):
        return None
    diagnostics = failure["diagnostics"]
    failed_stage = failure["stage"]
    identity = hashlib.sha256((parent["candidate_hash"] + child["candidate_hash"]
                               + "|".join(diagnostics)).encode()).hexdigest()[:16]
    return {
        "candidate_id": "exp_" + identity,
        "kind": "error_lesson", "trust_state": "candidate",
        "claim": (f"A candidate-owned {failed_stage} rejection with "
                  f"{failure['diagnostic_kind']} {', '.join(diagnostics)} was followed "
                  "by a focused RTL change and a fresh "
                  "pass of the configured verification plan."),
        "applicability": [*sorted(set(problem.get("retrieval_features", []))),
                          f"failing stage: {failed_stage}",
                          *[f"diagnostic: {value}" for value in diagnostics]],
        "preconditions": [f"same {failure['diagnostic_kind']}", "candidate-owned failure",
                          "focused RTL-only change"],
        "invariants_or_actions": ["Preserve the public interface and unaffected requirements",
                                  "Use the retained diagnostic location to bound the source change",
                                  "Rerun the complete configured verification plan"],
        "counterindications_or_avoid_when": [
            "failure is owned by the tool, environment, license or cancellation",
            "repair changes checks or the public interface"],
        "limitations": ["Candidate wording is not promoted knowledge",
                        "Evidence supports only the recorded verification scope",
                        *failure["limitations"]],
        "evidence": {
            "source_hashes": ["sha256:" + parent["candidate_hash"],
                              "sha256:" + child["candidate_hash"]],
            "attempt_ids": [parent["attempt_id"], child["attempt_id"]],
            "observation_refs": [failure["archive_ref"], success["archive_ref"]],
            "verification_scope": success.get("scope", {}).get("established", []),
        },
        "retrieved_memory_ids": list(dict.fromkeys(retrieved_memory_ids)),
    }


def _design_pattern_specs(problem: dict, source: str) -> list[dict]:
    """Recognize only small, reusable structures backed by problem features."""
    features = _normalized_terms(problem.get("retrieval_features", []))
    sequential_source = bool(re.search(r"\balways_ff\b|@\s*\(\s*(?:pos|neg)edge\b", source))
    combinational_source = bool(re.search(r"\bassign\b|\balways_comb\b", source))
    bitwise_source = bool(re.search(r"(?<![|&])(?:\||&|\^)(?![|&])", source))
    logical_source = bool(re.search(r"\|\||&&", source))
    packed_source = bool(re.search(r"\{[^{}]+,[^{}]+\}", source, re.S))
    patterns = []

    if ({"vector_bitwise_logic", "scalar_logical_logic"} <= features
            and bitwise_source and logical_source):
        patterns.append({
            "name": "vector-operator-semantics",
            "features": ["vector_bitwise_logic", "scalar_logical_logic"],
            "claim": ("Use width-preserving bitwise operators for vector results and scalar "
                      "logical operators only for aggregate truth results; the configured "
                      "verification plan accepted this separation."),
            "invariants": [
                "Preserve the vector width for per-bit results",
                "Produce exactly one truth value for aggregate logical results",
                "Do not interchange bitwise and logical operators when output widths differ",
            ],
            "avoid": ["the specification requests a reduction operator instead",
                      "four-state X/Z treatment requires a separately reviewed policy"],
        })
    if "vector_packing" in features and packed_source:
        patterns.append({
            "name": "explicit-vector-packing",
            "features": ["vector_packing"],
            "claim": ("Use an explicit concatenation for a specified multi-field output so "
                      "field order and width remain visible and reviewable."),
            "invariants": [
                "Keep every field width explicit or derivable from a declared vector",
                "Preserve the specified most-significant to least-significant field order",
                "Apply per-field transformations before concatenation",
            ],
            "avoid": ["field ordering is unspecified", "the packed output requires sequential state"],
        })
    if "counter" in features and sequential_source and re.search(r"(?:\+|-)\s*\d", source):
        patterns.append({
            "name": "clocked-counter-update",
            "features": ["counter", "sequential"],
            "claim": ("Keep a counter update in clocked state logic and make its hold, reset "
                      "and boundary behavior explicit before relying on arithmetic rollover."),
            "invariants": ["Update state only on the required clock event",
                           "Preserve required reset and enable priority",
                           "Keep terminal behavior within the declared counter width"],
            "avoid": ["the required output is combinational", "multiple clock domains drive the state"],
        })
    if ("combinational" in features and combinational_source and not sequential_source
            and "level_sensitive_storage" not in features):
        patterns.append({
            "name": "stateless-combinational-dataflow",
            "features": ["combinational"],
            "claim": ("For a stateless mapping with no required cycle latency, drive outputs "
                      "from current inputs using complete combinational dataflow."),
            "invariants": ["Every output reflects the current inputs",
                           "Do not introduce clock, reset or cycle latency",
                           "Keep every output continuously or completely assigned"],
            "avoid": ["state or cycle latency is required", "level-sensitive storage is required"],
        })
    if "sequential" in features and sequential_source:
        patterns.append({
            "name": "single-event-clocked-state",
            "features": ["sequential"],
            "claim": ("Keep state transitions in clocked logic tied to the specified event, "
                      "with control priority represented directly in that update."),
            "invariants": ["State changes only on the specified clock event",
                           "Reset and enable priority match the requirements",
                           "Observable latency remains unchanged"],
            "avoid": ["the task requires a purely combinational result",
                      "clock-domain crossing behavior is not separately specified"],
        })
    return patterns


def _design_experience_candidates(problem: dict, attempts: list[dict],
                                  observations: dict[int, dict],
                                  selected_number: int, selected_source: str,
                                  retrieved_memory_ids: list[str], limit: int = 2) -> list[dict]:
    if not isinstance(selected_source, str) or not selected_source.strip():
        return []
    selected = attempts[selected_number - 1]
    digest = hashlib.sha256(selected_source.encode()).hexdigest()
    success = observations.get(selected_number, {})
    scope = success.get("scope", {}).get("established", [])
    if (digest != selected.get("candidate_hash") or success.get("outcome") != "passed"
            or not success.get("archive_ref") or not scope):
        return []
    limitations = ["Candidate wording is not promoted knowledge",
                   "Evidence supports only the recorded verification scope"]
    if "simulate" not in scope:
        limitations.append("No retained simulation established functional behavior")
    if any(item.get("assumption") for item in problem.get("ambiguities", [])):
        limitations.append("Applicability depends on the recorded problem assumptions")

    candidates = []
    for pattern in _design_pattern_specs(problem, selected_source)[:limit]:
        identity = hashlib.sha256((selected["candidate_hash"] + "|" + pattern["name"])
                                  .encode()).hexdigest()[:16]
        candidates.append({
            "candidate_id": "exp_" + identity,
            "kind": "design_pattern", "trust_state": "candidate",
            "claim": pattern["claim"],
            "applicability": pattern["features"],
            "preconditions": pattern["features"],
            "invariants_or_actions": pattern["invariants"],
            "counterindications_or_avoid_when": pattern["avoid"],
            "limitations": limitations,
            "evidence": {
                "source_hashes": ["sha256:" + selected["candidate_hash"]],
                "attempt_ids": [selected["attempt_id"]],
                "observation_refs": [success["archive_ref"]],
                "verification_scope": scope,
            },
            "retrieved_memory_ids": list(dict.fromkeys(retrieved_memory_ids)),
        })
    return candidates


def _validate_experience_candidate(candidate: dict) -> None:
    if candidate.get("kind") not in ("error_lesson", "design_pattern"):
        raise ValueError("Experience candidate has an unsupported kind")
    if candidate.get("trust_state") != "candidate":
        raise ValueError("Run-local experience must remain candidate")
    if not re.fullmatch(r"exp_[0-9a-f]{16}", str(candidate.get("candidate_id", ""))):
        raise ValueError("Experience candidate has an invalid stable ID")
    if not isinstance(candidate.get("claim"), str) or not candidate["claim"].strip():
        raise ValueError("Experience candidate claim must be nonempty")
    for field in ("applicability", "preconditions", "invariants_or_actions",
                  "counterindications_or_avoid_when", "limitations", "retrieved_memory_ids"):
        values = candidate.get(field)
        if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"Experience candidate {field} must be a text list")
    evidence = candidate.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("Experience candidate evidence must be an object")
    for field in ("source_hashes", "attempt_ids", "observation_refs", "verification_scope"):
        values = evidence.get(field)
        if not isinstance(values, list) or not values or any(
                not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"Experience candidate evidence.{field} must be nonempty")
    if any(not re.fullmatch(r"sha256:[0-9a-f]{64}", value)
           for value in evidence["source_hashes"]):
        raise ValueError("Experience candidate source hashes must be SHA-256 identities")


def extract_experience(*, problem: dict, attempts: list[dict],
                       observations: dict[int, dict], selected_number: int | None,
                       selected_verified: bool, selected_source: str,
                       retrieved_memory_ids: list[str],
                       static_observations: dict[int, dict] | None = None) -> list[dict]:
    """Route verified run evidence to design and repair candidate extractors."""
    if (not selected_number or not selected_verified
            or selected_number < 1 or selected_number > len(attempts)):
        return []
    error = _error_experience_candidate(
        problem, attempts, static_observations or {}, observations,
        selected_number, retrieved_memory_ids)
    designs = _design_experience_candidates(
        problem, attempts, observations, selected_number, selected_source,
        retrieved_memory_ids)
    candidates = ([error] if error is not None else []) + designs
    for candidate in candidates:
        _validate_experience_candidate(candidate)
    identifiers = [candidate["candidate_id"] for candidate in candidates]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Experience candidate IDs must be unique within a run")
    return candidates
