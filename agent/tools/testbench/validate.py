"""Two-stage validation of specification-derived testbench configurations.

L1 delegates structure to the bundled Draft-07 schema and translates library failures
into T02 contract error codes. L2 implements the cross-field ``R-VAL-*`` rules. A
rejected configuration is always ``unknown``: mapping a config problem to ``failed``
would push the solver into pointless RTL repair (contract 7.1).

The tool never calls a model, never starts a simulator, and never opens a path that
comes from config content or from a caller string. The single file read is the
module-bundled schema resource at a fixed path.
"""

from dataclasses import dataclass, field
import hashlib
import itertools
import json
from pathlib import Path
import re

import jsonschema

from agent.tools.types import ToolResult


VERSION = "t03-config-validate-v1"

# R-VAL-007 / LIB-V: hard comparison until the T04 component registry exists.
SUPPORTED_LIBRARY_VERSION = "components-v1"

_DRAFT7 = "http://json-schema.org/draft-07/schema#"
SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "testbench_config.schema.json"

# Contract 2.9 defaults. A budget above its default is a relaxation (R-VAL-BUDGET-RELAXED).
BUDGET_DEFAULTS = {"max_components": 64, "max_nets": 128, "max_checks": 256,
                   "max_schedule_cycles": 512, "max_expanded_stimulus_cycles": 4096,
                   "max_reset_pulses": 8, "max_source_chars": 100000,
                   "max_expected_literals": 20000, "max_spec_chars": 60000}

_CLASSES = ("config_invalid", "requirement_missing", "requirement_ambiguous", "unsupported",
            "budget_exceeded", "requirement_uncovered", "build_defect")

# Diagnostic class per error-code prefix (contract 2.10 / 7.1).
CODE_CLASS = {"missing_field": "config_invalid", "unknown_field": "config_invalid",
              "unknown_enum": "config_invalid", "duplicate_id": "config_invalid",
              "constant_out_of_range": "config_invalid", "unknown_ref": "config_invalid",
              "illegal_connection": "config_invalid", "combinational_loop": "config_invalid",
              "next_state_cycle": "config_invalid", "priority_incomplete": "config_invalid",
              "design_class_mismatch": "config_invalid", "quote_not_verbatim": "config_invalid",
              "quote_contains_elision": "config_invalid", "reset_pulse_overlap": "config_invalid",
              "reset_pulse_out_of_range": "config_invalid", "drain_insufficient": "config_invalid",
              "window_out_of_range": "config_invalid",
              "stable_window_needs_prior_cycle": "config_invalid",
              "sequence_length": "config_invalid", "fsm_transition_incomplete": "config_invalid",
              "random_weights_invalid": "config_invalid",
              "random_value_out_of_range": "config_invalid",
              "fsm_transition_unproven": "config_invalid",
              "fsm_when_reads_committed": "config_invalid",
              "uninitialized_state_read": "config_invalid",
              "reset_polarity_mismatch": "config_invalid", "reset_mode_mismatch": "config_invalid",
              "counter_limit_inconsistent": "config_invalid",
              "shift_amount_negative": "config_invalid", "slice_out_of_range": "config_invalid",
              "concat_width": "config_invalid", "extend_width": "config_invalid",
              "lut_table": "config_invalid", "mux_arity": "config_invalid",
              "decode_width": "config_invalid", "encode_width": "config_invalid",
              "priority_select_arity": "config_invalid", "queue_count_width": "config_invalid",
              "memory_collision": "config_invalid", "prompt_text_mismatch": "config_invalid",
              "provenance_synthetic_inconsistent": "config_invalid",
              "model_provenance_inconsistent": "config_invalid",
              "evaluation_side_material_accessed": "config_invalid",
              "structural_requirement_with_runtime_check": "config_invalid",
              "unknown_requirement": "config_invalid", "design_note_on_real_problem": "config_invalid",
              "sequence_next_gated_test": "config_invalid",
              "reset_port_driven_by_stimulus": "config_invalid",
              "reset_release_race": "config_invalid", "config_invalid": "config_invalid",
              "requirement_uncovered": "requirement_uncovered",
              "requirement_missing": "requirement_missing",
              "requirement_ambiguous": "requirement_ambiguous",
              "unsupported": "unsupported", "budget_exceeded": "budget_exceeded",
              "budget_relaxed": "config_invalid", "build_defect": "build_defect"}

# Contract 3.6 / 4.3: which input slots contribute a mandatory priority operation.
OPERATION_SLOT = {
    "reg": {"enable": "enable", "load": "load", "parallel_load": "parallel_load"},
    "counter": {"enable": "count", "load": "load"},
    "bcd_counter": {"enable": "count", "load": "load"},
    "gray_counter": {"enable": "count", "load": "load"},
    "shift_register": {"enable": "enable", "parallel_load": "parallel_load"},
    "fsm": {"enable": "enable"},
    "timer": {"start": "start", "pause": "pause", "tick_enable": "count", "reload_trigger": "load"},
    "queue": {"enq": "enq", "deq": "deq", "clear": "clear", "clear_and_load": "clear_and_load"},
    "memory": {},
}

# R-VAL-PRIORITY (c): the last item is hold or that kind's own default action.
DEFAULT_ITEM = {"reg": {"hold", "enable"}, "counter": {"hold", "count"},
                "bcd_counter": {"hold", "count"}, "gray_counter": {"hold", "count"},
                "shift_register": {"hold", "enable"}, "fsm": {"hold", "enable"},
                "timer": {"hold", "tick", "count"}, "queue": {"hold", "enq", "deq"}, "memory": {"hold"}}

# R-VAL-001: conditionally required params the schema cannot express per kind. The queue
# semantics fields belong to R-VAL-QUEUE-FULL-PARAMS and memory's four to R-VAL-MEMORY,
# so exactly one rule produces each code.
PARAMS_REQUIRED = {
    "arith": ("op",), "logic": ("op",), "compare": ("op",), "reduce": ("op",),
    "shift": ("op", "amount"), "mux": ("select_width",), "priority_select": ("n", "polarity"),
    "bits": ("op",), "decode": ("n",), "encode": ("n", "priority"),
    "lut": ("in_width", "table"),
    "reg": ("width",), "counter": ("width", "step"),
    "bcd_counter": ("digits",), "gray_counter": ("width",),
    "shift_register": ("stages", "width"),
    "fsm": ("states", "initial_state", "encoding", "transitions"),
    "timer": ("width", "mode", "reload_value", "on_done", "done_pulse_width"),
    "queue": ("depth", "width", "count_width", "enq_latency", "deq_latency"),
    "memory": ("depth", "width"),
}

STATEFUL_KINDS = ("reg", "counter", "bcd_counter", "gray_counter", "shift_register",
                  "fsm", "timer", "queue", "memory")

# R-VAL-001 handwritten part: the `inputs` slots each kind consumes. `mux` and
# `priority_select` in0.. slots belong to R-VAL-MUX / R-VAL-PSEL, which count them against
# params, so only their fixed slots appear here.
INPUTS_REQUIRED = {
    "arith": ("a",), "logic": ("a",), "compare": ("a", "b"), "reduce": ("a",),
    "shift": ("a",), "bits": ("a",), "decode": ("a",), "encode": ("a",),
    "lut": ("a",), "mux": ("sel",), "priority_select": (), "reg": ("d",),
}

CHECK_BASE_FIELDS = frozenset(("id", "requirement_id", "kind", "on_fail", "message",
                               "when", "latency_cycles", "in_flight_cycles"))
CHECK_KIND_FIELDS = {
    "output_equals": frozenset(("target_port", "expect")),
    "output_in_range": frozenset(("target_port", "min", "max", "signed")),
    "output_changed_by": frozenset(("target_port", "value", "only_when_changed")),
    "output_stable": frozenset(("target_port", "while")),
    "never_unknown": frozenset(("ports",)),
    "pulse_count": frozenset(("target_port", "edge", "expected")),
    "sequence_next": frozenset(("start_event", "test_net", "num_cks", "overlapping")),
    "queue_protocol": frozenset(("queue_instance", "no_overflow", "no_underflow",
                                 "order_preserved", "value_integrity")),
    "fsm_path": frozenset(("fsm_instance", "expected_states", "allow_repeats")),
    "final_value": frozenset(("target_kind", "target", "expect")),
    "handshake": frozenset(("req_port", "ack_port", "max_wait_cycles")),
}
QUEUE_BOOLEANS = frozenset(("no_overflow", "no_underflow", "order_preserved", "value_integrity"))

# Cycle-sampled kinds must state their latency pair explicitly.
WHEN_REQUIRED_KINDS = frozenset(k for k in CHECK_KIND_FIELDS if k != "final_value")

OVL_BACKEND_TOKENS = ("ovl", "sva", "assertion_ip")
BACKEND_KEYS = ("backend", "assertion_backend", "checker_backend")

# Maps whose keys are named in brackets, as the contract writes `encoding[<state_id>]`.
MAP_KEYS = frozenset(("encoding",))

# Arrays whose elements are named in a contract path (contract 2.1 error-code examples).
ID_KEYS = {"requirements": "id", "nets": "id", "components": "id", "checks": "id",
           "constants": "id", "sources": "id", "ports": "name", "outputs": "name",
           "quotes": None, "transitions": None, "fsm_outputs": "name", "states": None,
           "schedule": None, "reset_pulses": None}

RULE_IDS = (
    "R-VAL-001", "R-VAL-002", "R-VAL-003", "R-VAL-004", "R-VAL-005", "R-VAL-006", "R-VAL-007",
    "R-VAL-CLASS-001", "R-VAL-CLASS-002", "R-VAL-CLASS-003", "R-VAL-CLASS-004", "R-VAL-CLASS-005",
    "R-VAL-PROV-001", "R-VAL-PROV-002", "R-VAL-PROV-SYNTHETIC", "R-VAL-PROV-003", "R-VAL-PROV-004",
    "R-VAL-PROV-LOCATOR-OPAQUE",
    "R-VAL-REQ-COVER", "R-VAL-REQ-NOFABRICATED-CHECK", "R-VAL-REQ-EVIDENCE", "R-VAL-REQ-QUOTE",
    "R-VAL-REQ-QUOTE-SPLICE", "R-VAL-REQ-DERIVED", "R-VAL-REQ-SOURCE-KIND",
    "R-VAL-PORT-001", "R-VAL-PORT-002", "R-VAL-PORT-003", "R-VAL-PORT-004", "R-VAL-PORT-005",
    "R-VAL-CLK-001", "R-VAL-CLK-002", "R-VAL-CLK-003", "R-VAL-RST-AGREE", "R-VAL-RST-AGREE-MODE",
    "R-VAL-RST-VALUE", "R-VAL-CLK-PERIOD",
    "R-VAL-CONN-001", "R-VAL-CONN-002", "R-VAL-CONN-003", "R-VAL-CONN-004", "R-VAL-CONN-005",
    "R-VAL-CONN-006", "R-VAL-CONN-007",
    "R-VAL-STATE-CYCLE", "R-VAL-PRIORITY", "R-VAL-FSM-FULL", "R-VAL-FSM-WHEN", "R-VAL-FSM-ENCODING",
    "R-VAL-TIMING-DECL", "R-VAL-COUNTER-DIR", "R-VAL-COUNTER-LIMIT", "R-VAL-COMPARE-OPS",
    "R-VAL-LOGIC-WIDTH", "R-VAL-SHIFT-AMOUNT", "R-VAL-BITS-SLICE", "R-VAL-BITS-CONCAT",
    "R-VAL-BITS-EXTEND", "R-VAL-LUT", "R-VAL-MUX", "R-VAL-DECODE", "R-VAL-ENCODE", "R-VAL-PSEL",
    "R-VAL-QUEUE-FULL-PARAMS", "R-VAL-QUEUE-COUNT", "R-VAL-MEMORY",
    "R-VAL-STIM-NO-RESET-DRIVE", "R-VAL-STIM-RESET-PULSE-OVERLAP", "R-VAL-STIM-BUDGET",
    "R-VAL-STIM-SEQ-LEN", "R-VAL-STIM-RANDOM", "R-VAL-STIM-DRAIN", "R-VAL-STIM-WINDOW",
    "R-VAL-STIM-STABLE-FROM", "R-VAL-STIM-COMPLETE",
    "R-VAL-CHK-FIELDS-FOR-KIND", "R-VAL-CHK-LATENCY-EXPLICIT", "R-VAL-CHK-LITERAL-RANGE",
    "R-VAL-CHK-NET-REF", "R-VAL-CHK-ONFAIL", "R-VAL-CHK-OVL-BACKEND", "R-VAL-CHK-QUEUE-BOOLEANS",
    "R-VAL-CHK-SEQ-NEXT",
    "R-VAL-BUDGET-RELAXED", "R-VAL-BUDGET-EXPAND",
)

# Rules owned by the L1 translation layer rather than by a semantic function.
TRANSLATED_RULES = ("R-VAL-002", "R-VAL-003", "R-VAL-CLASS-001", "R-VAL-CLASS-002",
                    "R-VAL-CLASS-003", "R-VAL-CLASS-004", "R-VAL-CLK-002", "R-VAL-CLK-PERIOD",
                    "R-VAL-PORT-004", "R-VAL-PORT-005", "R-VAL-BUDGET-RELAXED")

