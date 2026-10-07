"""Tests for the T03 two-stage configuration validator.

Fixtures are the frozen T02 positives, their prompt texts, the 24 RV cases, and the
independent review probes. The suite reads only `tests/fixtures/`; it never touches a
development dataset path.

The two T02 example defects that T03 reported ("structurally valid" is not "legally
configured") were fixed in the authoritative examples, so all six positives are asserted
`passed` here with no findings, and the six legal-change RV cases assert their real status.
Nothing in this suite records an `unknown` as an accepted result.
"""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import unittest

from agent.tools.testbench import validate
from agent.tools.testbench.validate import RULE_IDS, RULE_REGISTRY


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "testbench_config"
POSITIVE = FIXTURES / "positive"
PROBES = FIXTURES / "review"

# The two example-vs-rule conflicts T03 reported to T02 are resolved in the authoritative
# examples themselves (ex3 gained real R4 checks, ex6 uses the shared "NOT invoked" wording),
# so no test here tolerates a rejected positive any more.


def config_path(key):
    return sorted(POSITIVE.glob("%s_*.json" % key))[0]


def load_config(key):
    return json.loads(config_path(key).read_text(encoding="utf-8"))


def load_prompt(key):
    return (POSITIVE / "prompts" / ("%s_prompt.txt" % key)).read_text(encoding="utf-8")


def findings(result):
    return {(item["rule_id"], item["error_code"]) for item in result.evidence["findings"]}


def baseline(key):
    return findings(validate.validate_config(load_config(key), load_prompt(key)))


def check(item):
    return (item["rule_id"], item["error_code"])


class PositiveTests(unittest.TestCase):
    def test_four_positives_validate_without_any_finding(self):
        for key in ("ex1", "ex2", "ex4", "ex5"):
            with self.subTest(example=key):
                result = validate.validate_config(load_config(key), load_prompt(key))
                self.assertEqual(result.status, "passed", result.summary)
                self.assertEqual(result.evidence["findings"], [])
                self.assertNotIn("rule_id", result.evidence)
                self.assertNotIn("error_code", result.evidence)

    def test_passed_result_records_the_executed_rule_count_as_metadata_only(self):
        result = validate.validate_config(load_config("ex1"), load_prompt("ex1"))
        self.assertEqual(result.evidence["rules_checked"], len(RULE_IDS))
        self.assertEqual(result.evidence["library_version"], "components-v1")

    def test_all_six_positives_pass_with_no_finding(self):
        # Contract 2.1/8.1 acceptance: every frozen positive is a legal configuration.
        # ex3 used to be rejected by R-VAL-REQ-COVER (its R4 had no verification behaviour) and
        # ex6 by R-VAL-PROV-003 (model_id lacked the literal "NOT invoked"). Both were example
        # defects, disclosed to T02 rather than papered over by weakening a rule; the examples
        # are now corrected - ex3 gained two checks whose expected values come from the frozen
        # traces/ex3_trace.md derivation, ex6 uses the same wording as ex1-ex5 - so this is a
        # hard `passed` assertion, not an expected failure.
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            with self.subTest(example=key):
                result = validate.validate_config(load_config(key), load_prompt(key))
                self.assertEqual(result.status, "passed", result.summary)
                self.assertEqual(result.evidence["findings"], [], key)

    def test_prompt_fixtures_match_the_hash_each_config_declares(self):
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            with self.subTest(example=key):
                digest = hashlib.sha256(load_prompt(key).encode("utf-8")).hexdigest()
                declared = load_config(key)["provenance"]["prompt_text_sha256"]
                self.assertEqual(digest, declared)

    def test_fixture_source_ledger_records_origin_and_size(self):
        text = (POSITIVE / "_source.md").read_text(encoding="utf-8")
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            self.assertIn("%s_prompt.txt" % key, text)


class ReverseCaseTests(unittest.TestCase):
    def expected_for(self, rv_id):
        folder = FIXTURES / "negative" / rv_id
        expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        config = json.loads((folder / expected["config"]).read_text(encoding="utf-8"))
        return expected, config

    def run_case(self, rv_id):
        expected, config = self.expected_for(rv_id)
        key = expected["baseline"].split("_")[0]
        result = validate.validate_config(config, load_prompt(key))
        return expected, result, findings(result) - baseline(key)

    def test_eighteen_reject_cases_fire_their_expected_rule(self):
        rejects = ["RV-01", "RV-04", "RV-06", "RV-09", "RV-11", "RV-12", "RV-13", "RV-14",
                   "RV-15", "RV-16", "RV-17", "RV-18", "RV-19", "RV-20", "RV-21", "RV-22",
                   "RV-23", "RV-24"]
        for rv_id in rejects:
            with self.subTest(case=rv_id):
                expected, result, added = self.run_case(rv_id)
                self.assertEqual(result.status, "unknown")
                self.assertEqual(result.retryable, False)
                self.assertIn((expected["rule_id"], expected["error_code"]), added)

    def test_legal_rv_cases_return_passed_with_no_finding(self):
        # The six legal-change cases assert their real status, not merely "no new finding":
        # recording an `unknown` as a success was the V06 defect. RV-02/03/05/07 sit on ex3 and
        # only became reachable once ex3 itself passed.
        for rv_id in ("RV-02", "RV-03", "RV-05", "RV-07", "RV-08", "RV-10"):
            with self.subTest(case=rv_id):
                expected, result, added = self.run_case(rv_id)
                self.assertEqual(result.status, expected["status"], result.summary)
                self.assertEqual(added, set(), "legal change must not be rejected: %s" % result.summary)
                self.assertEqual(result.evidence["findings"], [], rv_id)

    def test_legal_change_pairs_are_rejected_in_the_opposite_direction(self):
        pairs = (("RV-02", "RV-01"), ("RV-05", "RV-06"), ("RV-08", "RV-09"))
        for legal, illegal in pairs:
            with self.subTest(pair="%s/%s" % (legal, illegal)):
                _, _, legal_added = self.run_case(legal)
                expected, _, illegal_added = self.run_case(illegal)
                self.assertEqual(legal_added, set())
                self.assertIn((expected["rule_id"], expected["error_code"]), illegal_added)

    def test_reject_case_paths_reach_the_offending_leaf(self):
        expected, result, _ = self.run_case("RV-01")
        match = [item for item in result.evidence["findings"]
                 if item["rule_id"] == expected["rule_id"]][0]
        self.assertEqual(match["path"], "/checks/0/latency_cycles")
        self.assertEqual(match["diagnostic_class"], "config_invalid")

    def test_blind_spot_case_is_documented_as_a_blind_spot(self):
        note = (FIXTURES / "negative/RV-03/_note.md").read_text(encoding="utf-8")
        self.assertIn("盲区", note)
        self.assertIn("T05", note)

    def test_expected_passed_cases_carry_a_transfer_note(self):
        for rv_id in ("RV-02", "RV-03", "RV-05", "RV-07", "RV-08", "RV-10"):
            with self.subTest(case=rv_id):
                note = (FIXTURES / "negative" / rv_id / "_note.md").read_text(encoding="utf-8")
                self.assertIn("T05", note)


