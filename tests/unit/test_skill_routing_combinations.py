"""Task guidance survives helper features without model or EDA calls."""

import unittest

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem, design_guidance
from agent.tools.rtl import check_saturating_add_width


INTERFACE = (
    "module TopModule(input clk, input valid, input ready, "
    "input [7:0] data, output reg tx);"
)


class CombinedSkillRoutingTests(unittest.TestCase):
    DEFAULTS = (
        "All ports are unsigned bit vectors unless signed interpretation is explicitly stated. "
        "Arithmetic stored in a W-bit quantity wraps modulo 2^W unless saturation "
        "or a different modulus is specified."
    )

    def guidance(self, problem, feature):
        catalog = {"lessons": [{"id": "feature-evidence-control",
                               "kind": "design_pattern", "trust_state": "promoted",
                               "features": [feature], "preconditions": [feature],
                               "design_decision": "Follow the explicit requirement."}]}
        return design_guidance(problem, catalog, {})["guidance"]

    def bundle(self, prompt, *, repairing=False):
        catalog = RuntimeSkillCatalog()
        generation = catalog.load("rtl-candidate-generation")
        stage = catalog.load("rtl-candidate-repair") if repairing else generation
        return build_messages(
            prompt, INTERFACE, "module TopModule; endmodule" if repairing else "",
            "", 60000, stage_instructions=stage.model_instructions,
            conditional_rule_packs=catalog.retrieve(
                decompose_problem(prompt, INTERFACE)["retrieval_features"],
                phase="repair" if repairing else "generation"),
            stage_policy_complete=True, repair_response=repairing,
            problem_definition=decompose_problem(prompt, INTERFACE),
        )

    def test_serial_handshake_keeps_transmitter_and_excludes_fifo(self):
        prompt = (
            "Implement a serial transmitter. On rising edge of clk, capture data "
            "on a valid ready handshake and present one captured bit per cycle "
            "in LSB-first order."
        )
        for repairing in (False, True):
            with self.subTest(repairing=repairing):
                bundle = self.bundle(prompt, repairing=repairing)
                self.assertIn("serial_transmitter", bundle.conditional_rule_pack_ids)
                self.assertNotIn("two_entry_fifo", bundle.conditional_rule_pack_ids)
                system = bundle.messages[0]["content"]
                self.assertIn("[serial_transmitter]", system)
                self.assertNotIn("[two_entry_fifo]", system)
                self.assertIn("ready_valid", bundle.conditional_rule_pack_ids)

    def test_task_structure_survives_modulo_counter_and_fsm_features(self):
        for specialist, requirement in (
            ("serial_transmitter", "Implement a serial transmitter."),
            ("handshake_timeout",
             "Complete when the next elapsed value would equal timeout_limit."),
        ):
            prompt = (
                "On rising edge of clk, implement a finite state machine "
                "with a counter that wraps modulo 8. " + requirement
            )
            for repairing in (False, True):
                with self.subTest(specialist=specialist, repairing=repairing):
                    bundle = self.bundle(prompt, repairing=repairing)
                    self.assertIn(specialist, bundle.conditional_rule_pack_ids)
                    self.assertIn("[" + specialist + "]", bundle.messages[0]["content"])
                    self.assertGreater(len(bundle.conditional_rule_pack_ids), 2)
                    self.assertIn("[sequential_base]", bundle.messages[0]["content"])

    def test_plain_handshake_does_not_imply_two_entry_fifo(self):
        bundle = self.bundle(
            "On rising edge of clk, accept data on a valid ready handshake."
        )
        self.assertNotIn("two_entry_fifo", bundle.conditional_rule_pack_ids)
        self.assertIn("ready_valid", bundle.conditional_rule_pack_ids)
        self.assertNotIn("fsm_handshake", bundle.conditional_rule_pack_ids)

    def test_unsigned_port_default_does_not_load_arithmetic_guidance(self):
        for declaration in (
            "All ports are unsigned bit vectors unless explicitly stated otherwise.",
            "All ports are unsigned bit vectors unless signed interpretation is explicitly stated.",
            "All ports are unsigned bit vectors unless signed interpretation is explicitly stated. Hold data.",
            "All input and output ports are unsigned unless otherwise specified.",
            "Ports are unsigned by default.",
            "Ports default to unsigned.\r\n",
        ):
            prompt = (
                "Implement a serial transmitter. On rising edge of clk, "
                "accept start while idle regardless of pause. While busy, "
                "pause holds the captured word and bit index.\n" + declaration
            )
            for repairing in (False, True):
                with self.subTest(declaration=declaration, repairing=repairing):
                    bundle = self.bundle(prompt, repairing=repairing)
                    self.assertIn("serial_transmitter", bundle.conditional_rule_pack_ids)
                    self.assertNotIn("arithmetic_signedness", bundle.conditional_rule_pack_ids)
                    self.assertNotIn("[arithmetic_signedness]", bundle.messages[0]["content"])
                    self.assertIn(prompt, bundle.messages[-1]["content"])

    def test_explicit_arithmetic_still_routes_with_unsigned_port_default(self):
        for requirement in (
            "Compare the unsigned operands and output the greater value.",
            "Add the unsigned operands and report overflow.",
            "Shift signed data right arithmetically.",
            "Zero-extend each operand before addition.",
            "Truncate the result to the specified operand width.",
            "Increment the epoch modulo 16.",
        ):
            prompt = (
                "On rising edge of clk, " + requirement + "\n"
                "All ports are unsigned bit vectors unless explicitly stated otherwise."
            )
            for repairing in (False, True):
                with self.subTest(requirement=requirement, repairing=repairing):
                    bundle = self.bundle(prompt, repairing=repairing)
                    self.assertIn("arithmetic_signedness", bundle.conditional_rule_pack_ids)
                    self.assertIn("[arithmetic_signedness]", bundle.messages[0]["content"])

    def test_unsigned_behavior_in_same_sentence_is_not_discarded(self):
        prompt = (
            "All ports are unsigned bit vectors unless explicitly stated otherwise; "
            "compare the operands on each clock edge."
        )
        for repairing in (False, True):
            with self.subTest(repairing=repairing):
                bundle = self.bundle(prompt, repairing=repairing)
                self.assertIn("arithmetic_signedness", bundle.conditional_rule_pack_ids)

    def test_explicit_fifo_still_receives_fifo_guidance(self):
        bundle = self.bundle(
            "On rising edge of clk, implement a two-entry ready/valid FIFO. "
            "Hold full data under backpressure."
        )
        self.assertIn("two_entry_fifo", bundle.conditional_rule_pack_ids)
        self.assertIn("[two_entry_fifo]", bundle.messages[0]["content"])

    def test_default_exceptions_are_not_positive_arithmetic_requirements(self):
        prompt = "On each clock edge hold the last received word.\n" + self.DEFAULTS
        for repairing in (False, True):
            with self.subTest(repairing=repairing):
                bundle = self.bundle(prompt, repairing=repairing)
                self.assertNotIn("signed_arithmetic", bundle.conditional_rule_pack_ids)
                self.assertNotIn("saturating_arithmetic", bundle.conditional_rule_pack_ids)
                self.assertIn("modulo_arithmetic", bundle.conditional_rule_pack_ids)
                self.assertIn(prompt, bundle.messages[-1]["content"])
        problem = decompose_problem(prompt, INTERFACE)
        for feature in ("signed_arithmetic", "saturating_arithmetic"):
            # A stale feature label must not turn an exception into evidence.
            problem["retrieval_features"] = [feature]
            self.assertEqual(self.guidance(problem, feature), [])

    def test_explicit_numeric_behavior_survives_default_exception_filter(self):
        for feature, requirement in (
            ("signed_arithmetic", "Interpret x as a signed value and compare it to zero."),
            ("saturating_arithmetic", "Saturate the sum at the largest representable value."),
            ("saturating_arithmetic", "Clamp the result unless bypass is asserted."),
        ):
            # Two default statements precede the actual requirement; masking
            # must not attribute it to either default or move its source span.
            prompt = self.DEFAULTS + "\n" + requirement
            for repairing in (False, True):
                with self.subTest(feature=feature, repairing=repairing):
                    self.assertIn(feature, self.bundle(
                        prompt, repairing=repairing).conditional_rule_pack_ids)
            problem = decompose_problem(prompt, INTERFACE)
            self.assertEqual(self.guidance(problem, feature)[0]["applies_to_requirement_ids"],
                             ["R3"])
            row = problem["requirements"][2]
            self.assertEqual(prompt[row["source_span"]["start"]:row["source_span"]["end"]],
                             requirement)

    def test_exception_wording_and_following_requirement_remain_separate(self):
        for qualifier in ("specified", "explicitly stated", "stated", "explicitly specified"):
            for feature, mention, requirement in (
                ("signed_arithmetic", "signed interpretation", "Use signed comparison."),
                ("saturating_arithmetic", "saturation", "Saturate the output."),
            ):
                # A document convention supplies the scope. A bare default
                # mode may instead be selected per request and must be kept.
                prefix = ("All ports are unsigned bit vectors " if feature == "signed_arithmetic"
                          else "Arithmetic stored in a W-bit quantity wraps modulo 2^W ")
                prefix += f"unless {mention} is {qualifier}. "
                with self.subTest(qualifier=qualifier, feature=feature):
                    self.assertNotIn(feature, decompose_problem(prefix, "")["retrieval_features"])
                    self.assertIn(feature, decompose_problem(
                        prefix + requirement, "")["retrieval_features"])

    def test_runtime_mode_exceptions_are_not_masked_as_document_defaults(self):
        for feature, text in (
            ("signed_arithmetic", "Treat data as unsigned unless signed interpretation is required by mode."),
            ("saturating_arithmetic", "Wrap unless saturation is specified by the mode input."),
            ("saturating_arithmetic", "Wrap unless saturation is enabled."),
            ("saturating_arithmetic", "Each request carries an overflow-mode bit that specifies "
             "the operation for that request. Wrap the result unless saturation is specified."),
            ("signed_arithmetic", "An instruction flag specifies how to interpret operand data "
             "for that instruction. Use unsigned interpretation unless signed interpretation is specified."),
            ("saturating_arithmetic", "Use the default mode unless saturation is specified."),
            ("saturating_arithmetic", "The request mode specifies the overflow operation. "
             "Arithmetic stored in a W-bit quantity wraps modulo 2^W unless saturation is specified."),
            ("signed_arithmetic", "An instruction flag specifies how to interpret operand data.\n"
             "All ports are unsigned bit vectors unless signed interpretation is specified."),
        ):
            with self.subTest(text=text):
                self.assertIn(feature, decompose_problem(text, "")["retrieval_features"])
                for repairing in (False, True):
                    self.assertIn(feature, self.bundle(text, repairing=repairing).conditional_rule_pack_ids)

    def test_wrapped_document_conventions_keep_the_same_features_and_binding(self):
        for text in (
            self.DEFAULTS,
            "Implement a clocked receiver. " + self.DEFAULTS,
            self.DEFAULTS.replace("signed interpretation", "signed\ninterpretation"),
            self.DEFAULTS.replace("saturation or", "saturation\nor"),
        ):
            with self.subTest(text=text):
                problem = decompose_problem(text, INTERFACE)
                self.assertNotIn("signed_arithmetic", problem["retrieval_features"])
                self.assertNotIn("saturating_arithmetic", problem["retrieval_features"])
                self.assertIn("modulo_arithmetic", problem["retrieval_features"])
                for feature in ("signed_arithmetic", "saturating_arithmetic"):
                    problem["retrieval_features"] = [feature]
                    self.assertEqual(self.guidance(problem, feature), [])

    def test_runtime_exception_retains_carry_loss_check(self):
        code = ("module TopModule(input [7:0] a,b, output y); "
                "assign y = (a + b > 8'hff); endmodule")
        prompt = ("Each request carries an overflow-mode bit that specifies the operation "
                  "for that request. Wrap the result unless saturation is specified.")
        problem = decompose_problem(prompt, code)
        self.assertEqual(check_saturating_add_width(
            code, "TopModule", problem["retrieval_features"]).status, "failed")
        self.assertEqual(self.guidance(problem, "saturating_arithmetic")[0]
                         ["applies_to_requirement_ids"], ["R2"])

    def test_denied_capture_does_not_supply_design_evidence(self):
        prompt = ("Do not repeatedly sample one rx bit, MSB first; "
                  "load the complete parallel word on start instead.")
        problem = decompose_problem(prompt, INTERFACE)
        problem["retrieval_features"] = ["serial_capture"]
        self.assertEqual(self.guidance(problem, "serial_capture"), [])

    def test_single_bit_append_reaches_prompt_and_requirement_binding(self):
        prompt = ("Sample one bit from rx on each rising edge and append it to the pending word. "
                  "Publish after W samples, most significant bit first.")
        problem = decompose_problem(prompt, INTERFACE)
        self.assertEqual(self.guidance(problem, "serial_capture")[0]
                         ["applies_to_requirement_ids"], ["R1"])
        for repairing in (False, True):
            self.assertIn("serial_capture", self.bundle(prompt, repairing=repairing).conditional_rule_pack_ids)

    def test_saturation_check_requires_actual_saturation_not_default_exception(self):
        code = ("module TopModule(input [7:0] a,b, output y); "
                "assign y = (a + b > 8'hff); endmodule")
        default = decompose_problem(self.DEFAULTS, code)["retrieval_features"]
        explicit = decompose_problem(
            self.DEFAULTS + "\nImplement saturating addition.", code)["retrieval_features"]
        self.assertIsNone(check_saturating_add_width(code, "TopModule", default))
        self.assertEqual(check_saturating_add_width(code, "TopModule", explicit).status, "failed")

    def test_ordered_capture_reaches_both_model_prompts(self):
        prompt = ("Each observed falling input-clock transition captures one rx bit, MSB first. "
                  "Publish the assembled word on its final bit.\n" + self.DEFAULTS)
        for repairing in (False, True):
            with self.subTest(repairing=repairing):
                bundle = self.bundle(prompt, repairing=repairing)
                self.assertIn("serial_capture", bundle.conditional_rule_pack_ids)
                self.assertIn("[serial_capture]", bundle.messages[0]["content"])
                self.assertIn(prompt, bundle.messages[-1]["content"])
                self.assertNotIn("saturating_arithmetic", bundle.conditional_rule_pack_ids)
        self.assertEqual(self.guidance(decompose_problem(prompt, INTERFACE),
                                       "serial_capture")[0]["applies_to_requirement_ids"],
                         ["R1"])