TRANSLATION_OWNERSHIP = {
    "R-VAL-001": "required -> missing_field (plus the hand-written conditional-required part)",
    "R-VAL-002": "additionalProperties -> unknown_field",
    "R-VAL-003": "enum/const and oneOf discriminator -> unknown_enum",
    "R-VAL-CLASS-001": "allOf then not(clocking) -> design_class_mismatch:combinational_with_clocking",
    "R-VAL-CLASS-002": "allOf then components items not -> design_class_mismatch:stateful_component",
    "R-VAL-CLASS-003": "allOf then stimulus reset_pulses maxItems -> design_class_mismatch:reset_pulse_in_combinational",
    "R-VAL-CLASS-004": "allOf then required clocking -> design_class_mismatch:sequential_without_clocking",
    "R-VAL-CLK-002": "const on clocking.compare_phase -> unknown_enum:clocking.compare_phase",
    "R-VAL-CLK-PERIOD": "numeric bounds on clocking.period_ns",
    "R-VAL-PROV-LOCATOR-OPAQUE": "no config-driven file access exists in this module; ex6 proves "
                                 "unresolvable locators are never read",
    "R-VAL-PORT-004": "direction enum with value inout -> unsupported:inout_port",
    "R-VAL-PORT-005": "minimum/maximum on width, out_width, to_width",
    "R-VAL-BUDGET-RELAXED": "maximum on budgets.<field> -> budget_relaxed:<field>",
    "R-VAL-STIM-RESET-PULSE-OVERLAP": "maxItems on stimulus.reset_pulses -> "
                                      "budget_exceeded:max_reset_pulses (the schema encodes the "
                                      "same cap as maxItems: 8)",
    "R-VAL-PROV-002": "pattern on provenance.set_id -> unknown_enum:set_id (and never rejects "
                      "on absent optional dataset metadata)",
}


class SchemaDialectError(RuntimeError):
    """The bundled schema is not Draft-07, or the library cannot honour that dialect.

    Declaring one dialect while validating under another is refused instead of
    silently degrading to a weaker check.
    """


def _load_schema():
    # The only file this module reads. The path is fixed here, never config or caller data.
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _draft7_validator(schema):
    if not hasattr(jsonschema, "Draft7Validator"):
        raise SchemaDialectError("jsonschema provides no Draft7Validator")
    return jsonschema.Draft7Validator(schema)


_SCHEMA = _load_schema()
if _SCHEMA.get("$schema") != _DRAFT7:
    raise SchemaDialectError("bundled schema declares %r, expected %r"
                             % (_SCHEMA.get("$schema"), _DRAFT7))
_VALIDATOR = _draft7_validator(_SCHEMA)

# The design_class constraints the schema expresses with top-level allOf/if-then.
# Each entry is (rule id, error code, absolute schema path prefix, extra validator name),
# derived from the schema itself so the mapping never depends on branch ordering.
_CLASS_BRANCHES = []
for _index, _branch in enumerate(_SCHEMA.get("allOf", [])):
    _kind = (_branch.get("if", {}).get("properties", {}).get("design_class", {}) or {}).get("const")
    _then = _branch.get("then") or {}
    if _kind is None or not _then:
        continue
    _prefix = ("allOf", _index, "then")
    if _kind == "sequential" and "clocking" in _then.get("required", []):
        _CLASS_BRANCHES.append(("R-VAL-CLASS-004", "design_class_mismatch:sequential_without_clocking",
                                _prefix + ("required",), "required"))
    elif _kind == "combinational":
        if "not" in _then:
            _CLASS_BRANCHES.append(("R-VAL-CLASS-001",
                                    "design_class_mismatch:combinational_with_clocking",
                                    _prefix + ("not",), "not"))
        _properties = _then.get("properties") or {}
        if "items" in (_properties.get("components") or {}):
            _CLASS_BRANCHES.append(("R-VAL-CLASS-002", None,
                                    _prefix + ("properties", "components", "items"), "not"))
        _pulses = (((_properties.get("stimulus") or {}).get("properties") or {})
                   .get("reset_pulses") or {})
        if "maxItems" in _pulses:
            _CLASS_BRANCHES.append(("R-VAL-CLASS-003",
                                    "design_class_mismatch:reset_pulse_in_combinational",
                                    _prefix + ("properties", "stimulus", "properties",
                                               "reset_pulses"), "maxItems"))


def _clog2(value):
    return max(0, (int(value) - 1).bit_length())


def _representable(value, width, signed):
    width = int(width)
    value = int(value)
    if signed:
        return -(1 << (width - 1)) <= value <= (1 << (width - 1)) - 1
    return 0 <= value <= (1 << width) - 1


def _pointer(tokens):
    """RFC 6901 pointer: `~` is `~0` and `/` is `~1`, so object keys survive verbatim."""
    if not tokens:
        return ""
    return "/" + "/".join(str(token).replace("~", "~0").replace("/", "~1") for token in tokens)


def _cpath(config, tokens):
    """Render a location the way the contract writes it: checks[chk_q_all].latency_cycles."""
    if not tokens:
        return "<root>"
    segments = []
    node = config
    parent = None
    for token in tokens:
        if isinstance(token, int):
            element = node[token] if isinstance(node, list) and token < len(node) else None
            key = ID_KEYS.get(parent)
            ident = None
            if isinstance(element, dict):
                ident = element.get(key) if key else element.get("id")
            label = "%s[%s]" % (parent, ident if ident is not None else token)
            if segments and segments[-1] == str(parent):
                segments[-1] = label
            else:
                segments.append(label)
            node = element
            parent = None
            continue
        node = node.get(token) if isinstance(node, dict) else None
        if parent in MAP_KEYS and segments:
            segments[-1] = "%s[%s]" % (parent, token)
        else:
            segments.append(str(token))
        parent = token
    return ".".join(segments)


def _component_entries(config):
    """(index, component) for the elements that are component objects; L1 reports the rest."""
    return [(index, item) for index, item in enumerate(config["components"])
            if isinstance(item, dict)]


def _named(items, key):
    """The declared objects in an array, ignoring the elements L1 already rejected as malformed.

    A config that fails structure has no meaningful semantics, so the lookup tables that L2
    rules rely on skip anything that is not an object carrying its name. L1 still reports it.
    """
    return [item for item in items if isinstance(item, dict) and key in item]


@dataclass
class _Context:
    """One validation run: the config, the caller-supplied prompt text, the findings."""

    config: dict
    prompt_text: str
    findings: list = field(default_factory=list)

    @property
    def ports(self):
        return {item["name"]: item for item in _named(self.config["interface"]["ports"], "name")}

    @property
    def nets(self):
        return {item["id"]: item for item in _named(self.config["nets"], "id")}

    @property
    def components(self):
        return {item["id"]: item for item in _named(self.config["components"], "id")}

    @property
    def constants(self):
        return {item["id"]: item for item in _named(self.config["constants"], "id")}

    @property
    def sources(self):
        return {item["id"]: item
                for item in _named(self.config["stimulus"]["sources"], "id")}

    def add(self, rule_id, code, tokens=(), detail=""):
        prefix = code.split(":", 1)[0]
        diagnostic = CODE_CLASS.get(prefix)
        if diagnostic is None:
            raise AssertionError("no contract class for error code %r" % code)
        path = _pointer(list(tokens))
        self.findings.append({"rule_id": rule_id, "error_code": code, "path": path,
                              "diagnostic_class": diagnostic, "detail": detail})


def _sort_key(finding):
    return (finding["rule_id"], finding["path"], finding["error_code"])


def _deduped(findings):
    seen = {}
    for item in findings:
        seen.setdefault((item["rule_id"], item["error_code"], item["path"]), item)
    return list(seen.values())


# --- L1: structure plus translation of library failures --------------------------------

def _condition_nets(node):
    """Every net referenced anywhere inside a condition AST."""
    return [name for _, kind, name in _condition_leaves(node, ()) if kind == "net"]


# Params that name a net the component reads, rather than a literal parameter value.
NET_VALUED_PARAMS = ("step", "amount")


def _condition_leaves(node, tokens):
    """(tokens, "net" | "const", name) for every leaf reference inside a condition AST.

    A condition can hide a reference at any depth and in an operand, so existence, DUT
    independence and the next-state graph all have to come from this one traversal.
    """
    found = []
    if isinstance(node, dict):
        if isinstance(node.get("net"), str):
            found.append((tokens + ("net",), "net", node["net"]))
        operand = node.get("operand")
        if isinstance(operand, dict):
            if operand.get("kind") == "net" and isinstance(operand.get("ref"), str):
                found.append((tokens + ("operand", "ref"), "net", operand["ref"]))
            if operand.get("kind") == "const" and isinstance(operand.get("constant"), str):
                found.append((tokens + ("operand", "constant"), "const", operand["constant"]))
        for key in ("terms", "term"):
            child = node.get(key)
            if isinstance(child, list):
                for position, item in enumerate(child):
                    found.extend(_condition_leaves(item, tokens + (key, position)))
            elif isinstance(child, dict):
                found.extend(_condition_leaves(child, tokens + (key,)))
    return found


def _component_reads(component):
    """Every net this component reads, as (relative tokens, net id) pairs."""
    found = []
    for slot, net_id in sorted((component.get("inputs") or {}).items()):
        found.append((["inputs", slot], net_id))
    params = component.get("params") or {}
    for name in NET_VALUED_PARAMS:
        value = params.get(name)
        if isinstance(value, str):
            found.append((["params", name], value))
    for t_index, transition in enumerate(params.get("transitions") or []):
        base = ["params", "transitions", t_index, "when"]
        for tokens, kind, net_id in _condition_leaves(transition.get("when"), tuple(base)):
            if kind == "net":
                found.append((list(tokens), net_id))
    return found


def _branch_for_kind(branch, value):
    """Does this oneOf branch fix `kind` to a set containing value?"""
    schema = branch
    for _ in range(3):
        if not isinstance(schema, dict):
            return False
        if "$ref" in schema:
            schema = _resolve_ref(schema["$ref"])
            continue
        break
    kinds = ((schema.get("properties") or {}).get("kind") or {})
    allowed = kinds.get("enum")
    if allowed is not None:
        return value in allowed
    if "const" in kinds:
        return value == kinds["const"]
    return False


def _resolve_ref(reference):
    node = _SCHEMA
    for part in reference.lstrip("#/").split("/"):
        node = node[part]
    return node


def _structural_findings(config):
    context = _Context(config, "")
    for error in _VALIDATOR.iter_errors(config):
        _translate(context, error, 0)
    findings = _inout_redirect(_queue_required_redirect(_deduped(context.findings)))
    return sorted(findings, key=_sort_key)


def _translate(context, error, depth):
    config = context.config
    # The library already yields ints for array indexes and verbatim strings for object
    # keys, so the tokens are carried unchanged.
    tokens = list(error.absolute_path)
    validator = error.validator

    if validator in ("oneOf", "anyOf") and getattr(error, "context", None):
        instance = error.instance
        branches = error.schema.get(validator) or []
        discriminators = [_kind_enum(branch) for branch in branches]
        discriminated = bool(branches) and all(discriminators)
        kind = instance.get("kind") if isinstance(instance, dict) else None
        if discriminated and isinstance(instance, dict):
            if kind is None:
                # Every branch requires `kind`, so the one violation here is the absent
                # discriminator, not an invented per-branch failure.
                context.add("R-VAL-001", "missing_field:%s" % _cpath(config, tokens + ["kind"]),
                            tokens + ["kind"])
                return
            selected = [branch for branch in branches if _branch_for_kind(branch, kind)]
            if not selected:
                known = sorted({item for allowed in discriminators for item in allowed})
                context.add("R-VAL-003", "unknown_enum:%s=%s"
                            % (_cpath(config, tokens + ["kind"]), kind), tokens + ["kind"],
                            "expected one of %s" % ",".join(known))
                return

            if depth < 3:
                for child in _errors_in_branch(error.context, branches, kind):
                    _translate(context, child, depth + 1)
                return
        # A type-shaped union (e.g. reset.value integer | "from_clocking") has no per-branch
        # location worth reporting separately: one finding at the union's own path keeps the
        # "one violation, one code" rule.
        allowed = sorted({item for kinds in discriminators if kinds for item in kinds})
        expected = ("an object of kind %s" % ",".join(allowed) if allowed else
                    " or ".join(sorted({str(branch.get("const") or branch.get("type") or "schema")
                                        for branch in branches if isinstance(branch, dict)})))
        context.add("R-VAL-SCHEMA-UNMAPPED",
                    "config_invalid:%s" % _cpath(config, tokens), tokens,
                    "%s expects %s, not %s"
                    % (validator, expected, type(error.instance).__name__))
        return

    branch = _class_branch(context, error, tokens)
    if branch:
        return

    if validator == "required":
        instance = error.instance if isinstance(error.instance, dict) else {}
        for key in sorted(k for k in error.validator_value if k not in instance):
            rule = "R-VAL-001"
            context.add(rule, "missing_field:%s" % _cpath(config, tokens + [key]), tokens + [key])
        return
    if validator == "additionalProperties":
        allowed = set((error.schema.get("properties") or {}).keys())
        instance = error.instance if isinstance(error.instance, dict) else {}
        for key in sorted(set(instance) - allowed):
            context.add("R-VAL-002", "unknown_field:%s" % _cpath(config, tokens + [key]),
                        tokens + [key])
        return
    if validator == "enum":
        context.add("R-VAL-003", "unknown_enum:%s=%s" % (_cpath(config, tokens), error.instance),
                    tokens, "expected one of %s" % ",".join(str(v) for v in error.validator_value))
        return
    if validator == "const":
        rule = "R-VAL-CLK-002" if tokens[-2:] == ["clocking", "compare_phase"] else "R-VAL-003"
        context.add(rule, "unknown_enum:%s" % _cpath(config, tokens), tokens,
                    "expected %s" % error.validator_value)
        return
    if validator == "pattern":
        if tokens[-1] == "set_id":
            context.add("R-VAL-PROV-002", "unknown_enum:set_id", tokens,
                        "expected ^set_[0-9]{2}$")
            return
        _unmapped(context, error, tokens)
        return
    if validator == "maximum":
        if len(tokens) == 2 and tokens[0] == "budgets" and tokens[1] in BUDGET_DEFAULTS:
            context.add("R-VAL-BUDGET-RELAXED", "budget_relaxed:%s" % tokens[1], tokens,
                        "contract default is %s" % BUDGET_DEFAULTS[tokens[1]])
            return
        if tokens[-1] in ("width", "out_width", "to_width"):
            context.add("R-VAL-PORT-005", "config_invalid:%s" % _cpath(config, tokens), tokens,
                        "width must be between 1 and 1024")
            return
        _unmapped(context, error, tokens)
        return
    if validator in ("minimum", "exclusiveMinimum", "exclusiveMaximum"):
        if tokens[-2:] == ["clocking", "period_ns"]:
            context.add("R-VAL-CLK-PERIOD", "config_invalid:%s" % _cpath(config, tokens), tokens,
                        "period_ns must be a positive number")
            return
        if tokens[-1] in ("width", "out_width", "to_width"):
            context.add("R-VAL-PORT-005", "config_invalid:%s" % _cpath(config, tokens), tokens,
                        "width must be between 1 and 1024")
            return
        _unmapped(context, error, tokens)
        return
    if validator == "maxItems":
        if tokens[-1] == "reset_pulses":
            context.add("R-VAL-STIM-RESET-PULSE-OVERLAP", "budget_exceeded:max_reset_pulses",
                        tokens, "%d pulses against a budget of %s"
                        % (len(error.instance or ()), error.validator_value))
            return
        _unmapped(context, error, tokens)
        return
    _unmapped(context, error, tokens)