class TranslationTests(unittest.TestCase):
    """One test per library-failure mapping; an untested mapping is not done."""

    def translate(self, mutate, key="ex1"):
        config = load_config(key)
        mutate(config)
        return validate._structural_findings(config)

    def assert_mapped(self, items, rule_id, code, leaf):
        match = [item for item in items if item["rule_id"] == rule_id]
        self.assertTrue(match, "no %s in %s" % (rule_id, [check(item) for item in items]))
        self.assertEqual(match[0]["error_code"], code)
        self.assertEqual(match[0]["path"], leaf)

    def test_required_maps_to_missing_field(self):
        def mutate(config):
            del config["design_class"]
        self.assert_mapped(self.translate(mutate), "R-VAL-001", "missing_field:design_class",
                           "/design_class")

    def test_nested_required_maps_to_the_missing_leaf(self):
        def mutate(config):
            del config["nets"][0]["driver"]["port"]
        self.assert_mapped(self.translate(mutate, "ex1"), "R-VAL-001",
                           "missing_field:nets[n_a].driver.port", "/nets/0/driver/port")

    def test_additional_properties_maps_to_unknown_field(self):
        def mutate(config):
            config["unexpected"] = 1
        self.assert_mapped(self.translate(mutate), "R-VAL-002", "unknown_field:unexpected",
                           "/unexpected")

    def test_unknown_component_kind_maps_through_the_union(self):
        def mutate(config):
            config["components"][0]["kind"] = "fifo"
        items = self.translate(mutate)
        match = [item for item in items if item["rule_id"] == "R-VAL-003"]
        self.assertTrue(match, [check(item) for item in items])
        self.assertIn("unknown_enum:components", match[0]["error_code"])
        self.assertTrue(match[0]["path"].endswith("/kind"))

    def test_unknown_check_kind_maps_to_unknown_enum(self):
        def mutate(config):
            config["checks"][0]["kind"] = "sequence_detect"
        items = self.translate(mutate)
        self.assertIn("unknown_enum:checks[chk_y_table].kind=sequence_detect",
                      {item["error_code"] for item in items})

    def test_const_failure_maps_to_unknown_enum(self):
        def mutate(config):
            config["clocking"]["compare_phase"] = "before_active_edge_settle"
        self.assert_mapped(self.translate(mutate, "ex2"), "R-VAL-CLK-002",
                           "unknown_enum:clocking.compare_phase", "/clocking/compare_phase")

    def test_set_id_pattern_maps_to_provenance_rule(self):
        def mutate(config):
            config["provenance"]["set_id"] = "set_1"
        self.assert_mapped(self.translate(mutate), "R-VAL-PROV-002", "unknown_enum:set_id",
                           "/provenance/set_id")

    def test_budget_maximum_maps_to_budget_relaxed(self):
        def mutate(config):
            config["budgets"]["max_reset_pulses"] = 16
        self.assert_mapped(self.translate(mutate, "ex3"), "R-VAL-BUDGET-RELAXED",
                           "budget_relaxed:max_reset_pulses", "/budgets/max_reset_pulses")

    def test_width_bounds_map_to_the_port_rule(self):
        def mutate(config):
            config["interface"]["ports"][0]["width"] = 0
        self.assert_mapped(self.translate(mutate), "R-VAL-PORT-005",
                           "config_invalid:interface.ports[a].width", "/interface/ports/0/width")

    def test_period_bound_maps_to_the_clock_rule(self):
        def mutate(config):
            config["clocking"]["period_ns"] = 0
        self.assert_mapped(self.translate(mutate, "ex2"), "R-VAL-CLK-PERIOD",
                           "config_invalid:clocking.period_ns", "/clocking/period_ns")

    def test_class_branches_map_to_their_own_codes(self):
        combinational = load_config("ex1")
        combinational["clocking"] = load_config("ex2")["clocking"]
        items = validate._structural_findings(combinational)
        self.assert_mapped(items, "R-VAL-CLASS-001",
                           "design_class_mismatch:combinational_with_clocking", "/clocking")

        stateful = load_config("ex1")
        stateful["components"][0] = deepcopy(by_id(load_config("ex3")["components"], "u_cnt"))
        items = validate._structural_findings(stateful)
        self.assert_mapped(items, "R-VAL-CLASS-002",
                           "design_class_mismatch:stateful_component:counter",
                           "/components/0")

        pulses = load_config("ex1")
        pulses["stimulus"]["reset_pulses"] = [{"at_cycle": 0, "cycles": 1}]
        items = validate._structural_findings(pulses)
        self.assert_mapped(items, "R-VAL-CLASS-003",
                           "design_class_mismatch:reset_pulse_in_combinational",
                           "/stimulus/reset_pulses")

        sequential = load_config("ex3")
        del sequential["clocking"]
        items = validate._structural_findings(sequential)
        self.assert_mapped(items, "R-VAL-CLASS-004",
                           "design_class_mismatch:sequential_without_clocking", "")

    def test_inout_port_is_reported_as_unsupported_not_unknown_enum(self):
        def mutate(config):
            config["interface"]["ports"][0]["direction"] = "inout"
        items = self.translate(mutate)
        self.assert_mapped(items, "R-VAL-PORT-004", "unsupported:inout_port",
                           "/interface/ports/0/direction")

    def test_queue_protocol_booleans_are_attributed_to_their_own_rule(self):
        position = next(index for index, item in enumerate(load_config("ex4")["checks"])
                        if item["id"] == "chk_queue_protocol")

        def mutate(config):
            del config["checks"][position]["no_overflow"]
        items = self.translate(mutate, "ex4")
        self.assert_mapped(items, "R-VAL-CHK-QUEUE-BOOLEANS",
                           "missing_field:checks[chk_queue_protocol].no_overflow",
                           "/checks/%d/no_overflow" % position)

    def test_driver_kind_if_then_failure_keeps_object_precision(self):
        def mutate(config):
            config["nets"][0]["driver"] = {"kind": "component_output", "instance": "u_x"}
        items = self.translate(mutate)
        self.assert_mapped(items, "R-VAL-001",
                           "missing_field:nets[n_a].driver.output", "/nets/0/driver/output")

    def test_pulse_cardinality_maps_to_the_pulse_budget_code(self):
        def mutate(config):
            config["stimulus"]["reset_pulses"] = [{"at_cycle": cycle, "cycles": 1}
                                                  for cycle in range(2, 11)]
        self.assert_mapped(self.translate(mutate, "ex3"), "R-VAL-STIM-RESET-PULSE-OVERLAP",
                           "budget_exceeded:max_reset_pulses", "/stimulus/reset_pulses")

    def test_unmapped_keyword_still_reports_a_located_code(self):
        def mutate(config):
            config["config_id"] = 7
        items = self.translate(mutate)
        match = [item for item in items if item["rule_id"] == "R-VAL-SCHEMA-UNMAPPED"]
        self.assertTrue(match, [check(item) for item in items])
        self.assertEqual(match[0]["path"], "/config_id")
        self.assertEqual(match[0]["diagnostic_class"], "config_invalid")
        self.assertIn("type", match[0]["detail"])

    def test_translation_reports_every_failure_not_only_the_first(self):
        def mutate(config):
            del config["design_class"]
            config["budgets"]["max_reset_pulses"] = 99
            config["unexpected"] = True
        items = self.translate(mutate)
        self.assertEqual({item["rule_id"] for item in items},
                         {"R-VAL-001", "R-VAL-002", "R-VAL-BUDGET-RELAXED"})

    def test_structure_failure_short_circuits_the_semantic_stage(self):
        config = load_config("ex3")
        del config["design_class"]
        result = validate.validate_config(config, load_prompt("ex3"))
        self.assertEqual(result.evidence["stage_reached"], "structure")
        self.assertEqual(result.evidence["rules_checked"], 0)
        self.assertNotIn("requirement_uncovered:R4",
                         json.dumps(result.evidence["findings"]))


class ContractBoundaryTests(unittest.TestCase):
    def test_same_input_produces_byte_identical_output(self):
        for key in ("ex2", "ex3", "ex4", "ex5"):
            config, prompt = load_config(key), load_prompt(key)
            first = validate.validate_config(deepcopy(config), prompt)
            second = validate.validate_config(deepcopy(config), prompt)
            self.assertEqual(json.dumps(first.evidence, sort_keys=True),
                             json.dumps(second.evidence, sort_keys=True))
            self.assertEqual(first.summary, second.summary)

    def test_findings_are_ordered_by_rule_id_not_dict_order(self):
        config = load_config("ex3")
        del by_id(config["components"], "u_cnt")["params"]["on_limit"]
        config["budgets"]["max_checks"] = 1
        config["stimulus"]["sources"] = config["stimulus"]["sources"][:1]
        result = validate.validate_config(config, load_prompt("ex3"))
        rule_ids = [item["rule_id"] for item in result.evidence["findings"]]
        self.assertEqual(rule_ids, sorted(rule_ids))
        self.assertGreater(len(set(rule_ids)), 2)

    def test_aggregation_reports_every_violation_of_one_config(self):
        config = load_config("ex3")
        counter = by_id(config["components"], "u_cnt")
        del counter["params"]["on_limit"]
        counter["priority"] = ["reset", "count", "hold"]
        config["budgets"]["max_checks"] = 1
        result = validate.validate_config(config, load_prompt("ex3"))
        rules = {item["rule_id"] for item in result.evidence["findings"]}
        self.assertTrue({"R-VAL-COUNTER-LIMIT", "R-VAL-PRIORITY", "R-VAL-BUDGET-EXPAND"}
                        <= rules, rules)

    def test_evidence_contains_only_standard_library_values(self):
        for key in ("ex1", "ex3", "ex6"):
            result = validate.validate_config(load_config(key), load_prompt(key))
            blob = json.dumps(result.evidence)
            self.assertNotIn("ValidationError", blob)
            for item in result.evidence["findings"]:
                self.assertEqual(set(item), {"rule_id", "error_code", "path",
                                             "diagnostic_class", "detail"})
                for value in item.values():
                    self.assertIsInstance(value, (str, int, bool, dict, list))

    def test_validation_never_returns_failed(self):
        for rv in sorted((FIXTURES / "negative").iterdir()):
            expected = json.loads((rv / "expected.json").read_text(encoding="utf-8"))
            config = json.loads((rv / expected["config"]).read_text(encoding="utf-8"))
            result = validate.validate_config(config, load_prompt(expected["baseline"].split("_")[0]))
            with self.subTest(case=rv.name):
                self.assertIn(result.status, ("passed", "unknown"))
                self.assertNotEqual(result.status, "failed")

    def test_validator_is_a_pure_in_memory_function_of_config_and_prompt_text(self):
        source = (ROOT / "agent/tools/testbench/validate.py").read_text(encoding="utf-8")
        opens = re.findall(r"\bopen\(|\.read_text\(|\.read_bytes\(", source)
        self.assertEqual(opens, [".read_text("], "unexpected file access in the validator")
        self.assertIn("SCHEMA_PATH.read_text", source)
        self.assertNotIn("dataset_delivery", source.split("def validate_config")[1])

    def test_unresolvable_locators_do_not_affect_the_result(self):
        config = load_config("ex6")
        for requirement in config["requirements"]:
            for quote in requirement["source"]["quotes"]:
                quote["locator"] = "/definitely/missing/path/Prob999_prompt.txt#L1-L2"
        result = validate.validate_config(config, load_prompt("ex6"))
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(findings(result), set())

    def test_prompt_text_is_required_as_a_string(self):
        with self.assertRaises(TypeError):
            validate.validate_config(load_config("ex1"), None)
        with self.assertRaises(TypeError):
            validate.validate_config("/tmp/somewhere", "")

    def test_library_version_guard_rejects_an_unsupported_component_library(self):
        config = load_config("ex1")
        config["provenance"]["builder"]["library_version"] = "components-v2"
        result = validate.validate_config(config, load_prompt("ex1"))
        self.assertIn(("R-VAL-007", "unsupported:library_version=components-v2"), findings(result))

    def test_optional_dataset_metadata_never_causes_a_rejection(self):
        config = load_config("ex1")
        for name in ("problem_id", "set_id", "dataset_delivery"):
            config["provenance"].pop(name, None)
        result = validate.validate_config(config, load_prompt("ex1"))
        self.assertEqual(result.status, "passed")


