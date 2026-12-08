"""Problem interfaces keep their declared top and use the shared port reader."""

import unittest

from agent.solver.stages import decompose_problem


class ProblemInterfaceTests(unittest.TestCase):
    HELPER = "module Helper(input a, output y); assign y = a; endmodule\n"
    PARAMETERIZED = (
        "module TopModule #(parameter W=8)(input [W-1:0] a, output y);\n"
        "assign y = |a; endmodule\n")

    def test_named_complex_top_never_falls_back_to_parseable_helper(self):
        for declarations in (self.PARAMETERIZED + self.HELPER,
                             self.HELPER + self.PARAMETERIZED):
            with self.subTest(declarations=declarations):
                problem = decompose_problem(
                    "Implement a module named TopModule.\n" + declarations, "")
                self.assertEqual(problem["design_top"]["name"], "TopModule")
                self.assertEqual(problem["ports"], [])
                self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")

    def test_first_declared_complex_top_is_not_selected_by_parseability(self):
        for prompt, interface in ((self.PARAMETERIZED + self.HELPER, ""),
                                  ("Implement the supplied interface.",
                                   self.PARAMETERIZED + self.HELPER)):
            with self.subTest(interface=interface):
                problem = decompose_problem(prompt, interface)
                self.assertEqual(problem["design_top"]["name"], "TopModule")
                self.assertEqual(problem["ports"], [])
                self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")

    def test_absent_named_top_does_not_take_a_helpers_interface(self):
        problem = decompose_problem(
            "Implement a module named TopModule.\n" + self.HELPER, "")
        self.assertEqual(problem["design_top"]["name"], "TopModule")
        self.assertEqual(problem["ports"], [])
        self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")

    def test_named_supported_top_wins_over_a_helper_declared_first(self):
        problem = decompose_problem(
            "Implement a module named TopModule.\n" + self.HELPER
            + "module TopModule(input [3:0] data, output ready); endmodule\n", "")
        self.assertEqual(problem["design_top"]["name"], "TopModule")
        self.assertEqual([port["name"] for port in problem["ports"]], ["data", "ready"])
        self.assertEqual(problem["port_list"]["completeness"], "complete")

    def test_supported_nonansi_ports_preserve_signedness_and_range_order(self):
        interface = ("module TopModule(a, y);\n"
                     "input signed [0:7] a;\n"
                     "output reg [3:0] y;\n"
                     "endmodule\n")
        problem = decompose_problem("Implement the supplied interface.", interface)
        self.assertEqual(problem["design_top"]["name"], "TopModule")
        self.assertEqual(problem["ports"], [
            {"name": "a", "direction": "input", "width": "[0:7]", "signed": True,
             "role": "data", "basis": "explicit"},
            {"name": "y", "direction": "output", "width": "[3:0]", "signed": False,
             "role": "data", "basis": "explicit"},
        ])
        self.assertEqual(problem["port_list"], {
            "completeness": "complete", "source": "interface",
            "basis": "interface_declaration_parser",
        })

    def test_lifetime_on_inline_module_is_not_its_name(self):
        for lifetime in ("automatic", "static"):
            with self.subTest(lifetime=lifetime):
                problem = decompose_problem(
                    f"Implement module {lifetime} Demo(input a, output y);", "")
                self.assertEqual(problem["design_top"]["name"], "Demo")
                self.assertEqual([port["name"] for port in problem["ports"]], ["a", "y"])
                self.assertEqual(problem["port_list"]["completeness"], "complete")

    def test_prose_module_word_cannot_become_the_first_declaration(self):
        problem = decompose_problem(
            "The module must preserve this interface.\n"
            "module Demo(input a, output y);", "")
        self.assertEqual(problem["design_top"]["name"], "Demo")
        self.assertEqual(problem["port_list"]["completeness"], "complete")

    def test_unnamed_instruction_uses_the_first_actual_declaration(self):
        for verb in ("Implement", "Design", "Write"):
            for article in ("a ", "the ", ""):
                with self.subTest(verb=verb, article=article):
                    problem = decompose_problem(
                        f"{verb} {article}module with the following interface.\n"
                        "module Demo(input a, output y);", "")
                    self.assertEqual(problem["design_top"]["name"], "Demo")
                    self.assertEqual(problem["port_list"]["completeness"], "complete")
        problem = decompose_problem("Implement a module with the following behavior.", "")
        self.assertIsNone(problem["design_top"]["name"])
        self.assertEqual(problem["status"], "blocked")

    def test_bare_name_requires_a_supported_naming_boundary(self):
        for suffix in (" with the specified behavior.", " that copies a to y.",
                       ".", ":", ";", ",", "", "(input a, output y);",
                       " #(parameter W=8)(input [W-1:0] a);"):
            with self.subTest(suffix=suffix):
                problem = decompose_problem("Implement the module Demo" + suffix, "")
                self.assertEqual(problem["design_top"]["name"], "Demo")
        problem = decompose_problem("Implement a module that copies a to y.", "")
        self.assertIsNone(problem["design_top"]["name"])
        self.assertEqual(problem["status"], "blocked")

    def test_named_or_quoted_top_takes_priority_over_weak_inference(self):
        for naming in ("Design the module named TopModule.",
                       'Write the module "TopModule" using the supplied interface.',
                       "Write the module 'TopModule' using the supplied interface.",
                       "Write the module `TopModule` using the supplied interface."):
            with self.subTest(naming=naming):
                problem = decompose_problem(
                    "Implement module Helper.\n" + naming + "\n" + self.HELPER
                    + self.PARAMETERIZED, "")
                self.assertEqual(problem["design_top"]["name"], "TopModule")
                self.assertEqual(problem["ports"], [])
                self.assertEqual(problem["port_list"]["completeness"], "unconfirmed")


if __name__ == "__main__":
    unittest.main()
