"""Competition runtime Skill loading and structured handoff contracts."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, ExperienceCatalogError, catalog_snapshot
from agent.context.guidance import model_guidance_chars
from agent.context.prompts import build_messages
from agent.context.runtime_skills import (CONDITIONAL_RULE_PACK_IDS,
                                          MODEL_EXECUTION_SKILL_IDS,
                                          RUNTIME_SKILL_IDS, RuntimeSkillCatalog,
                                          select_conditional_rule_packs)
from agent.solver.stages import (affected_requirement_ids, decompose_problem,
                                 design_guidance, error_guidance, extract_experience,
                                 static_observation, verification_observation)
from agent.tools.rtl import module_ports
from agent.verification.base import ToolResult


ROOT = Path(__file__).resolve().parents[2]


def _evidence():
    return {"source_hashes": ["sha256:" + "a" * 64],
            "evidence_refs": ["runs/example/result.json"]}


def _promotion():
    return {"reviewer": "reviewer-1", "policy_version": "policy-v1",
            "evaluation_ref": "evaluation/held-out.json"}


def _promoted_design(identifier="design"):
    return {"id": identifier, "kind": "design_pattern", "trust_state": "promoted",
            "features": ["combinational"], "preconditions": ["combinational"],
            "applicability": ["Combinational output follows current inputs"],
            "design_decision": "Use direct combinational logic.",
            "rationale": "The output has no required state or latency.",
            "invariants": ["Preserve the specified public interface and truth table."],
            "alternatives": [], "tradeoffs": [], "avoid_when": ["state is required"],
            "limitations": [], "verification_scope": ["behavioral simulation"],
            "evidence": _evidence(), "promotion": _promotion()}


def _promoted_error(identifier="error"):
    return {"id": identifier, "kind": "error_lesson", "trust_state": "promoted",
            "applicability": ["Candidate RTL compile failure"],
            "diagnostic_codes": ["[VRFC 10-4982]"], "stable_phrases": ["syntax error"],
            "match_conditions": {
                "stages": ["compile"], "tools": ["vivado"],
                "tool_versions": ["2026.1"], "languages": ["systemverilog"],
                "rtl_constructs": ["declaration_or_syntax"]},
            "cause": "A candidate declaration is syntactically incomplete.",
            "actions": ["Correct the first causal declaration and rerun the frozen plan."],
            "counterindications": ["The source role is a testbench."],
            "limitations": [], "verification_scope": ["compile", "elaborate"],
            "evidence": _evidence(), "promotion": _promotion()}


class RuntimeSkillCatalogTests(unittest.TestCase):
    def test_fixed_runtime_allowlist_loads_without_host_paths(self):
        catalog = RuntimeSkillCatalog()
        identities = [catalog.load(name).identity() for name in RUNTIME_SKILL_IDS]
        self.assertEqual([item["name"] for item in identities], list(RUNTIME_SKILL_IDS))
        self.assertTrue(all(item["path"] == f"skill/{item['name']}/SKILL.md"
                            for item in identities))
        with self.assertRaisesRegex(ValueError, "Unknown competition runtime Skill"):
            catalog.load("rtl-development-workflow")

    def test_model_execution_skills_project_only_explicit_instructions(self):
        catalog = RuntimeSkillCatalog()
        expected_markers = {
            "rtl-candidate-generation": (
                "highest authority",
                "Implement every specified mode",
                "overlapping drivers",
                "old=1,input=1",
                "exactly\n  `1+R` attempts",
                "missing, reordered and repeated tokens",
                "Return only one complete `verilog` code fence",
            ),
            "rtl-candidate-repair": (
                "diagnostic order",
                "preserve legal shadow state",
                "preserve counter meaning",
                "expanding the repair scope",
                "Environment, license\nand board-configuration failures",
                "changing a\n  temporary does not recompute",
                "exactly `1+R` attempts",
                "missing, reordered and repeated tokens",
                "Never alter constraints",
                "corrected DUT and all required helper modules in one `verilog` fence",
            ),
        }
        for name in MODEL_EXECUTION_SKILL_IDS:
            with self.subTest(name=name):
                skill = catalog.load(name)
                full_bytes = skill.path.read_bytes()
                self.assertEqual(skill.sha256, hashlib.sha256(full_bytes).hexdigest())
                for marker in expected_markers[name]:
                    self.assertIn(marker, skill.model_instructions)
                self.assertNotIn("## Model Instructions", skill.model_instructions)
                self.assertNotIn("## Maintainer Reference", skill.model_instructions)
                self.assertNotIn("The loader hashes this complete", skill.model_instructions)
                self.assertLess(len(skill.model_instructions), len(full_bytes.decode("utf-8")))
                if name == "rtl-candidate-generation":
                    self.assertGreaterEqual(len(skill.model_instructions), 800)
                    self.assertLessEqual(len(skill.model_instructions), 2200)
                    self.assertEqual(
                        [pack_id for pack_id, _ in skill.conditional_rule_packs],
                        list(CONDITIONAL_RULE_PACK_IDS),
                    )
                    self.assertTrue(all(text.strip()
                                        for _, text in skill.conditional_rule_packs))
                else:
                    self.assertEqual(skill.conditional_rule_packs, ())
                    self.assertGreaterEqual(len(skill.model_instructions), 700)
                    self.assertLessEqual(len(skill.model_instructions), 2200)
                    for duplicated_domain_rule in (
                            "saturat", "modulo", "memory latency", "counter rollover",
                            "non-power-of-two"):
                        self.assertNotIn(duplicated_domain_rule,
                                         skill.model_instructions.lower())
        self.assertEqual(catalog.load("rtl-solving-workflow").model_instructions, "")
        self.assertEqual(catalog.load("rtl-solving-workflow").conditional_rule_packs, ())

    def test_model_execution_skill_requires_one_ordered_nonempty_projection(self):
        front = ("---\nname: rtl-candidate-generation\n---\n"
                 "# Test\nAudience: the competition RTL agent\n")
        cases = {
            "missing": front + "No model section.\n",
            "duplicate": (front + "## Model Instructions\nFirst\n"
                          "## Model Instructions\nSecond\n"
                          "## Maintainer Reference\nNotes\n"),
            "reversed": (front + "## Maintainer Reference\nNotes\n"
                         "## Model Instructions\nExecute\n"),
            "intervening": (front + "## Model Instructions\nExecute\n"
                            "## Extra Notes\nShould not reach the model.\n"
                            "## Maintainer Reference\nNotes\n"),
            "empty": (front + "## Model Instructions\n\n"
                      "## Maintainer Reference\nNotes\n"),
            "duplicate conditional feature": (
                front + "## Model Instructions\nExecute\n"
                "## Conditional Model Instructions\n"
                "### counter\nFirst\n### counter\nSecond\n"
                "## Maintainer Reference\nNotes\n"),
            "malformed conditional feature": (
                front + "## Model Instructions\nExecute\n"
                "## Conditional Model Instructions\n"
                "### counter-rule\nExecute only for counters.\n"
                "## Maintainer Reference\nNotes\n"),
            "core cannot be conditional": (
                front + "## Model Instructions\nExecute\n"
                "## Conditional Model Instructions\n"
                "### core\nDuplicate the always-on policy.\n"
                "## Maintainer Reference\nNotes\n"),
            "unsupported conditional pack": (
                front + "## Model Instructions\nExecute\n"
                "## Conditional Model Instructions\n"
                "### universal_rules\nInject everything.\n"
                "## Maintainer Reference\nNotes\n"),
        }
        for label, content in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "rtl-candidate-generation" / "SKILL.md"
                path.parent.mkdir()
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    RuntimeSkillCatalog(Path(directory)).load("rtl-candidate-generation")

    def test_reset_event_contract_remains_in_core_when_sequential_pack_is_capped(self):
        prompt = """Design a synthesizable SystemVerilog module named TopModule.