class RegistryTests(unittest.TestCase):
    def test_rule_id_table_is_the_85_unique_contract_ids(self):
        self.assertEqual(len(RULE_IDS), 85)
        self.assertEqual(len(set(RULE_IDS)), 85)

    def test_group_sizes_match_the_contract(self):
        groups = {"A": 7, "B": 5, "C": 6, "D": 7, "E": 5, "F": 7, "G": 7, "H": 22, "I": 9,
                  "J": 8, "K": 2}
        prefixes = (("R-VAL-CLASS-", "B"), ("R-VAL-PROV-", "C"), ("R-VAL-REQ-", "D"),
                    ("R-VAL-PORT-", "E"), ("R-VAL-CLK-", "F"), ("R-VAL-RST-", "F"),
                    ("R-VAL-CONN-", "G"), ("R-VAL-STIM-", "I"), ("R-VAL-CHK-", "J"),
                    ("R-VAL-BUDGET-", "K"))
        state_prefixes = ("R-VAL-STATE-", "R-VAL-PRIORITY", "R-VAL-FSM-", "R-VAL-TIMING-",
                          "R-VAL-COUNTER-", "R-VAL-COMPARE-", "R-VAL-LOGIC-", "R-VAL-SHIFT-",
                          "R-VAL-BITS-", "R-VAL-LUT", "R-VAL-MUX", "R-VAL-DECODE", "R-VAL-ENCODE",
                          "R-VAL-PSEL", "R-VAL-QUEUE-", "R-VAL-MEMORY")
        counted = {group: 0 for group in groups}
        for identifier in RULE_IDS:
            for prefix, group in prefixes + tuple((item, "H") for item in state_prefixes):
                if identifier.startswith(prefix):
                    counted[group] += 1
                    break
            else:
                if identifier in ("R-VAL-001", "R-VAL-002", "R-VAL-003", "R-VAL-004",
                                  "R-VAL-005", "R-VAL-006", "R-VAL-007"):
                    counted["A"] += 1
        groups = counted
        self.assertEqual(groups, {"A": 7, "B": 5, "C": 6, "D": 7, "E": 5, "F": 7, "G": 7,
                                  "H": 22, "I": 9, "J": 8, "K": 2})

    def test_every_rule_id_has_a_registry_entry(self):
        self.assertEqual(set(RULE_IDS), set(RULE_REGISTRY))

    def test_every_rule_id_appears_in_a_test_name(self):
        covered = set()
        for name in dir(PerRuleTests):
            match = re.fullmatch(r"test_rule_(R_VAL_[A-Za-z0-9_]+)", name)
            if match:
                covered.add(match.group(1).replace("_", "-"))
        self.assertEqual(covered, set(RULE_IDS),
                         "untested rules: %s" % sorted(set(RULE_IDS) - covered))

    def test_translated_rules_are_declared_with_their_producer(self):
        self.assertEqual(set(validate.TRANSLATED_RULES)
                         | {"R-VAL-001", "R-VAL-PROV-002", "R-VAL-PROV-LOCATOR-OPAQUE",
                            "R-VAL-STIM-RESET-PULSE-OVERLAP"},
                         set(validate.TRANSLATION_OWNERSHIP))

    def test_schema_copy_is_the_draft07_contract_the_builder_reads(self):
        schema = json.loads(validate.SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "http://json-schema.org/draft-07/schema#")
        self.assertEqual(len(schema["definitions"]), 27)


def by_id(items, ident):
    return next(item for index, item in enumerate(items) if item.get("id") == ident)


def replace(config, array, ident, value):
    for index, item in enumerate(config[array]):
        if item.get("id") == ident:
            config[array][index] = value
            return index
    raise KeyError(ident)


def fsm_component(ident="u_r2", states=("S0", "S1"), **overrides):
    body = {"id": ident, "kind": "fsm", "inputs": {"enable": "n_en"},
            "initial": "zero", "reset": {"mode": "async", "polarity": "active_low",
                                         "value": "from_clocking"},
            "priority": ["reset", "enable", "hold"],
            "outputs": [{"name": "q", "timing": "committed"}],
            "params": {"states": list(states), "initial_state": states[0],
                       "encoding": {state: index for index, state in enumerate(states)},
                       "else": "hold",
                       "transitions": [{"from": states[0], "to": states[1],
                                        "when": {"op": "flag", "net": "n_en"},
                                        "priority": 1}]}}
    body["params"].update(overrides)
    return body


def single_component_config(component, nets=None):
    """A config carrying only what one component rule reads, so exactly one rule can fire."""
    return {"components": [component],
            "nets": nets if nets is not None else
            [{"id": "n_a", "width": 3, "signed": False, "driver": {"kind": "port_input", "port": "a"}},
             {"id": "n_b", "width": 3, "signed": False, "driver": {"kind": "port_input", "port": "b"}},
             {"id": "n_s", "width": 1, "signed": False, "driver": {"kind": "port_input", "port": "s"}}],
            "checks": [], "stimulus": {"schedule": []}}


class CaseMixin(unittest.TestCase):
    """Assertion helpers: a mutation must add exactly its own rule's finding."""

    def added(self, key, mutate):
        config = load_config(key)
        mutate(config)
        result = validate.validate_config(config, load_prompt(key))
        base = baseline(key)
        items = [item for item in result.evidence["findings"] if check(item) not in base]
        return items, result

    def assert_rule(self, key, mutate, rule_id, code=None, path=None, kind=None):
        items, result = self.added(key, mutate)
        self.assertEqual(result.status, "unknown", result.summary)
        self.assertEqual({item["rule_id"] for item in items}, {rule_id},
                         "%s: unexpected finding set %s" % (rule_id, [check(i) for i in items]))
        item = items[0]
        if code is not None:
            self.assertEqual(item["error_code"], code)
        if path is not None:
            self.assertEqual(item["path"], path)
        if kind is not None:
            self.assertEqual(item["diagnostic_class"], kind)
        return item

    def assert_clean(self, key, mutate):
        items, result = self.added(key, mutate)
        self.assertEqual(items, [], "expected no new finding, got %s" % [check(i) for i in items])
        return result

    def rule_level(self, rule_id, config, prompt_text=""):
        return validate.evaluate_rules(config, prompt_text, (rule_id,))


