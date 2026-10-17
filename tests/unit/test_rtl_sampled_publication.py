"""First-sample publication must not register an old internal state copy."""

from pathlib import Path
import unittest

from agent.tools.rtl import check_mixed_output_drivers, check_same_edge_next_shadow


FIXTURE = (Path(__file__).resolve().parents[1] /
           "fixtures/ablation_judge_vivado/sampled_extrema_shadow_mutant.sv")
PROMPT = (
    "Use rising-edge updates. Reset has highest priority, followed by clear; "
    "either clears have_value, minimum, and maximum. The first valid sample when "
    "have_value is zero initializes both minimum and maximum and sets have_value. "
    "Later valid samples update unsigned extrema. Invalid edges hold all outputs.")


def continuous_owner(source):
    """Retain internal extrema as sole state owners and publish plain aliases."""
    source = source.replace("minimum <= 0;", "lo_state <= 0;")
    source = source.replace("maximum <= 0;", "hi_state <= 0;")
    source = source.replace("            minimum <= lo_state;\n", "")
    source = source.replace("            maximum <= hi_state;\n", "")
    return source.replace("endmodule", "assign minimum = lo_state;\n"
                          "assign maximum = hi_state;\nendmodule")


class SampledPublicationTests(unittest.TestCase):
    def check(self, source, prompt=PROMPT):
        return check_same_edge_next_shadow(source, prompt, "TopModule", ["sequential"])

    def test_existing_clocked_alias_owner_gets_one_concrete_repair_plan(self):
        source = continuous_owner(FIXTURE.read_text(encoding="utf-8"))
        source = source.replace("lo_state <= 0;", "lo_state <= 0; minimum <= 0;")
        source = source.replace("hi_state <= 0;", "hi_state <= 0; maximum <= 0;")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertIn("Keep `assign minimum = lo_state;`", result.summary)
        self.assertIn("Keep `assign maximum = hi_state;`", result.summary)
        self.assertIn("remove every procedural write", result.summary)
        self.assertNotIn("Remove every listed continuous", result.summary)

    def test_unowned_or_multiply_owned_alias_does_not_choose_the_retained_owner_plan(self):
        source = continuous_owner(FIXTURE.read_text(encoding="utf-8"))
        source = source.replace("lo_state <= 0;", "lo_state <= 0; minimum <= 0;")
        source = source.replace("hi_state <= 0;", "hi_state <= 0; maximum <= 0;")
        source = source.replace("endmodule", "always_ff @(posedge clk) begin "
                                "lo_state <= data; hi_state <= data; end\nendmodule")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertNotIn("Keep `assign minimum = lo_state;`", result.summary)

    def test_public_data_updates_do_not_force_a_single_stage_alias_plan(self):
        source = continuous_owner(FIXTURE.read_text(encoding="utf-8"))
        source = source.replace("lo_state <= 0;", "lo_state <= 0; minimum <= 0;")
        source = source.replace("hi_state <= 0;", "hi_state <= 0; maximum <= 0;")
        source = source.replace("            if (valid) begin", "            minimum <= lo_state;\n"
                                "            maximum <= hi_state;\n            if (valid) begin")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertNotIn("Keep `assign minimum = lo_state;`", result.summary)

    def test_reset_or_data_condition_does_not_masquerade_as_reset_only_writes(self):
        source = continuous_owner(FIXTURE.read_text(encoding="utf-8"))
        source = source.replace("lo_state <= 0;", "lo_state <= 0; minimum <= 0;")
        source = source.replace("hi_state <= 0;", "hi_state <= 0; maximum <= 0;")
        source = source.replace("if (rst)", "if (rst || valid)")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertNotIn("Keep `assign minimum = lo_state;`", result.summary)

    def test_first_sample_contract_rejects_arbitrarily_named_registered_output_copies(self):
        result = self.check(FIXTURE.read_text(encoding="utf-8"))
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-NBA-NEXT-SHADOW-001")
        self.assertIn("minimum", result.summary)
        self.assertIn("maximum", result.summary)

    def test_renamed_public_ports_and_shadow_names_are_not_special_cased(self):
        source = FIXTURE.read_text(encoding="utf-8")
        prompt = PROMPT
        for old, new in (("minimum", "low_out"), ("maximum", "high_out"),
                         ("lo_state", "store_a"), ("hi_state", "store_b")):
            source = source.replace(old, new)
            prompt = prompt.replace(old, new)
        self.assertEqual(self.check(source, prompt).status, "failed")

    def test_one_continuous_alias_or_direct_public_owner_is_preserved(self):
        source = FIXTURE.read_text(encoding="utf-8")
        self.assertEqual(self.check(continuous_owner(source)).status, "passed")
        direct = source.replace("    logic [7:0] lo_state, hi_state;\n", "")
        direct = direct.replace("            minimum <= lo_state;\n", "")
        direct = direct.replace("            maximum <= hi_state;\n", "")
        direct = direct.replace("lo_state", "minimum").replace("hi_state", "maximum")
        self.assertEqual(self.check(direct).status, "passed")

    def test_explicit_latency_or_unrelated_contract_is_not_reinterpreted(self):
        source = FIXTURE.read_text(encoding="utf-8")
        self.assertIsNone(self.check(source, PROMPT + " Required pipeline latency is one cycle."))
        result = self.check(source, "On each rising edge, expose the saved state.")
        self.assertEqual(result.status, "passed")

    def test_unknown_width_blocking_and_direct_initialization_shapes_are_deferred(self):
        source = FIXTURE.read_text(encoding="utf-8")
        for changed in (
                source.replace("[7:0] lo_state, hi_state", "[15:0] lo_state, hi_state"),
                source.replace("lo_state <=", "lo_state =").replace("hi_state <=", "hi_state ="),
                source.replace("lo_state <= data;", "lo_state <= data; minimum <= data;")
                      .replace("hi_state <= data;", "hi_state <= data; maximum <= data;")):
            with self.subTest(changed=changed):
                self.assertEqual(self.check(changed).status, "passed")

    def test_non_top_module_does_not_supply_a_shadow_publication_finding(self):
        bad = FIXTURE.read_text(encoding="utf-8")
        helper = bad.replace("module TopModule", "module Helper")
        self.assertEqual(self.check(continuous_owner(bad) + helper).status, "passed")


if __name__ == "__main__":
    unittest.main()