def _kind_enum(branch):
    schema = branch
    for _ in range(3):
        if not isinstance(schema, dict):
            return None
        if "$ref" in schema:
            schema = _resolve_ref(schema["$ref"])
            continue
        break
    kinds = ((schema.get("properties") or {}).get("kind") or {})
    return set(kinds.get("enum") or ([kinds["const"]] if "const" in kinds else ())) or None


def _errors_in_branch(children, branches, kind):
    """Keep only the errors of the branch the discriminator selects; report nothing else.

    Reporting every branch would invent collateral codes for a second branch the
    instance was never meant to satisfy.
    """
    keep = []
    for child in children:
        index = _branch_index(list(child.absolute_schema_path))
        if index is not None and index < len(branches) and _branch_for_kind(branches[index], kind):
            keep.append(child)
    return keep or list(children)


def _branch_index(path):
    """The union branch a child error came from, read off its absolute schema path."""
    found = None
    for position, token in enumerate(path[:-1]):
        if token in ("oneOf", "anyOf") and isinstance(path[position + 1], int):
            found = path[position + 1]
    return found


def _unmapped(context, error, tokens):
    context.add("R-VAL-SCHEMA-UNMAPPED",
                "config_invalid:%s" % _cpath(context.config, tokens), tokens,
                "schema keyword %s has no contract error code (reported to T02)" % error.validator)


def _class_branch(context, error, tokens):
    config = context.config
    path = tuple(error.absolute_schema_path)
    for rule, code, prefix, validator in _CLASS_BRANCHES:
        if path[:len(prefix)] != prefix or error.validator != validator:
            continue
        if rule == "R-VAL-CLASS-002":
            kind = None
            element = error.instance
            if not isinstance(element, dict) and len(tokens) > 1 and isinstance(tokens[1], int) \
                    and tokens[0] == "components" and tokens[1] < len(config["components"]):
                element = config["components"][tokens[1]]
            if isinstance(element, dict) and element.get("kind") in STATEFUL_KINDS:
                kind = element.get("kind")
            if kind is None:
                # The branch's `not` also rejects an element that is not a component object at
                # all. That is a type violation the library reports on its own, so translating it
                # as "stateful component in a combinational design" would invent a violation.
                return False
            context.add(rule, "design_class_mismatch:stateful_component:%s" % kind, tokens,
                        "combinational designs must not use stateful components")
            return True
        if rule == "R-VAL-CLASS-001":
            context.add(rule, code, ["clocking"], "combinational designs must omit clocking")
            return True
        if rule == "R-VAL-CLASS-003":
            context.add(rule, code, ["stimulus", "reset_pulses"],
                        "combinational designs must not schedule reset pulses")
            return True
        context.add(rule, code, [], "sequential designs must declare clocking")
        return True
    return False


def _inout_redirect(findings):
    """A declared inout port is an unsupported capability, not a bare unknown enum."""
    out = []
    for item in findings:
        if item["rule_id"] == "R-VAL-003" and item["error_code"].startswith("unknown_enum:interface") \
                and item["error_code"].endswith("=inout"):
            out.append({"rule_id": "R-VAL-PORT-004", "error_code": "unsupported:inout_port",
                        "path": item["path"], "diagnostic_class": "unsupported",
                        "detail": "bidirectional or interface ports are outside the component library"})
        else:
            out.append(item)
    return out


def _queue_required_redirect(findings):
    """The four queue_protocol booleans are owned by R-VAL-CHK-QUEUE-BOOLEANS."""
    for item in findings:
        if item["rule_id"] == "R-VAL-001" and item["path"].startswith("/checks/") \
                and item["path"].rsplit("/", 1)[-1] in QUEUE_BOOLEANS:
            item["rule_id"] = "R-VAL-CHK-QUEUE-BOOLEANS"
    return findings


# --- L2: cross-field semantic rules ----------------------------------------------------

_RULES = []


def _rule(rule_id):
    def decorator(function):
        _RULES.append((rule_id, function))
        function.rule_id = rule_id
        return function
    return decorator


def _noop(rule_id, reason):
    """Register a rule whose enforceable content lives elsewhere, with the reason kept."""
    def function(config, context):
        del config, context
        return ()
    function.__doc__ = reason
    _RULES.append((rule_id, function))


@_rule("R-VAL-001")
def _conditional_required(config, context):
    """Conditionally required params and input slots; unconditional `required` is L1's."""
    for index, component in _component_entries(config):
        if not isinstance(component, dict):
            continue
        params = component.get("params") or {}
        for name in PARAMS_REQUIRED.get(component.get("kind"), ()):
            if name not in params:
                context.add("R-VAL-001", "missing_field:%s"
                            % _cpath(config, ["components", index, "params", name]),
                            ["components", index, "params", name])
        inputs = component.get("inputs") or {}
        for slot in _required_input_slots(component):
            if slot in inputs:
                continue
            context.add("R-VAL-001", "missing_field:%s"
                        % _cpath(config, ["components", index, "inputs", slot]),
                        ["components", index, "inputs", slot],
                        "%s needs the %r input slot" % (component.get("kind"), slot))


_noop("R-VAL-002",
      "Unknown fields are schema-expressed (additionalProperties: false) and translated to "
      "unknown_field:<path> by L1; the only semantic addition is R-VAL-CHK-FIELDS-FOR-KIND, "
      "which owns fields a schema object legitimately allows for other check kinds.")


@_rule("R-VAL-003")
def _unknown_enum_semantic_part(config, context):
    """Enums are L1's; this part covers the enum-valued references the schema cannot express."""
    for index, component in _component_entries(config):
        params = component.get("params") or {}
        op = params.get("op")
        allowed = OPS_FOR_KIND.get(component["kind"])
        if op is not None and allowed and op not in allowed:
            context.add("R-VAL-003", "unknown_enum:%s=%s"
                        % (_cpath(config, ["components", index, "params", "op"]), op),
                        ["components", index, "params", "op"],
                        "%s takes %s" % (component["kind"], ",".join(sorted(allowed))))
        direction = params.get("direction")
        directions = ({"left", "right"} if component["kind"] == "shift_register"
                      else {"up", "down"})
        if direction is not None and direction not in directions:
            context.add("R-VAL-003", "unknown_enum:%s=%s" % (
                _cpath(config, ["components", index, "params", "direction"]), direction),
                ["components", index, "params", "direction"],
                "%s takes %s" % (component["kind"], ",".join(sorted(directions))))


OPS_FOR_KIND = {"arith": {"add", "sub", "mul_low", "mul_high", "neg", "min", "max"},
                 "logic": {"and", "or", "xor", "nand", "nor", "xnor", "not"},
                 "compare": {"eq", "ne", "lt", "le", "gt", "ge"},
                 "shift": {"shl", "shr", "ashr", "rotl", "rotr"},
                 "reduce": {"and", "or", "xor"},
                 "bits": {"slice", "concat", "zext", "sext", "truncate"}}


def _required_input_slots(component):
    """The input slots a kind must have, which Draft-07 cannot tie to `kind` or `params.op`.

    Declaring these here is the handwritten half of R-VAL-001, and it is also what keeps the
    rules that read a slot from failing on a configuration that never supplied it.
    """
    kind = component.get("kind")
    if kind not in INPUTS_REQUIRED:
        return ()
    slots = list(INPUTS_REQUIRED[kind])
    params = component.get("params") or {}
    op = params.get("op")
    if kind == "arith" and op != "neg":
        slots.append("b")
    elif kind == "logic" and op != "not":
        slots.append("b")
    elif kind == "bits" and op == "concat":
        slots.append("b")
    return tuple(slots)


@_rule("R-VAL-004")
def _duplicate_ids(config, context):
    # R-VAL-004 uniqueness is per array: an id lives in its own namespace, so a net and a
    # component may legitimately share a name.
    for array in ("requirements", "nets", "components", "checks", "constants"):
        first = {}
        for index, item in enumerate(config[array]):
            identifier = item.get("id")
            if identifier in first:
                context.add("R-VAL-004", "duplicate_id:%s" % identifier,
                            [array, index, "id"], "first declared at %s" % first[identifier])
            else:
                first[identifier] = "%s[%d]" % (array, index)
    first = {}
    for index, port in enumerate(config["interface"]["ports"]):
        if port["name"] in first:
            context.add("R-VAL-004", "duplicate_id:%s" % port["name"],
                        ["interface", "ports", index, "name"],
                        "port declared twice, first at %s" % first[port["name"]])
        else:
            first[port["name"]] = "interface.ports[%d]" % index


@_rule("R-VAL-005")
def _constants_representable(config, context):
    for index, constant in enumerate(config["constants"]):
        if not _representable(constant["value"], constant["width"], constant["signed"]):
            context.add("R-VAL-005", "constant_out_of_range:%s" % constant["id"],
                        ["constants", index, "value"],
                        "%s does not fit %d bits signed=%s"
                        % (constant["value"], constant["width"], constant["signed"]))


@_rule("R-VAL-006")
def _reference_integrity(config, context):
    """Every reference must resolve to an already declared object of the right shape."""
    ports, nets, components, constants, sources = (context.ports, context.nets,
                                                   context.components, context.constants,
                                                   context.sources)

    def missing(tokens, value):
        context.add("R-VAL-006", "unknown_ref:%s=%s" % (_cpath(config, tokens), value), tokens)

    for index, net in enumerate(config["nets"]):
        driver = net.get("driver") or {}
        kind = driver.get("kind")
        if kind in ("port_input", "port_output"):
            expected = "input" if kind == "port_input" else "output"
            port = ports.get(driver.get("port"))
            if port is None or port.get("direction") != expected:
                missing(["nets", index, "driver", "port"], driver.get("port"))
        elif kind == "const":
            if driver.get("constant") not in constants:
                missing(["nets", index, "driver", "constant"], driver.get("constant"))
        elif kind == "component_output":
            component = components.get(driver.get("instance"))
            if component is None:
                missing(["nets", index, "driver", "instance"], driver.get("instance"))
            elif not _exports(component, driver.get("output")):
                missing(["nets", index, "driver", "output"],
                        "%s.%s" % (driver.get("instance"), driver.get("output")))
        elif kind == "stimulus":
            if driver.get("source") not in sources:
                missing(["nets", index, "driver", "source"], driver.get("source"))

    for index, component in _component_entries(config):
        if not isinstance(component, dict):
            continue
        for tokens, net_id in _component_reads(component):
            if net_id not in nets:
                missing(["components", index] + tokens, net_id)
        params = component.get("params") or {}
        for t_index, transition in enumerate(params.get("transitions") or []):
            for tokens, kind, name in _condition_leaves(transition.get("when"),
                                                         tuple(["params", "transitions",
                                                                t_index, "when"])):
                if kind == "const" and name not in constants:
                    missing(["components", index] + list(tokens), name)
        initial = component.get("initial")
        if isinstance(initial, dict) and initial.get("const") not in constants:
            missing(["components", index, "initial", "const"], initial.get("const"))
        if component["kind"] == "fsm":
            states = set(params.get("states") or [])
            if params.get("initial_state") not in states:
                missing(["components", index, "params", "initial_state"], params.get("initial_state"))
            for state in sorted(params.get("encoding") or {}):
                if state not in states:
                    missing(["components", index, "params", "encoding", state], state)
            for t_index, transition in enumerate(params.get("transitions") or []):
                for name in ("from", "to"):
                    value = transition.get(name)
                    if value != "*" and value not in states:
                        missing(["components", index, "params", "transitions", t_index, name], value)
            for o_index, output in enumerate(params.get("fsm_outputs") or []):
                if output.get("match") is not None and output["match"] not in states:
                    missing(["components", index, "params", "fsm_outputs", o_index, "match"],
                            output.get("match"))

    clocking = config.get("clocking") or {}
    if clocking:
        clock = ports.get(clocking.get("clock_port"))
        if clock is None or clock.get("direction") != "input":
            missing(["clocking", "clock_port"], clocking.get("clock_port"))
        reset = clocking.get("reset") or {}
        port = ports.get(reset.get("port"))
        if port is None or port.get("direction") != "input":
            missing(["clocking", "reset", "port"], reset.get("port"))

    for index, source in enumerate(config["stimulus"]["sources"]):
        if source.get("port") not in ports:
            missing(["stimulus", "sources", index, "port"], source.get("port"))
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            if slot not in sources:
                missing(["stimulus", "schedule", index, "assign", slot], slot)
            if pattern.get("kind") == "net" and pattern.get("ref") not in nets:
                missing(["stimulus", "schedule", index, "assign", slot, "ref"], pattern.get("ref"))

    for index, check in enumerate(config["checks"]):
        expect = check.get("expect") or {}
        if expect.get("kind") == "net" and expect.get("ref") not in nets:
            missing(["checks", index, "expect", "ref"], expect.get("ref"))
        if expect.get("kind") == "const" and expect.get("constant") not in constants:
            missing(["checks", index, "expect", "constant"], expect.get("constant"))
        if check.get("kind") == "final_value":
            if check.get("target_kind") == "port":
                port = ports.get(check.get("target"))
                if port is None or port.get("direction") != "output":
                    missing(["checks", index, "target"], check.get("target"))
            elif check.get("target") not in nets:
                missing(["checks", index, "target"], check.get("target"))
        if check.get("kind") == "fsm_path":
            instance = components.get(check.get("fsm_instance"))
            if instance is None or instance.get("kind") != "fsm":
                missing(["checks", index, "fsm_instance"], check.get("fsm_instance"))
            states = set((instance or {}).get("params", {}).get("states") or [])
            for position, state in enumerate(check.get("expected_states") or []):
                if state not in states:
                    missing(["checks", index, "expected_states", position], state)
        if check.get("kind") == "queue_protocol":
            instance = components.get(check.get("queue_instance"))
            if instance is None:
                missing(["checks", index, "queue_instance"], check.get("queue_instance"))
        for name in ("test_net",):
            if name in check and check[name] not in nets:
                missing(["checks", index, name], check[name])
        for name in ("while", "start_event"):
            if name in check:
                for net in _condition_nets(check[name]):
                    if net not in nets:
                        missing(["checks", index, name], net)
        if "on_event" in (check.get("when") or {}):
            for net in _condition_nets(check["when"]["on_event"]):
                if net not in nets:
                    missing(["checks", index, "when", "on_event"], net)