The state is updated only on the rising edge of clk. rst_n is an active-low
synchronous reset. Load values 10 through 15 as zero. Otherwise count upward
or downward modulo 10, including terminal rollover and a wrap pulse.
"""
        interface = (
            "module TopModule(input logic clk, input logic rst_n, "
            "input logic [3:0] load_value, output logic [3:0] count);"
        )
        problem = decompose_problem(prompt, interface)
        skill = RuntimeSkillCatalog().load("rtl-candidate-generation")
        matched, selected = select_conditional_rule_packs(
            skill.conditional_rule_packs, problem["retrieval_features"])

        self.assertIn("sequential", [pack_id for pack_id, _ in matched])
        self.assertNotIn("sequential", [pack_id for pack_id, _ in selected])
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["arithmetic_signedness", "counter"])
        for required in (
                "Reset timing is\nbehavior",
                "test a synchronous reset inside clock-only event control",
                "never\nadd a reset edge",
                "for an asynchronous reset add only the specified assertion\nedge",
                "Never infer asynchronous reset from a name or template",
                "invent a reset"):
            self.assertIn(required, skill.model_instructions)

        bundle = build_messages(
            prompt, interface, "", "", 20_000,
            stage_instructions=skill.model_instructions,
            conditional_rule_packs=skill.conditional_rule_packs,
            stage_policy_complete=True,
            problem_definition=problem,
        )
        self.assertNotIn("[sequential]", bundle.messages[0]["content"])
        self.assertIn("synchronous reset inside clock-only event control",
                      bundle.messages[0]["content"])

    def test_sequential_pack_distinguishes_reset_event_controls(self):
        skill = RuntimeSkillCatalog().load("rtl-candidate-generation")
        packs = dict(skill.conditional_rule_packs)
        sequential = packs["sequential"]

        for required in (
                "one clocked owner",
                "`temp <= expr; out <= temp;` reads pre-update `temp`",
                "same-edge\nresults"):
            self.assertIn(required, packs["sequential_base"])

        for required in (
                "synchronous reset",
                "only the specified clock edge",
                "assertion or deassertion between clock edges must not update state",
                "asynchronous reset",
                "only the reset\nassertion edge",
                "`negedge` for active-low",
                "`posedge` for active-high",
                "Do not use both reset edges",
                "Use exact reset values",
                "first accepted\nsample",
                "preserve the stated\nreset/load/enable priority"):
            self.assertIn(required, sequential)

    def test_stateful_specialist_packs_contain_structural_recipes(self):
        packs = dict(RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs)

        for required in (
                "never put the whole read under the\nwrite branch's `else`",
                "waddr == raddr) ? wdata : mem[raddr]",
                "independently perform"):
            self.assertIn(required, packs["memory_parameter"])
        for required in (
                "`assign in_ready = !out_valid || out_ready;`",
                "out_valid <= in_valid",
                "dequeue/enqueue replaces the item without a bubble",
                "Do not append a consume-clear branch",
                "not one edge later"):
            self.assertIn(required, packs["elastic_buffer"])
        for required in (
                "`2'd2`",
                "never write decimal two as\n`2'h10`",
                "Use the public `output logic [1:0] level` itself",
                "branch only on `{push,pop}`",
                "never write `logic push = ...`",
                "handle `{push,pop}` explicitly",
                "at level one replace the consumed head",
                "at level two move the old tail to head",
                "push-only at `level==0` does `head <= in_data`",
                "pop-only at `level==2` does\n`head <= tail`",
                "Never use one\nunconditional `head <= in_data` branch",
                "must never use `<=`",
                "never create a\nreset-only writer"):
            self.assertIn(required, packs["two_entry_fifo"])
        self.assertNotIn("buffer_valid", packs["fsm_handshake"])
        for required in (
                "ordered `if/else if` chain",
                "prevent later lower-priority matches from overwriting",
                "one-hot result",
                "selected requester"):
            self.assertIn(required, packs["combinational"])
        for required in (
                "`$signed(data) >>> amount`",
                "unsigned `data >> amount`"):
            self.assertIn(required, packs["arithmetic_signedness"])
        for required in (
                "bit or a W-bit symbol",
                "specified output bit",
                "`W*(L-1)` history bits",
                "Count accepted symbols, not individual bits",
                "bit-specific formulas below apply only to W=1",
                "last `L-1` accepted bits",
                "{history, bit_in} == PATTERN",
                "use an FSM or a history window",
                "old prefix state and current accepted bit",
                "CW = (M < 2) ? 1 : $clog2(M+1)",
                "otherwise hold M",
                "Discard after ANY hit",
                "clear history AND count",
                "Preserve all simultaneous hit",
                "previous\n  edge's result",
                "hold history and clear the pulse"):
            self.assertIn(required, packs["sequence_detector"])
        for required in (
                "exactly one clocked process",
                "`attempts_used` be the used-attempt counter itself",
                "first statements inside the non-reset `else begin`",
                "attempt_pulse <= 1'b0",
                "done_pulse    <= 1'b0",
                "logic [1:0] max_retries_latched",
                "max_retries_latched <= max_retries",
                "attempts_used       <= 3'd1",
                "attempts_used <= attempts_used + 3'd1",
                "cancel before completed success",
                "latches both `max_retries` and `timeout_limit`",
                "must test `!busy` before cancel/response/timeout",
                "Give timeout the same retry-versus-bound decision",
                "never compare\nthe active transaction against live limit inputs",
                "`attempts_used <= latched_max_retries`",
                "exactly `1+R` attempts",
                "`attempts_used <= 1+R` permits one too many",
                "For R=0, first failure ends at used=1",
                "for R=1, it issues one retry at used=2",
                "if (attempts_used <= max_retries_latched)",
                "never\nredeclare `busy`",
                "Do not introduce `state_t`, `current_*` shadows"):
            self.assertIn(required, packs["retry_controller"])

    def test_reset_variants_and_reset_free_sequence_receive_the_contract(self):
        cases = {
            "sync_active_low": (
                "State updates on posedge clk. rst_n is an active-low synchronous reset.",
                True),
            "sync_active_high": (
                "State updates on posedge clk. rst is an active-high synchronous reset.",
                True),
            "async_active_low": (
                "State updates on posedge clk. rst_n is an active-low asynchronous reset.",
                True),
            "async_active_high": (
                "State updates on posedge clk. rst is an active-high asynchronous reset.",
                True),
            "reset_free": (
                "State updates on posedge clk. There is no reset.",
                False),
        }
        skill = RuntimeSkillCatalog().load("rtl-candidate-generation")
        interface = "module Demo(input logic clk, output logic q);"
        for label, (prompt, has_reset) in cases.items():
            with self.subTest(label=label):
                problem = decompose_problem("Design module Demo. " + prompt, interface)
                self.assertEqual("reset" in problem["retrieval_features"], has_reset)
                bundle = build_messages(
                    prompt, interface, "", "", 20_000,
                    stage_instructions=skill.model_instructions,
                    conditional_rule_packs=skill.conditional_rule_packs,
                    stage_policy_complete=True,
                    problem_definition=problem,
                )
                self.assertIn("sequential", bundle.conditional_rule_pack_ids)
                system = bundle.messages[0]["content"]
                self.assertIn("clock-only event control", system)
                self.assertIn("[sequential]", system)
                self.assertIn("`negedge` for active-low", system)
                self.assertIn("`posedge` for active-high", system)
                self.assertIn("invent a reset", system)

    def test_mod10_fixed_sample_uses_projected_skill_context(self):
        prompt = (ROOT / "examples/mod10_pulse/task.md").read_text(encoding="utf-8")
        source = (ROOT / "examples/mod10_pulse/mod10_pulse.v").read_text(encoding="utf-8")
        interface = source.split(");", 1)[0] + ");"
        problem = decompose_problem(prompt, interface)
        self.assertEqual(problem["status"], "ready")
        self.assertIn("counter_rollover", problem["retrieval_features"])
        catalog = RuntimeSkillCatalog()
        domain_rule_packs = catalog.load(
            "rtl-candidate-generation").conditional_rule_packs
        measured = {}
        for name in sorted(MODEL_EXECUTION_SKILL_IDS):
            skill = catalog.load(name)
            repairing = name == "rtl-candidate-repair"
            repair_feedback = (
                "ERROR: [VRFC 10-4982] syntax error near terminal count comparison."
                if repairing else "")
            repair_observation = ({
                "attempt_id": "attempt_001",
                "candidate_hash": "sha256:" + "a" * 64,
                "plan_id": "sha256:fixed-plan",
                "producer": {"tool": "vivado", "version": "2026.1",
                             "language": "systemverilog"},
                "cause": {"owner": "candidate", "actionable": True,
                          "retryable": True},
                "stages": [{"name": "compile", "outcome": "failed",
                            "diagnostic_codes": ["[VRFC 10-4982]"],
                            "duration": 0.25,
                            "evidence_refs": ["compile.console.log"]}],
                "diagnostic": {
                    "summary": repair_feedback,
                    "source_ref": "attempt_001", "location": {
                        "file": "candidate.sv", "line": 12, "column": 7},
                    "expected": "a complete comparison",
                    "actual": "an incomplete expression",
                    "requirement_ids": ["R2"],
                },
                "scope": {"established": [], "not_established": ["compile"]},
                "artifact_manifest_ref": "runs/fixed/result.json",
            } if repairing else None)
            bundle = build_messages(
                prompt, interface, source if repairing else "",
                repair_feedback,
                100_000, stage_instructions=skill.model_instructions,
                conditional_rule_packs=domain_rule_packs,
                stage_policy_complete=True,
                repair_response=repairing,
                problem_definition=problem,
                observation=repair_observation,
            )
            measured[name] = {
                "full_skill_chars": len(skill.path.read_text(encoding="utf-8")),
                "full_skill_sha256": "sha256:" + skill.sha256,
                "model_instructions_chars": len(skill.model_instructions),
                "context_total_chars": bundle.manifest["total_chars"],
                "context_sections": {
                    section["name"]: section["chars"]
                    for section in bundle.manifest["sections"]
                },
            }
            if repairing:
                projected_chars = measured[name]["context_sections"][
                    "candidate_observation"]
                legacy_observation_chars = len(
                    "\nCurrent candidate observation (data):\n" + json.dumps(
                        repair_observation, ensure_ascii=False,
                        separators=(",", ":")))
                legacy_feedback_chars = len(
                    "\nObserved feedback (data):\n" + repair_feedback[:2000])
                legacy_total = (bundle.manifest["total_chars"] - projected_chars
                                + legacy_observation_chars + legacy_feedback_chars)
                measured[name]["pre_observation_projection_context_chars"] = legacy_total
                measured[name]["observation_projection_saved_chars"] = (
                    legacy_total - bundle.manifest["total_chars"])
            self.assertLessEqual(bundle.manifest["total_chars"], 8_000)
        expected = json.loads((ROOT / "tests/fixtures/model_skill_projection.json").read_text(encoding="utf-8"))
        self.assertEqual(measured, expected["skills"])

    def test_wrong_audience_cannot_enter_runtime_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "rtl-solving-workflow" / "SKILL.md"
            path.parent.mkdir()
            path.write_text("---\nname: rtl-solving-workflow\n---\nAudience: coding agent\n")
            with self.assertRaisesRegex(ValueError, "wrong audience"):
                RuntimeSkillCatalog(root).load("rtl-solving-workflow")


class StructuredStageTests(unittest.TestCase):
    def test_rtl_identifiers_do_not_override_candidate_failure(self):
        for name in ("timeout", "cancel", "license", "cancelled_request"):
            with self.subTest(name=name):
                result = ToolResult("failed", f"ERROR: [VRFC 10-2989] '{name}' is not declared", True)
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], "candidate")
                self.assertTrue(observation["cause"]["actionable"])

    def test_license_notice_does_not_override_rtl_diagnostic(self):
        result = ToolResult("failed", "INFO: A valid Vivado license has been detected.\n"
                            "ERROR: [VRFC 10-4982] syntax error", True)
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertTrue(observation["cause"]["retryable"])

    def test_process_timeout_is_recognized_without_timeout_text(self):
        result = ToolResult("unavailable", "compile failed without diagnostic output",
                            evidence={"report": {"stages": [
                                {"name": "compile", "success": False, "timed_out": True}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "cancellation")
        self.assertFalse(observation["cause"]["retryable"])

    def test_cleanup_failure_does_not_trigger_rtl_repair(self):
        result = ToolResult("unavailable", "compile failed", evidence={"report": {"stages": [
            {"name": "compile", "success": False, "cleanup_error": "child exit not confirmed"}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "environment")
        self.assertFalse(observation["cause"]["actionable"])

    def test_deadline_diagnostic_and_report_error_stop_repair(self):
        cases = [ToolResult("failed", "wall clock timeout", True),
                 ToolResult("unavailable", "Verification deadline exhausted"),
                 ToolResult("unavailable", "last stage log", evidence={"report": {
                     "error": "Total verification wall clock timeout"}})]
        for result in cases:
            with self.subTest(summary=result.summary):
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], "cancellation")
                self.assertFalse(observation["cause"]["actionable"])

    def test_environment_failures_remain_nonrepairable(self):
        cases = [(ToolResult("unavailable", "License checkout failed"), "license"),
                 (ToolResult("unavailable", "No complete native Vivado installation"), "environment")]
        for result, owner in cases:
            with self.subTest(owner=owner):
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], owner)
                self.assertFalse(observation["cause"]["actionable"])

    def test_static_failure_summary_reaches_error_retrieval(self):
        observation = {"attempt_id": "attempt_001",
                       "cause": {"owner": "candidate", "actionable": True},
                       "producer": {"tool": "fodex-static", "version": "1",
                                    "language": "systemverilog"},
                       "rtl_constructs": ["module_interface"],
                       "gates": [{"status": "passed", "summary": "irrelevant diagnostic"},
                                 {"status": "failed", "summary": "Required module TopModule missing"}]}
        catalog = {"lessons": [{"id": "module-name", "kind": "error_lesson",
                                "trust_state": "promoted", "stable_phrases": ["Required module"],
                                "match_conditions": {
                                    "stages": ["static"], "tools": ["fodex-static"],
                                    "tool_versions": ["1"], "languages": ["systemverilog"],
                                    "rtl_constructs": ["module_interface"]},
                                "actions": ["Restore the requested module name"]}]}
        result = error_guidance(observation, {}, catalog, {})
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["guidance"][0]["memory_ids"], ["module-name"])
        self.assertNotIn("irrelevant", result["query"]["stable_phrases"][0])

    def test_static_observation_records_matching_context(self):
        observation = static_observation(
            "attempt_001", "a" * 64,
            ToolResult("failed", "Generated RTL uses host operations or external files", True),
            None, source="module Demo; initial $readmemh(\"data.hex\", memory); endmodule")
        self.assertEqual(observation["producer"], {
            "tool": "fodex-static", "version": "1", "language": "systemverilog"})
        self.assertIn("external_dependency", observation["rtl_constructs"])

    def test_error_guidance_ranks_exact_code_before_phrase_and_merges_duplicates(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax", "module_declaration"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        phrase = _promoted_error("a-phrase")
        phrase["diagnostic_codes"] = []
        phrase["cause"] = "The diagnostic may reflect a different parser context."
        phrase["actions"] = ["Inspect the parser context before changing a declaration."]
        exact = _promoted_error("z-exact")
        duplicate = _promoted_error("y-exact-duplicate")
        result = error_guidance(
            observation, {}, {"lessons": [phrase, exact, duplicate]}, {}, limit=1)
        self.assertEqual(result["guidance"][0]["memory_ids"],
                         ["y-exact-duplicate", "z-exact"])
        self.assertTrue(result["guidance"][0]["match_basis"][0].startswith(
            "diagnostic code:"))
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_error_guidance_context_budget_keeps_highest_ranked_prefix(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        exact = _promoted_error("exact")
        phrase = _promoted_error("phrase")
        phrase["diagnostic_codes"] = []
        phrase["cause"] = "The parser lost synchronization after an earlier construct."
        phrase["actions"] = ["Inspect the preceding construct before editing the declaration."]
        unbounded = error_guidance(
            observation, {}, {"lessons": [phrase, exact]}, {},
            max_context_chars=10_000)
        first_item_chars = model_guidance_chars([unbounded["guidance"][0]])

        result = error_guidance(
            observation, {}, {"lessons": [phrase, exact]}, {},
            max_context_chars=first_item_chars)

        self.assertEqual(result["guidance"][0]["memory_ids"], ["exact"])
        self.assertEqual(len(result["guidance"]), 1)
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_error_guidance_maps_only_diagnostic_owned_requirements(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error",
                           "requirement_ids": ["R2", "R99", "R2"]},
        }
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Keep the interface."},
            {"id": "R2", "requirement": "Advance the counter."},
            {"id": "R3", "requirement": "Pulse on rollover."},
        ]}

        result = error_guidance(
            observation, problem, {"lessons": [_promoted_error()]}, {})

        self.assertEqual(affected_requirement_ids(observation, problem), ["R2"])
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], ["R2"])
        self.assertIsNone(result["guidance"][0]["preservation_scope"])

    def test_error_guidance_preserves_explicit_mapping_even_when_all_are_affected(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error",
                           "requirement_ids": ["R1", "R2"]},
        }
        problem = {"retrieval_features": [], "requirements": [
            {"id": "R1", "requirement": "Keep the interface."},
            {"id": "R2", "requirement": "Produce the required output."},
        ]}

        result = error_guidance(
            observation, problem, {"lessons": [_promoted_error()]}, {})

        self.assertEqual(affected_requirement_ids(observation, problem), ["R1", "R2"])
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"],
                         ["R1", "R2"])
        self.assertIsNone(result["guidance"][0]["preservation_scope"])

    def test_error_guidance_uses_preservation_sentence_without_a_mapping(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error",
                           "requirement_ids": []},
        }
        problem = {"retrieval_features": [], "requirements": [
            {"id": "R1", "requirement": "Keep the interface."},
            {"id": "R2", "requirement": "Produce the required output."},
        ]}

        result = error_guidance(
            observation, problem, {"lessons": [_promoted_error()]}, {})

        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], [])
        self.assertEqual(result["guidance"][0]["preservation_scope"],
                         "Preserve all other requirements.")

    def test_error_guidance_hard_filters_scope_before_diagnostic_matching(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        lessons = []
        mismatches = {
            "stage": ("stages", ["elaborate"]),
            "tool": ("tools", ["other-tool"]),
            "version": ("tool_versions", ["2025.2"]),
            "language": ("languages", ["verilog"]),
            "construct": ("rtl_constructs", ["memory_or_index"]),
        }
        for identifier, (field, value) in mismatches.items():
            lesson = _promoted_error(identifier)
            lesson["match_conditions"] = {**lesson["match_conditions"], field: value}
            lessons.append(lesson)
        diagnostic = _promoted_error("diagnostic")
        diagnostic["diagnostic_codes"] = ["[VRFC 10-9999]"]
        diagnostic["stable_phrases"] = ["unrelated distinctive diagnostic"]
        lessons.append(diagnostic)
        result = error_guidance(observation, {}, {"lessons": lessons}, {})
        self.assertEqual(result["status"], "empty")
        for reason in ("stage_mismatch", "tool_mismatch", "version_mismatch",
                       "language_mismatch", "rtl_construct_mismatch",
                       "diagnostic_mismatch"):
            self.assertEqual(result["rejection_summary"][reason], 1)

    def test_verification_observation_records_matching_context(self):
        result = ToolResult(
            "failed", "ERROR: [VRFC 10-4982] syntax error", True,
            evidence={"report": {"vivado_version": "2026.1", "stages": [
                {"name": "compile", "success": False}], "diagnostic": {
                    "summary": "ERROR: [VRFC 10-4982] syntax error near count",
                    "diagnostic_codes": ["[VRFC 10-4982]"],
                    "location": {"file": "solution.sv", "line": 12},
                    "expected": "identifier", "actual": ";",
                    "requirement_ids": ["R3"],
                }}})
        observation = verification_observation(
            "attempt_001", "a" * 64, result,
            source=("module Demo(input logic a, output logic y); assign y = a; endmodule "
                    "// always_ff signed [7:0] is only commentary"))
        self.assertEqual(observation["producer"], {
            "tool": "vivado", "version": "2026.1", "language": "systemverilog"})
        self.assertTrue({"declaration_or_syntax", "module_declaration",
                         "continuous_assignment"}.issubset(observation["rtl_constructs"]))
        self.assertNotIn("sequential_logic", observation["rtl_constructs"])
        self.assertEqual(observation["diagnostic"], {
            "summary": "ERROR: [VRFC 10-4982] syntax error near count",
            "source_ref": None,
            "location": {"file": "solution.sv", "line": 12},
            "requirement_ids": ["R3"],
            "expected": "identifier",
            "actual": ";",
        })

    def test_error_retrieval_uses_code_not_escaped_names_or_string_comment_markers(self):
        failure = ToolResult("failed", "ERROR: [VRFC 10-4982] syntax error", True,
            evidence={"report": {"vivado_version": "2026.1", "stages": [
                {"name": "compile", "success": False}], "diagnostic": {
                    "summary": "ERROR: [VRFC 10-4982] syntax error",
                    "diagnostic_codes": ["[VRFC 10-4982]"]}}})
        cases = (
            ("module Demo; wire \\always_ff ; endmodule", "sequential_logic", False),
            ("module Demo; wire \\signed ; endmodule", "signed_arithmetic", False),
            ('module Demo; localparam TEXT="//"; wire signed [7:0] data; endmodule',
             "signed_arithmetic", True),
            ('module Demo; localparam TEXT="/*"; always_ff @(posedge clk) q<=d; endmodule',
             "sequential_logic", True),
            ('module Demo; localparam TEXT="always_ff signed"; endmodule',
             "sequential_logic", False),
        )
        for source, construct, should_match in cases:
            with self.subTest(source=source, construct=construct):
                observation = verification_observation("attempt_001", "a" * 64,
                                                       failure, source=source)
                lesson = _promoted_error()
                lesson["match_conditions"]["rtl_constructs"] = [construct]
                result = error_guidance(observation, {}, {"lessons": [lesson]}, {})
                self.assertEqual(bool(result["guidance"]), should_match)
                if not should_match:
                    self.assertEqual(result["rejection_summary"]["rtl_construct_mismatch"], 1)

    def test_design_guidance_uses_current_requirement_text_not_historical_ids(self):
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Reset is synchronous."},
            {"id": "R2", "requirement": "Implement a counter."}]}
        lesson = {"id": "count", "kind": "design_pattern", "trust_state": "promoted",
                  "preconditions": ["counter"], "features": ["counter"],
                  "requirement_ids": ["R1", "R99"]}
        result = design_guidance(problem, {"lessons": [lesson]}, {})
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], ["R2"])

    def test_design_guidance_rejects_unrelated_feature_even_without_preconditions(self):
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Implement a counter."}]}
        lesson = {"id": "pipeline", "kind": "design_pattern", "trust_state": "promoted",
                  "preconditions": [], "features": ["pipeline"],
                  "design_decision": "Keep data and control aligned."}
        result = design_guidance(problem, {"lessons": [lesson]}, {})
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["rejection_summary"]["precondition_mismatch"], 1)

    def test_design_guidance_ranks_specific_matches_and_merges_duplicate_decisions(self):
        problem = {"retrieval_features": ["combinational", "vector_packing"],
                   "requirements": [
                       {"id": "R1", "requirement": "Implement combinational logic."},
                       {"id": "R2", "requirement": "Place fields in the upper and lower half."}]}
        broad = {"id": "broad", "kind": "design_pattern", "trust_state": "promoted",
                 "preconditions": ["combinational"], "features": ["combinational"],
                 "design_decision": "Use explicit dataflow."}
        specific = {"id": "specific", "kind": "design_pattern", "trust_state": "promoted",
                    "preconditions": ["combinational"],
                    "features": ["combinational", "vector_packing"],
                    "design_decision": "Use explicit concatenation."}
        duplicate = {**specific, "id": "specific-second"}
        result = design_guidance(
            problem, {"lessons": [broad, duplicate, specific]}, {}, limit=1)
        self.assertEqual(result["guidance"][0]["memory_ids"],
                         ["specific", "specific-second"])
        self.assertEqual(result["guidance"][0]["matched_features"],
                         ["combinational", "vector_packing"])
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_design_guidance_context_budget_keeps_highest_ranked_prefix(self):
        problem = {"retrieval_features": ["combinational", "vector_packing"],
                   "requirements": [
                       {"id": "R1", "requirement": "Implement combinational logic."},
                       {"id": "R2", "requirement": "Pack upper and lower fields."}]}
        specific = _promoted_design("specific")
        specific["features"] = ["combinational", "vector_packing"]
        specific["design_decision"] = "Use explicit concatenation."
        broad = _promoted_design("broad")
        broad["design_decision"] = "Use direct combinational dataflow."
        unbounded = design_guidance(
            problem, {"lessons": [broad, specific]}, {}, max_context_chars=10_000)
        first_item_chars = model_guidance_chars([unbounded["guidance"][0]])

        result = design_guidance(
            problem, {"lessons": [broad, specific]}, {},
            max_context_chars=first_item_chars)

        self.assertEqual(result["guidance"][0]["memory_ids"], ["specific"])
        self.assertEqual(len(result["guidance"]), 1)
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)
        self.assertEqual(result["limits"]["max_context"], {
            "value": first_item_chars, "unit": "characters"})

    def test_design_guidance_does_not_truncate_an_oversized_item(self):
        problem = {"retrieval_features": ["combinational"],
                   "requirements": [{"id": "R1",
                                     "requirement": "Implement combinational logic."}]}
        result = design_guidance(
            problem, {"lessons": [_promoted_design()]}, {}, max_context_chars=1)
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["guidance"], [])
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_split_catalogs_freeze_validated_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            design = Path(directory) / "design.json"
            error = Path(directory) / "error.json"
            design.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_design()]}))
            error.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_error()]}))
            catalog, snapshot = catalog_snapshot((design, error))
            self.assertEqual([item["id"] for item in catalog["lessons"]], ["design", "error"])
            problem = decompose_problem(
                "Implement combinational module Demo(input a, output y).", "")
            guidance = design_guidance(problem, catalog, snapshot)
            self.assertEqual(guidance["guidance"][0]["memory_ids"], ["design"])
            error.write_text('{"schema_version": 1, "lessons": []}')
            _, changed = catalog_snapshot((design, error))
            self.assertNotEqual(snapshot["catalog_hash"], changed["catalog_hash"])
            self.assertEqual(len(catalog["lessons"]), 2)
            error.unlink()
            with self.assertRaises(FileNotFoundError):
                catalog_snapshot((design, error))
            error.write_text('invalid JSON')
            with self.assertRaises(ValueError):
                catalog_snapshot((design, error))
            error.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_error("design")]}))
            with self.assertRaisesRegex(ValueError, "unique"):
                catalog_snapshot((design, error))

    def test_reviewed_experience_fixture_contains_only_reviewed_entries(self):
        root = ROOT / "tests/fixtures/reviewed_experience"
        catalog, snapshot = catalog_snapshot((
            root / "design-lessons.json", root / "error-lessons.json"))
        ids = [item["id"] for item in catalog["lessons"]]
        self.assertEqual(ids[:2], [
            "vector-operator-semantics", "explicit-vector-packing"])
        self.assertEqual(ids[2:], ["vivado-candidate-declaration-syntax",
                                   "ansi-port-redeclaration"])
        self.assertFalse(snapshot["empty"])
        self.assertEqual(snapshot["counts"]["design_pattern"], 2)
        self.assertEqual(snapshot["counts"]["error_lesson"], len(ids[2:]))

    def test_missing_top_blocks_without_inventing_topmodule(self):
        problem = decompose_problem("Create a small combinational circuit.", "")
        self.assertEqual(problem["status"], "blocked")
        self.assertIsNone(problem["design_top"]["name"])

    def test_explicit_inline_signature_is_traceable(self):
        problem = decompose_problem(
            "Implement module Demo(input logic a, output logic y); Assign y to a.", "")
        self.assertEqual(problem["status"], "ready_with_assumptions")
        self.assertEqual(problem["design_top"]["name"], "Demo")
        self.assertEqual([port["name"] for port in problem["ports"]], ["a", "y"])
        self.assertEqual(problem["port_list"], {
            "completeness": "complete", "source": "problem",
            "basis": "interface_declaration_parser",
        })

    def test_complete_inline_grouped_ports_inherit_width_and_signedness(self):
        source = ("Implement module Demo(input wire signed [0:7] a,b, "
                  "output logic [3:0] y,z);")
        problem = decompose_problem(source, "")
        self.assertEqual(problem["port_list"]["completeness"], "complete")
        self.assertEqual([
            (port["name"], port["width"], port["signed"])
            for port in problem["ports"]
        ], [
            ("a", "[0:7]", True), ("b", "[0:7]", True),
            ("y", "[3:0]", False), ("z", "[3:0]", False),
        ])
        tool_ports = module_ports(source, "Demo")
        self.assertIsNotNone(tool_ports)
        self.assertEqual([
            (name,
             "1" if port.packed_range is None
             else f"[{port.packed_range[0]}:{port.packed_range[1]}]",
             port.signed)
            for name, port in tool_ports.items()
        ], [
            (port["name"], port["width"], port["signed"])
            for port in problem["ports"]
        ])

    def test_complete_header_wins_over_earlier_prose_using_module_word(self):
        problem = decompose_problem(
            "The module must preserve this interface. "
            "module Demo(input a, output y);", "")
        self.assertEqual(problem["design_top"]["name"], "Demo")
        self.assertEqual(problem["port_list"]["completeness"], "complete")

    def test_quoted_prose_top_is_not_replaced_by_following_word(self):
        for spelling in ('"QuotedTop"', "'QuotedTop'", "`QuotedTop`"):
            with self.subTest(spelling=spelling):
                problem = decompose_problem(
                    f"Implement a module named {spelling} that copies a to y.", "")
                self.assertEqual(problem["design_top"]["name"], "QuotedTop")
        malformed = decompose_problem(
            'Implement a module named "two words" that copies a to y.', "")
        self.assertIsNone(malformed["design_top"]["name"])
        self.assertEqual(malformed["status"], "blocked")

    def test_duplicate_inline_port_does_not_receive_complete_confidence(self):
        problem = decompose_problem(
            "Implement module Demo(input a, output a);", "")
        self.assertEqual(problem["ports"], [])
        self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")

    def test_unconfirmed_inline_port_parse_keeps_only_the_inferred_top(self):
        problem = decompose_problem(
            "Implement module Demo(a, y). Input a drives output y.", "")
        self.assertEqual(problem["design_top"]["name"], "Demo")
        self.assertEqual(problem["ports"], [])
        self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")
        from agent.context.problem import model_problem_view
        view = model_problem_view(problem)
        self.assertEqual(view["top"], "Demo")
        self.assertNotIn("ports", view)

    def test_requirement_ids_retain_original_physical_line_numbers(self):
        problem = decompose_problem(
            "Implement module Demo(input a, output y).\n\nAssign y to a.\n", "")
        self.assertEqual([(item["id"], item["source_line"])
                          for item in problem["requirements"]],
                         [("R1", 1), ("R2", 3)])
        self.assertEqual(problem["verification_obligations"][1]["observable"],
                         "Assign y to a.")

    def test_latch_exception_requires_positive_problem_evidence(self):
        required = decompose_problem(
            "Design a D latch as module Hold(input d, input en, output q).", "")
        forbidden = decompose_problem(
            "Implement module Logic(input a, output y). Avoid unintended latches.", "")
        self.assertIn("level_sensitive_storage", required["retrieval_features"])
        self.assertNotIn("level_sensitive_storage", forbidden["retrieval_features"])

    def test_width_qualified_latch_and_level_sensitive_storage_requirements(self):
        statements = (
            "Implement an active-high transparent eight-bit latch with an active-low asynchronous reset.",
            "Design a transparent 16-bit latch.",
            "Use a 32-bit level-sensitive latch.",
            "Implement level-sensitive storage, not an edge-triggered flip-flop.",
            "Use level sensitive storage.",
            "Do not design a transparent 16-bit latch. Instead implement a D latch.",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                problem = decompose_problem(statement,
                    "module TopModule(input logic gate, input logic d, output logic q);")
                self.assertIn("level_sensitive_storage", problem["retrieval_features"])

    def test_negated_qualified_latch_requirements_do_not_allow_storage(self):
        statements = (
            "Do not implement an active-high transparent eight-bit latch.",
            "Do not design a transparent 16-bit latch.",
            "Do not use a 32-bit level-sensitive latch.",
            "Do not implement a transparent D latch.",
            "Do not implement level-sensitive storage.",
            "Avoid level sensitive storage.",
            "A transparent eight-bit latch is not required.",
            "Implement combinational logic without a transparent eight-bit latch.",
            "Use a counter; latch is only a signal name, not a storage requirement.",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                problem = decompose_problem(statement,
                    "module TopModule(input logic gate, input logic d, output logic q);")
                self.assertNotIn("level_sensitive_storage", problem["retrieval_features"])

    def test_negated_timing_reset_and_latch_terms_do_not_create_features(self):
        problem = decompose_problem(
            "Design a purely combinational module named Logic. Produce current outputs with no "
            "clock, reset, state, or cycle latency. Use complete combinational dataflow and do "
            "not infer a latch. Compute a bitwise result, a logical AND, and concatenate fields.",
            "module Logic(input logic [7:0] a, output logic [7:0] y);")
        self.assertEqual(problem["classification"], "combinational")
        self.assertEqual(problem["retrieval_features"], [
            "combinational", "vector_bitwise_logic", "scalar_logical_logic",
            "vector_packing",
        ])

    def test_affirmed_sequential_features_remain_detectable_after_negation_fix(self):
        problem = decompose_problem(
            "Design module Seq with state updated on the posedge clock. A synchronous reset is "
            "required and the output has one cycle latency. Implement a D latch helper.",
            "module Seq(input logic clock, input logic reset, output logic q);")
        self.assertEqual(problem["classification"], "sequential")
        self.assertTrue({"sequential", "reset", "pipeline", "level_sensitive_storage"}
                        .issubset(problem["retrieval_features"]))

    def test_conditional_generation_features_are_detected_from_affirmed_requirements(self):
        problem = decompose_problem(
            "Design parameterized module Engine with an FSM and valid/ready handshake. "
            "It reads a RAM, packs fields, computes a saturated absolute value modulo 10, "
            "and advances a counter through a two-stage pipeline.",
            "module Engine(input logic clk, output logic y);")
        self.assertTrue({
            "saturating_arithmetic", "modulo_arithmetic",
            "twos_complement_absolute", "counter", "counter_rollover", "memory",
            "memory_parameter", "vector_packing", "parameter_edge_cases",
            "finite_state_machine", "pipeline", "handshake",
        }.issubset(problem["retrieval_features"]))

    def test_explicit_append_fields_selects_packing_but_signal_names_and_negation_do_not(self):
        packs = RuntimeSkillCatalog().load("rtl-candidate-generation").conditional_rule_packs
        for verb in ("Append one nibble", "Each accepted edge appends the input byte",
                     "Append another symbol", "Append fields"):
            with self.subTest(verb=verb):
                problem = decompose_problem(verb + " to the partial word.", "")
                self.assertIn("vector_packing", problem["retrieval_features"])
                selected = dict(select_conditional_rule_packs(packs, problem["retrieval_features"])[1])
                self.assertIn("packing_mapping", selected)
                self.assertIn("trace distinct accepted pieces", selected["packing_mapping"])
                self.assertIn("Preserve restart, abort, stall", selected["packing_mapping"])
        for text in ("Do not append bytes to the word.", "An append input is asserted.",
                     "The packet input selects a mode."):
            with self.subTest(text=text):
                self.assertNotIn("vector_packing", decompose_problem(text, "")["retrieval_features"])

    def test_negated_conditional_features_do_not_trigger_rules(self):
        problem = decompose_problem(
            "Implement module Logic(input a, output y). Use combinational logic with no "
            "memory, FSM, counter, pipeline, handshake, modulo, saturation, or latch.", "")
        excluded = {
            "memory", "memory_parameter", "finite_state_machine", "counter",
            "counter_rollover", "pipeline", "handshake", "modulo_arithmetic",
            "saturating_arithmetic", "level_sensitive_storage",
        }
        self.assertTrue(excluded.isdisjoint(problem["retrieval_features"]))

    def test_population_count_and_valid_values_do_not_imply_protocol_rules(self):
        problem = decompose_problem(
            "Implement module Pop(input [7:0] a, output [3:0] y). Count the valid binary "
            "one bits in a using combinational logic.", "")
        self.assertIn("counter", problem["retrieval_features"])
        self.assertNotIn("counter_rollover", problem["retrieval_features"])
        self.assertNotIn("handshake", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected], ["combinational"])

    def test_registered_population_count_does_not_imply_counter_rollover(self):
        problem = decompose_problem(
            "Implement module Pop(input logic clk, input logic [7:0] a, "
            "output logic [3:0] y); Count the one bits and register y on each clock.", "")
        self.assertEqual(problem["classification"], "sequential")
        self.assertIn("counter", problem["retrieval_features"])
        self.assertNotIn("counter_rollover", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected], ["sequential"])

    def test_combinational_reset_input_does_not_imply_sequential_logic(self):
        problem = decompose_problem(
            "Implement combinational module Gate(input logic reset, input logic a, "
            "output logic y); Compute y as a & ~reset.", "")
        self.assertEqual(problem["classification"], "combinational")
        self.assertIn("reset", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected], ["combinational"])

    def test_valid_flag_alone_does_not_imply_handshake(self):
        problem = decompose_problem(
            "Implement combinational module Flag(input logic a, output logic valid); "
            "The valid signal is the inverse of a.", "")
        self.assertNotIn("handshake", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected], ["combinational"])

    def test_explicit_counter_and_handshake_evidence_still_selects_rules(self):
        counter = decompose_problem(
            "Implement module Count10(input logic clk, output logic [3:0] q); "
            "Count from 0 to 9 on every clock.", "")
        built_counter = decompose_problem(
            "Make a decade counter that counts 1 through 10, inclusive.", "")
        handshake = decompose_problem(
            "Implement module Stream(input logic valid, output logic ready); "
            "Keep valid asserted until ready accepts the transfer.", "")
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        self.assertIn("counter_rollover", counter["retrieval_features"])
        self.assertIn("counter_rollover", built_counter["retrieval_features"])
        self.assertIn("handshake", handshake["retrieval_features"])
        self.assertNotIn("elastic_buffer", handshake["retrieval_features"])
        self.assertIn("counter", [pack_id for pack_id, _ in
                                  select_conditional_rule_packs(
                                      packs, counter["retrieval_features"])[1]])
        self.assertIn("fsm_handshake", [pack_id for pack_id, _ in
                                        select_conditional_rule_packs(
                                            packs, handshake["retrieval_features"])[1]])
        self.assertNotIn("elastic_buffer", [pack_id for pack_id, _ in
                                             select_conditional_rule_packs(
                                                 packs, handshake["retrieval_features"])[1]])

    def test_stateful_specialists_are_detected_and_render_last(self):
        cases = {
            "memory_parameter": ("memory_parameter",
                "Build a five-entry memory with synchronous read and write-first behavior.",
                "module M(input logic clk, input logic [2:0] raddr, waddr, "
                "output logic [7:0] rdata);"),
            "elastic_buffer": ("elastic_buffer",
                "Build a one-entry ready/valid elastic buffer. Hold under backpressure.",
                "module B(input logic clk, input logic in_valid, out_ready, "
                "output logic in_ready, out_valid);"),
            "two_entry_fifo": ("two_entry_fifo",
                "Build a two-entry ready/valid FIFO. Hold full data under backpressure.",
                "module F(input logic clk, input logic in_valid, out_ready, "
                "output logic in_ready, out_valid);"),
            "sequence_detector": ("sequence_detector",
                "Detect the accepted-bit sequence 1011 with overlapping matches.",
                "module S(input logic clk, input logic bit_in, output logic hit);"),
            "retry_controller": ("retry_controller",
                "Build a retry controller with max_retries after the initial attempt.",
                "module R(input logic clk, output logic busy);"),
            "serial_transmitter": ("serial_transmitter",
                "While busy, present one captured bit per cycle in LSB-first order.",
                "module S(input logic clk, start, input logic [7:0] data, "
                "output logic tx, busy);"),
            "handshake_timeout": ("handshake_timeout",
                "Complete when the next elapsed value would equal timeout_limit.",
                "module H(input logic clk, ack, input logic [7:0] timeout_limit, "
                "output logic [7:0] elapsed);")
        }
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        for specialist, (feature, prompt, interface) in cases.items():
            with self.subTest(specialist=specialist):
                problem = decompose_problem(prompt, interface)
                self.assertIn(feature, problem["retrieval_features"])
                selected = select_conditional_rule_packs(
                    packs, problem["retrieval_features"])[1]
                ids = [pack_id for pack_id, _ in selected]
                self.assertIn(specialist, ids)
                self.assertEqual(ids[-1], specialist)

        elastic = decompose_problem(
            "Build a one-entry ready/valid elastic buffer. Hold under backpressure.",
            "module B(input logic clk, input logic in_valid, out_ready, "
            "output logic in_ready, out_valid);")
        selected = select_conditional_rule_packs(
            packs, elastic["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["fsm_handshake", "elastic_buffer"])

        fifo = decompose_problem(
            "Build a two-entry ready/valid FIFO. Hold full data under backpressure.",
            "module F(input logic clk, input logic in_valid, out_ready, "
            "output logic in_ready, out_valid);")
        self.assertIn("two_entry_fifo", fifo["retrieval_features"])
        self.assertNotIn("memory_parameter", fifo["retrieval_features"])
        selected = select_conditional_rule_packs(
            packs, fifo["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["fsm_handshake", "two_entry_fifo"])

        negated = decompose_problem(
            "Implement combinational logic. No sequence detector is required. "
            "No retries are required.",
            "module N(input logic a, output logic y);")
        self.assertNotIn("sequence_detector", negated["retrieval_features"])
        self.assertNotIn("retry_controller", negated["retrieval_features"])
        self.assertNotIn("elastic_buffer", negated["retrieval_features"])
        self.assertNotIn("two_entry_fifo", negated["retrieval_features"])
        unrelated = decompose_problem(
            "Implement a register with no serial transmitter. "
            "A timeout_limit input is only forwarded to elapsed.",
            "module N(input logic clk, input logic [7:0] timeout_limit, "
            "output logic [7:0] elapsed);")
        self.assertNotIn("serial_transmitter", unrelated["retrieval_features"])
        self.assertNotIn("handshake_timeout", unrelated["retrieval_features"])

    def test_serial_pattern_behavior_selects_sequence_guidance_in_messages(self):
        skill = RuntimeSkillCatalog().load("rtl-candidate-generation")
        interface = "module S(input logic clk, input logic din, output logic hit);"
        positives = (
            "Recognize two symbol patterns on accepted events: A=[2, 0, 2].",
            "Recognise fixed symbol patterns on accepted symbols.",
            "Detect a symbol pattern within the input symbol stream.",
            "Match target patterns in a stream of symbols.",
            "Recognize patterns within a symbol stream.",
            "Assert a hit when accepted input symbols match a specified pattern.",
            "Do not transmit patterns; recognize symbol patterns on accepted events.",
            "Classify a serial stream using pattern A=000101 and B=111.",
            "Classify a serial bit stream using two bit patterns.",
            "Assert a hit when the accepted input bits match the target pattern.",
            "Assert a hit when accepted input history matches a specified pattern.",
            "Detect the target pattern in a serial stream.",
            "Match a bit pattern within the serial bit stream.",
            "Do not transmit data; classify a serial stream using target patterns.",
            "Detect the accepted-bit sequence 1011 with overlapping matches.",
        )
        negatives = (
            "Recognize two symbol patterns in a parallel word.",
            "Decode each symbol to its output pattern on accepted events.",
            "Transmit two symbol patterns on accepted events.",
            "Recognize symbol patterns. Buffer accepted events.",
            "Do not recognize two symbol patterns on accepted events.",
            "Never match target patterns in a stream of symbols.",
            "Recognizing symbol patterns on accepted events is not required.",
            "Recognize two symbol patterns on accepted events is not required.",
            "The accepted input symbols do not match a target pattern.",
            "Shift incoming bits into a word.",
            "Transmit the supplied data pattern over a serial stream.",
            "Classify a parallel word using two bit patterns.",
            "Classify a serial stream using parity.",
            "Do not classify a serial stream using target patterns.",
            "Never detect a target pattern in a serial stream.",
            "The accepted input bits do not match a target pattern.",
            "Classify a serial stream. Transmit the target pattern.",
            "Classify a serial stream using patterns is not required.",
        )
        for expected, prompts in ((True, positives), (False, negatives)):
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    prompt += " State updates on every clock; use unsigned state."
                    problem = decompose_problem(prompt, interface)
                    self.assertEqual("sequence_detector" in
                                     problem["retrieval_features"], expected)
                    bundle = build_messages(
                        prompt, interface, "", "", 20_000,
                        stage_instructions=skill.model_instructions,
                        conditional_rule_packs=skill.conditional_rule_packs,
                        stage_policy_complete=True, problem_definition=problem)
                    self.assertEqual("sequence_detector" in
                                     bundle.conditional_rule_pack_ids, expected)
                    self.assertEqual("[sequence_detector]" in
                                     bundle.messages[0]["content"], expected)

    def test_decrement_count_transition_pulse_selects_counter_rules(self):
        problem = decompose_problem(
            "Implement module DownCounter(input logic clk, input logic en, "
            "output logic [7:0] count, output logic done_pulse). If en is 1 and "
            "count is greater than 0, decrement count by 1. Assert done_pulse for "
            "exactly one cycle only for the transition from 1 to 0. Do not add "
            "ports, parameters, latches, initial blocks, delays, assertions, "
            "testbench code, or additional modules.", "")
        self.assertIn("counter_rollover", problem["retrieval_features"])
        self.assertNotIn("parameter_edge_cases", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["counter", "sequential"])
        counter_rules = dict(selected)["counter"]
        self.assertIn("pre-update count and exact boundary", counter_rules)
        self.assertIn("Do not equate every decrement or increment", counter_rules)
        self.assertIn("done_pulse <= (count == 1)", counter_rules)
        self.assertIn("old counts 2, 1, and 0", counter_rules)

    def test_unsigned_saturation_rules_preserve_carry_before_narrowing(self):
        problem = decompose_problem(
            "Implement module SaturatingAccumulator(input logic clk, input logic "
            "[7:0] operand, output logic [7:0] acc). On each enabled clock, add "
            "operand to acc and saturate at 8'hFF. Do not add ports or parameters.",
            "")
        self.assertIn("saturating_arithmetic", problem["retrieval_features"])
        self.assertNotIn("parameter_edge_cases", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["arithmetic_signedness", "sequential"])
        arithmetic_rules = dict(selected)["arithmetic_signedness"]
        self.assertIn("explicit N+1-bit intermediate", arithmetic_rules)
        self.assertIn("self-determined", arithmetic_rules)

    def test_layer_numbering_does_not_select_counter_rules(self):
        problem = decompose_problem(
            "Implement the following circuit. The circuit is composed of two layers. "
            "The first layer, counting from the input, is two AND gates. The second "
            "layer is an OR gate.", "")
        self.assertNotIn("counter_rollover", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertNotIn("counter", [pack_id for pack_id, _ in selected])

    def test_history_counter_phrase_does_not_displace_shift_register_rules(self):
        problem = decompose_problem(
            "Build a 32-bit global history shift register. On a branch misprediction, "
            "load train_history concatenated with train_taken. predict_history is the "
            "value of the branch history register. areset is a positive edge triggered "
            "asynchronous reset that resets the history counter to zero. The module has clk.", "")
        self.assertIn("counter", problem["retrieval_features"])
        self.assertNotIn("counter_rollover", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["packing_mapping", "sequential"])

    def test_one_bit_flip_flop_memory_does_not_select_memory_parameter_rules(self):
        problem = decompose_problem(
            "This is a sequential circuit. The circuit consists of combinational logic "
            "and one bit of memory (i.e., one flip-flop). The output of the flip-flop "
            "has been made observable through the output state. The module has clk.", "")
        self.assertIn("memory", problem["retrieval_features"])
        self.assertNotIn("memory_parameter", problem["retrieval_features"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["combinational", "sequential"])

    def test_addressed_memory_still_selects_memory_parameter_rules(self):
        problem = decompose_problem(
            "Build an 8x1 memory with synchronous writing and random-access reading. "
            "Use clk for writes and an address input for both ports.", "")
        self.assertTrue({"memory", "memory_parameter"}.issubset(
            problem["retrieval_features"]))
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertIn("memory_parameter", [pack_id for pack_id, _ in selected])

    def test_mixed_problem_receives_both_generic_rule_packs(self):
        problem = decompose_problem(
            "Implement module Mix(input clk, input a, output logic y); "
            "On the posedge clock store a, then compute y with combinational logic.", "")
        self.assertEqual(problem["retrieval_features"], ["mixed"])
        packs = RuntimeSkillCatalog().load(
            "rtl-candidate-generation").conditional_rule_packs
        selected = select_conditional_rule_packs(
            packs, problem["retrieval_features"])[1]
        self.assertEqual([pack_id for pack_id, _ in selected],
                         ["combinational", "sequential"])

    def test_snapshot_rejects_legacy_or_unpromoted_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lessons.json"
            path.write_text(json.dumps({"schema_version": 1, "lessons": [
                {"id": "legacy", "verification": {"status": "verified"}}
            ]}), encoding="utf-8")
            with self.assertRaises(ExperienceCatalogError):
                catalog_snapshot(path)
            entry = _promoted_design("promoted")
            entry["trust_state"] = "verified"
            path.write_text(json.dumps(
                {"schema_version": 1, "lessons": [entry]}), encoding="utf-8")
            with self.assertRaisesRegex(ExperienceCatalogError, "not promoted"):
                catalog_snapshot(path)
            entry["trust_state"] = "promoted"
            path.write_text(json.dumps(
                {"schema_version": 1, "lessons": [entry]}), encoding="utf-8")
            catalog, snapshot = catalog_snapshot(path)
        self.assertEqual([item["id"] for item in catalog["lessons"]], ["promoted"])
        self.assertEqual(snapshot["promoted_entry_count"], 1)
        problem = decompose_problem(
            "Implement combinational module Demo(input a, output y).", "")
        guidance = design_guidance(problem, catalog, snapshot)
        self.assertEqual(guidance["guidance"][0]["memory_ids"], ["promoted"])

    def test_extraction_requires_failed_focused_repair_then_fresh_pass(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "--- attempt_001\n+++ attempt_002\n-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        observations = {
            1: {"outcome": "failed", "cause": {"owner": "candidate", "actionable": True},
                "stages": [{"name": "compile", "outcome": "failed",
                            "diagnostic_codes": ["[VRFC 10-4982]"]}],
                "archive_ref": "attempts/attempt_001/observations/vivado.json"},
            2: {"outcome": "passed", "scope": {"established": ["compile", "synthesize"]},
                "archive_ref": "attempts/attempt_002/observations/vivado.json"},
        }
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=observations, selected_number=2, selected_verified=True,
            selected_source="", retrieved_memory_ids=[])
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["trust_state"], "candidate")
        self.assertIn("[VRFC 10-4982]", candidates[0]["claim"])
        self.assertNotIn("old", json.dumps(candidates))
        self.assertEqual(extract_experience(
            problem={}, attempts=attempts, observations=observations,
            selected_number=2, selected_verified=False, selected_source="",
            retrieved_memory_ids=[]), [])

    def test_extraction_accepts_static_failure_followed_by_verified_repair(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "--- attempt_001\n+++ attempt_002\n-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        static_observations = {
            1: {"status": "failed", "cause": {"owner": "candidate", "actionable": True},
                "gates": [{"name": "interface", "status": "failed",
                           "diagnostic_code": None,
                           "summary": "Required module SecretTaskTop is missing"}],
                "archive_ref": "attempts/attempt_001/observations/static.json"},
        }
        verification_observations = {
            2: {"outcome": "passed", "scope": {"established": ["compile", "synthesize"]},
                "archive_ref": "attempts/attempt_002/observations/vivado.json"},
        }
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=verification_observations,
            static_observations=static_observations,
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["kind"], "error_lesson")
        self.assertIn("static interface", candidate["claim"])
        self.assertIn("required top module is missing", candidate["claim"])
        self.assertNotIn("SecretTaskTop", json.dumps(candidate))
        self.assertEqual(candidate["evidence"]["observation_refs"], [
            "attempts/attempt_001/observations/static.json",
            "attempts/attempt_002/observations/vivado.json",
        ])

    def test_extraction_rejects_nonactionable_static_failure(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        candidates = extract_experience(
            problem={}, attempts=attempts,
            observations={2: {"outcome": "passed",
                              "scope": {"established": ["synthesize"]},
                              "archive_ref": "success.json"}},
            static_observations={1: {"status": "failed",
                                    "cause": {"owner": "tool", "actionable": False},
                                    "gates": [{"name": "interface", "status": "failed",
                                               "summary": "internal checker failure"}],
                                    "archive_ref": "static.json"}},
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(candidates, [])

    def test_extraction_rejects_static_failure_without_stable_diagnostic(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        candidates = extract_experience(
            problem={}, attempts=attempts,
            observations={2: {"outcome": "passed",
                              "scope": {"established": ["synthesize"]},
                              "archive_ref": "success.json"}},
            static_observations={1: {"status": "failed",
                                    "cause": {"owner": "candidate", "actionable": True},
                                    "gates": [{"name": "future_gate", "status": "failed",
                                               "diagnostic_code": None,
                                               "summary": "task-specific finding"}],
                                    "archive_ref": "static.json"}},
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(candidates, [])

    def test_verified_first_candidate_extracts_design_patterns_without_a_repair(self):
        source = ("module TopModule(input [2:0] a, b, output [2:0] y, "
                  "output truth, output [5:0] packed); "
                  "assign y = a | b; assign truth = a || b; "
                  "assign packed = {~b, ~a}; endmodule\n")
        digest = hashlib.sha256(source.encode()).hexdigest()
        attempts = [{"attempt_id": "attempt_001", "parent_attempt_id": None,
                     "candidate_hash": digest, "repair": None}]
        observations = {1: {"outcome": "passed",
                            "scope": {"established": ["compile", "elaborate", "simulate",
                                                        "synthesize"]},
                            "archive_ref": "attempts/attempt_001/observations/vivado.json"}}
        problem = decompose_problem(
            "Implement a module named TopModule. Compute bitwise-OR and logical-OR. "
            "Place fields in the upper half and lower half of a packed output.", "")
        candidates = extract_experience(
            problem=problem, attempts=attempts, observations=observations,
            selected_number=1, selected_verified=True, selected_source=source,
            retrieved_memory_ids=[])
        self.assertEqual([item["kind"] for item in candidates],
                         ["design_pattern", "design_pattern"])
        self.assertIn("vector_bitwise_logic", candidates[0]["preconditions"])
        self.assertIn("vector_packing", candidates[1]["preconditions"])
        self.assertTrue(all(item["trust_state"] == "candidate" for item in candidates))
        self.assertTrue(all("simulate" in item["evidence"]["verification_scope"]
                            for item in candidates))

        reviewed = candidates[0]
        promoted = {
            "id": "vector-operator-semantics", "kind": "design_pattern",
            "trust_state": "promoted", "features": reviewed["applicability"],
            "preconditions": reviewed["preconditions"],
            "applicability": reviewed["applicability"],
            "design_decision": reviewed["claim"],
            "rationale": "The reviewed source and verification evidence support this scope.",
            "invariants": reviewed["invariants_or_actions"], "alternatives": [],
            "tradeoffs": [], "avoid_when": reviewed["counterindications_or_avoid_when"],
            "limitations": reviewed["limitations"],
            "verification_scope": reviewed["evidence"]["verification_scope"],
        }
        guidance = design_guidance(problem, {"lessons": [promoted]}, {})
        self.assertEqual(guidance["status"], "matched")
        self.assertEqual(guidance["guidance"][0]["memory_ids"],
                         ["vector-operator-semantics"])

    def test_design_extraction_rejects_source_that_does_not_match_selected_attempt(self):
        attempts = [{"attempt_id": "attempt_001", "parent_attempt_id": None,
                     "candidate_hash": "a" * 64, "repair": None}]
        observations = {1: {"outcome": "passed", "scope": {"established": ["synthesize"]},
                            "archive_ref": "attempts/attempt_001/observations/vivado.json"}}
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=observations, selected_number=1, selected_verified=True,
            selected_source="module TopModule; endmodule", retrieved_memory_ids=[])
        self.assertEqual(candidates, [])

    def test_width_qualified_latch_and_level_sensitive_storage_requirements(self):
        statements = (
            "Implement an active-high transparent eight-bit latch with an active-low asynchronous reset.",
            "Design a transparent 16-bit latch.",
            "Use a 32-bit level-sensitive latch.",
            "Implement level-sensitive storage, not an edge-triggered flip-flop.",
            "Use level sensitive storage.",
            "Do not design a transparent 16-bit latch. Instead implement a D latch.",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                problem = decompose_problem(statement,
                    "module TopModule(input logic gate, input logic d, output logic q);")
                self.assertIn("level_sensitive_storage", problem["retrieval_features"])


    def test_negated_qualified_latch_requirements_do_not_allow_storage(self):
        statements = (
            "Do not implement an active-high transparent eight-bit latch.",
            "Do not design a transparent 16-bit latch.",
            "Do not use a 32-bit level-sensitive latch.",
            "Do not implement a transparent D latch.",
            "Do not implement level-sensitive storage.",
            "Avoid level sensitive storage.",
            "A transparent eight-bit latch is not required.",
            "Implement combinational logic without a transparent eight-bit latch.",
            "Use a counter; latch is only a signal name, not a storage requirement.",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                problem = decompose_problem(statement,
                    "module TopModule(input logic gate, input logic d, output logic q);")
                self.assertNotIn("level_sensitive_storage", problem["retrieval_features"])



if __name__ == "__main__":
    unittest.main()
