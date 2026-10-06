"""Text-boundary regressions; no model, compiler or simulator is invoked."""

import unittest

from agent.tools.rtl import check_interface, check_standalone, code_tokens
from agent.solver.candidates import extract_rtl
from agent.verification.rtl import complete_module_text
from agent.verification.selftest import TestbenchError, parse_testbench
from tests.unit.test_selftest import TB, response


INTERFACE = "module TopModule(input a, output y);"


class LexicalBoundaryTests(unittest.TestCase):
    def test_documentation_words_are_not_host_operations(self):
        for note in ('$fopen', '`include "data.v"', 'DPI', '$system', '$readmemh'):
            with self.subTest(note=note):
                literal = note.replace('"', '\\"')
                code = (INTERFACE + f' localparam NOTE = "{literal}"; '
                        'assign y=a; endmodule')
                self.assertEqual(check_standalone(code).status, 'passed')

    def test_actual_operation_after_string_is_still_rejected(self):
        for operation in ('$fopen("file")', '$system("command")', '`include "x.v"'):
            with self.subTest(operation=operation):
                code = INTERFACE + ' localparam NOTE = "\\\" // not a comment"; ' + operation
                self.assertEqual(check_standalone(code).status, 'failed')

    def test_string_cannot_supply_missing_top_or_ports(self):
        code = 'module Other; initial $display("' + INTERFACE + '"); endmodule'
        self.assertEqual(check_interface(code, '', INTERFACE, 'TopModule').status, 'failed')
        code = ('module TopModule(input a, output [3:0] y); '
                'localparam NOTE = "' + INTERFACE + '"; endmodule')
        self.assertEqual(check_interface(code, '', INTERFACE, 'TopModule').status, 'failed')

    def test_comments_and_strings_do_not_change_module_balance(self):
        code = (INTERFACE + '\n localparam NOTE = "module Helper(); // endmodule";\n'
                ' assign y=a; /* module phantom; */ endmodule\n')
        self.assertTrue(complete_module_text(code))
        self.assertEqual(extract_rtl('```verilog\n' + code + '```'), code)
        incomplete = INTERFACE + ' localparam NOTE = "endmodule";'
        self.assertFalse(complete_module_text(incomplete))
        self.assertEqual(extract_rtl('```verilog\n' + incomplete + '\n```'), '')

    def test_escaped_identifiers_are_not_keywords_or_operations(self):
        code = (INTERFACE + '\n wire \\endmodule ; wire \\$fopen ; '
                'wire \\a//b ; assign y=a; endmodule')
        self.assertTrue(complete_module_text(code))
        self.assertEqual(check_standalone(code).status, 'passed')
        # A comment marker inside an escaped identifier must not swallow code.
        self.assertEqual(check_standalone(code + '\nwire \\a//b ; $fopen("x");').status,
                         'failed')

    def test_mask_preserves_offsets_and_line_endings(self):
        code = '/* module\r\n */ module Real; "\\\"//endmodule";\nendmodule'
        masked = code_tokens(code)
        self.assertEqual(len(masked), len(code))
        self.assertEqual([i for i, c in enumerate(masked) if c in '\r\n'],
                         [i for i, c in enumerate(code) if c in '\r\n'])
        self.assertEqual(masked.index('module Real'), code.index('module Real'))

    def test_testbench_messages_may_describe_code(self):
        source = TB.replace('low mismatch', 'module endmodule $fopen DPI // low mismatch')
        parsed, _ = parse_testbench(response(source=source), design_top='TopModule')
        self.assertEqual(parsed, source)

    def test_testbench_cannot_hide_required_constructs_in_strings(self):
        mutations = (
            TB.replace('TopModule dut (.a(a), .y(y));',
                       'initial $display("TopModule dut (.a(a), .y(y));");'),
            TB.replace('$finish;', '$display("$finish;");'),
            TB.replace('initial begin #100; $fatal(1, "watchdog"); end',
                       'initial $display("initial begin #100; $fatal(1); end");'),
            TB.replace('!==', '!=').replace('low mismatch', '!=='),
        )
        for source in mutations:
            with self.subTest(source=source), self.assertRaises(TestbenchError):
                parse_testbench(response(source=source), design_top='TopModule')


if __name__ == '__main__':
    unittest.main()