def _exports(component, name):
    if name is None:
        return False
    if component.get("kind") in STATEFUL_KINDS:
        return name in {item.get("name") for item in component.get("outputs", [])}
    if component.get("kind") == "arith" and name == "ovf":
        return (component.get("params") or {}).get("emit_overflow") is True
    if component.get("kind") == "encode" and name == "valid":
        return True
    return name == "out"


@_rule("R-VAL-007")
def _library_version(config, context):
    value = (config["provenance"].get("builder") or {}).get("library_version")
    if value != SUPPORTED_LIBRARY_VERSION:
        context.add("R-VAL-007", "unsupported:library_version=%s" % value,
                    ["provenance", "builder", "library_version"],
                    "this builder supports %s only (LIB-V)" % SUPPORTED_LIBRARY_VERSION)



_noop("R-VAL-CLASS-001",
      "The schema's top-level allOf branch forbids clocking for combinational designs; L1 "
      "translates that failure to design_class_mismatch:combinational_with_clocking.")
_noop("R-VAL-CLASS-002",
      "The allOf branch lists the nine stateful kinds inside components.items.not; L1 translates "
      "it to design_class_mismatch:stateful_component:<kind>. A second producer would report the "
      "same violation twice.")
_noop("R-VAL-CLASS-003",
      "reset_pulses carries maxItems: 0 in the combinational branch; L1 translates it to "
      "design_class_mismatch:reset_pulse_in_combinational.")
_noop("R-VAL-CLASS-004",
      "The sequential branch requires clocking; L1 translates it to "
      "design_class_mismatch:sequential_without_clocking.")


@_rule("R-VAL-CLASS-005")
def _class_vector_coverage(config, context):
    """Combinational stimulus vectors must all be sampled, the last one included."""
    if config["design_class"] != "combinational":
        return ()
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    sampled = set()
    for check in config["checks"]:
        when = check.get("when") or {}
        if "at_cycle" in when:
            sampled.add(when["at_cycle"])
        elif "every_cycle" in when:
            start = when.get("from_cycle", 0)
            stop = when.get("to_cycle", start)
            sampled.update(range(start, stop + 1))
        elif check.get("kind") == "final_value":
            sampled.add(total - 1)
    if total and (total - 1) not in sampled:
        context.add("R-VAL-CLASS-005", "design_class_mismatch:vector_count",
                    ["stimulus", "schedule"], "vector %d is never sampled" % (total - 1))


@_rule("R-VAL-PROV-001")
def _prompt_hash(config, context):
    declared = config["provenance"]["prompt_text_sha256"]
    computed = hashlib.sha256(context.prompt_text.encode("utf-8")).hexdigest()
    if computed != declared:
        context.add("R-VAL-PROV-001", "prompt_text_mismatch", ["provenance", "prompt_text_sha256"],
                    "the supplied text hashes to %s" % computed[:16])


_noop("R-VAL-PROV-002",
       "Optional dataset metadata never causes a rejection and is never resolved into a path; "
       "the only reachable code (unknown_enum:set_id) is produced by L1's pattern failure.")
@_rule("R-VAL-PROV-SYNTHETIC")
def _synthetic(config, context):
    provenance = config["provenance"]
    if not provenance.get("synthetic"):
        return ()
    problem_id = provenance.get("problem_id") or ""
    if re.match(r"^Prob[0-9]{3}_", problem_id):
        context.add("R-VAL-PROV-SYNTHETIC", "provenance_synthetic_inconsistent",
                    ["provenance", "problem_id"], "problem_id impersonates a dataset task")
        return ()
    if "set_id" in provenance or "dataset_delivery" in provenance:
        context.add("R-VAL-PROV-SYNTHETIC", "provenance_synthetic_inconsistent",
                    ["provenance", "synthetic"], "set_id/dataset_delivery must be absent")
        return ()
    kinds = {(item.get("source") or {}).get("kind") for item in config["requirements"]}
    if kinds - {"design_note"}:
        context.add("R-VAL-PROV-SYNTHETIC", "provenance_synthetic_inconsistent",
                    ["requirements"], "every source.kind must be design_note")
        return ()
    # `synthetic` qualifies the problem statement (T02 §2.3); `generated_by` qualifies the
    # configuration. A hand-authored prompt may legitimately be configured by a model, so no
    # link is enforced here. R-VAL-PROV-003 still requires "NOT invoked" when the model was
    # not called.
    return ()


@_rule("R-VAL-PROV-003")
def _model_provenance(config, context):
    generated = config["provenance"].get("generated_by") or {}
    if generated.get("actually_invoked") is False and "NOT invoked" not in (generated.get("model_id") or ""):
        context.add("R-VAL-PROV-003", "model_provenance_inconsistent",
                    ["provenance", "generated_by", "model_id"],
                    "actually_invoked is false, so model_id must record NOT invoked")


@_rule("R-VAL-PROV-004")
def _evaluation_side(config, context):
    value = config["provenance"].get("evaluation_side_material_accessed")
    blocked = ("ref.sv", "test.sv", "_meta", "scripts")
    listed = isinstance(value, list) and any(any(token in str(item) for token in blocked)
                                             for item in value)
    if value is not False or listed:
        context.add("R-VAL-PROV-004", "evaluation_side_material_accessed",
                    ["provenance", "evaluation_side_material_accessed"],
                    "evaluation-side material must stay out of the solving context")


_noop("R-VAL-PROV-LOCATOR-OPAQUE",
       "Constraint on the implementation, not on config content: this module's only file read is "
       "the bundled schema, so ex6 (locators pointing at non-existent paths) validates cleanly.")


@_rule("R-VAL-REQ-COVER")
def _requirement_coverage(config, context):
    covered = {check.get("requirement_id") for check in config["checks"]}
    missing = sorted(item["id"] for item in config["requirements"]
                     if item.get("mandatory") and item.get("evidence_kind") == "runtime_check"
                     and item["id"] not in covered)
    if missing:
        context.add("R-VAL-REQ-COVER", "requirement_uncovered:%s" % ",".join(missing),
                    ["requirements"], "%d mandatory runtime requirement(s) unchecked" % len(missing))


@_rule("R-VAL-REQ-NOFABRICATED-CHECK")
def _check_needs_existing_requirement(config, context):
    known = {item["id"] for item in config["requirements"]}
    for index, check in enumerate(config["checks"]):
        reference = check.get("requirement_id")
        if reference not in known:
            context.add("R-VAL-REQ-NOFABRICATED-CHECK", "unknown_requirement:%s" % reference,
                        ["checks", index, "requirement_id"],
                        "a check may only verify a requirement the prompt established")


@_rule("R-VAL-REQ-EVIDENCE")
def _structural_requirement_has_no_check(config, context):
    kinds = {item["id"]: item.get("evidence_kind") for item in config["requirements"]}
    for index, check in enumerate(config["checks"]):
        if kinds.get(check.get("requirement_id")) in ("structural", "static_gate"):
            context.add("R-VAL-REQ-EVIDENCE",
                        "structural_requirement_with_runtime_check:%s" % check["requirement_id"],
                        ["checks", index, "requirement_id"],
                        "structural needs are covered by L1 and the static gates")


@_rule("R-VAL-REQ-QUOTE")
def _quotes_verbatim(config, context):
    for index, requirement in enumerate(config["requirements"]):
        for position, quote in enumerate((requirement.get("source") or {}).get("quotes") or []):
            text = quote.get("text", "")
            if "..." in text or "\u2026" in text:
                continue
            if text not in context.prompt_text:
                prefix = _longest_prefix(text, context.prompt_text)
                context.add("R-VAL-REQ-QUOTE",
                            "quote_not_verbatim:%s:%d" % (requirement["id"], position),
                            ["requirements", index, "source", "quotes", position, "text"],
                            "longest common prefix %d/%d characters" % (prefix, len(text)))


@_rule("R-VAL-REQ-QUOTE-SPLICE")
def _quotes_no_elision(config, context):
    for index, requirement in enumerate(config["requirements"]):
        for position, quote in enumerate((requirement.get("source") or {}).get("quotes") or []):
            text = quote.get("text", "")
            if "..." in text or "\u2026" in text:
                context.add("R-VAL-REQ-QUOTE-SPLICE",
                            "quote_contains_elision:%s:%d" % (requirement["id"], position),
                            ["requirements", index, "source", "quotes", position, "text"],
                            "list separate quotes instead of faking contiguity")


def _longest_prefix(quote, text):
    for size in range(len(quote), 0, -1):
        if quote[:size] in text:
            return size
    return 0


_noop("R-VAL-REQ-DERIVED",
       "Machine-checkable half: derived requirements are not exempt from R-VAL-REQ-COVER, which "
       "counts every mandatory runtime_check requirement regardless of `derived`. The requirement "
       "to spell out the inference basis in `text` is an L2 review duty, not a string test.")
@_rule("R-VAL-REQ-SOURCE-KIND")
def _design_note_gating(config, context):
    synthetic = bool(config["provenance"].get("synthetic"))
    for index, requirement in enumerate(config["requirements"]):
        if (requirement.get("source") or {}).get("kind") == "design_note" and not synthetic:
            context.add("R-VAL-REQ-SOURCE-KIND", "design_note_on_real_problem",
                        ["requirements", index, "source", "kind"],
                        "design_note evidence is only lawful for synthetic sources")


@_rule("R-VAL-PORT-001")
def _source_ports_are_inputs(config, context):
    for index, source in enumerate(config["stimulus"]["sources"]):
        port = context.ports.get(source["port"])
        if port is not None and port["direction"] != "input":
            context.add("R-VAL-PORT-001", "illegal_connection:%s" % source["port"],
                        ["stimulus", "sources", index, "port"], "stimulus may only drive inputs")


@_rule("R-VAL-PORT-002")
def _every_input_driven_once(config, context):
    clocking = config.get("clocking") or {}
    reserved = {clocking.get("clock_port"), (clocking.get("reset") or {}).get("port")}
    reserved.discard(None)
    counts = {}
    for index, source in enumerate(config["stimulus"]["sources"]):
        counts.setdefault(source["port"], []).append(index)
    for index, port in enumerate(config["interface"]["ports"]):
        name = port["name"]
        if port["direction"] != "input" or name in reserved:
            continue
        hits = counts.get(name, [])
        if not hits:
            context.add("R-VAL-PORT-002", "missing_field:stimulus.sources[port=%s]" % name,
                        ["stimulus", "sources", index], "dangling input reads as z in simulation")
        elif len(hits) > 1:
            context.add("R-VAL-PORT-002", "duplicate_id:%s" % name,
                        ["stimulus", "sources", hits[1]], "input driven by %d sources" % len(hits))


@_rule("R-VAL-PORT-003")
def _check_ports_have_the_right_direction(config, context):
    """What a check observes must be a DUT port of the direction the kind implies."""
    ports = context.ports
    for index, check in enumerate(config["checks"]):
        for name in ("target_port", "req_port", "ack_port"):
            if name not in check:
                continue
            # The contract constrains target ports to outputs. Handshake
            # endpoints only need to be declared: the DUT can be requester
            # or responder, so hardcoding both endpoints as inputs is wrong.
            expected = "output" if name == "target_port" else None
            port = ports.get(check[name])
            if port is None or expected is not None and port.get("direction") != expected:
                context.add("R-VAL-PORT-003", "illegal_connection:%s" % check[name],
                            ["checks", index, name],
                            "%s must be a declared %s port" % (check[name], expected or "input/output"))
        for position, name in enumerate(check.get("ports") or []):
            port = ports.get(name)
            if port is None or port.get("direction") != "output":
                context.add("R-VAL-PORT-003", "illegal_connection:%s" % name,
                            ["checks", index, "ports", position],
                            "%s must be an output port" % name)
_noop("R-VAL-PORT-004",
       "An `inout` declaration is rejected by the schema enum and redirected to "
       "unsupported:inout_port by _inout_redirect, keeping one producer per code.")
_noop("R-VAL-PORT-005",
       "Width bounds are schema-expressed (1..1024) and translated to this rule id; `signed` is "
       "required without a default by the schema.")
_noop("R-VAL-CLK-002",
       "compare_phase is a schema const; the failure is translated to "
       "unknown_enum:clocking.compare_phase by L1.")


@_rule("R-VAL-CLK-001")
def _reset_release_race(config, context):
    reset = (config.get("clocking") or {}).get("reset") or {}
    if reset.get("release_phase") != "active_edge":
        return ()
    for index, check in enumerate(config["checks"]):
        if check.get("kind") == "sequence_next" or _declares_backend(check):
            context.add("R-VAL-CLK-001", "reset_release_race:%s" % check["id"],
                        ["clocking", "reset", "release_phase"],
                        "releasing reset on the active edge races the checker's sampling")


def _declares_backend(check):
    """Only an explicit backend declaration moves a check onto the OVL/SVA path.

    `id`, `message` and the other free-text fields are author wording. Reading them as a
    configuration switch would reject a perfectly ordinary check that merely mentions "sva".
    """
    for key in BACKEND_KEYS:
        value = check.get(key)
        if isinstance(value, str) and value.strip().lower() in OVL_BACKEND_TOKENS:
            return True
    return False


