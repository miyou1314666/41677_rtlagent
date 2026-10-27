"""Task guidance survives helper features without model or EDA calls."""

import unittest

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


INTERFACE = (
    "module TopModule(input clk, input valid, input ready, "
    "input [7:0] data, output reg tx);"
)


class CombinedSkillRoutingTests(unittest.TestCase):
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
