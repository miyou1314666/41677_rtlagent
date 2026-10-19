"""Declaration repair preserves logic and refuses unsupported diagnoses/scopes."""

import hashlib
import unittest

from agent.context.prompts import build_messages
from agent.tools.repair.declarations import repair_declarations
from agent.tools.repair.literals import repair_negative_decimal_literals
from agent.tools.rtl import module_ports
from agent.verification.repair import (repair_candidate_declarations,
                                       repair_candidate_literals)


MISSING = "module Top(input clk, input [7:0] d, output [7:0] q);\n always @(posedge clk) q <= d;\nendmodule\n"
DIAGNOSTIC = "ERROR: [VRFC 10-1280] procedural assignment to a non-register q is not permitted"
DUPLICATE = "ERROR: [VRFC 10-9336] redeclaration of ANSI port 'q' is not allowed"


class DeclarationRepairTests(unittest.TestCase):
    def test_invalid_negative_decimal_literals_are_repaired_together(self):
        source = ("module Top; logic signed [7:0] y;\n"
                  "always_comb begin\n"
                  "  if (y < 8'd-128) y = 16'sd-128;\n"
                  "  // keep 8'd-128 in this comment\n"
                  "end\nendmodule\n")
        result = repair_negative_decimal_literals(source)
        self.assertIn("if (y < -9'sd128) y = -16'sd128;", result.source)
        self.assertIn("// keep 8'd-128 in this comment", result.source)
        self.assertEqual(len(result.edits), 2)
        self.assertIsNone(repair_negative_decimal_literals(result.source).source)

    def test_literal_wrapper_requires_bound_source_failure_and_source_hash(self):
        source = "module Top; logic signed [7:0] y = 8'd-128; endmodule\n"
        observation = {
            'status': 'failed',
            'candidate_hash': 'sha256:' + hashlib.sha256(source.encode()).hexdigest(),
            'cause': {'owner': 'candidate', 'actionable': True, 'retryable': True},
            'gates': [{'name': 'slang', 'status': 'failed',
                       'diagnostic_code': 'DiagCode(ExpectedToken)'}],
        }
        repaired = repair_candidate_literals(source, observation)
        self.assertIn("-9'sd128", repaired.source)
        legacy = {**observation, 'gates': [{
            'name': 'legacy_source_syntax', 'status': 'failed',
            'diagnostic_code': 'FODEX-STATIC-NEGATIVE-LITERAL-001'}]}
        self.assertIn("-9'sd128", repair_candidate_literals(source, legacy).source)
        for change in ({'status': 'unknown'}, {'candidate_hash': 'sha256:wrong'},
                       {'cause': {'owner': 'tool', 'actionable': True,
                                  'retryable': True}},
                       {'gates': [{'name': 'interface', 'status': 'failed',
                                   'diagnostic_code': 'OTHER'}]}):
            with self.subTest(change=change):
                self.assertIsNone(repair_candidate_literals(
                    source, {**observation, **change}).source)

    def repair(self, source=MISSING, diagnostic=DIAGNOSTIC):
        return repair_declarations(source, diagnostic, top='Top')

    def test_missing_reg_changes_only_the_output_type(self):
        result = self.repair()
        self.assertEqual(result.source, MISSING.replace('output ', 'output reg '))
        self.assertEqual(module_ports(MISSING, 'Top'), module_ports(result.source, 'Top'))
        self.assertEqual(len(result.edits), 1)

    def test_explicit_wire_is_replaced_without_changing_signed_range(self):
        source = MISSING.replace('output [7:0]', 'output wire signed [0:7]')
        self.assertEqual(self.repair(source).source, source.replace('output wire', 'output reg'))

    def test_compatible_redeclaration_moves_the_variable_type_into_header(self):
        source = MISSING.replace(' always', ' reg [7:0] q;\n always')
        result = self.repair(source, DUPLICATE)
        self.assertIn('output reg [7:0] q', result.source)
        self.assertNotIn(' reg [7:0] q;', result.source)
        self.assertIn('always @(posedge clk) q <= d;', result.source)
        self.assertEqual(len(result.edits), 2)

    def test_existing_header_variable_only_removes_redundant_body_declaration(self):
        source = MISSING.replace('output ', 'output reg ').replace(' always', ' reg [7:0] q;\n always')
        result = self.repair(source, DUPLICATE)
        self.assertEqual(len(result.edits), 1)
        self.assertEqual(result.source.count('output reg'), 1)

    def test_comments_strings_and_other_modules_are_preserved(self):
        source = ('// output q\n' + MISSING.replace(' always',
                  ' reg /* keep this */ [7:0] q;\n localparam NOTE="output q";\n always')
                  + MISSING.replace('module Top', 'module Helper'))
        result = self.repair(source, DUPLICATE)
        self.assertIsNotNone(result.source)
        self.assertIn('/* keep this */', result.source)
        self.assertIn('localparam NOTE="output q";', result.source)
        self.assertTrue(result.source.endswith(MISSING.replace('module Top', 'module Helper')))

    def test_multiple_named_outputs_are_repaired_together(self):
        source = MISSING.replace('output [7:0] q', 'output [7:0] q, output r').replace(
            'q <= d;', 'begin q <= d; r <= d[0]; end')
        result = self.repair(source, DIAGNOSTIC + '\n' + DIAGNOSTIC.replace(' q ', ' r '))
        self.assertIn('output reg [7:0] q, output reg r', result.source)

    def test_declared_wire_reading_q_is_not_a_redeclaration(self):
        source = MISSING.replace(' always', " wire [8:0] next_q = {1'b0,q} + 1;\n always")
        self.assertEqual(self.repair(source).source, source.replace('output ', 'output reg '))

    def test_second_application_does_not_create_a_new_candidate(self):
        result = self.repair()
        self.assertIsNone(self.repair(result.source).source)

    def test_unsupported_constructs_are_unchanged(self):
        variants = [
            MISSING.replace('output [7:0] q', 'output [7:0] q, r'),
            MISSING.replace(' always', ' wire [7:0] q;\n always'),
            MISSING.replace(' always', ' reg signed [7:0] q;\n always'),
            MISSING.replace(' always', ' reg [0:7] q;\n always'),
            MISSING.replace(' always', ' reg [7:0] q = 0;\n always'),
            MISSING.replace(' always', ' reg [7:0] q, x;\n always'),
            MISSING.replace(' always', ' assign q = d;\n always'),
            MISSING.replace(' always', ' function f; f=0; endfunction\n always'),
            MISSING.replace(' always', ' generate if(1) begin end endgenerate\n always'),
            MISSING.replace('[7:0]', '[WIDTH-1:0]'),
            '`define X 1\n' + MISSING,
            MISSING + MISSING,
            MISSING.replace('always @(posedge clk) q <= d;', 'always @(posedge clk) begin end'),
        ]
        for source in variants:
            with self.subTest(source=source):
                self.assertIsNone(self.repair(source).source)

    def test_other_diagnostics_or_targets_do_not_trigger(self):
        for diagnostic in ('', DIAGNOSTIC.replace('ERROR:', 'WARNING:'),
                           DIAGNOSTIC.replace('10-1280', '10-4982'),
                           DIAGNOSTIC.replace(' q ', ' d '), DUPLICATE):
            with self.subTest(diagnostic=diagnostic):
                self.assertIsNone(self.repair(diagnostic=diagnostic).source)

    def test_verification_wrapper_requires_candidate_owner_stage_and_source_hash(self):
        observation = {'outcome': 'failed',
                       'candidate_hash': 'sha256:' + hashlib.sha256(MISSING.encode()).hexdigest(),
                       'cause': {'owner': 'candidate', 'actionable': True, 'retryable': True},
                       'stages': [{'name': 'compile', 'outcome': 'failed'}],
                       'diagnostic': {'summary': DIAGNOSTIC}}
        self.assertIsNotNone(repair_candidate_declarations(MISSING, observation, top='Top').source)
        changes = [{'outcome': 'unknown'}, {'candidate_hash': 'sha256:wrong'},
                   {'cause': {'owner': 'testbench', 'actionable': True, 'retryable': True}},
                   {'cause': {'owner': 'candidate', 'actionable': False, 'retryable': True}},
                   {'stages': [{'name': 'simulate', 'outcome': 'failed'}]}]
        for change in changes:
            with self.subTest(change=change):
                self.assertIsNone(repair_candidate_declarations(
                    MISSING, {**observation, **change}, top='Top').source)

    def test_small_source_output_policy_is_measured_and_keeps_the_full_parent(self):
        bundle = build_messages('clocked register', '', MISSING, '', 20000,
                                repair_response=True, repair_full_source=True)
        self.assertIn('ONLY one complete verilog code fence', bundle.messages[0]['content'])
        self.assertIn(MISSING, bundle.messages[1]['content'])
        self.assertIn('output_format', [s['name'] for s in bundle.manifest['sections']])
        self.assertIn('Do not return a diff, prose or a testbench.',
                      bundle.messages[0]['content'])
        self.assertEqual(bundle.messages[1]['content'].count(MISSING), 1)
        with self.assertRaises(ValueError):
            build_messages('register', '', '', '', 20000, repair_full_source=True)