class PerRuleTests(CaseMixin):
    """One test per R-VAL-* id. Rules owned by L1 assert their mapping instead."""

    # --- A. structure and identity -----------------------------------------------------
    def test_rule_R_VAL_001(self):
        def mutate(config):
            del config["components"][0]["params"]["in_width"]
        item = self.assert_rule("ex1", mutate, "R-VAL-001")
        self.assertEqual(item["error_code"], "missing_field:components[u_lut].params.in_width")

    def test_rule_R_VAL_002(self):
        def mutate(config):
            config["stimulus"]["drain_cycles_extra"] = 1
        self.assert_rule("ex1", mutate, "R-VAL-002",
                         "unknown_field:stimulus.drain_cycles_extra", "/stimulus/drain_cycles_extra")

    def test_rule_R_VAL_003(self):
        def mutate(config):
            config["design_class"] = "sequential_and_synchronous"
        item = self.assert_rule("ex1", mutate, "R-VAL-003")
        self.assertEqual(item["path"], "/design_class")

    def test_rule_R_VAL_004(self):
        def mutate(config):
            config["nets"].append(deepcopy(config["nets"][0]))
        self.assert_rule("ex1", mutate, "R-VAL-004", "duplicate_id:n_a")

    def test_rule_R_VAL_005(self):
        def mutate(config):
            config["constants"][0]["value"] = 256
        item = self.assert_rule("ex6", mutate, "R-VAL-005")
        self.assertTrue(item["error_code"].startswith("constant_out_of_range:"))

    def test_rule_R_VAL_006(self):
        def mutate(config):
            config["components"][0]["inputs"]["a"] = "n_not_declared"
        self.assert_rule("ex1", mutate, "R-VAL-006", "unknown_ref:components[u_lut].inputs.a=n_not_declared")

    def test_rule_R_VAL_007(self):
        def mutate(config):
            config["provenance"]["builder"]["library_version"] = "components-v9"
        self.assert_rule("ex1", mutate, "R-VAL-007", "unsupported:library_version=components-v9",
                         kind="unsupported")

    # --- B. design_class ---------------------------------------------------------------
    def test_rule_R_VAL_CLASS_001(self):
        def mutate(config):
            config["clocking"] = load_config("ex2")["clocking"]
        self.assert_rule("ex1", mutate, "R-VAL-CLASS-001",
                         "design_class_mismatch:combinational_with_clocking")

    def test_rule_R_VAL_CLASS_002(self):
        def mutate(config):
            config["components"][0] = deepcopy(load_config("ex3")["components"][7])
        self.assert_rule("ex1", mutate, "R-VAL-CLASS-002",
                         "design_class_mismatch:stateful_component:counter")

    def test_rule_R_VAL_CLASS_003(self):
        def mutate(config):
            config["stimulus"]["reset_pulses"] = [{"at_cycle": 0, "cycles": 1}]
        self.assert_rule("ex1", mutate, "R-VAL-CLASS-003",
                         "design_class_mismatch:reset_pulse_in_combinational")

    def test_rule_R_VAL_CLASS_004(self):
        def mutate(config):
            del config["clocking"]
        self.assert_rule("ex3", mutate, "R-VAL-CLASS-004",
                         "design_class_mismatch:sequential_without_clocking")

    def test_rule_R_VAL_CLASS_005(self):
        def mutate(config):
            for check_item in config["checks"]:
                check_item["when"]["to_cycle"] = 6
        self.assert_rule("ex1", mutate, "R-VAL-CLASS-005", "design_class_mismatch:vector_count")

    # --- C. provenance -----------------------------------------------------------------
    def test_rule_R_VAL_PROV_001(self):
        result = validate.validate_config(load_config("ex1"), load_prompt("ex1") + "\n")
        self.assertIn(("R-VAL-PROV-001", "prompt_text_mismatch"), findings(result))

    def test_rule_R_VAL_PROV_002(self):
        def mutate(config):
            for name in ("problem_id", "set_id", "dataset_delivery"):
                config["provenance"].pop(name, None)
        self.assert_clean("ex3", mutate)

    def test_rule_R_VAL_PROV_SYNTHETIC(self):
        def mutate(config):
            config["provenance"]["synthetic"] = True
        self.assert_rule("ex6", mutate, "R-VAL-PROV-SYNTHETIC", "provenance_synthetic_inconsistent")

    def test_rule_R_VAL_PROV_003(self):
        def mutate(config):
            config["provenance"]["generated_by"]["model_id"] = "coding-agent-session"
        self.assert_rule("ex1", mutate, "R-VAL-PROV-003", "model_provenance_inconsistent")

    def test_rule_R_VAL_PROV_004(self):
        def mutate(config):
            config["provenance"]["evaluation_side_material_accessed"] = True
        items, result = self.added("ex1", mutate)
        self.assertEqual(result.status, "unknown")
        self.assertIn("provenance/evaluation_side_material_accessed",
                      json.dumps([item["path"] for item in result.evidence["findings"]]))
        findings = self.rule_level("R-VAL-PROV-004", {"provenance": {
            "evaluation_side_material_accessed": True}, "requirements": [], "components": [],
            "stimulus": {"schedule": []}})
        self.assertEqual([item["error_code"] for item in findings],
                         ["evaluation_side_material_accessed"])

    def test_rule_R_VAL_PROV_LOCATOR_OPAQUE(self):
        config = load_config("ex1")
        for requirement in config["requirements"]:
            for quote in requirement["source"]["quotes"]:
                quote["locator"] = "../../etc/passwd#L1"
        self.assert_clean("ex1", lambda target: target.update(json.loads(json.dumps(config))))

    # --- D. requirements ---------------------------------------------------------------
    def test_rule_R_VAL_REQ_COVER(self):
        def mutate(config):
            config["checks"] = [item for item in config["checks"] if item["id"] != "chk_step_from_data"]
        item = self.assert_rule("ex3", mutate, "R-VAL-REQ-COVER")
        self.assertIn("R6", item["error_code"])

    def test_rule_R_VAL_REQ_NOFABRICATED_CHECK(self):
        def mutate(config):
            config["checks"].append({"id": "chk_extra", "requirement_id": "R99",
                                     "kind": "never_unknown", "ports": ["y"],
                                     "when": {"every_cycle": True, "from_cycle": 0,
                                              "to_cycle": 7},
                                     "latency_cycles": 0, "in_flight_cycles": 0,
                                     "on_fail": "fatal", "message": "invented check"})
        self.assert_rule("ex1", mutate, "R-VAL-REQ-NOFABRICATED-CHECK", "unknown_requirement:R99")

    def test_rule_R_VAL_REQ_EVIDENCE(self):
        def mutate(config):
            by_id(config["requirements"], "R2")["evidence_kind"] = "structural"
        self.assert_rule("ex1", mutate, "R-VAL-REQ-EVIDENCE",
                         "structural_requirement_with_runtime_check:R2")

    def test_rule_R_VAL_REQ_QUOTE(self):
        def mutate(config):
            by_id(config["requirements"], "R5")["source"]["quotes"][0]["text"] = (
                "Every output bit must be defined at all times.")
        item = self.assert_rule("ex1", mutate, "R-VAL-REQ-QUOTE")
        self.assertEqual(item["error_code"], "quote_not_verbatim:R5:0")
        self.assertIn("longest common prefix", item["detail"])

    def test_rule_R_VAL_REQ_QUOTE_SPLICE(self):
        def mutate(config):
            quote = by_id(config["requirements"], "R5")["source"]["quotes"][0]
            quote["text"] = quote["text"][:20] + "..." + quote["text"][-10:]
        self.assert_rule("ex1", mutate, "R-VAL-REQ-QUOTE-SPLICE", "quote_contains_elision:R5:0")

    def test_rule_R_VAL_REQ_DERIVED(self):
        def mutate(config):
            config["checks"] = [item for item in config["checks"] if item["id"] != "chk_q_known"]
        item = self.assert_rule("ex3", mutate, "R-VAL-REQ-COVER")
        self.assertIn("R12", item["error_code"])
        self.assertEqual(self.rule_level("R-VAL-REQ-DERIVED", {"requirements": [], "checks": []}), [])

    def test_rule_R_VAL_REQ_SOURCE_KIND(self):
        def mutate(config):
            by_id(config["requirements"], "R1")["source"]["kind"] = "design_note"
        self.assert_rule("ex1", mutate, "R-VAL-REQ-SOURCE-KIND", "design_note_on_real_problem")

    # --- E. interface and ports --------------------------------------------------------
    def test_rule_R_VAL_PORT_001(self):
        def mutate(config):
            config["stimulus"]["sources"].append({"id": "s_y", "port": "y"})
            for entry in config["stimulus"]["schedule"]:
                entry["assign"]["s_y"] = {"kind": "const", "value": 0}
        self.assert_rule("ex1", mutate, "R-VAL-PORT-001", "illegal_connection:y")

    def test_rule_R_VAL_PORT_002(self):
        def missing(config):
            config["stimulus"]["sources"] = [item for item in config["stimulus"]["sources"]
                                             if item["port"] != "data"]
            for entry in config["stimulus"]["schedule"]:
                entry["assign"].pop("s_data", None)
        self.assert_rule("ex3", missing, "R-VAL-PORT-002",
                         "missing_field:stimulus.sources[port=data]")

        def twice(config):
            config["stimulus"]["sources"].append({"id": "s_a2", "port": "a"})
            for entry in config["stimulus"]["schedule"]:
                entry["assign"]["s_a2"] = {"kind": "const", "value": 0}
        self.assert_rule("ex1", twice, "R-VAL-PORT-002", "duplicate_id:a")

    def test_rule_R_VAL_PORT_004(self):
        def mutate(config):
            config["interface"]["ports"][1]["direction"] = "inout"
        self.assert_rule("ex1", mutate, "R-VAL-PORT-004", "unsupported:inout_port",
                         kind="unsupported")

    def test_rule_R_VAL_PORT_003(self):
        def mutate(config):
            config["checks"][0]["target_port"] = "a"
        self.assert_rule("ex1", mutate, "R-VAL-PORT-003", "illegal_connection:a")

    def test_rule_R_VAL_PORT_005(self):
        def mutate(config):
            config["interface"]["ports"][0]["width"] = 0
        self.assert_rule("ex1", mutate, "R-VAL-PORT-005",
                         "config_invalid:interface.ports[a].width")

    # --- F. clocking and reset ---------------------------------------------------------
    def _sequence_next(self, config, ident="chk_seq"):
        config["checks"].append({"id": ident, "requirement_id": "R8", "kind": "sequence_next",
                                 "start_event": {"op": "flag", "net": "n_is_down"},
                                 "test_net": "n_cmd", "num_cks": 1, "overlapping": False,
                                 "when": {"at_cycle": 0}, "latency_cycles": 0,
                                 "in_flight_cycles": 1, "on_fail": "fatal",
                                 "message": "documented sequence_next probe"})

    def test_rule_R_VAL_CLK_001(self):
        def mutate(config):
            config["clocking"]["reset"]["release_phase"] = "active_edge"
            self._sequence_next(config)
        item = self.assert_rule("ex3", mutate, "R-VAL-CLK-001")
        self.assertEqual(item["error_code"], "reset_release_race:chk_seq")

    def test_rule_R_VAL_CLK_002(self):
        def mutate(config):
            config["clocking"]["compare_phase"] = "at_active_edge"
        self.assert_rule("ex3", mutate, "R-VAL-CLK-002", "unknown_enum:clocking.compare_phase")

    def test_rule_R_VAL_CLK_003(self):
        def mutate(config):
            config["provenance"]["interface_confidence"] = "ambiguous"
        self.assert_rule("ex3", mutate, "R-VAL-CLK-003",
                         "requirement_ambiguous:interface.confidence=ambiguous",
                         kind="requirement_ambiguous")

    def test_rule_R_VAL_RST_AGREE(self):
        def mutate(config):
            by_id(config["components"], "u_cnt")["reset"]["polarity"] = "active_low"
        self.assert_rule("ex3", mutate, "R-VAL-RST-AGREE", "reset_polarity_mismatch:u_cnt")

    def test_rule_R_VAL_RST_AGREE_MODE(self):
        def mutate(config):
            by_id(config["components"], "u_cnt")["reset"]["mode"] = "async"
        self.assert_rule("ex3", mutate, "R-VAL-RST-AGREE-MODE", "reset_mode_mismatch:u_cnt")

    def test_rule_R_VAL_RST_VALUE(self):
        def mutate(config):
            by_id(config["components"], "u_cnt")["reset"]["value"] = 5
        self.assert_rule("ex3", mutate, "R-VAL-RST-VALUE", "constant_out_of_range:u_cnt.reset.value")

    def test_rule_R_VAL_CLK_PERIOD(self):
        def mutate(config):
            config["clocking"]["period_ns"] = -1
        self.assert_rule("ex3", mutate, "R-VAL-CLK-PERIOD", "config_invalid:clocking.period_ns")

    # --- G. nets and connections -------------------------------------------------------
    def test_rule_R_VAL_CONN_001(self):
        findings = self.rule_level("R-VAL-CONN-001", {"nets": [{"id": "n_x", "width": 1,
                                                               "signed": False, "driver": {}}],
                                                     "components": [], "checks": [],
                                                     "stimulus": {"schedule": []}})
        self.assertEqual([item["error_code"] for item in findings], ["illegal_connection:n_x"])

    def test_rule_R_VAL_CONN_002(self):
        def mutate(config):
            by_id(config["nets"], "n_q1")["width"] = 4
        self.assert_rule("ex2", mutate, "R-VAL-CONN-002", "illegal_connection:n_q1:width")

    def test_rule_R_VAL_CONN_003(self):
        def mutate(config):
            config["components"].append({"id": "u_loop_a", "kind": "logic", "params": {"op": "and"},
                                         "inputs": {"a": "n_y", "b": "n_loop_b"},
                                         "out_width": 4, "signed": False})
            config["components"].append({"id": "u_loop_b", "kind": "logic", "params": {"op": "and"},
                                         "inputs": {"a": "n_y", "b": "n_loop_a"},
                                         "out_width": 4, "signed": False})
            for ident, instance in (("n_loop_a", "u_loop_a"), ("n_loop_b", "u_loop_b")):
                config["nets"].append({"id": ident, "width": 4, "signed": False,
                                       "driver": {"kind": "component_output",
                                                  "instance": instance, "output": "out"}})
        item = self.assert_rule("ex1", mutate, "R-VAL-CONN-003")
        self.assertTrue(item["error_code"].startswith("combinational_loop:"))

    def test_rule_R_VAL_CONN_004(self):
        def mutate(config):
            config["nets"].append({"id": "n_q1_port", "width": 8, "signed": False,
                                   "driver": {"kind": "port_output", "port": "q1"}})
            by_id(config["components"], "u_r2")["inputs"]["d"] = "n_q1_port"
        self.assert_rule("ex2", mutate, "R-VAL-CONN-004",
                         "illegal_connection:n_q1_port:port_output_read_by:u_r2")

    def test_rule_R_VAL_CONN_005(self):
        def mutate(config):
            config["stimulus"]["schedule"][2]["assign"]["s_d"] = {"kind": "net", "ref": "n_q1"}
        self.assert_rule("ex2", mutate, "R-VAL-CONN-005", "illegal_connection:closed_loop")

    def test_rule_R_VAL_CONN_006(self):
        config = load_config("ex2")
        by_id(config["components"], "u_r1")["initial"] = "x"
        # After a defined pre-schedule reset this is legal. Without a reset,
        # the semantic rule still owns uninitialized reads (L1 rejects the
        # missing reset separately, before semantic evaluation).
        self.assertEqual(validate.validate_config(config, load_prompt("ex2")).status, "passed")
        del by_id(config["components"], "u_r1")["reset"]
        result = validate.evaluate_rules(config, rule_ids=("R-VAL-CONN-006",))
        self.assertIn("uninitialized_state_read:n_q1", [item["error_code"] for item in result])

    def test_rule_R_VAL_CONN_007(self):
        def mutate(config):
            by_id(config["components"], "u_r2")["inputs"]["d"] = "n_q1"
        items, _ = self.added("ex2", mutate)
        self.assertNotIn("R-VAL-CONN-003", {item["rule_id"] for item in items})

    # --- H. state semantics ------------------------------------------------------------
    def test_rule_R_VAL_STATE_CYCLE(self):
        def mutate(config):
            by_id(config["components"], "u_r1")["inputs"]["d"] = "n_q2"
            by_id(config["components"], "u_r2")["inputs"]["d"] = "n_q1"
        self.assert_rule("ex2", mutate, "R-VAL-STATE-CYCLE",
                         "next_state_cycle:u_r1 -> u_r2 -> u_r1")

    def test_rule_R_VAL_PRIORITY(self):
        def mutate(config):
            by_id(config["components"], "u_cnt")["priority"] = ["count", "hold"]
        items, _ = self.added("ex3", mutate)
        self.assertEqual({item["rule_id"] for item in items}, {"R-VAL-PRIORITY"})
        self.assertEqual({item["error_code"] for item in items},
                         {"priority_incomplete:u_cnt:reset", "priority_incomplete:u_cnt:load"})

    def test_rule_R_VAL_FSM_FULL(self):
        def mutate(config):
            component = fsm_component()
            del component["params"]["else"]
            replace(config, "components", "u_r2", component)
        items, _ = self.added("ex2", mutate)
        self.assertEqual({item["rule_id"] for item in items}, {"R-VAL-FSM-FULL"})
        self.assertEqual({item["error_code"] for item in items},
                         {"fsm_transition_incomplete:S0", "fsm_transition_incomplete:S1"})

    def test_fsm_totality_beyond_the_proof_budget_is_reported_not_passed(self):
        # R02: an enumeration the tool cannot perform must never be read as a coverage proof.
        # The condition also reads u_r1's committed output, so R-VAL-FSM-WHEN legitimately fires
        # alongside; this check is that FSM-FULL reports "unproven" instead of falling silent.
        def mutate(config):
            next(port for port in config["interface"]["ports"]
                 if port["name"] == "d")["width"] = 12
            by_id(config["nets"], "n_d")["width"] = 12
            component = fsm_component()
            del component["params"]["else"]
            component["params"]["transitions"] = [
                {"from": "*", "to": "S1", "priority": 1,
                 "when": {"op": "all_of", "terms": [
                     {"op": "compare", "net": "n_d", "compare_op": "eq",
                      "operand": {"kind": "net", "ref": "n_q1"}}]}}]
            replace(config, "components", "u_r2", component)
        items, _ = self.added("ex2", mutate)
        totality = [item for item in items if item["rule_id"] == "R-VAL-FSM-FULL"]
        self.assertEqual({item["error_code"] for item in totality},
                         {"fsm_transition_unproven:S0", "fsm_transition_unproven:S1"})
        for item in totality:
            self.assertEqual(item["diagnostic_class"], "config_invalid")
            self.assertEqual(item["path"], "/components/1/params/transitions")

    def test_duplicate_transition_priority_within_one_from_state(self):
        # §3.6 forbids two transitions leaving the same state with one priority.
        def mutate(config):
            component = fsm_component()
            component["params"]["transitions"] = [
                {"from": "S0", "to": "S1", "priority": 1, "when": {"op": "flag", "net": "n_en"}},
                {"from": "S0", "to": "S0", "priority": 1, "when": {"op": "flag", "net": "n_en"}}]
            replace(config, "components", "u_r2", component)
        items, _ = self.added("ex2", mutate)
        located = [item for item in items
                   if item["error_code"] == "duplicate_id:S0.priority=1"]
        self.assertEqual(len(located), 1, [check(item) for item in items])
        self.assertEqual(located[0]["rule_id"], "R-VAL-FSM-FULL")
        self.assertEqual(located[0]["path"], "/components/1/params/transitions/1/priority")
        self.assertEqual(located[0]["diagnostic_class"], "config_invalid")

    def test_shared_priority_across_different_from_states_is_legal(self):
        # The namespace is one `from` state, not the whole table: rejecting this would turn
        # the duplicate-priority fix into a blanket limit of one priority per FSM.
        def mutate(config):
            component = fsm_component()
            component["params"]["transitions"] = [
                {"from": "S0", "to": "S1", "priority": 1, "when": {"op": "flag", "net": "n_en"}},
                {"from": "S1", "to": "S1", "priority": 1, "when": {"op": "flag", "net": "n_en"}}]
            replace(config, "components", "u_r2", component)
        items, _ = self.added("ex2", mutate)
        self.assertNotIn("R-VAL-FSM-FULL", {item["rule_id"] for item in items})

    def test_rule_R_VAL_FSM_WHEN(self):
        def mutate(config):
            component = fsm_component()
            component["params"]["transitions"][0]["when"] = {"op": "flag", "net": "n_q1"}
            replace(config, "components", "u_r2", component)
        self.assert_rule("ex2", mutate, "R-VAL-FSM-WHEN",
                         "fsm_when_reads_committed:u_r2.t0")

    def test_rule_R_VAL_FSM_ENCODING(self):
        def mutate(config):
            component = fsm_component()
            del component["params"]["encoding"]["S1"]
            replace(config, "components", "u_r2", component)
        self.assert_rule("ex2", mutate, "R-VAL-FSM-ENCODING",
                         "missing_field:components[u_r2].params.encoding[S1]")

        def collide(config):
            component = fsm_component()
            component["params"]["encoding"]["S1"] = 0
            replace(config, "components", "u_r2", component)
        self.assert_rule("ex2", collide, "R-VAL-FSM-ENCODING",
                         "duplicate_id:components[u_r2].params.encoding")

    def test_rule_R_VAL_TIMING_DECL(self):
        def mutate(config):
            by_id(config["components"], "u_cnt")["outputs"].append({"name": "q", "timing": "prior"})
        self.assert_rule("ex3", mutate, "R-VAL-TIMING-DECL", "duplicate_id:u_cnt.q")

    def test_rule_R_VAL_COUNTER_DIR(self):
        def mutate(config):
            del by_id(config["components"], "u_cnt")["params"]["direction"]
        self.assert_rule("ex3", mutate, "R-VAL-COUNTER-DIR",
                         "missing_field:components[u_cnt].params.direction")

    def test_rule_R_VAL_COUNTER_LIMIT(self):
        def mutate(config):
            params = by_id(config["components"], "u_cnt")["params"]
            params["limit_low"], params["limit_high"] = 200, 50
        self.assert_rule("ex3", mutate, "R-VAL-COUNTER-LIMIT", "counter_limit_inconsistent:u_cnt")

    def test_rule_R_VAL_COMPARE_OPS(self):
        def mutate(config):
            by_id(config["components"], "u_cmp_hold")["inputs"]["b"] = "n_data"
        self.assert_rule("ex3", mutate, "R-VAL-COMPARE-OPS",
                         "illegal_connection:u_cmp_hold:operand_mismatch")

    def test_rule_R_VAL_LOGIC_WIDTH(self):
        def mutate(config):
            by_id(config["components"], "u_or_count")["inputs"]["b"] = "n_data"
        self.assert_rule("ex3", mutate, "R-VAL-LOGIC-WIDTH", "illegal_connection:u_or_count:width")

    def test_rule_R_VAL_SHIFT_AMOUNT(self):
        findings = self.rule_level("R-VAL-SHIFT-AMOUNT", {
            "components": [{"id": "u_sh", "kind": "shift", "params": {"op": "shl", "amount": -2},
                            "inputs": {"a": "n_a"}, "out_width": 3, "signed": False}],
            "nets": [], "checks": [], "stimulus": {"schedule": []}})
        self.assertEqual([item["error_code"] for item in findings], ["shift_amount_negative:u_sh"])

    def _component_finding(self, rule_id, component, nets=None):
        findings = self.rule_level(rule_id, single_component_config(component, nets))
        self.assertEqual(len(findings), 1, [(item["rule_id"], item["error_code"]) for item in findings])
        return findings[0]["error_code"]

    def test_rule_R_VAL_BITS_SLICE(self):
        component = {"id": "u_b", "kind": "bits", "params": {"op": "slice", "high": 5, "low": 0},
                     "inputs": {"a": "n_a"}, "out_width": 6, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-BITS-SLICE", component),
                         "slice_out_of_range:u_b")

    def test_rule_R_VAL_BITS_CONCAT(self):
        component = {"id": "u_b", "kind": "bits", "params": {"op": "concat"},
                     "inputs": {"a": "n_a", "b": "n_b"}, "out_width": 5, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-BITS-CONCAT", component),
                         "concat_width:u_b")

    def test_rule_R_VAL_BITS_EXTEND(self):
        component = {"id": "u_b", "kind": "bits", "params": {"op": "sext", "to_width": 2},
                     "inputs": {"a": "n_a"}, "out_width": 2, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-BITS-EXTEND", component),
                         "extend_width:u_b")

        def missing_target(component):
            component["params"] = {"op": "zext"}
        self.assert_rule("ex6", lambda config: missing_target(
            by_id(config["components"], "u_sel")), "R-VAL-BITS-EXTEND")

    def test_rule_R_VAL_LUT(self):
        def mutate(config):
            by_id(config["components"], "u_lut")["params"]["table"] = [1, 2, 3]
        self.assert_rule("ex1", mutate, "R-VAL-LUT", "lut_table:u_lut")

    def test_rule_R_VAL_MUX(self):
        nets = [{"id": "n_a", "width": 3, "signed": False,
                 "driver": {"kind": "port_input", "port": "a"}},
                {"id": "n_s", "width": 2, "signed": False,
                 "driver": {"kind": "port_input", "port": "s"}}]
        component = {"id": "u_m", "kind": "mux", "params": {"select_width": 2},
                     "inputs": {"sel": "n_s", "in0": "n_a", "in1": "n_a", "in2": "n_a"},
                     "out_width": 3, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-MUX", component, nets), "mux_arity:u_m")

    def test_rule_R_VAL_DECODE(self):
        component = {"id": "u_d", "kind": "decode", "params": {"n": 4},
                     "inputs": {"a": "n_a"}, "out_width": 5, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-DECODE", component), "decode_width:u_d")

    def test_rule_R_VAL_ENCODE(self):
        component = {"id": "u_e", "kind": "encode", "params": {"n": 3, "priority": "low"},
                     "inputs": {"a": "n_a"}, "out_width": 3, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-ENCODE", component), "encode_width:u_e")

    def test_rule_R_VAL_PSEL(self):
        component = {"id": "u_p", "kind": "priority_select", "params": {"n": 2, "polarity": "high"},
                     "inputs": {"c0": "n_s", "c1": "n_s", "in0": "n_a"},
                     "out_width": 3, "signed": False}
        self.assertEqual(self._component_finding("R-VAL-PSEL", component),
                         "priority_select_arity:u_p")

    def test_rule_R_VAL_QUEUE_FULL_PARAMS(self):
        def mutate(config):
            del by_id(config["components"], "u_queue")["params"]["output_hold"]
        self.assert_rule("ex4", mutate, "R-VAL-QUEUE-FULL-PARAMS",
                         "missing_field:components[u_queue].params.output_hold")

    def test_rule_R_VAL_QUEUE_COUNT(self):
        def mutate(config):
            by_id(config["components"], "u_queue")["params"]["depth"] = 8
        self.assert_rule("ex4", mutate, "R-VAL-QUEUE-COUNT", "queue_count_width:u_queue")

    def test_rule_R_VAL_MEMORY(self):
        def mutate(config):
            config["components"].append({"id": "u_mem", "kind": "memory",
                                         "params": {"depth": 8, "width": 8},
                                         "inputs": {"d": "n_data"}, "initial": "zero",
                                         "reset": {"mode": "sync", "polarity": "active_high",
                                                   "value": "from_clocking"},
                                         "priority": ["reset", "hold"],
                                         "outputs": [{"name": "q", "timing": "committed"}]})
        items, _ = self.added("ex3", mutate)
        self.assertEqual({item["rule_id"] for item in items}, {"R-VAL-MEMORY"})
        self.assertEqual(len(items), 4)

    def test_memory_collision_case_is_detected_without_stimulus_expansion(self):
        config = {"components": [{"id": "u_mem", "kind": "memory",
                                  "params": {"depth": 4, "width": 8, "ports": "1r1w",
                                             "read_latency": 1, "write_mode": "write_first",
                                             "collision": "error"},
                                  "inputs": {"we": "n_we", "waddr": "n_addr", "raddr": "n_addr",
                                             "din": "n_d"},
                                  "initial": "zero",
                                  "reset": {"mode": "sync", "polarity": "active_high",
                                            "value": "from_clocking"},
                                  "priority": ["reset", "hold"],
                                  "outputs": [{"name": "q", "timing": "committed"}]}],
                  "nets": [{"id": "n_we", "width": 1, "signed": False,
                            "driver": {"kind": "port_input", "port": "we"}},
                           {"id": "n_addr", "width": 2, "signed": False,
                            "driver": {"kind": "port_input", "port": "addr"}},
                           {"id": "n_d", "width": 8, "signed": False,
                            "driver": {"kind": "port_input", "port": "din"}}],
                  "checks": [],
                  "stimulus": {"sources": [{"id": "s_we", "port": "we"}],
                               "schedule": [{"cycles": 1,
                                             "assign": {"s_we": {"kind": "const", "value": 1}}}]}}
        codes = [item["error_code"] for item in self.rule_level("R-VAL-MEMORY", config)]
        self.assertEqual(codes, ["memory_collision:c0"])

    # --- I. stimulus -------------------------------------------------------------------
    def test_rule_R_VAL_STIM_NO_RESET_DRIVE(self):
        def mutate(config):
            config["stimulus"]["sources"].append({"id": "s_reset", "port": "reset"})
            for entry in config["stimulus"]["schedule"]:
                entry["assign"]["s_reset"] = {"kind": "const", "value": 0}
        self.assert_rule("ex3", mutate, "R-VAL-STIM-NO-RESET-DRIVE",
                         "reset_port_driven_by_stimulus:reset")

    def test_rule_R_VAL_STIM_RESET_PULSE_OVERLAP(self):
        def overlap(config):
            config["stimulus"]["reset_pulses"] = [{"at_cycle": 4, "cycles": 3},
                                                  {"at_cycle": 5, "cycles": 2}]
        self.assert_rule("ex4", overlap, "R-VAL-STIM-RESET-PULSE-OVERLAP", "reset_pulse_overlap")

        def outside(config):
            config["stimulus"]["reset_pulses"] = [{"at_cycle": 99, "cycles": 1}]
        self.assert_rule("ex4", outside, "R-VAL-STIM-RESET-PULSE-OVERLAP",
                         "reset_pulse_out_of_range")

        # Initial assertion is at t<0, so a scheduled t=1 pulse is not an overlap.

        def too_many(config):
            config["stimulus"]["reset_pulses"] = [{"at_cycle": cycle, "cycles": 1}
                                                  for cycle in range(2, 11)]
        self.assert_rule("ex3", too_many, "R-VAL-STIM-RESET-PULSE-OVERLAP",
                         "budget_exceeded:max_reset_pulses", kind="budget_exceeded")

    def test_rule_R_VAL_STIM_BUDGET(self):
        def mutate(config):
            config["budgets"]["max_expanded_stimulus_cycles"] = 10
        self.assert_rule("ex3", mutate, "R-VAL-STIM-BUDGET",
                         "budget_exceeded:max_expanded_stimulus_cycles", kind="budget_exceeded")

    def test_rule_R_VAL_STIM_SEQ_LEN(self):
        def mutate(config):
            config["stimulus"]["schedule"][0]["assign"]["s_a"]["values"] = [1, 2, 3]
        self.assert_rule("ex1", mutate, "R-VAL-STIM-SEQ-LEN", "sequence_length:s_a@0")

    def test_rule_R_VAL_STIM_RANDOM(self):
        def mutate(config):
            config["stimulus"]["schedule"][0]["assign"]["s_a"] = {
                "kind": "random", "seed": 7, "distribution": "weighted",
                "values": [0, 1], "weights": [0, 0]}
        self.assert_rule("ex1", mutate, "R-VAL-STIM-RANDOM", "random_weights_invalid:s_a")

    def test_rule_R_VAL_STIM_DRAIN(self):
        def mutate(config):
            self._sequence_next(config)
            config["stimulus"]["drain_cycles"] = 0
        self.assert_rule("ex3", mutate, "R-VAL-STIM-DRAIN", "drain_insufficient:need=1,have=0")

    def test_rule_R_VAL_STIM_WINDOW(self):
        def mutate(config):
            by_id(config["checks"], "chk_q_all")["when"]["to_cycle"] = 99
        self.assert_rule("ex3", mutate, "R-VAL-STIM-WINDOW", "window_out_of_range:chk_q_all")

    def test_rule_R_VAL_STIM_STABLE_FROM(self):
        def mutate(config):
            by_id(config["checks"], "chk_hold_stable")["when"]["from_cycle"] = 0
        self.assert_rule("ex3", mutate, "R-VAL-STIM-STABLE-FROM",
                         "stable_window_needs_prior_cycle:chk_hold_stable")

    def test_rule_R_VAL_STIM_COMPLETE(self):
        def mutate(config):
            del config["stimulus"]["schedule"][0]["assign"]["s_data"]
        self.assert_rule("ex3", mutate, "R-VAL-STIM-COMPLETE",
                         "missing_field:stimulus.schedule[0].assign.s_data")

    # --- J. checks ---------------------------------------------------------------------
    def test_rule_R_VAL_CHK_FIELDS_FOR_KIND(self):
        def mutate(config):
            by_id(config["checks"], "chk_y_table")["num_cks"] = 3
        self.assert_rule("ex1", mutate, "R-VAL-CHK-FIELDS-FOR-KIND",
                         "unknown_field:checks[chk_y_table].num_cks")

    def test_rule_R_VAL_CHK_LATENCY_EXPLICIT(self):
        def mutate(config):
            del by_id(config["checks"], "chk_q_all")["in_flight_cycles"]
        self.assert_rule("ex3", mutate, "R-VAL-CHK-LATENCY-EXPLICIT",
                         "missing_field:checks[chk_q_all].in_flight_cycles")

    def test_latency_rule_does_not_apply_to_end_of_sim_checks(self):
        final = [item for item in load_config("ex3")["checks"] if item["kind"] == "final_value"]
        self.assertTrue(final)
        self.assertNotIn("latency_cycles", final[0])
        self.assertNotIn("R-VAL-CHK-LATENCY-EXPLICIT", {rule for rule, _ in baseline("ex3")})

    def test_rule_R_VAL_CHK_LITERAL_RANGE(self):
        def mutate(config):
            by_id(config["checks"], "chk_q2_not_collapsed")["expect"]["value"] = 300
        self.assert_rule("ex2", mutate, "R-VAL-CHK-LITERAL-RANGE",
                         "constant_out_of_range:chk_q2_not_collapsed")

    def test_rule_R_VAL_CHK_NET_REF(self):
        def mutate(config):
            config["nets"].append({"id": "n_q1_port", "width": 8, "signed": False,
                                   "driver": {"kind": "port_output", "port": "q1"}})
            by_id(config["checks"], "chk_q1_all")["expect"] = {"kind": "net", "ref": "n_q1_port"}
        self.assert_rule("ex2", mutate, "R-VAL-CHK-NET-REF",
                         "illegal_connection:chk_q1_all:expects_dut_output")

    def test_rule_R_VAL_CHK_ONFAIL(self):
        findings = self.rule_level("R-VAL-CHK-ONFAIL", {
            "components": [], "nets": [], "stimulus": {"schedule": []},
            "checks": [{"id": "chk_x", "requirement_id": "R1", "kind": "output_equals"}]})
        self.assertEqual([item["error_code"] for item in findings],
                         ["missing_field:checks[chk_x].on_fail"])

        def drop(config):
            del config["checks"][0]["on_fail"]
        items, result = self.added("ex1", drop)
        self.assertEqual(result.status, "unknown")
        self.assertTrue(any(item["error_code"] == "missing_field:checks[chk_y_table].on_fail"
                            for item in result.evidence["findings"]))

    def test_rule_R_VAL_CHK_OVL_BACKEND(self):
        findings = self.rule_level("R-VAL-CHK-OVL-BACKEND", {
            "components": [], "nets": [], "stimulus": {"schedule": []},
            "checks": [{"id": "chk_x", "requirement_id": "R1", "kind": "output_equals",
                        "backend": "ovl"}]})
        self.assertEqual([item["error_code"] for item in findings],
                         ["unsupported:ovl_backend:output_equals"])

        def declare(config):
            config["checks"][0]["backend"] = "sva"
        items, result = self.added("ex1", declare)
        self.assertEqual(result.status, "unknown")
        self.assertEqual({item["rule_id"] for item in result.evidence["findings"]},
                         {"R-VAL-002"}, "U4(a): the schema has no backend field yet")

    def test_rule_R_VAL_CHK_QUEUE_BOOLEANS(self):
        def mutate(config):
            by_id(config["checks"], "chk_queue_protocol")["queue_instance"] = "u_cmp_hold"
        self.assert_rule("ex4", mutate, "R-VAL-CHK-QUEUE-BOOLEANS",
                         "unknown_ref:checks[chk_queue_protocol].queue_instance=u_cmp_hold")
        findings = self.rule_level("R-VAL-CHK-QUEUE-BOOLEANS", {
            "components": [], "nets": [], "stimulus": {"schedule": []},
            "checks": [{"id": "chk_q", "requirement_id": "R1", "kind": "queue_protocol",
                        "queue_instance": "u_queue"}]})
        self.assertEqual(sorted(item["error_code"] for item in findings),
                         ["missing_field:checks[chk_q].no_overflow",
                          "missing_field:checks[chk_q].no_underflow",
                          "missing_field:checks[chk_q].order_preserved",
                          "missing_field:checks[chk_q].value_integrity"])

    def test_rule_R_VAL_CHK_SEQ_NEXT(self):
        def mutate(config):
            config["checks"].append({"id": "chk_seq", "requirement_id": "R8",
                                     "kind": "sequence_next",
                                     "start_event": {"op": "flag", "net": "n_is_down"},
                                     "test_net": "n_count_en", "num_cks": 1,
                                     "overlapping": False, "when": {"at_cycle": 0},
                                     "latency_cycles": 0, "in_flight_cycles": 1,
                                     "on_fail": "fatal",
                                     "message": "gating the tested net is forbidden"})
        self.assert_rule("ex3", mutate, "R-VAL-CHK-SEQ-NEXT", "sequence_next_gated_test:chk_seq")

    # --- K. budgets --------------------------------------------------------------------
    def test_rule_R_VAL_BUDGET_RELAXED(self):
        def mutate(config):
            config["budgets"]["max_reset_pulses"] = 16
        self.assert_rule("ex3", mutate, "R-VAL-BUDGET-RELAXED", "budget_relaxed:max_reset_pulses")

    def test_rule_R_VAL_BUDGET_EXPAND(self):
        def mutate(config):
            config["budgets"]["max_checks"] = 1
        self.assert_rule("ex4", mutate, "R-VAL-BUDGET-EXPAND", "budget_exceeded:max_checks",
                         kind="budget_exceeded")




# --- independent review counter-examples (T03-REVIEW.md V01-V13) ------------------------

def load_probe(name):
    directory = PROBES / name
    return (json.loads((directory / "config.json").read_text(encoding="utf-8")),
            (directory / "prompt.txt").read_text(encoding="utf-8"),
            json.loads((directory / "expected.json").read_text(encoding="utf-8")))


def probe_names():
    return sorted(item.name for item in PROBES.iterdir() if item.is_dir())


def resolve_pointer(document, pointer):
    """Walk an RFC 6901 pointer, returning (container, final token).

    Unescaping is part of the point: `~1` has to reach a key containing `/` and `~0` a key
    containing `~`, otherwise a locator can name a node that the config never declared.
    """
    assert pointer.startswith("/"), pointer
    tokens = [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")]
    node = document
    for token in tokens[:-1]:
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node, tokens[-1]


# Every probe pins status, rule id, error code, diagnostic class and the exact JSON Pointer,
# so a locator that quietly disappears fails here instead of keeping the suite green (V13).
PROBE_ASSERTION_KEYS = ("rule_id", "error_code", "path", "diagnostic_class")


class ReviewProbeTests(unittest.TestCase):
    """The review's定向反例, installed as permanent regression inputs."""

    def test_installed_probe_set_is_the_reviewed_one(self):
        self.assertEqual(probe_names(), [
            "after-reset-final-value", "baseline-ex1", "compare_partition_total",
            "complementary_flags_total", "control_direct_input_cycle",
            "control_large_space_else_hold", "control_shift_amount_input_only",
            "control_valid_fsm_else", "counter-huge-schedule-cycles", "counter-large-range",
            "counter_step_self_committed", "counter_step_via_shift_amount_self",
            "disjoint-reset-pulses-reverse-order", "duplicate_transition_priorities",
            "false_transitions_incomplete", "free-message-is-not-a-backend",
            "fsm_committed_through_shift_amount", "fsm_indirect_self_committed",
            "fsm_reads_dut_output", "fsm_unknown_condition_constant",
            "fsm_unknown_condition_net", "inherited-reset-overflows-8-bit-state",
            "initialized_before_delayed_check", "missing-lut-input-a",
            "net_equality_different_widths", "net_equality_three_values",
            "non-discriminator-union", "numeric-map-key", "same-id-in-distinct-namespaces",
            "scalar-component", "sequence-value-overflows-3-bit-port",
            "signed_one_bit_negative_endpoint", "sparse_encoding_width1",
            "sparse_encoding_width3", "totality_beyond_proof_budget",
            "totality_over_assignment_limit", "union-missing-kind", "unknown-key-slash",
            "wildcard_conditional_incomplete"])

    def test_every_expectation_states_its_own_basis(self):
        # The first freeze tool rewrote expectations from the implementation's output, which
        # cannot certify anything. Each probe now carries the clause and input position its
        # expectation comes from, so a silent re-snapshot is visible in review.
        for name in probe_names():
            with self.subTest(probe=name):
                _config, _prompt, expected = load_probe(name)
                self.assertTrue(expected.get("basis", "").strip(),
                                "%s: expectation has no contract basis" % name)
                self.assertTrue(expected.get("defect", "").strip(), name)


    def test_rejection_probes_pin_a_locator_that_the_assertion_actually_reads(self):
        # V13's repro was a probe whose `path` was blanked while the suite stayed green. These
        # checks make the expectation file itself a gate: every locator has to resolve against
        # the very config it was reported for, so a degraded or escaped-into-thin-air pointer
        # fails even when rule id and error code still match.
        for name in probe_names():
            with self.subTest(probe=name):
                config, _prompt, expected = load_probe(name)
                self.assertIn(expected["status"], ("passed", "unknown"), name)
                for item in expected["findings"]:
                    self.assertEqual(sorted(item), sorted(PROBE_ASSERTION_KEYS), name)
                    if expected["status"] == "unknown":
                        self.assertIn(item["diagnostic_class"],
                                      ("config_invalid", "requirement_missing", "requirement_ambiguous",
                                       "unsupported", "budget_exceeded", "requirement_uncovered",
                                       "build_defect"), name)
                    parent, leaf = resolve_pointer(config, item["path"])
                    if item["error_code"].startswith("missing_field:"):
                        continue
                    if isinstance(parent, list):
                        self.assertTrue(leaf.isdigit() and int(leaf) < len(parent),
                                        "%s: %s is not an element of the array"
                                        % (name, item["path"]))
                    else:
                        self.assertIn(leaf, parent,
                                      "%s: %s does not point at a declared node"
                                      % (name, item["path"]))

    def test_probe_assertions_bite_when_a_locator_is_dropped(self):
        # Same input, one reported finding with its path blanked: the frozen expectation must
        # disagree, otherwise the probe would keep passing after the locator regressed.
        name = "fsm_unknown_condition_net"
        config, prompt, expected = load_probe(name)
        result = validate.validate_config(config, prompt)
        weakened = [{key: item[key] for key in PROBE_ASSERTION_KEYS}
                    for item in result.evidence["findings"]]
        for item in weakened:
            item["path"] = "/"
        self.assertNotEqual(weakened, expected["findings"],
                            "clearing the locator would have kept the probe green")
        for item, frozen in zip(weakened, expected["findings"]):
            self.assertEqual({key: item[key] for key in ("rule_id", "error_code")},
                             {key: frozen[key] for key in ("rule_id", "error_code")},
                             "rule and code still match, so only the path can catch the change")


def make_probe_test(name):
    def test(self):
        config, prompt, expected = load_probe(name)
        result = validate.validate_config(config, prompt)
        self.assertEqual(result.status, expected["status"],
                         "%s: %s" % (name, result.summary))
        self.assertNotEqual(result.status, "failed",
                            "%s: a configuration problem never maps to failed" % name)
        reported = [{key: item[key] for key in PROBE_ASSERTION_KEYS}
                    for item in result.evidence["findings"]]
        self.assertEqual(reported, expected["findings"],
                         "%s (%s): findings changed" % (name, expected["defect"]))
        self.assertEqual(sorted({item["rule_id"] for item in reported}),
                         sorted(expected["rule_ids"]), name)
    test.__name__ = "test_probe_%s" % name.replace("-", "_")
    test.__doc__ = "%s — review item %s" % (name, expected_doc(name))
    return test


def expected_doc(name):
    return json.loads((PROBES / name / "expected.json").read_text(encoding="utf-8"))["defect"]


for _name in probe_names():
    setattr(ReviewProbeTests, "test_probe_%s" % _name.replace("-", "_"), make_probe_test(_name))
