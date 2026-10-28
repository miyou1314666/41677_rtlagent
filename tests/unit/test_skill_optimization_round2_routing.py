"""Requirement-driven route and dependency controls for the second Skill revision."""

import unittest

from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


class SecondSkillRevisionRoutingTests(unittest.TestCase):
    def selection(self, prompt, phase="generation", interface=None):
        interface = interface or "module TopModule(input clk, output y);"
        problem = decompose_problem(prompt, interface)
        return RuntimeSkillCatalog().retrieve(problem["retrieval_features"], phase=phase)

    def ids(self, prompt, phase="generation", interface=None):
        return {r.metadata.id for r in self.selection(prompt, phase, interface).rules}

    def test_retained_sample_windows_load_history_and_shared_indices(self):
        for count in (1, 7, 11, 19):
            for phase in ("generation", "repair"):
                with self.subTest(count=count, phase=phase):
                    ids = self.ids(
                        f"On each clock edge maintain the most recent {count} accepted "
                        "eleven-bit samples and compute the sum of the new window.", phase)
                    self.assertTrue({"sample_history", "bounded_storage_index", "sequential_base"} <= ids)
                    self.assertNotIn("fifo_storage", ids)

    def test_fir_history_is_separate_from_combinational_dot_products(self):
        for phase in ("generation", "repair"):
            for description in ("FIR", "finite impulse response"):
                with self.subTest(phase=phase, description=description):
                    ids = self.ids(f"Implement a {description} stream transform. On each "
                                   "clock accept a sample and compute from new tap history.", phase)
                    self.assertIn("sample_history", ids)
            ids = self.ids("Implement a combinational FIR dot product over supplied tap inputs.",
                           phase, "module TopModule(input [8:0] a, output [17:0] y);")
            self.assertNotIn("sample_history", ids)

    def test_unrelated_and_negated_windows_do_not_create_sample_storage(self):
        for text in ("Implement a RAM with seven addressed locations.",
                     "Implement a clocked register. Do not maintain the last seven samples.",
                     "Display the time window on a counter; no sample history is needed."):
            with self.subTest(text=text):
                ids = self.ids(text)
                self.assertNotIn("sample_history", ids)
                self.assertNotIn("bounded_storage_index", ids)

    def test_fifo_dependency_is_loaded_once_and_drops_with_its_only_consumer(self):
        selection = self.selection("Implement a clocked FIFO with capacity seven.")
        metadata = selection.audit(selection.roots)
        source = next(r for r in metadata["sources"] if r["id"] == "bounded_storage_index")
        self.assertEqual(source["relevance"], "dependency")
        required, optional = selection.project()
        ids = [key for key, _ in (*required, *optional)]
        self.assertEqual(ids.count("bounded_storage_index"), 1)
        required, optional = selection.project(())
        self.assertNotIn("bounded_storage_index", {key for key, _ in (*required, *optional)})

    def test_shared_dependency_survives_another_matching_root(self):
        selection = self.selection("On each clock maintain the last seven samples and a FIFO.")
        roots = tuple(key for key in selection.roots if key != "fifo_storage")
        required, optional = selection.project(roots)
        ids = [key for key, _ in (*required, *optional)]
        self.assertEqual(ids.count("bounded_storage_index"), 1)
        self.assertNotIn("fifo_storage", ids)

    def test_serial_input_capture_uses_mapping_in_both_model_stages(self):
        for text in ("Capture an eleven-bit serial word, most significant bit first.",
                     "Receive a twelve-bit word from a serial input stream.",
                     "Implement a serial-to-parallel receiver."):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    self.assertIn("serial_capture", self.ids(text, phase))
                    self.assertNotIn("packing_mapping", self.ids(text, phase))
                    self.assertNotIn("bit_rotation", self.ids(text, phase))

    def test_parallel_capture_for_transmission_does_not_select_receiver_mapping(self):
        for text in ("Capture a parallel word and transmit serial bits.",
                     "Implement a serial transmitter. Capture the parallel input on start.",
                     "Implement a register. Do not capture an eleven-bit serial word."):
            with self.subTest(text=text):
                self.assertNotIn("serial_capture", self.ids(text))

    def test_ordered_bit_acquisition_without_protocol_keyword(self):
        for text in (
            "Each observed falling edge captures one rx bit, MSB first.",
            "Observed rising transitions capture 15 data bits LSB first, then skip an ACK slot.",
            "Sample a payload bit in most significant bit-first order on each enabled edge.",
            "Receive single input bits least significant bit first into the pending word.",
            "On each observed rising edge capture one rx bit, most-significant-bit first.",
            "Receive W data bits LSB first and publish the complete word.",
            "Sample one bit from rx on each rising edge and append it to the pending word.",
            "Receive a data bit and append that bit to the partial word.",
            "While not busy, sample one rx bit, MSB first.",
            "Capture one rx bit, MSB first, and in parallel update the status counter.",
        ):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    self.assertIn("serial_capture", self.ids(text, phase))

    def test_capture_order_must_describe_the_same_positive_acquisition(self):
        for text in (
            "Capture a parallel word and transmit its bits MSB first.",
            "Capture 8 parallel bits MSB first.",
            "Capture 8 simultaneous bits LSB first.",
            "Do not capture one rx bit, MSB first.",
            "Sample one status bit. Transmit a separate word LSB first.",
            "Capture one event bit; a separate encoder runs MSB first.",
            "Capture one rx bit, but transmit one tx bit LSB first.",
            "Detect the sequence 101 on one input bit and pulse match.",
            "Do not repeatedly sample one rx bit, MSB first; load the complete parallel word instead.",
            "Capturing one rx bit, MSB first, is not required. Load a complete parallel word instead.",
            "Capturing one rx bit, MSB first, is not needed. Load the complete word instead.",
            "Capture 8 bits MSB first in parallel on one clock edge; all inputs are sampled simultaneously.",
            "In parallel, capture eight data bits MSB first.",
            "Capture parallel bits MSB first.",
            "Never continuously receive W data bits LSB first.",
            "Sample one bit from rx. Append the separate input byte to the pending word.",
            "Sample one bit from rx and append a parallel byte to the pending word.",
            "Do not repeatedly sample one bit from rx and append it to the pending word.",
        ):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    self.assertNotIn("serial_capture", self.ids(text, phase))

    def test_integer_numeric_modes_use_the_same_division_rule(self):
        for text in ("Implement a thirteen-bit unsigned division engine.",
                     "Implement a signed integer divider producing quotient and remainder.",
                     "Implement integer division with a mode selecting signed or unsigned."):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    ids = self.ids(text, phase)
                    self.assertTrue({"integer_division", "arithmetic_signedness"} <= ids)

    def test_clock_division_and_fixed_scaling_do_not_load_integer_engine_rules(self):
        for text in ("Implement a clock divider using an unsigned counter.",
                     "Scale a signed value by dividing it by 2^5 with floor rounding.",
                     "Implement a mux. Do not implement an integer divider."):
            with self.subTest(text=text):
                self.assertNotIn("integer_division", self.ids(text))

    def test_nearest_even_is_separate_from_other_signed_math(self):
        for text in ("Scale a signed value by 2^5, rounding nearest, ties to even.",
                     "Scale an unsigned value using nearest-even rounding."):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    self.assertIn("nearest_even_rounding", self.ids(text, phase))
        for text in ("Compute a signed product and arithmetic right shift, rounding floor.",
                     "Compute a signed sum. Do not use nearest-even rounding."):
            self.assertNotIn("nearest_even_rounding", self.ids(text))

    def test_explicit_arbitration_nouns_select_the_existing_rule(self):
        for text in ("Perform arbitration between the nonempty channels.",
                     "Implement an arbiter with an ordered cursor.",
                     "Scan cyclically from the cursor and select the first requesting channel."):
            for phase in ("generation", "repair"):
                with self.subTest(text=text, phase=phase):
                    self.assertIn("arbitration", self.ids(text, phase))
        for text in ("Scan cyclically through RAM to compute a checksum.",
                     "Implement a mux without arbitration."):
            self.assertNotIn("arbitration", self.ids(text))


if __name__ == "__main__":
    unittest.main()