@_rule("R-VAL-CLK-003")
def _clocking_ambiguity(config, context):
    confidence = config["provenance"].get("interface_confidence")
    if confidence in ("partial", "ambiguous"):
        context.add("R-VAL-CLK-003", "requirement_ambiguous:interface.confidence=%s" % confidence,
                    ["provenance", "interface_confidence"],
                    "the interface is %s; the validator must not guess and report verified"
                    % confidence)


@_rule("R-VAL-RST-AGREE")
def _reset_polarity_agreement(config, context):
    expected = ((config.get("clocking") or {}).get("reset") or {}).get("polarity")
    if expected is None:
        return ()
    for index, component in _component_entries(config):
        reset = component.get("reset")
        if reset and reset.get("polarity") != expected:
            context.add("R-VAL-RST-AGREE", "reset_polarity_mismatch:%s" % component["id"],
                        ["components", index, "reset", "polarity"],
                        "clocking.reset.polarity is %s" % expected)


@_rule("R-VAL-RST-AGREE-MODE")
def _reset_mode_agreement(config, context):
    expected = ((config.get("clocking") or {}).get("reset") or {}).get("mode")
    if expected is None:
        return ()
    for index, component in _component_entries(config):
        reset = component.get("reset")
        if not reset:
            continue
        mode = reset.get("mode")
        if mode == expected or (expected == "async" and mode == "sync"):
            continue
        context.add("R-VAL-RST-AGREE-MODE", "reset_mode_mismatch:%s" % component["id"],
                    ["components", index, "reset", "mode"],
                    "clocking.reset.mode is %s; a component may not claim async under a sync design"
                    % expected)


@_rule("R-VAL-RST-VALUE")
def _reset_value(config, context):
    inherited = ((config.get("clocking") or {}).get("reset") or {}).get("value")
    for index, component in _component_entries(config):
        reset = component.get("reset")
        if not reset:
            continue
        width = _state_extent(component)
        declared = reset.get("value")
        # "from_clocking" is resolved first: an inherited reset value has to be representable
        # in this component's own state width, which the literal token alone cannot show.
        value = inherited if declared == "from_clocking" else declared
        if value == "from_clocking" or value is None:
            continue
        if width and not _representable(value, width, False):
            context.add("R-VAL-RST-VALUE", "constant_out_of_range:%s.reset.value" % component["id"],
                        ["components", index, "reset", "value"],
                        "%s does not fit %d state bits" % (value, width))
        elif declared != "from_clocking" and inherited is not None and value != inherited:
            context.add("R-VAL-RST-VALUE", "constant_out_of_range:%s.reset.value" % component["id"],
                        ["components", index, "reset", "value"],
                        "clocking.reset.value is %s" % inherited)


def _state_extent(component):
    params = component.get("params") or {}
    if component["kind"] == "fsm":
        return _fsm_state_width(params)
    return _component_width(component)


def _component_width(component):
    params = component.get("params") or {}
    if component["kind"] == "bcd_counter":
        return 4 * (params.get("digits") or 0) or None
    if component["kind"] == "shift_register":
        return (params.get("stages") or 0) * (params.get("width") or 0) or None
    return params.get("width")


_noop("R-VAL-CLK-PERIOD",
       "period_ns positivity is schema-expressed and translated to this rule id; the watchdog "
       "derivation itself belongs to T05.")
_noop("R-VAL-CONN-007",
       "Snapshot reads of state outputs are excluded from the combinational graph in "
       "R-VAL-CONN-003, which is what makes ex2's two-stage register loop-free.")


@_rule("R-VAL-CONN-001")
def _one_driver_per_net(config, context):
    for index, net in enumerate(config["nets"]):
        driver = net.get("driver")
        if not isinstance(driver, dict) or "kind" not in driver:
            context.add("R-VAL-CONN-001", "illegal_connection:%s" % net["id"],
                        ["nets", index, "driver"], "a net needs exactly one driver")


@_rule("R-VAL-CONN-002")
def _net_width_matches_driver(config, context):
    for index, net in enumerate(config["nets"]):
        driver = net.get("driver") or {}
        extent = _driver_extent(config, context, driver)
        if extent and (net["width"], net["signed"]) != extent:
            context.add("R-VAL-CONN-002", "illegal_connection:%s:width" % net["id"],
                        ["nets", index, "width"],
                        "driver is %d bits signed=%s; use a bits component explicitly"
                        % (extent[0], extent[1]))


def _driver_extent(config, context, driver):
    kind = driver.get("kind")
    if kind in ("port_input", "port_output"):
        port = context.ports.get(driver.get("port"))
        return (port["width"], port["signed"]) if port else None
    if kind == "const":
        constant = context.constants.get(driver.get("constant"))
        return (constant["width"], constant["signed"]) if constant else None
    if kind == "stimulus":
        source = context.sources.get(driver.get("source"))
        port = context.ports.get((source or {}).get("port"))
        return (port["width"], port["signed"]) if port else None
    if kind == "component_output":
        component = context.components.get(driver.get("instance"))
        if component is None:
            return None
        return _output_extent(component, driver.get("output"))
    return None


def _output_extent(component, name):
    params = component.get("params") or {}
    kind = component["kind"]
    if kind not in STATEFUL_KINDS:
        if name in ("ovf", "valid"):
            return 1, False
        return component.get("out_width"), component.get("signed", False)
    single = {"count": params.get("count_width"), "full": 1, "empty": 1, "carry": 1,
              "at_max": 1, "at_min": 1, "valid": 1, "done": 1, "busy": 1, "ovf": 1,
              "out": 1, "serial_out": params.get("width")}
    if name in single and single[name] is not None:
        return int(single[name]), False
    if kind == "fsm":
        if name in ("state", "state_prior"):
            return _fsm_state_width(params), False
        for output in params.get("fsm_outputs") or []:
            if output.get("name") == name:
                return max(1, int(output.get("value", 0)).bit_length()), False
        return None
    return _component_width(component) or 1, False


def _fsm_state_width(params):
    """Bits needed to hold the declared encodings, not merely a count of the states."""
    encodings = [value for value in (params.get("encoding") or {}).values()
                 if isinstance(value, int) and not isinstance(value, bool)]
    if encodings:
        return max(1, _clog2(max(encodings) + 1))
    return max(1, _clog2(max(len(params.get("states") or []), 2)))


@_rule("R-VAL-CONN-003")
def _combinational_loop(config, context):
    components = context.components
    nodes = {component["id"]: index for index, component in _component_entries(config)
             if component["kind"] not in STATEFUL_KINDS}
    edges = {name: set() for name in nodes}
    for name in nodes:
        for net_id in (components[name].get("inputs") or {}).values():
            driver = (context.nets.get(net_id) or {}).get("driver") or {}
            if driver.get("kind") != "component_output":
                continue
            other = driver.get("instance")
            if other in nodes and other != name:
                edges[name].add(other)
            elif other == name:
                edges[name].add(name)
    cycle = _find_cycle(edges)
    if cycle:
        context.add("R-VAL-CONN-003", "combinational_loop:%s" % " -> ".join(cycle),
                    ["components"], "the combinational subgraph is not topologically orderable")


def _find_cycle(edges):
    """Deterministic: nodes and successors are visited in sorted order, smallest cycle wins."""
    state, stack, best = {}, [], None

    def visit(node):
        nonlocal best
        state[node] = 1
        stack.append(node)
        for successor in sorted(edges.get(node, ())):
            if state.get(successor) == 1:
                cycle = stack[stack.index(successor):] + [successor]
                if best is None or _cycle_key(cycle) < _cycle_key(best):
                    best = list(cycle)
            elif state.get(successor) is None:
                visit(successor)
        state[node] = 2
        stack.pop()

    for node in sorted(edges):
        if state.get(node) is None:
            visit(node)
    return best


def _cycle_key(cycle):
    return (tuple(sorted(cycle)), tuple(cycle))


@_rule("R-VAL-CONN-004")
def _port_output_reads(config, context):
    """The structural guarantee that expectations never depend on DUT outputs."""
    outputs = {net["id"] for net in config["nets"]
               if (net.get("driver") or {}).get("kind") == "port_output"}
    if not outputs:
        return ()
    for index, component in _component_entries(config):
        if not isinstance(component, dict):
            continue
        for tokens, net_id in _component_reads(component):
            if net_id in outputs:
                context.add("R-VAL-CONN-004",
                            "illegal_connection:%s:port_output_read_by:%s"
                            % (net_id, component["id"]),
                            ["components", index] + tokens,
                            "expectations must be computed independently of the DUT")
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            if pattern.get("kind") == "net" and pattern.get("ref") in outputs:
                context.add("R-VAL-CONN-004",
                            "illegal_connection:%s:port_output_read_by:stimulus" % pattern["ref"],
                            ["stimulus", "schedule", index, "assign", slot, "ref"],
                            "stimulus must not read back a DUT output")


@_rule("R-VAL-CONN-005")
def _closed_loop_required(config, context):
    if config["stimulus"].get("closed_loop"):
        return ()
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            if pattern.get("kind") == "net":
                context.add("R-VAL-CONN-005", "illegal_connection:closed_loop",
                            ["stimulus", "schedule", index, "assign", slot],
                            "assigning a model net requires stimulus.closed_loop = true")


@_rule("R-VAL-CONN-006")
def _uninitialized_state_read(config, context):
    unknown = {component["id"] for _index, component in _component_entries(config)
               if component.get("kind") in STATEFUL_KINDS and component.get("initial") == "x"}
    if not unknown:
        return ()
    owners = {component["id"]: component for _index, component in _component_entries(config)
              if component["id"] in unknown}
    assert_cycles = ((config.get("clocking") or {}).get("reset") or {}).get("assert_cycles") or 0
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    for index, net in enumerate(config["nets"]):
        driver = net.get("driver") or {}
        if driver.get("kind") != "component_output" or driver.get("instance") not in unknown:
            continue
        owner = owners.get(driver.get("instance")) or {}
        # A component that carries a reset is no longer undefined once the assert phase ends,
        # so the prohibition is about *when* the check samples, not about the net forever.
        reset = owner.get("reset") or {}
        clock_reset = ((config.get("clocking") or {}).get("reset") or {})
        reset_spec = reset.get("value")
        if reset_spec == "from_clocking":
            reset_spec = clock_reset.get("value")
        defined_from = (0 if assert_cycles > 0 and reset_spec != "x"
                        and reset_spec is not None
                        and reset.get("mode") in ("sync", "async") else None)
        for c_index, check in enumerate(config["checks"]):
            expect = check.get("expect") or {}
            if not (expect.get("kind") == "net" and expect.get("ref") == net["id"]):
                continue
            sampled = _first_sampled_cycle(check, total)
            if defined_from is not None and sampled is not None and sampled >= defined_from:
                continue
            context.add("R-VAL-CONN-006", "uninitialized_state_read:%s" % net["id"],
                        ["checks", c_index, "expect"],
                        "declare expect kind x, or sample only after the state is defined"
                        " (from cycle %s)" % ("unset" if defined_from is None else defined_from))


def _first_sampled_cycle(check, total_cycles):
    """The earliest cycle a check observes, or None when that cannot be established."""
    when = check.get("when") or {}
    if "at_cycle" in when:
        return when["at_cycle"]
    if check.get("kind") == "final_value":
        # `final_value` has no `when` by contract: it samples the end of simulation, which is
        # after every scheduled cycle and therefore after reset release. Returning None here
        # used to reject a legal end-of-run read of a state that was reset long ago.
        return max(total_cycles - 1, 0)
    if "every_cycle" in when:
        return when.get("from_cycle", 0)
    return None


@_rule("R-VAL-STATE-CYCLE")
def _next_state_cycle(config, context):
    components, nets = context.components, context.nets
    committed = {}
    for name, component in components.items():
        if component["kind"] not in STATEFUL_KINDS:
            continue
        for output in component.get("outputs", []):
            if output.get("timing") == "committed":
                committed[(name, output.get("name"))] = name
    edges = {}
    position = {}
    for index, component in _component_entries(config):
        if component.get("kind") not in STATEFUL_KINDS:
            continue
        identifier = component["id"]
        position[identifier] = index
        edges[identifier] = set()
        for _tokens, net_id in sorted(_component_reads(component),
                                     key=lambda pair: (_pointer(pair[0]), pair[1])):
            for key in _reachable_committed(context, nets, net_id, committed):
                edges[identifier].add(committed[key])
    cycle = _find_cycle(edges)
    if cycle:
        # The cycle is a relation, but the component that first has to be solved is a real
        # element, so the locator points at that element rather than at the whole array.
        context.add("R-VAL-STATE-CYCLE", "next_state_cycle:%s" % " -> ".join(cycle),
                    ["components", position.get(cycle[0], 0)],
                    "next-state computation cannot be solved inside S3")


def _reachable_committed(context, nets, net_id, committed):
    found, stack, seen = set(), [net_id], set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        driver = (nets.get(current) or {}).get("driver") or {}
        if driver.get("kind") != "component_output":
            continue
        key = (driver.get("instance"), driver.get("output"))
        if key in committed:
            found.add(key)
            continue
        component = context.components.get(key[0])
        if component is None or component.get("kind") in STATEFUL_KINDS:
            continue
        # Every reference of the intermediate component, not just its `inputs`: a shift's
        # `params.amount` carries a net into the next-state computation exactly as a port does.
        stack.extend(sorted(net for _tokens, net in _component_reads(component)))
    return found


@_rule("R-VAL-PRIORITY")
def _priority_completeness(config, context):
    for index, component in _component_entries(config):
        if component["kind"] not in STATEFUL_KINDS:
            continue
        priority = list(component.get("priority") or [])
        kind = component["kind"]
        slots = OPERATION_SLOT.get(kind, {})
        required = {slots[name] for name in sorted(component.get("inputs") or {}) if name in slots}
        if kind == "timer" and "tick" in priority:
            required.discard("count")
        if component.get("reset") is not None and "reset" not in priority:
            context.add("R-VAL-PRIORITY", "priority_incomplete:%s:reset" % component["id"],
                        ["components", index, "priority"], "reset must be ordered")
        for name in sorted(required - set(priority)):
            context.add("R-VAL-PRIORITY", "priority_incomplete:%s:%s" % (component["id"], name),
                        ["components", index, "priority"],
                        "the connected operation %s is not ordered" % name)
        if priority and priority[-1] not in DEFAULT_ITEM.get(kind, {"hold"}):
            context.add("R-VAL-PRIORITY", "priority_incomplete:%s:hold" % component["id"],
                        ["components", index, "priority"],
                        "the last item must be hold or this kind's default action")


@_rule("R-VAL-FSM-FULL")
def _fsm_transitions_total(config, context):
    for index, component in _component_entries(config):
        if component.get("kind") != "fsm":
            continue
        params = component.get("params") or {}
        transitions = [item for item in (params.get("transitions") or []) if isinstance(item, dict)]
        states = [state for state in (params.get("states") or [])]
        _transition_priority_unique(context, index, states, transitions)
        if params.get("else") == "hold":
            continue
        # `from: "*"` widens the *source states* of a transition; it does not make its
        # condition true. The condition still has to be evaluated.
        domains, size = _totality_space(context, transitions)
        for state in states:
            if domains is None:
                # A coverage claim we cannot perform is not a coverage claim that succeeded.
                context.add("R-VAL-FSM-FULL", "fsm_transition_unproven:%s" % state,
                            ["components", index, "params", "transitions"],
                            "condition space of %d assignments is beyond the proof budget; "
                            "declare else: hold or narrow the compared nets" % size)
                continue
            outgoing = [item for item in transitions if item.get("from") in (state, "*")]
            if not outgoing or not _covers(outgoing, domains, context.constants):
                context.add("R-VAL-FSM-FULL", "fsm_transition_incomplete:%s" % state,
                            ["components", index, "params", "transitions"],
                            "declare else: hold or cover every input combination")


def _transition_priority_unique(context, index, states, transitions):
    """T02 §3.6: two transitions leaving the same state may not share a priority.

    An explicit `else: hold` settles what happens with *no* match, but it does not settle which
    of two equally prioritised rows wins, so the duplicate is reported regardless of `else`.
    """
    taken = {}
    for t_index, transition in enumerate(transitions):
        priority = transition.get("priority")
        if not isinstance(priority, int) or isinstance(priority, bool):
            continue
        scope = states if transition.get("from") == "*" else [transition.get("from")]
        for state in scope:
            first = taken.get((state, priority))
            if first is None:
                taken[(state, priority)] = t_index
                continue
            context.add("R-VAL-FSM-FULL", "duplicate_id:%s.priority=%s" % (state, priority),
                        ["components", index, "params", "transitions", t_index, "priority"],
                        "priority %s already used by transitions[%d] from %s"
                        % (priority, first, state))


# The largest assignment space the coverage proof walks. A net-net relation forces exact
# ranges, so a wide operand can push the FSM past this budget instead of being approximated.
TOTALITY_PROOF_BUDGET = 65536


def _totality_space(context, transitions):
    """(domains, size) for the coverage proof, or (None, size) when it is beyond the budget.

    For a net compared only against literals, the truth of every operator is constant between
    consecutive literals, so {low, 0, high} plus the neighbours of each compared literal
    represents each region exactly. A comparison against *another net* is not a per-net
    property - an unlisted value can differ from every other operand - so those nets have to
    enumerate their full range, and signed endpoints are part of that range.
    """
    referenced, literals, related = [], {}, set()

    def register(name):
        if name not in referenced:
            referenced.append(name)
            literals[name] = set()

    def collect(node):
        if not isinstance(node, dict):
            return
        for key in ("terms", "term"):
            child = node.get(key)
            if isinstance(child, list):
                for item in child:
                    collect(item)
            elif isinstance(child, dict):
                collect(child)
        operand = node.get("operand")
        if isinstance(operand, dict) and operand.get("kind") == "net" \
                and isinstance(operand.get("ref"), str):
            register(operand["ref"])
            if isinstance(node.get("net"), str):
                related.add(node["net"])
                related.add(operand["ref"])
        net = node.get("net")
        if not isinstance(net, str):
            return
        register(net)
        if not isinstance(operand, dict):
            return
        if isinstance(operand.get("value"), int) and not isinstance(operand.get("value"), bool):
            literals[net].add(operand["value"])
        elif operand.get("kind") == "const":
            constant = context.constants.get(operand.get("constant")) or {}
            if isinstance(constant.get("value"), int):
                literals[net].add(constant["value"])

    for transition in transitions:
        collect(transition.get("when"))

    domains, size = {}, 1
    for name in referenced:
        net = context.nets.get(name) or {}
        low, high = _value_range(net.get("width", 1), net.get("signed", False))
        if name in related:
            count = high - low + 1
            values = None
        else:
            picks = {0, low, high}
            for value in literals.get(name, set()):
                picks.update((value - 1, value, value + 1))
            values = sorted(value for value in picks if low <= value <= high) or [low]
            count = len(values)
        size *= count
        if size > TOTALITY_PROOF_BUDGET:
            # Sized first: materialising a 32-bit range to discover it is too big is its own bug.
            return None, size
        domains[name] = values if values is not None else list(range(low, high + 1))
    return domains, size


def _value_range(width, signed):
    if signed:
        return (-(1 << (width - 1)), (1 << (width - 1)) - 1)
    return (0, (1 << width) - 1)


def _covers(transitions, domains, constants):
    """Does the disjunction of the transitions' conditions hold for every assignment?"""
    for assignment in itertools.product(*[domains[name] for name in sorted(domains)]):
        pick = dict(zip(sorted(domains), assignment))
        if not any(_condition_matches(item.get("when"), pick, constants)
                   for item in transitions):
            return False
    return True


def _condition_matches(condition, assignment, constants):
    """Three-valued evaluation of one condition under one assignment: True / False / None."""
    if not isinstance(condition, dict):
        return None
    op = condition.get("op")
    if op == "true":
        return True
    if op == "false":
        return False
    if op in ("all_of", "any_of"):
        results = [_condition_matches(item, assignment, constants)
                   for item in condition.get("terms") or []]
        if not results:
            return False
        if op == "all_of":
            if False in results:
                return False
            return None if None in results else True
        if True in results:
            return True
        return None if None in results else False
    if op == "not":
        inner = _condition_matches(condition.get("term"), assignment, constants)
        return None if inner is None else not inner
    if op == "flag":
        net = condition.get("net")
        if not isinstance(net, str) or net not in assignment:
            return None
        return bool(assignment[net])
    if op == "compare":
        net = condition.get("net")
        if not isinstance(net, str) or net not in assignment:
            return None
        operand = condition.get("operand") or {}
        kind = operand.get("kind")
        if kind == "literal" and isinstance(operand.get("value"), int):
            expected = operand["value"]
        elif kind == "const":
            constant = constants.get(operand.get("constant")) or {}
            if not isinstance(constant.get("value"), int):
                return None
            expected = constant["value"]
        elif kind == "net":
            referenced = operand.get("ref")
            if not isinstance(referenced, str) or referenced not in assignment:
                return None
            expected = assignment[referenced]
        else:
            return None
        return _apply_compare(condition.get("compare_op"), assignment[net], expected)
    return None


def _apply_compare(op, actual, expected):
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "lt":
        return actual < expected
    if op == "le":
        return actual <= expected
    if op == "gt":
        return actual > expected
    if op == "ge":
        return actual >= expected
    return None


@_rule("R-VAL-FSM-WHEN")
def _fsm_when_reads_committed(config, context):
    committed = {}
    for name, component in context.components.items():
        if component["kind"] not in STATEFUL_KINDS:
            continue
        for output in component.get("outputs", []):
            if output.get("timing") == "committed":
                committed[(name, output.get("name"))] = name
    for index, component in _component_entries(config):
        if component["kind"] != "fsm":
            continue
        transitions = (component.get("params") or {}).get("transitions") or []
        for t_index, transition in enumerate(transitions):
            leaves = _condition_leaves(transition.get("when"),
                                       ("params", "transitions", t_index, "when"))
            for tokens, kind, net_id in sorted(leaves, key=lambda pair: (_pointer(pair[0]), pair[2])):
                if kind != "net":
                    continue
                if not _reachable_committed(context, context.nets, net_id, committed):
                    continue
                context.add("R-VAL-FSM-WHEN", "fsm_when_reads_committed:%s.t%d"
                            % (component["id"], t_index),
                            ["components", index] + list(tokens),
                            "when may read input ports and prior outputs only")


@_rule("R-VAL-FSM-ENCODING")
def _fsm_encoding_complete(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "fsm":
            continue
        params = component.get("params") or {}
        encoding = params.get("encoding") or {}
        states = params.get("states") or []
        for state in states:
            if state not in encoding:
                context.add("R-VAL-FSM-ENCODING", "missing_field:%s"
                            % _cpath(config, ["components", index, "params", "encoding", state]),
                            ["components", index, "params", "encoding", state])
        values = list(encoding.values())
        if len(set(values)) != len(values):
            context.add("R-VAL-FSM-ENCODING", "duplicate_id:%s"
                        % _cpath(config, ["components", index, "params", "encoding"]),
                        ["components", index, "params", "encoding"], "encodings must be distinct")


@_rule("R-VAL-TIMING-DECL")
def _timing_declaration(config, context):
    for index, component in _component_entries(config):
        if component["kind"] not in STATEFUL_KINDS:
            continue
        names = [item.get("name") for item in component.get("outputs", [])]
        for position, name in enumerate(names):
            if names.count(name) > 1:
                context.add("R-VAL-TIMING-DECL", "duplicate_id:%s.%s" % (component["id"], name),
                            ["components", index, "outputs", position, "name"],
                            "the same output name is declared twice")


@_rule("R-VAL-COUNTER-DIR")
def _counter_direction(config, context):
    """Counter direction is mandatory without a default.

    The contract sentence covers the connected `direction_sel` case; because
    `params.direction` is also the fixed direction when `direction_sel` is absent
    (contract 4.3), the requirement is applied to every counter. R-VAL-001 deliberately
    omits `direction` so only this rule produces the code.
    """
    for index, component in _component_entries(config):
        if component["kind"] != "counter":
            continue
        if "direction" not in (component.get("params") or {}):
            context.add("R-VAL-COUNTER-DIR", "missing_field:%s"
                        % _cpath(config, ["components", index, "params", "direction"]),
                        ["components", index, "params", "direction"],
                        "direction_sel == 1 counts opposite to params.direction")


@_rule("R-VAL-COUNTER-LIMIT")
def _counter_limits(config, context):
    for index, component in _component_entries(config):
        if component["kind"] not in ("counter", "bcd_counter", "gray_counter"):
            continue
        params = component.get("params") or {}
        if "on_limit" not in params:
            context.add("R-VAL-COUNTER-LIMIT", "missing_field:%s"
                        % _cpath(config, ["components", index, "params", "on_limit"]),
                        ["components", index, "params", "on_limit"], "no default limit policy")
        low, high = params.get("limit_low"), params.get("limit_high")
        if low is None or high is None:
            continue
        code = "counter_limit_inconsistent:%s" % component["id"]
        width = _component_width(component) or 0
        if low > high:
            context.add("R-VAL-COUNTER-LIMIT", code, ["components", index, "params", "limit_low"],
                        "limit_low %d exceeds limit_high %d" % (low, high))
        for name, value in (("limit_low", low), ("limit_high", high)):
            if width and not _representable(value, width, False):
                context.add("R-VAL-COUNTER-LIMIT", code,
                            ["components", index, "params", name],
                            "%d does not fit %d bits" % (value, width))


@_rule("R-VAL-COMPARE-OPS")
def _compare_operands(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "compare":
            continue
        extents = [_net_extent(context, net_id) for net_id in sorted(component["inputs"].values())]
        extents = [item for item in extents if item]
        if len(extents) == 2 and extents[0] != extents[1]:
            context.add("R-VAL-COMPARE-OPS", "illegal_connection:%s:operand_mismatch"
                        % component["id"], ["components", index, "inputs"],
                        "operands are %s and %s" % (extents[0], extents[1]))


def _net_extent(context, net_id):
    net = context.nets.get(net_id)
    return (net["width"], net["signed"]) if net else None


@_rule("R-VAL-LOGIC-WIDTH")
def _logic_widths(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "logic":
            continue
        extents = {_net_extent(context, net_id) for net_id in component["inputs"].values()}
        extents.discard(None)
        if len(extents) > 1:
            context.add("R-VAL-LOGIC-WIDTH", "illegal_connection:%s:width" % component["id"],
                        ["components", index, "inputs"],
                        "bitwise inputs must share a width, found %s" % sorted(extents))


@_rule("R-VAL-SHIFT-AMOUNT")
def _shift_amount(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "shift":
            continue
        amount = (component.get("params") or {}).get("amount")
        if isinstance(amount, int) and amount < 0:
            context.add("R-VAL-SHIFT-AMOUNT", "shift_amount_negative:%s" % component["id"],
                        ["components", index, "params", "amount"])


@_rule("R-VAL-BITS-SLICE")
def _bits_slice(config, context):
    for index, component in _component_entries(config):
        params = component.get("params") or {}
        if component["kind"] != "bits" or params.get("op") != "slice":
            continue
        source = _net_extent(context, sorted(component["inputs"].values())[0])
        high, low = params.get("high"), params.get("low")
        if source is None or high is None or low is None:
            continue
        code = "slice_out_of_range:%s" % component["id"]
        if low > high or high >= source[0]:
            context.add("R-VAL-BITS-SLICE", code, ["components", index, "params", "high"],
                        "source width is %d" % source[0])
        elif component["out_width"] != high - low + 1:
            context.add("R-VAL-BITS-SLICE", code, ["components", index, "out_width"],
                        "expected %d" % (high - low + 1))


@_rule("R-VAL-BITS-CONCAT")
def _bits_concat(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "bits" or (component.get("params") or {}).get("op") != "concat":
            continue
        extents = [_net_extent(context, net_id) for net_id in component["inputs"].values()]
        if any(item is None for item in extents):
            continue
        total = sum(item[0] for item in extents)
        if component["out_width"] != total:
            context.add("R-VAL-BITS-CONCAT", "concat_width:%s" % component["id"],
                        ["components", index, "out_width"], "inputs total %d bits" % total)


@_rule("R-VAL-BITS-EXTEND")
def _bits_extend(config, context):
    for index, component in _component_entries(config):
        params = component.get("params") or {}
        op = params.get("op")
        if component["kind"] != "bits" or op not in ("zext", "sext", "truncate"):
            continue
        to_width = params.get("to_width")
        if to_width is None:
            context.add("R-VAL-BITS-EXTEND", "missing_field:%s"
                        % _cpath(config, ["components", index, "params", "to_width"]),
                        ["components", index, "params", "to_width"])
            continue
        source = _net_extent(context, sorted(component["inputs"].values())[0])
        if source is None:
            continue
        code = "extend_width:%s" % component["id"]
        if op == "truncate" and not to_width < source[0]:
            context.add("R-VAL-BITS-EXTEND", code, ["components", index, "params", "to_width"],
                        "source is %d bits" % source[0])
        elif op in ("zext", "sext") and not to_width > source[0]:
            context.add("R-VAL-BITS-EXTEND", code, ["components", index, "params", "to_width"],
                        "source is %d bits" % source[0])
        elif component["out_width"] != to_width:
            context.add("R-VAL-BITS-EXTEND", code, ["components", index, "out_width"],
                        "to_width is %d" % to_width)


@_rule("R-VAL-LUT")
def _lut_table(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "lut":
            continue
        params = component.get("params") or {}
        table, in_width = params.get("table") or [], params.get("in_width")
        if in_width is None:
            continue
        code = "lut_table:%s" % component["id"]
        if len(table) != 2 ** in_width:
            context.add("R-VAL-LUT", code, ["components", index, "params", "table"],
                        "%d entries for in_width %d" % (len(table), in_width))
        if "a" not in (component.get("inputs") or {}):
            continue
        source = _net_extent(context, component["inputs"]["a"])
        if source and source[0] != in_width:
            context.add("R-VAL-LUT", code, ["components", index, "params", "in_width"],
                        "input a is %d bits" % source[0])
        for position, value in enumerate(table):
            if not _representable(value, component["out_width"], component["signed"]):
                context.add("R-VAL-LUT", code, ["components", index, "params", "table", position],
                            "%d does not fit out_width" % value)


@_rule("R-VAL-MUX")
def _mux_arity(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "mux":
            continue
        params = component.get("params") or {}
        select_width, inputs = params.get("select_width"), component.get("inputs") or {}
        if select_width is None:
            continue
        code = "mux_arity:%s" % component["id"]
        count = 2 ** select_width
        missing = sorted("in%d" % position for position in range(count)
                         if "in%d" % position not in inputs)
        if "sel" not in inputs or missing:
            context.add("R-VAL-MUX", code, ["components", index, "inputs"],
                        "missing %s" % ",".join(([] if "sel" in inputs else ["sel"]) + missing))
        sel = _net_extent(context, inputs.get("sel", ""))
        if sel and sel[0] != select_width:
            context.add("R-VAL-MUX", code, ["components", index, "params", "select_width"],
                        "sel is %d bits" % sel[0])
        data = {_net_extent(context, inputs["in%d" % position]) for position in range(count)
                if "in%d" % position in inputs}
        data.discard(None)
        widths = {item[0] for item in data}
        if len(widths) > 1 or (widths and component["out_width"] not in widths):
            context.add("R-VAL-MUX", code, ["components", index, "out_width"],
                        "data widths %s" % sorted(widths))


@_rule("R-VAL-DECODE")
def _decode_width(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "decode":
            continue
        n = (component.get("params") or {}).get("n")
        if n is None:
            continue
        code = "decode_width:%s" % component["id"]
        if component["out_width"] != n:
            context.add("R-VAL-DECODE", code, ["components", index, "out_width"], "n is %d" % n)
        if "a" not in (component.get("inputs") or {}):
            continue
        source = _net_extent(context, component["inputs"]["a"])
        if source and source[0] < _clog2(n):
            context.add("R-VAL-DECODE", code, ["components", index, "inputs", "a"],
                        "input must be at least %d bits" % _clog2(n))


@_rule("R-VAL-ENCODE")
def _encode_width(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "encode":
            continue
        params = component.get("params") or {}
        n = params.get("n")
        if n is None:
            continue
        code = "encode_width:%s" % component["id"]
        if "a" not in (component.get("inputs") or {}):
            continue
        source = _net_extent(context, component["inputs"]["a"])
        if source and source[0] != n:
            context.add("R-VAL-ENCODE", code, ["components", index, "inputs", "a"],
                        "input is %d bits, n is %d" % (source[0], n))
        if component["out_width"] != _clog2(n):
            context.add("R-VAL-ENCODE", code, ["components", index, "out_width"],
                        "expected %d bits" % _clog2(n))
        if "priority" not in params:
            context.add("R-VAL-ENCODE", "missing_field:%s"
                        % _cpath(config, ["components", index, "params", "priority"]),
                        ["components", index, "params", "priority"])


@_rule("R-VAL-PSEL")
def _priority_select_arity(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "priority_select":
            continue
        params = component.get("params") or {}
        n, inputs = params.get("n"), component.get("inputs") or {}
        if n is None:
            continue
        conditions = [key for key in inputs if re.fullmatch(r"c[0-9]+", key)]
        data = [key for key in inputs if re.fullmatch(r"in[0-9]+", key)]
        if len(conditions) != n or len(data) != n or "else" not in inputs:
            context.add("R-VAL-PSEL", "priority_select_arity:%s" % component["id"],
                        ["components", index, "inputs"],
                        "n=%d conditions=%d data=%d else=%s"
                        % (n, len(conditions), len(data), "else" in inputs))
        if "polarity" not in params:
            context.add("R-VAL-PSEL", "missing_field:%s"
                        % _cpath(config, ["components", index, "params", "polarity"]),
                        ["components", index, "params", "polarity"])


@_rule("R-VAL-QUEUE-FULL-PARAMS")
def _queue_parameters(config, context):
    fields = ("dout_semantics", "on_full_enq", "on_empty_deq", "same_cycle_rw", "output_hold")
    for index, component in _component_entries(config):
        if component["kind"] != "queue":
            continue
        params = component.get("params") or {}
        for name in fields:
            if name not in params:
                context.add("R-VAL-QUEUE-FULL-PARAMS", "missing_field:%s"
                            % _cpath(config, ["components", index, "params", name]),
                            ["components", index, "params", name],
                            "contract 4.4 fixes this mapping; no default is allowed")


@_rule("R-VAL-QUEUE-COUNT")
def _queue_count_width(config, context):
    for index, component in _component_entries(config):
        if component["kind"] != "queue":
            continue
        params = component.get("params") or {}
        depth, count_width = params.get("depth"), params.get("count_width")
        if depth is None or count_width is None:
            continue
        if count_width < _clog2(depth + 1):
            context.add("R-VAL-QUEUE-COUNT", "queue_count_width:%s" % component["id"],
                        ["components", index, "params", "count_width"],
                        "depth %d needs %d bits" % (depth, _clog2(depth + 1)))


@_rule("R-VAL-MEMORY")
def _memory_parameters(config, context):
    """Memory behaviour has no defaults; `collision: error` also forbids certain conflicts.

    The conflict half decides only what is provable from the schedule without expanding
    stimulus (that evaluation is T04/T05): a write enable held high while the read and
    write ports share one address net is a same-cycle same-address collision.
    """
    fields = ("write_mode", "collision", "read_latency", "ports")
    for index, component in _component_entries(config):
        if component["kind"] != "memory":
            continue
        params = component.get("params") or {}
        for name in fields:
            if name not in params:
                context.add("R-VAL-MEMORY", "missing_field:%s"
                            % _cpath(config, ["components", index, "params", name]),
                            ["components", index, "params", name], "no default memory behaviour")
        inputs = component.get("inputs") or {}
        if params.get("collision") != "error" or "we" not in inputs:
            continue
        if inputs.get("waddr") != inputs.get("raddr"):
            continue
        for e_index, entry in enumerate(config["stimulus"]["schedule"]):
            if _held_high(config, context, inputs["we"], entry.get("assign") or {}):
                context.add("R-VAL-MEMORY", "memory_collision:c%d"
                            % _entry_start(config, e_index, entry),
                            ["stimulus", "schedule", e_index],
                            "write enable is held high while read and write share %s"
                            % inputs.get("waddr"))


def _held_high(config, context, net_id, assign):
    """True when this cycle drives the named single-bit model net to constant 1."""
    net = context.nets.get(net_id) or {}
    driver = net.get("driver") or {}
    if net.get("width") != 1 or driver.get("kind") != "port_input":
        return False
    for source in config["stimulus"]["sources"]:
        if source.get("port") != driver.get("port"):
            continue
        pattern = assign.get(source.get("id")) or {}
        return pattern.get("kind") == "const" and pattern.get("value") == 1
    return False


def _entry_start(config, index, entry):
    del entry
    return sum(item["cycles"] for item in config["stimulus"]["schedule"][:index])


@_rule("R-VAL-STIM-NO-RESET-DRIVE")
def _reset_port_owned(config, context):
    clocking = config.get("clocking") or {}
    reserved = {clocking.get("clock_port"), (clocking.get("reset") or {}).get("port")}
    reserved.discard(None)
    for index, source in enumerate(config["stimulus"]["sources"]):
        if source["port"] in reserved:
            context.add("R-VAL-STIM-NO-RESET-DRIVE",
                        "reset_port_driven_by_stimulus:%s" % source["port"],
                        ["stimulus", "sources", index, "port"],
                        "reset pulses are the only way to assert reset after the start phase")


@_rule("R-VAL-STIM-RESET-PULSE-OVERLAP")
def _reset_pulses(config, context):
    reset = (config.get("clocking") or {}).get("reset") or {}
    pulses = config["stimulus"].get("reset_pulses") or []
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    budget = config["budgets"]["max_reset_pulses"]
    if len(pulses) > budget:
        context.add("R-VAL-STIM-RESET-PULSE-OVERLAP", "budget_exceeded:max_reset_pulses",
                    ["stimulus", "reset_pulses"], "%d pulses against a budget of %d"
                    % (len(pulses), budget))
        return
    ranges = []
    for index, pulse in enumerate(pulses):
        start, length = pulse["at_cycle"], pulse["cycles"]
        if start + length - 1 >= total:
            context.add("R-VAL-STIM-RESET-PULSE-OVERLAP", "reset_pulse_out_of_range",
                        ["stimulus", "reset_pulses", index],
                        "%d..%d outside 0..%d" % (start, start + length - 1, total - 1))
            continue
        ranges.append((start, start + length - 1, index))
    # Overlap is a property of the intervals on the cycle axis, not of the order they were
    # declared in: sort first, then compare neighbours and report the later interval by its
    # original index.
    ranges.sort()
    for position in range(1, len(ranges)):
        low, high, index = ranges[position]
        previous_low, previous_high, previous_index = ranges[position - 1]
        if low <= previous_high:
            context.add("R-VAL-STIM-RESET-PULSE-OVERLAP", "reset_pulse_overlap",
                        ["stimulus", "reset_pulses", index],
                        "overlaps pulse %d (%d..%d)" % (previous_index, previous_low, previous_high))


@_rule("R-VAL-STIM-BUDGET")
def _stimulus_budget(config, context):
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    if total > config["budgets"]["max_expanded_stimulus_cycles"]:
        context.add("R-VAL-STIM-BUDGET", "budget_exceeded:max_expanded_stimulus_cycles",
                    ["stimulus", "schedule"], "%d expanded cycles" % total)
    if len(config["stimulus"]["schedule"]) > config["budgets"]["max_schedule_cycles"]:
        context.add("R-VAL-STIM-BUDGET", "budget_exceeded:max_schedule_cycles",
                    ["stimulus", "schedule"], "%d entries" % len(config["stimulus"]["schedule"]))


@_rule("R-VAL-STIM-SEQ-LEN")
def _sequence_length(config, context):
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        start = _entry_start(config, index, entry)
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            source = context.sources.get(slot) or {}
            port = context.ports.get(source.get("port", "")) or {}
            if pattern.get("kind") == "sequence":
                values = pattern.get("values") or []
                if len(values) != entry["cycles"]:
                    context.add("R-VAL-STIM-SEQ-LEN", "sequence_length:%s@%d" % (slot, start),
                                ["stimulus", "schedule", index, "assign", slot, "values"],
                                "%d values for %d cycles" % (len(values), entry["cycles"]))
            elif pattern.get("kind") == "const":
                values = [pattern.get("value")]
            elif pattern.get("kind") == "counter":
                # A monotone arithmetic sequence is representable exactly when its consumed
                # endpoints are: checked by arithmetic, so a declared range of 100,000,001 values
                # never becomes a 100,000,001-element list (R04).
                values = _consumed_endpoints(pattern, entry["cycles"])
            else:
                continue
            if not port:
                continue
            for value in values:
                if not _representable(value, port.get("width", 1), port.get("signed", False)):
                    context.add("R-VAL-STIM-SEQ-LEN", "constant_out_of_range:%s" % slot,
                                ["stimulus", "schedule", index, "assign", slot],
                                "%s does not fit port %s (width %d, signed %s)"
                                % (value, port.get("name"), port.get("width", 1),
                                   port.get("signed", False)))


def _consumed_endpoints(pattern, cycles):
    """[first, last] of the values this schedule entry actually consumes, without enumerating."""
    if pattern.get("kind") != "counter":
        return [pattern.get("value")]
    start, stop, step = pattern.get("from", 0), pattern.get("to", 0), pattern.get("step", 1)
    if step <= 0 or stop < start or cycles <= 0:
        return []
    extent = _counter_extent(pattern)
    consumed = min(extent, cycles)
    return [start, start + (consumed - 1) * step]


def _counter_extent(pattern):
    """How many values the pattern declares, computed arithmetically, never enumerated."""
    if pattern.get("kind") != "counter":
        return 1
    start, stop, step = pattern.get("from", 0), pattern.get("to", 0), pattern.get("step", 1)
    if step <= 0 or stop < start:
        return 0
    return (stop - start) // step + 1


@_rule("R-VAL-STIM-RANDOM")
def _random_parameters(config, context):
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            if pattern.get("kind") == "random":
                values, weights = pattern.get("values"), pattern.get("weights")
                if pattern.get("distribution") == "weighted" and (
                        not values or not weights or len(values) != len(weights)
                        or sum(weights) == 0):
                    context.add("R-VAL-STIM-RANDOM", "random_weights_invalid:%s" % slot,
                                ["stimulus", "schedule", index, "assign", slot],
                                "weighted random needs equal-length values and positive total weight")
                source = context.sources.get(slot) or {}
                port = context.ports.get(source.get("port"))
                if port and values and any(not _representable(value, port["width"], port["signed"])
                                          for value in values):
                    context.add("R-VAL-STIM-RANDOM", "random_value_out_of_range:%s" % slot,
                                ["stimulus", "schedule", index, "assign", slot, "values"],
                                "random choices must fit the driven port")


@_rule("R-VAL-STIM-DRAIN")
def _drain_covers_in_flight(config, context):
    need = 0
    for check in config["checks"]:
        need = max(need, int(check.get("in_flight_cycles") or 0))
        if check.get("kind") == "sequence_next":
            need = max(need, int(check.get("num_cks") or 0))
    have = config["stimulus"]["drain_cycles"]
    if have < need:
        context.add("R-VAL-STIM-DRAIN", "drain_insufficient:need=%d,have=%d" % (need, have),
                    ["stimulus", "drain_cycles"], "in-flight attempts must be drained before finish")


@_rule("R-VAL-STIM-WINDOW")
def _check_windows_in_range(config, context):
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    for index, check in enumerate(config["checks"]):
        when = check.get("when") or {}
        bounds = []
        if "at_cycle" in when:
            bounds = [when["at_cycle"]]
        elif "every_cycle" in when:
            bounds = [when.get("from_cycle", 0), when.get("to_cycle", when.get("from_cycle", 0))]
        for value in bounds:
            if not 0 <= value <= total - 1:
                context.add("R-VAL-STIM-WINDOW", "window_out_of_range:%s" % check["id"],
                            ["checks", index, "when"], "%d outside 0..%d" % (value, total - 1))
                break


@_rule("R-VAL-STIM-STABLE-FROM")
def _stable_needs_prior_cycle(config, context):
    for index, check in enumerate(config["checks"]):
        if check.get("kind") != "output_stable":
            continue
        when = check.get("when") or {}
        start = when.get("from_cycle", when.get("at_cycle", 0))
        if start < 1:
            context.add("R-VAL-STIM-STABLE-FROM",
                        "stable_window_needs_prior_cycle:%s" % check["id"],
                        ["checks", index, "when"],
                        "c0 has no previous cycle, so a stable check from 0 passes vacuously")


@_rule("R-VAL-STIM-COMPLETE")
def _every_cycle_driven(config, context):
    sources = sorted(context.sources)
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot in sorted(set(sources) - set(entry.get("assign") or {})):
            context.add("R-VAL-STIM-COMPLETE", "missing_field:%s"
                        % _cpath(config, ["stimulus", "schedule", index, "assign", slot]),
                        ["stimulus", "schedule", index, "assign", slot],
                        "cycles from %d would be left undriven" % _entry_start(config, index, entry))


@_rule("R-VAL-CHK-FIELDS-FOR-KIND")
def _check_fields_per_kind(config, context):
    for index, check in enumerate(config["checks"]):
        kind = check.get("kind")
        allowed = CHECK_BASE_FIELDS | CHECK_KIND_FIELDS.get(kind, frozenset())
        for name in sorted(set(check) - allowed):
            context.add("R-VAL-CHK-FIELDS-FOR-KIND",
                        "unknown_field:%s" % _cpath(config, ["checks", index, name]),
                        ["checks", index, name], "%s does not take this field" % kind)


@_rule("R-VAL-CHK-LATENCY-EXPLICIT")
def _latency_explicit(config, context):
    """A silently shifted expectation is exactly what this rule prevents."""
    for index, check in enumerate(config["checks"]):
        if check.get("kind") not in WHEN_REQUIRED_KINDS:
            continue
        for name in ("latency_cycles", "in_flight_cycles"):
            if name not in check:
                context.add("R-VAL-CHK-LATENCY-EXPLICIT", "missing_field:%s"
                            % _cpath(config, ["checks", index, name]), ["checks", index, name])


@_rule("R-VAL-CHK-LITERAL-RANGE")
def _literal_range(config, context):
    for index, check in enumerate(config["checks"]):
        expect = check.get("expect") or {}
        if expect.get("kind") != "literal":
            continue
        name = check.get("target_port") or (check.get("target") if check.get("target_kind") == "port" else None)
        port = context.ports.get(name or "")
        if port and not _representable(expect["value"], port["width"], port["signed"]):
            context.add("R-VAL-CHK-LITERAL-RANGE", "constant_out_of_range:%s" % check["id"],
                        ["checks", index, "expect", "value"],
                        "%d does not fit %s" % (expect["value"], port["name"]))


@_rule("R-VAL-CHK-NET-REF")
def _expect_never_reads_dut_output(config, context):
    outputs = {net["id"] for net in config["nets"]
               if (net.get("driver") or {}).get("kind") == "port_output"}
    for index, check in enumerate(config["checks"]):
        expect = check.get("expect") or {}
        if expect.get("kind") == "net" and expect.get("ref") in outputs:
            context.add("R-VAL-CHK-NET-REF", "illegal_connection:%s:expects_dut_output" % check["id"],
                        ["checks", index, "expect", "ref"],
                        "expectations must be computed independently of the DUT")


@_rule("R-VAL-CHK-ONFAIL")
def _on_fail_no_default(config, context):
    for index, check in enumerate(config["checks"]):
        if "on_fail" not in check:
            context.add("R-VAL-CHK-ONFAIL", "missing_field:%s"
                        % _cpath(config, ["checks", index, "on_fail"]), ["checks", index, "on_fail"],
                        "no default failure mode; marker suppression must be declared")


@_rule("R-VAL-CHK-OVL-BACKEND")
def _ovl_backend_refused(config, context):
    for index, check in enumerate(config["checks"]):
        if _declares_backend(check):
            context.add("R-VAL-CHK-OVL-BACKEND", "unsupported:ovl_backend:%s" % check.get("kind"),
                        ["checks", index],
                        "U4(a): OVL/SVA backends stay refused until T05 measures them")


@_rule("R-VAL-CHK-QUEUE-BOOLEANS")
def _queue_check_booleans(config, context):
    for index, check in enumerate(config["checks"]):
        if check.get("kind") != "queue_protocol":
            continue
        for name in sorted(QUEUE_BOOLEANS):
            if name not in check:
                context.add("R-VAL-CHK-QUEUE-BOOLEANS", "missing_field:%s"
                            % _cpath(config, ["checks", index, name]), ["checks", index, name])
        instance = context.components.get(check.get("queue_instance"))
        if instance is not None and instance.get("kind") != "queue":
            context.add("R-VAL-CHK-QUEUE-BOOLEANS", "unknown_ref:%s=%s"
                        % (_cpath(config, ["checks", index, "queue_instance"]),
                           check.get("queue_instance")), ["checks", index, "queue_instance"],
                        "queue_protocol needs a queue component")


@_rule("R-VAL-CHK-SEQ-NEXT")
def _sequence_next_gating(config, context):
    """Only start_event may be gated; the tested net must remain the real signal."""
    for index, check in enumerate(config["checks"]):
        if check.get("kind") != "sequence_next":
            continue
        gated = set(_condition_nets(check.get("start_event")))
        driver = (context.nets.get(check.get("test_net")) or {}).get("driver") or {}
        if driver.get("kind") != "component_output":
            continue
        component = context.components.get(driver.get("instance"))
        if component is None or component["kind"] in STATEFUL_KINDS:
            continue
        if gated & set((component.get("inputs") or {}).values()):
            context.add("R-VAL-CHK-SEQ-NEXT", "sequence_next_gated_test:%s" % check["id"],
                        ["checks", index, "test_net"],
                        "the tested net is derived from the gating condition")


_noop("R-VAL-BUDGET-RELAXED",
       "Schema-expressed as a per-field maximum equal to the contract default and translated to "
       "budget_relaxed:<field>; no semantic duplicate is added here.")


@_rule("R-VAL-BUDGET-EXPAND")
def _expanded_sizes_within_budget(config, context):
    budgets = config["budgets"]
    for name, size, limit in (("components", len(config["components"]), "max_components"),
                              ("nets", len(config["nets"]), "max_nets"),
                              ("checks", len(config["checks"]), "max_checks")):
        if size > budgets[limit]:
            context.add("R-VAL-BUDGET-EXPAND", "budget_exceeded:%s" % limit, [name],
                        "%d against a budget of %d" % (size, budgets[limit]))
    literals = 0
    for check in config["checks"]:
        when = check.get("when") or {}
        if "every_cycle" in when:
            literals += max(0, when.get("to_cycle", when.get("from_cycle", 0))
                            - when.get("from_cycle", 0) + 1)
        else:
            literals += 1
    if literals > budgets["max_expected_literals"]:
        context.add("R-VAL-BUDGET-EXPAND", "budget_exceeded:max_expected_literals",
                    ["checks"], "%d comparisons" % literals)
    if len(context.prompt_text) > budgets["max_spec_chars"]:
        context.add("R-VAL-BUDGET-EXPAND", "budget_exceeded:max_spec_chars",
                    ["provenance", "prompt_text_sha256"],
                    "%d prompt characters" % len(context.prompt_text))
    if len(json.dumps(config, sort_keys=True)) > budgets["max_source_chars"]:
        context.add("R-VAL-BUDGET-EXPAND", "budget_exceeded:max_source_chars", [],
                    "config is %d characters" % len(json.dumps(config, sort_keys=True)))
    # A pattern's declared range extent is a scale of its own: the schedule entry consumes
    # `cycles` of it, but a generator still has to materialise the rest. Bounded by arithmetic,
    # never by enumeration (R-VAL-STIM-BUDGET owns the consumed-cycle total).
    for index, entry in enumerate(config["stimulus"]["schedule"]):
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            declared = _counter_extent(pattern)
            if declared > budgets["max_expanded_stimulus_cycles"]:
                context.add("R-VAL-BUDGET-EXPAND",
                            "budget_exceeded:stimulus_pattern_extent:%s" % slot,
                            ["stimulus", "schedule", index, "assign", slot],
                            "%s declares %d values against a budget of %d"
                            % (slot, declared, budgets["max_expanded_stimulus_cycles"]))


def _configured_rules():
    implemented = [rule_id for rule_id, _ in _RULES]
    missing = [rule_id for rule_id in RULE_IDS if rule_id not in implemented]
    extra = [rule_id for rule_id in implemented if rule_id not in RULE_IDS]
    if missing or extra or len(set(implemented)) != len(implemented):
        raise AssertionError("rule registry does not match §2.1: missing=%s extra=%s"
                             % (missing, extra))
    return implemented


RULE_REGISTRY = dict(_RULES)
_configured = _configured_rules()
if len(_configured) != len(RULE_IDS):
    raise AssertionError("registered rules drifted from the 85-rule contract")


def evaluate_rules(config, prompt_text="", rule_ids=RULE_IDS):
    """Run selected semantic rules over a config and return their findings.

    `validate_config` is the production entry point and always runs the whole set after
    L1. This partial evaluation exists for diagnostics and for one-rule-at-a-time tests,
    so a rule can be exercised even when its violation is unreachable through L1.
    """
    context = _Context(config, prompt_text)
    for rule_id in rule_ids:
        RULE_REGISTRY[rule_id](config, context)
    findings = _deduped(context.findings)
    findings.sort(key=_sort_key)
    return findings


def validate_config(config, prompt_text):
    """Validate one config object plus the caller-supplied prompt text string.

    `passed` only when the structure is Draft-07 valid and every rule is silent;
    otherwise `unknown` with all findings, deterministically ordered. Never `failed`.
    """
    if not isinstance(config, dict):
        raise TypeError("config must be a JSON object")
    if not isinstance(prompt_text, str):
        raise TypeError("prompt text must be supplied as a string by the caller")
    structure = _structural_findings(config)
    if structure:
        first = structure[0]
        return ToolResult("unknown",
                          "Configuration rejected by structure: %s" % first["error_code"],
                          retryable=False,
                          evidence={"version": VERSION, "stage_reached": "structure",
                                    "rules_checked": 0, "findings": structure,
                                    "rule_id": first["rule_id"], "error_code": first["error_code"],
                                    "path": first["path"],
                                    "diagnostic_class": first["diagnostic_class"]})
    context = _Context(config, prompt_text)
    for rule_id, function in _RULES:
        function(config, context)
    findings = _deduped(context.findings)
    findings.sort(key=_sort_key)
    if findings:
        codes = ", ".join(item["error_code"] for item in findings[:3])
        return ToolResult("unknown",
                          "Configuration rejected by %d finding(s): %s" % (len(findings), codes),
                          retryable=False,
                          evidence={"version": VERSION, "stage_reached": "semantic",
                                    "rules_checked": len(RULE_IDS), "findings": findings,
                                    "rule_id": findings[0]["rule_id"],
                                    "error_code": findings[0]["error_code"],
                                    "path": findings[0]["path"],
                                    "diagnostic_class": findings[0]["diagnostic_class"],
                                    "library_version": (config["provenance"].get("builder") or {})
                                    .get("library_version")})
    return ToolResult("passed",
                      "Configuration valid against structure and %d rules; DUT behavior not yet verified"
                      % len(RULE_IDS),
                      evidence={"version": VERSION, "stage_reached": "semantic",
                                "rules_checked": len(RULE_IDS), "findings": [],
                                "library_version": (config["provenance"].get("builder") or {})
                                .get("library_version")})
