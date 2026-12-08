"""Real pyslang checks, enabled only by FODEX_TEST_STATIC_PYTHON."""

import os
import json
import hashlib
from functools import partial
from pathlib import Path
import tempfile
import unittest

from agent.tools.slang import check_source
from agent.context.observation import compare_repair_progress, model_observation_view, model_repair_focus
from agent.context.prompts import build_messages
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult
from agent.verification.rtl import review_semantics
from tests.unit import test_runtime as runtime_fixtures


@unittest.skipUnless(os.environ.get("FODEX_TEST_STATIC_PYTHON"), "Real pyslang not configured")
class SlangToolTests(unittest.TestCase):
    def test_unsigned_shift_warning_reaches_review_for_different_widths_and_names(self):
        for width, operand, amount, output in ((7, "sample", "distance", "scaled"),
                                               (13, "value", "count", "out_word")):
            with self.subTest(width=width):
                interface = (f"module TopModule(input [{width - 1}:0] {operand}, "
                             f"input [2:0] {amount}, output [{width - 1}:0] {output});")
                source = interface + f"\nassign {output} = {operand} >>> {amount};\nendmodule\n"
                corrected = source.replace(f"{operand} >>>", f"$signed({operand}) >>>")
                prompt = (f"Implement {interface} Interpret {operand} as a two's-complement integer. "
                          f"Return floor({operand} / 2**{amount}), encoded in {width} bits.")
                checked = self.check(source)
                self.assertEqual(checked.status, "passed", checked.summary)
                records = [d for d in checked.evidence["diagnostics"]
                           if d["code"] == "DiagCode(UnsignedArithShift)"]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["severity"], "warning")
                harness = runtime_fixtures.RuntimeTests(methodName="runTest")
                self.addCleanup(harness.doCleanups)
                result, _, model, verified, _ = harness.run_solve(
                    [source, corrected], [ToolResult("passed", "DUT checks passed")] * 2,
                    prompt=prompt, interface=interface,
                    source_checker=partial(check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(verified, [source, corrected])
                self.assertEqual(len(model.contexts), 2)
                feedback = model.contexts[1][-1]["content"]
                self.assertIn(records[0]["message"], feedback)
                self.assertIn("Review guidance (UnsignedArithShift):", feedback)
                self.assertIn("intentional zero-fill unchanged", feedback)

    def test_intentional_zero_fill_can_return_unchanged_and_logical_shift_needs_no_review(self):
        interface = "module TopModule(input [8:0] payload, input [2:0] count, output [8:0] shifted);"
        prompt = f"Implement {interface} Shift payload right by count, filling vacated bits with zeros."
        for operator, expected_calls in ((">>>", 2), (">>", 1)):
            with self.subTest(operator=operator):
                source = interface + f"\nassign shifted = payload {operator} count;\nendmodule\n"
                harness = runtime_fixtures.RuntimeTests(methodName="runTest")
                self.addCleanup(harness.doCleanups)
                result, _, model, verified, _ = harness.run_solve(
                    [source] * expected_calls, [ToolResult("passed", "DUT checks passed")],
                    prompt=prompt, interface=interface,
                    source_checker=partial(check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
                self.assertEqual(len(model.contexts), expected_calls)
                self.assertEqual(result["selected_attempt"], 1)
                self.assertEqual(verified, [source])
                if operator == ">>>":
                    self.assertIn("return Current source unchanged", model.contexts[1][-1]["content"])

    def test_signed_operand_or_explicit_cast_needs_no_unsigned_shift_review(self):
        for declaration, expression in (("signed ", "payload"), ("", "$signed(payload)")):
            with self.subTest(declaration=declaration, expression=expression):
                interface = (f"module TopModule(input {declaration}[10:0] payload, "
                             "input [2:0] count, output [10:0] shifted);")
                source = interface + f"\nassign shifted = {expression} >>> count;\nendmodule\n"
                checked = self.check(source)
                self.assertEqual(checked.status, "passed", checked.summary)
                self.assertNotIn("DiagCode(UnsignedArithShift)",
                                 [d["code"] for d in checked.evidence["diagnostics"]])
                harness = runtime_fixtures.RuntimeTests(methodName="runTest")
                self.addCleanup(harness.doCleanups)
                result, _, model, verified, _ = harness.run_solve(
                    [source], [ToolResult("passed", "DUT checks passed")],
                    prompt=f"Implement {interface} Return floor(signed payload / 2**count).",
                    interface=interface,
                    source_checker=partial(check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(result["selected_attempt"], 1)
                self.assertEqual(verified, [source])

    def test_single_error_on_multi_statement_line_retains_native_pointer(self):
        source = ("module TopModule(input [7:0] a, input [8:0] b, output p, q);\n"
                  "assign p = a[8]; assign q = b[8];\nendmodule\n")
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        record = next(d for d in result.evidence["diagnostics"] if d["code"] == "DiagCode(IndexOOB)")
        text = self.feedback(source, result).messages[-1]["content"]
        self.assertIn(record["message"], text)
        self.assertIn(record["compiler_diagnostic"].split("\n", 1)[1], text)

    def test_long_native_block_is_shared_with_original_pointers(self):
        line = "assign y =" + " " * 600 + "a;"
        source = "module TopModule(input signed [8:0] a, output [3:0] y);\n" + line + "\nendmodule\n"
        result = self.check(source)
        self.assertEqual(result.status, "passed")
        records = result.evidence["diagnostics"]
        self.assertEqual({d["code"] for d in records},
                         {"DiagCode(SignConversion)", "DiagCode(WidthTruncate)"})
        text = self.feedback(source, result).messages[-1]["content"].split("## Slang warnings", 1)[1]
        self.assertEqual(text.count(line), 1)
        for record in records:
            self.assertIn(record["message"], text)
            self.assertIn(record["compiler_diagnostic"].split("\n", 1)[1], text)
        self.assertIn("Warning 1, Warning 2:", text)

    def test_literal_overflow_warning_reaches_runtime_review_after_verification(self):
        for literal, corrected in (("3'd8", "4'd8"), ("14'h8000", "14'h2000")):
            source = ("module TopModule(input a, output y);\n"
                      f"localparam VALUE = {literal};\n"
                      "assign y = a; endmodule\n")
            checked = self.check(source)
            self.assertEqual(checked.status, "passed", checked.summary)
            overflow = [d for d in checked.evidence["diagnostics"]
                        if d["code"] == "DiagCode(VectorLiteralOverflow)"]
            self.assertEqual(len(overflow), 1)
            self.assertEqual(overflow[0]["severity"], "warning")
            changed = source.replace(literal, corrected)
            for skills in (False, True):
                with self.subTest(literal=literal, skills=skills):
                    harness = runtime_fixtures.RuntimeTests(methodName="runTest")
                    self.addCleanup(harness.doCleanups)
                    result, _, model, verified, _ = harness.run_solve(
                        [source, changed],
                        [ToolResult("passed", "DUT checks passed"),
                         ToolResult("passed", "DUT checks passed")],
                        skills_enabled=skills,
                        source_checker=partial(
                            check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
                    self.assertEqual(result["selected_attempt"], 2)
                    self.assertEqual(verified, [source, changed])
                    self.assertEqual(len(model.contexts), 2)
                    self.assertIn("VectorLiteralOverflow", model.contexts[1][-1]["content"])
                    self.assertIn("return Current source unchanged", model.contexts[1][-1]["content"])

    def test_repeated_overflow_warnings_share_message_with_both_sites(self):
        source = ("module TopModule(input [1:0] p, q, output a, b);\n"
                  "assign a = p == 2'd4;\nassign b = q == 2'd4;\nendmodule\n")
        result = self.check(source)
        self.assertEqual(result.status, "passed")
        records = [d for d in result.evidence["diagnostics"]
                   if d["code"] == "DiagCode(VectorLiteralOverflow)"]
        self.assertEqual(len(records), 2)
        bundle = self.feedback(source, result, 100000)
        text = bundle.messages[-1]["content"].split("## Slang warnings", 1)[1]
        self.assertEqual(text.count(records[0]["message"]), 1)
        for index, record in enumerate(records, 1):
            code_line = record["compiler_diagnostic"].splitlines()[1]
            self.assertEqual(text.count(code_line), 1)
            self.assertIn(f"Warning {index}", text)
        for index, record in enumerate(records, 1):
            self.assertIn(f"Warning {index}:\n```text\n" + record["compiler_diagnostic"].split("\n", 1)[1], text)
        self.assertEqual(bundle.manifest["packing"]["slang_warnings_included"], 2)

    def test_always_comb_overlapping_drivers_are_errors(self):
        source = ("module TopModule(input [2:0] idx,input d,output logic [4:0] q);"
                  "always_comb q=0; always_comb q[idx]=d; endmodule")
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertTrue(any(d["code"] == "DiagCode(MultipleAlwaysAssigns)" and d["severity"] == "error"
                            for d in result.evidence["diagnostics"]))
        text = self.feedback(source, result).messages[-1]["content"]
        self.assertIn("MultipleAlwaysAssigns", text)
        self.assertIn("note:", text)

    def test_duplicate_declaration_and_part_select_are_errors(self):
        for source, diagnostic in (
            ("module TopModule; reg a; wire a; endmodule", "Redefinition"),
            ("module TopModule(input [3:0] a, output [6:0] y); assign y=a[6:0]; endmodule", "RangeOOB"),
        ):
            with self.subTest(diagnostic=diagnostic):
                result = self.check(source)
                self.assertEqual(result.status, "failed")
                self.assertTrue(any(d["code"] == f"DiagCode({diagnostic})" and d["severity"] == "error"
                                    for d in result.evidence["diagnostics"]))
                self.assertIn("error:", result.evidence["repair_errors"][0]["compiler_diagnostic"])

    def test_legal_scopes_ports_and_truncation_remain_accepted(self):
        for source in (
            "module TopModule(a,y); input a; output y; wire y; assign y=a; endmodule",
            "module TopModule(input a, output logic y); always_comb y=a; endmodule",
            "module TopModule; if(1) begin : x wire a; end if(1) begin : z wire a; end endmodule",
            "module TopModule(input [7:0] a, output [3:0] y); assign y=a; endmodule",
            "module TopModule(input [3:0] a, output logic [3:0] y); "
            "always_comb y[1:0]=a[1:0]; always_comb y[3:2]=a[3:2]; endmodule",
            "module TopModule(input [2:0] idx,input d,output logic [4:0] q); "
            "always_comb begin q=0; q[idx]=d; end endmodule",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.check(source).status, "passed")

    def test_semantic_guards_complete_existing_runtime_repair_chain(self):
        bcd_header = 'module TopModule(input logic [7:0] bcd, output logic [7:0] result);'
        shift_header = ('module TopModule(input logic [7:0] data, input logic [2:0] amount, '
                        'output logic [7:0] result);')
        gray_header = ('module TopModule(input logic clk, rst, '
                       'output logic [3:0] binary, gray);')
        gray_body = ('always_ff @(posedge clk) begin if(rst) begin binary<=0; gray<=0; end '
                     'else begin binary<=binary+1; gray<=binary^(binary>>1); end end')
        invalid_body = ("always_comb begin if(bcd[7:4]>9 || bcd[3:0]>9) begin "
                        "result=0; carry=1; end else begin carry=(bcd==8'h99); "
                        "result=bcd==8'h99 ? 8'h00 : bcd[3:0]==9 ? "
                        "{bcd[7:4]+4'd1,4'h0} : bcd+8'd1; end end")
        cases = (
            (bcd_header.replace('result);', 'result, output logic carry);'),
             invalid_body, invalid_body.replace('result=0; carry=1;', 'result=0; carry=0;'),
             'Implement a combinational BCD incrementer. Treat bcd[7:4] and bcd[3:0] '
             'as decimal tens and ones. 09 becomes 10. 99 becomes 00 with carry set. '
             'If either digit is greater than 9, output 00 and clear carry.',
             'bcd_increment_encoding'),
            (bcd_header, 'assign result=bcd+1;',
             "assign result=(bcd[7:4]>9 || bcd[3:0]>9 || bcd==8'h99) ? 8'h00 : "
             "bcd[3:0]==9 ? {bcd[7:4]+4'd1,4'h0} : bcd+8'd1;",
             'Implement a combinational BCD incrementer. Treat bcd[7:4] and bcd[3:0] '
             'as decimal tens and ones. 09 becomes 10. 99 becomes 00. Invalid digits produce 00.',
             'bcd_increment_encoding'),
            (shift_header, 'assign result=data>>>amount;',
             'assign result=$signed(data)>>>amount;',
             'Implement a combinational signed arithmetic right shift of data by amount.',
             'arithmetic_right_shift_signedness'),
            (gray_header, gray_body,
             'logic [3:0] next_binary; assign next_binary=binary+1; '
             + gray_body.replace('gray<=binary^(binary>>1)',
                                 'gray<=next_binary^(next_binary>>1)'),
             'On each rising clock edge increment binary and update gray to the reflected '
             'Gray encoding of the new binary value. Synchronous rst clears both outputs.',
             'gray_uses_new_binary'),
        )
        self.assert_runtime_cases(cases)

    def test_merged_stateful_guards_complete_runtime_repair_chain(self):
        self.assert_runtime_cases((
            ('module TopModule(input logic clk,d,output logic q);',
             'logic state; always @(posedge clk) state<=d; always @* state=d; assign q=~state;',
             'logic state; always @(posedge clk) state<=d; assign q=~state;',
             'Register input d on each rising clock edge; output q is the inverse of the stored bit.',
             'mixed_output_drivers'),
            ('module TopModule(input logic clk,start, input logic [2:0] max_retries, '
             'output logic [3:0] issued);',
             'always_ff @(posedge clk) begin if(start) issued<=1; '
             'else if(issued<=max_retries+1) issued<=issued+1; end',
             'always_ff @(posedge clk) begin if(start) issued<=1; '
             'else if(issued<=max_retries) issued<=issued+1; end',
             'Implement a retry controller. Allow 1 + max_retries attempts. '
             'issued counts all attempts including the initial attempt. '
             'Start initializes issued to one; each following clock can issue one more '
             'attempt until the allowance is exhausted.',
             'retry_attempt_bound'),
            ('module TopModule(input logic clk,rst,start,input logic [2:0] max_retries, '
             'output logic [2:0] held_limit);',
             'always_ff @(posedge clk) begin if(rst) held_limit<=0; '
             'else if(start) held_limit<=0; end',
             'always_ff @(posedge clk) begin if(rst) held_limit<=0; '
             'else if(start) held_limit<=max_retries; end',
             'Implement the limit register of a retry controller. Accepted start latches '
             'max_retries into held_limit for the active transaction. Synchronous rst clears it.',
             'retry_latched_limits'),
        ))

    def test_restored_teammate_checks_reach_existing_repair_chain(self):
        fixtures = Path(__file__).resolve().parents[1] / 'fixtures/ablation_judge_vivado'
        shift = (fixtures / 'dual_mode_shift_alias.sv').read_text(encoding='utf-8')
        timeout = (fixtures / 'timeout_zero_elapsed_clear_mutant.sv').read_text(encoding='utf-8')
        good_timeout = timeout.replace("success <= 1'b0;\n                    elapsed <= 8'b0;",
                                       "success <= 1'b0;\n                    elapsed <= elapsed;")
        accumulator = (fixtures / 'accumulator_widened_limit_mutant.sv').read_text(encoding='utf-8')
        cases = []
        for bad, good, prompt, gate in (
            (shift.replace('$signed(signed_data) >>> amount', '$signed(signed_data) >> amount'),
             shift, "Implement a purely combinational barrel shifter. Shift right logically with zero fill "
             "in logical mode, or shift right arithmetically by treating data as signed two's complement "
             "in arithmetic mode. When right is zero, shift left. Amount zero passes data unchanged.",
             'arithmetic_right_shift_signedness'),
            (timeout, good_timeout,
             "Implement a synchronous handshake timeout. Without ack, timeout_limit zero completes on "
             "the first busy edge. A nonzero next elapsed value is compared to timeout_limit. "
             "Retain elapsed and success after completion until next start or reset.",
             'handshake_timeout_progress'),
            (accumulator, accumulator.replace("9'h1FF", "9'h0FF"),
             "Implement an unsigned saturating accumulator with rising-edge updates. "
             "Addition clamps at 255 and subtraction at zero. Synchronous reset clears the outputs.",
             'saturating_add_width'),
        ):
            header, bad_body = bad.split(');', 1)
            good_body = good.split(');', 1)[1]
            cases.append((header + ');', bad_body.rsplit('endmodule', 1)[0],
                          good_body.rsplit('endmodule', 1)[0], prompt, gate))
        self.assert_runtime_cases(cases)

    def test_teammate_undeclared_retry_state_is_a_native_compiler_error(self):
        source = ('module TopModule(input logic clk, output logic busy); '
                  'always_ff @(posedge clk) begin if(current_attempts_used==0) busy<=1; end endmodule')
        result = self.check(source)
        self.assertEqual(result.status, 'failed')
        self.assertIn('current_attempts_used', str(result.evidence))
        self.assertEqual(review_semantics(source, 'Implement a retry controller.', 'TopModule',
                         features=['retry_controller'], source_result=result), (('slang', result),))

    def assert_runtime_cases(self, cases):
        for header, bad_body, good_body, prompt, gate in cases:
            for skills_enabled in (False, True):
                with self.subTest(gate=gate, skills_enabled=skills_enabled):
                    harness = runtime_fixtures.RuntimeTests(methodName='runTest')
                    self.addCleanup(harness.doCleanups)
                    bad = header + '\n' + bad_body + '\nendmodule\n'
                    good = header + '\n' + good_body + '\nendmodule\n'
                    result, output, model, verified, _ = harness.run_solve(
                        [bad, good], [ToolResult('passed', 'Injected verifier outcome')],
                        prompt=prompt, interface=header, skills_enabled=skills_enabled,
                        source_checker=partial(check_source,
                                               python=os.environ['FODEX_TEST_STATIC_PYTHON']))
                    self.assertEqual(result['selected_attempt'], 2)
                    self.assertEqual(verified, [good])
                    self.assertEqual(output.read('solution.v'), good)
                    observations = []
                    for index, source in ((1, bad), (2, good)):
                        path = output.root / f'runs/test/attempts/attempt_{index:03d}/observations/static.json'
                        observation = json.loads(path.read_text(encoding='utf-8'))
                        observations.append(observation)
                        self.assertIn(hashlib.sha256(source.encode()).hexdigest(),
                                      json.dumps(observation))
                    self.assertEqual(observations[0]['status'], 'failed')
                    self.assertEqual(observations[1]['status'], 'passed')
                    failed = next(item for item in observations[0]['gates'] if item['name'] == gate)
                    self.assertEqual(failed['status'], 'failed')
                    self.assertIn(failed['diagnostic_code'], model.contexts[1][-1]['content'])
                    self.assertIn(bad.strip(), model.contexts[1][-1]['content'])
                    self.assertIn(prompt, model.contexts[1][-1]['content'])

    def test_requirement_checks_follow_successful_native_compilation(self):
        cases = (
            ('module TopModule(input logic [7:0] bcd, output logic [7:0] result); '
             'assign result=bcd+1; endmodule',
             'Treat bcd[7:4] and bcd[3:0] as decimal digits. 09 becomes 10.',
             ['combinational'], 'bcd_increment_encoding'),
            ('module TopModule(input logic clk, output logic [3:0] binary, gray); '
             'always_ff @(posedge clk) begin binary<=binary+1; '
             'gray<=binary^(binary>>1); end endmodule',
             'Update gray to the reflected Gray encoding of the new binary value.',
             ['sequential'], 'gray_uses_new_binary'),
            ('module TopModule(input logic [7:0] data, input logic [2:0] amount, '
             'output logic [7:0] result); assign result=data>>>amount; endmodule',
             'Perform a signed arithmetic right shift.',
             ['arithmetic_signedness'], 'arithmetic_right_shift_signedness'),
        )
        for source, prompt, features, gate in cases:
            with self.subTest(gate=gate):
                native = self.check(source)
                self.assertEqual(native.status, 'passed', native.summary)
                checks = dict(review_semantics(source, prompt, 'TopModule',
                                             features=features, source_result=native))
                self.assertEqual(checks[gate].status, 'failed')

    def test_broken_source_does_not_receive_secondary_semantic_errors(self):
        source = ('module TopModule(input logic [7:0] bcd, output logic [7:0] result); '
                  'always_comb begin result=bcd+1; endmodule')
        native = self.check(source)
        self.assertEqual(native.status, 'failed')
        self.assertEqual(review_semantics(source,
                                         'Treat bcd[7:4] and bcd[3:0] as digits. 09 becomes 10.',
                                         'TopModule', features=['combinational'],
                                         source_result=native), (('slang', native),))

    def observation(self, source, result):
        return static_observation(
            "attempt_001", result.evidence["source_sha256"],
            ToolResult("passed", "source support checked"), None,
            semantic_results=(("slang", result),), source=source)

    def feedback(self, source, result, budget=100000):
        observation = self.observation(source, result)
        return build_messages("Implement the specified module.", "", source, "", budget,
                              repair_response=True, observation=observation)

    def check(self, code):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "solution.sv"
            source.write_bytes(code.encode("utf-8"))
            return check_source(source, top="TopModule", timeout=10,
                                python=os.environ["FODEX_TEST_STATIC_PYTHON"])

    def test_missing_end_is_a_specific_error(self):
        result = self.check("module TopModule(input a, output logic y); "
                            "always_comb begin y=a; endmodule")
        self.assertEqual(result.status, "failed")
        self.assertIn("expected 'end'", result.summary)
        self.assertTrue(result.evidence.get("source_spans"))

    def test_native_index_policy_reaches_repair_without_inventing_an_edit(self):
        source = "module TopModule(input [3:0] a, output y); assign y=a[4]; endmodule"
        result = self.check(source)
        self.assertEqual(result.status, "failed", result.summary)
        diagnostic = next(d for d in result.evidence["diagnostics"]
                          if d["code"] == "DiagCode(IndexOOB)")
        self.assertEqual(diagnostic["severity"], "error")
        self.assertIn("error: cannot refer to element 4", diagnostic["compiler_diagnostic"])
        user = self.feedback(source, result).messages[-1]["content"]
        self.assertIn("cannot refer to element 4", user)
        self.assertNotIn("Required edit for errors", user)
        self.assertNotIn("Apply each Required edit", user)
        self.assertEqual(self.check(source.replace("a[4]", "a[3]")).status, "passed")

    def test_index_policy_accepts_guarded_and_parameterized_accesses(self):
        sources = [
            "module TopModule(input [3:0] a,input [1:0] i,output y);assign y=a[i];endmodule",
            "module TopModule(input [3:0] a,output y);generate if(0)begin:g "
            "assign y=a[4];end else begin:h assign y=a[3];end endgenerate endmodule",
            "module TopModule #(parameter N=4)(input [N-1:0] a,output reg y);"
            "always_comb begin if(N>4)y=a[4];else y=a[N-1];end endmodule",
            "module TopModule(input [3:0] a,output reg y);always_comb begin "
            "if(0)y=a[4];else y=a[3];end endmodule",
            "module TopModule #(parameter N=4)(input [N-1:0] a,output [N-1:0] y);"
            "for(genvar k=0;k<N;k++)begin:g assign y[k]=a[k];end endmodule",
        ]
        for source in sources:
            with self.subTest(source=source):
                result = self.check(source)
                self.assertEqual(result.status, "passed", result.summary)

    def test_index_policy_checks_renamed_objects_and_generate_iterations(self):
        for source in [
            "module TopModule(input [7:4] payload,output y);assign y=payload[3];endmodule",
            "module TopModule(input [3:0] a,output [4:0] y);"
            "for(genvar k=0;k<5;k++)begin:g assign y[k]=a[k];end endmodule",
        ]:
            with self.subTest(source=source):
                result = self.check(source)
                self.assertEqual(result.status, "failed", result.summary)
                self.assertTrue(any(d["code"] == "DiagCode(IndexOOB)"
                                    and d["severity"] == "error"
                                    for d in result.evidence["diagnostics"]))

    def test_out_of_bounds_candidate_is_repaired_before_vivado(self):
        harness = runtime_fixtures.RuntimeTests(methodName="runTest")
        self.addCleanup(harness.doCleanups)
        bad = ("module TopModule(input a,output y);wire [0:0] bits;"
               "assign bits=a;assign y=bits[1];endmodule")
        result, _, model, verified, _ = harness.run_solve(
            [bad, runtime_fixtures.GOOD], [ToolResult("passed", "DUT checks passed")],
            source_checker=partial(check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(verified, [runtime_fixtures.GOOD])
        self.assertIn("cannot refer to element 1", model.contexts[1][-1]["content"])

    def test_slang_progress_uses_types_not_source_excerpt_changes(self):
        before = ("module TopModule(input [7:0] a,input [1:0] sh,output [7:0] y);"
                  "assign y={a[sh-1:0],a[7:sh]};endmodule")
        after = before.replace("a[sh-1:0],a[7:sh]", "a[sh:0],a[7:sh+1]")
        old = self.observation(before, self.check(before))
        new = self.observation(after, self.check(after))
        progress = compare_repair_progress(old, new)
        self.assertEqual(progress, "same_diagnostic_kind")
        user = build_messages("Implement the specified module.", "", after, "", 100000,
                              repair_response=True, observation=new,
                              previous_repair={"to_attempt_id": "attempt_001", "progress": progress}
                              ).messages[-1]["content"]
        self.assertNotIn("still reports an error type", user)
        self.assertIn("a[sh:0],a[7:sh+1]", user)
        self.assertIn("ConstEvalNonConstVariable", user)
        self.assertNotIn("primary diagnostic changed", user)
        self.assertNotIn("previous primary diagnostic is reported again", user)
        # Equal codes can describe a different object: claim only equal types.
        renamed = after.replace("sh", "amount")
        other = self.observation(renamed, self.check(renamed))
        self.assertEqual(compare_repair_progress(old, other), "same_diagnostic_kind")
        different = "module TopModule(output y);assign y=missing;endmodule"
        changed = self.observation(different, self.check(different))
        self.assertEqual(compare_repair_progress(old, changed), "unmatched_diagnostics")
        changed_user = build_messages(
            "Implement the specified module.", "", different, "", 100000,
            repair_response=True, observation=changed,
            previous_repair={"to_attempt_id": "attempt_001", "progress": "unmatched_diagnostics"}
        ).messages[-1]["content"]
        self.assertNotIn("diagnostic codes differ", changed_user)
        self.assertIn("missing", changed_user)
        changed["candidate_hash"] = "sha256:wrong"
        self.assertEqual(compare_repair_progress(old, changed), "indeterminate")

    def test_valid_generate_function_and_macro_are_accepted(self):
        result = self.check("`define WIDTH 4\nmodule TopModule(input [`WIDTH-1:0] a, "
            "output [`WIDTH-1:0] y); function automatic bit inv(input bit x); "
            "return ~x; endfunction for(genvar i=0;i<`WIDTH;i++) begin:g "
            "assign y[i]=inv(a[i]); end endmodule")
        self.assertEqual(result.status, "passed", result.summary)

    def test_undriven_output_is_reported(self):
        result = self.check("module TopModule(output logic [7:0] count); endmodule")
        self.assertEqual(result.status, "passed")
        self.assertTrue(any("UndrivenPort" in d["code"]
                            for d in result.evidence["diagnostics"]))

    def test_width_truncation_is_reported_without_automatic_rejection(self):
        result = self.check("module TopModule(input [7:0] a, output [7:0] y); "
                            "assign y={a[7],a}; endmodule")
        self.assertEqual(result.status, "passed")
        self.assertTrue(any("WidthTruncate" in d["code"]
                            for d in result.evidence["diagnostics"]))

    def test_real_diagnostic_reaches_feedback_with_exact_source_without_line_hints(self):
        source = ("// 中文字符，检查字符偏移\r\n"
                  "module TopModule(input a, output logic y);\r\n"
                  "always_comb begin y=a;\r\nendmodule\r\n")
        result = self.check(source)
        observation = static_observation(
            "attempt_001", result.evidence["source_sha256"],
            ToolResult("passed", "source support checked"), None,
            semantic_results=(("slang", result),), source=source)
        view = model_observation_view(observation)
        focus = model_repair_focus(observation, view, source)
        self.assertIsNotNone(focus)
        self.assertIn("expected 'end'", focus["message"])
        self.assertTrue(all(excerpt in source for excerpt in focus["excerpts"]))
        self.assertNotIn("line", result.summary)
        self.assertIsNone(model_repair_focus(observation, view, source + "\n"))

    def test_real_frontend_repair_handoff_uses_only_repaired_code_for_vivado(self):
        # Model replies and Vivado are fakes; only the professional frontend is real.
        harness = runtime_fixtures.RuntimeTests(methodName="runTest")
        self.addCleanup(harness.doCleanups)
        bad = "module TopModule(input a, output y); assign y = ; endmodule\n"
        result, _, model, verified, _ = harness.run_solve(
            [bad, runtime_fixtures.GOOD], [ToolResult("passed", "DUT checks passed")],
            source_checker=partial(check_source, python=os.environ["FODEX_TEST_STATIC_PYTHON"]))
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(verified, [runtime_fixtures.GOOD])
        self.assertIn("expected expression", model.contexts[1][-1]["content"])

    def test_missing_interpreter_is_tool_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "solution.sv"
            source.write_text("module TopModule; endmodule", encoding="utf-8")
            result = check_source(source, top="TopModule", timeout=10,
                                  python=str(Path(directory) / "absent-python"))
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)

    def test_all_35_independent_errors_reach_repair_input(self):
        source = ("module TopModule(output logic y);\nalways_comb begin\n"
                  + "\n".join(f"y=missing_{i};" for i in range(35)) + "\nend\nendmodule")
        result = self.check(source)
        errors = [d for d in result.evidence["diagnostics"] if d["severity"] == "error"]
        self.assertEqual(len(errors), 35)
        user = self.feedback(source, result).messages[-1]["content"]
        for i in range(35):
            self.assertIn(f"undeclared identifier 'missing_{i}'", user)
        self.assertIn("Resolve every listed slang compiler error", user)
        self.assertIn("slang compiler", user)
        self.assertNotIn("resolve the primary error", user)

    def test_output_net_guidance_has_compiler_bound_declaration(self):
        source = ("// 中文\nmodule TopModule(input a, output y);\n"
                  "always_comb y=a;\nendmodule")
        result = self.check(source)
        error = next(d for d in result.evidence["diagnostics"] if "AssignToNet" in d["code"])
        self.assertEqual(source[error["declaration_offset"]], "y")
        self.assertTrue(error["output_net"])
        user = self.feedback(source, result).messages[-1]["content"]
        self.assertIn("For reported output 'y'", user)
        self.assertIn("Procedural assignment: declare a variable", user)
        self.assertIn("Continuous assignment: keep a net", user)
        self.assertIn("output logic y; always_comb y = a;", user)
        self.assertIn("output wire y; assign y = a;", user)
        self.assertIn("Keep clocked, reset-dependent or state-holding logic in its process", user)
        self.assertIn("port names, widths and behavior required by Original specification", user)
        self.assertNotIn("If retaining procedural assignment", user)
        self.assertNotIn("declaration to a variable", user)
        self.assertNotIn("Change the existing declaration of output 'y'", user)
        feedback = user.split("## Slang errors", 1)[1]
        self.assertLess(feedback.index("### Error 1: AssignToNet"), feedback.index("always_comb y=a;"))
        self.assertLess(feedback.index("always_comb y=a;"), feedback.index("Required edit:"))
        self.assertIn("see Current source.", user)
        self.assertNotRegex(user, r"(?:at|from) line \d+")
        repaired = self.check(source.replace("output y", "output logic y"))
        self.assertEqual(repaired.status, "passed")
        # Both implement this combinational example; feedback must allow either.
        repaired_assignment = self.check(source.replace("always_comb y=a;", "assign y=a;"))
        self.assertEqual(repaired_assignment.status, "passed")

    def test_duplicate_net_repair_retains_compiler_errors_and_bound_declaration(self):
        source = ("module TopModule(input a, output y);\n"
                  "always_comb begin\nif(a)y=1'b1;else y=1'b0;\nend\nendmodule")
        result = self.check(source)
        observation = self.observation(source, result)
        observation["archive_ref"] = "attempts/attempt_001/observations/static.json"
        digest = "sha256:" + result.evidence["source_sha256"]
        feedback = {"parent_attempt_id": "attempt_001", "parent_candidate_hash": digest,
                    "repeated_attempt_id": "attempt_001", "repeated_candidate_hash": digest,
                    "observation_ref": observation["archive_ref"]}
        user = build_messages(
            "Implement the specified module.", "", source, "", 100000,
            repair_response=True, observation=observation, duplicate_feedback=feedback
        ).messages[-1]["content"]
        self.assertIn("Slang Verilog/SystemVerilog compiler", user)
        self.assertEqual(user.count("cannot assign to a net within a procedural context"), 1)
        self.assertIn("2 occurrences refer to the same declared net 'y'", user)
        self.assertIn("output y", user)
        self.assertIn("For reported output 'y'", user)
        self.assertEqual(user.count(source), 1)
        self.assertEqual(user.count("## Repair requirements"), 1)
        self.assertIn("Resolve every listed slang compiler error", user)
        self.assertNotIn("returned code is identical", user)
        self.assertNotIn("earlier rejected version", user)
        self.assertNotIn("attempt_001", user)
        self.assertNotIn("Do not return Current source unchanged", user)
        self.assertNotIn("Modify Current source to resolve the slang", user)
        normal = build_messages("Implement the specified module.", "", source, "", 100000,
                                repair_response=True, observation=observation)
        self.assertEqual(user, normal.messages[-1]["content"])
        # Returning an older rejected candidate uses the same source-bound repair guidance.
        earlier_observation = {**observation, "attempt_id": "attempt_002",
                               "archive_ref": "attempts/attempt_002/observations/static.json"}
        earlier_feedback = {**feedback, "parent_attempt_id": "attempt_002",
                            "repeated_candidate_hash": "sha256:" + "0" * 64,
                            "observation_ref": earlier_observation["archive_ref"]}
        earlier = build_messages("Implement the specified module.", "", source, "", 100000,
                                 repair_response=True, observation=earlier_observation,
                                 duplicate_feedback=earlier_feedback)
        self.assertEqual(user, earlier.messages[-1]["content"])

    def test_tab_indented_net_errors_keep_each_native_location(self):
        for first_indent in ("\t", "    "):
            with self.subTest(first_indent=repr(first_indent)):
                source = ("module TopModule(input a,b, output y);\nalways @* begin\n"
                          + first_indent + "if(a) y=b;\n\telse y=a;\nend\nendmodule\n")
                result = self.check(source)
                self.assertEqual(result.status, "failed")
                records = result.evidence["repair_errors"]
                self.assertEqual(len(records), 2)
                bundle = self.feedback(source, result)
                feedback = bundle.messages[-1]["content"].split("## Slang errors", 1)[1]
                self.assertEqual(bundle.manifest["packing"]["slang_errors_included"], 2)
                self.assertEqual(feedback.count(records[0]["message"]), 1)
                for index, record in enumerate(records, 1):
                    body = record["compiler_diagnostic"].split("\n", 1)[1]
                    self.assertIn(f"Error {index}:\n" + body, feedback)
                self.assertIn("output y", feedback)
                self.assertIn("Required edit:", feedback)
                self.assertEqual(feedback.count(records[0]["required_change"]), 1)
                self.assertNotIn("representative", feedback)

    def test_same_name_in_nested_scope_is_not_mistaken_for_output(self):
        source = ("module TopModule(input a, output y);\nassign y=a;\n"
                  "if (1) begin:g\nwire y;\nalways_comb y=a;\nend\nendmodule")
        result = self.check(source)
        error = next(d for d in result.evidence["diagnostics"] if "AssignToNet" in d["code"])
        self.assertEqual(error["declaration_offset"], source.index("wire y") + len("wire "))
        self.assertNotIn("output_net", error)
        self.assertNotIn("For reported output 'y'", self.feedback(source, result).messages[-1]["content"])

    def test_input_net_is_not_instructed_to_become_output_variable(self):
        source = "module TopModule(input a, output y); assign y=a; always_comb a=1'b0; endmodule"
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertNotIn("For reported output 'a'", self.feedback(source, result).messages[-1]["content"])

    def test_budget_omissions_are_explicit_and_do_not_change_archive(self):
        source = ("module TopModule(output logic y); always_comb begin\n"
                  + "\n".join(f"y=missing_{i};" for i in range(35)) + "\nend endmodule")
        result = self.check(source)
        user = self.feedback(source, result, 6500).messages[-1]["content"]
        self.assertIn("additional errors are omitted", user)
        self.assertEqual(len(result.evidence["repair_errors"]), 35)

    def test_redefinition_is_rejected_by_compiler_policy(self):
        source = "module TopModule(output logic y); reg y; endmodule"
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertTrue(any(d["code"] == "DiagCode(Redefinition)" for d in result.evidence["diagnostics"]))
        self.assertTrue(any(d["code"] == "DiagCode(Redefinition)" for d in result.evidence["repair_errors"]))

    def test_warning_prompt_and_budget_keep_compiler_errors(self):
        source = ("module TopModule(input [7:0] a, output [3:0] y); "
                  "assign y=a; wire unused; always_comb unused=a[0]; endmodule")
        result = self.check(source)
        bundle = self.feedback(source, result, 100000)
        text = bundle.messages[-1]["content"]
        self.assertIn("## Slang warnings", text)
        self.assertIn("### Warning 1: WidthTruncate", text)
        self.assertIn("### Error 1: AssignToNet", text)
        available = bundle.manifest["packing"]["slang_warnings_available"]
        self.assertGreater(available, 0)
        # A warning flood must be dropped before any compiler error or source.
        result.evidence["diagnostics"] += [
            {"severity": "warning", "code": "TestWarning", "message": "auxiliary " * 100,
             "offset": n} for n in range(100)]
        bounded = self.feedback(source, result, 8000)
        self.assertLess(bounded.manifest["packing"]["slang_warnings_included"], available + 100)
        self.assertIn("### Error 1: AssignToNet", bounded.messages[-1]["content"])
        self.assertIn(source, bounded.messages[-1]["content"])

    def test_archived_missing_end_failures_and_complete_repairs(self):
        fixtures = Path(__file__).parents[1] / "fixtures/rtl_structure"
        for case in ("set5_on_prob079.sv", "set5_on_prob092.sv"):
            with self.subTest(case=case):
                source = (fixtures / case).read_bytes().decode("utf-8")
                bad = self.check(source)
                self.assertEqual(bad.status, "failed")
                self.assertIn("expected 'end'", bad.summary)
                fixed = self.check(source.replace("endmodule", "end\nendmodule"))
                self.assertEqual(fixed.status, "passed", fixed.summary)

    def test_archived_expression_and_all_delimiter_pairs_are_checked(self):
        fixture = Path(__file__).parents[1] / "fixtures/rtl_structure/set5_on_prob016_unclosed_expression.sv"
        self.assertEqual(self.check(fixture.read_bytes().decode("utf-8")).status, "failed")
        header = "module TopModule(input [1:0] a, output [1:0] y);\n"
        for bad, good in (("(a", "(a)"), ("a[0", "a[0]"), ("{a", "{a}")):
            with self.subTest(expression=bad):
                self.assertEqual(self.check(header + f"assign y={bad};\nendmodule").status, "failed")
                fixed = self.check(header + f"assign y={good};\nendmodule")
                self.assertEqual(fixed.status, "passed", fixed.summary)

    def test_wrong_keyword_order_and_extra_closers_are_rejected(self):
        header = "module TopModule(input a, output logic y);\n"
        for body in ("end", "always_comb begin endcase", "always_comb case(a) 0:y=0; end",
                     "always_comb begin case(a) 0:y=0; end endcase"):
            with self.subTest(body=body):
                self.assertEqual(self.check(header + body + "\nendmodule").status, "failed")

    def test_comments_strings_and_escaped_identifiers_do_not_act_as_keywords(self):
        source = ('module TopModule(input a, output y);\n'
                  '// begin case endmodule\n/* end endcase */\n'
                  'wire \\begin ; wire \\endcase ;\n'
                  'initial $display("begin endcase endmodule");\nassign y=a;\nendmodule')
        result = self.check(source)
        self.assertEqual(result.status, "passed", result.summary)

    def test_different_legal_repairs_are_not_restricted_to_one_scope(self):
        source = ("module TopModule(input clk, a, output logic q);\n"
                  "always @(posedge clk) begin\nif (a) begin\n"
                  "if (q) begin q<=1; end\nq<=0;\nend\nendmodule\n")
        self.assertEqual(self.check(source).status, "failed")
        for fixed in (source.replace("endmodule", "end\nendmodule"),
                      source.replace("q<=0;", "end\nq<=0;")):
            result = self.check(fixed)
            self.assertEqual(result.status, "passed", result.summary)

    def test_long_source_and_eof_keep_exact_bounded_excerpts(self):
        for source in ("module TopModule;\ninitial begin\n",
                       "module TopModule;\ninitial begin " + " " * 2000 + "\nendmodule"):
            with self.subTest(length=len(source)):
                result = self.check(source)
                self.assertEqual(result.status, "failed")
                for span, excerpt in zip(result.evidence["source_spans"], result.evidence["excerpts"]):
                    self.assertEqual(source[span["start"]:span["end"]], excerpt)
                    self.assertLessEqual(len(excerpt), 600)

    def test_native_matching_note_reaches_model_without_line_numbers(self):
        source = ("// 中文\r\nmodule TopModule(input clk, a, output logic q);\r\n"
                  "always @(posedge clk) begin\r\n"
                  "if (a) begin\r\nq<=a;\r\nend\r\nendmodule\r\n")
        result = self.check(source)
        error = result.evidence["repair_errors"][0]
        native = error["compiler_diagnostic"]
        self.assertIn("expected 'end'", native)
        self.assertIn("to match this 'begin'", native)
        self.assertIn("always @(posedge clk) begin", native)
        user = self.feedback(source, result).messages[-1]["content"]
        self.assertIn("to match this 'begin'", user)
        self.assertNotRegex(user, r"candidate\.sv:\d+|(?:at|from) line \d+")
        self.assertNotIn("## Source excerpts", user)

    def test_parenthesis_note_stays_with_its_error(self):
        source = ("module TopModule(input a, output y);\n"
                  "assign y=(a;\nassign y=missing;\nendmodule")
        result = self.check(source)
        errors = result.evidence["repair_errors"]
        matching = next(e for e in errors if "expected ')'" in e["message"])
        undeclared = next(e for e in errors if "undeclared" in e["message"])
        self.assertIn("to match this '('", matching["compiler_diagnostic"])
        self.assertNotIn("to match this", undeclared["compiler_diagnostic"])
        user = self.feedback(source, result).messages[-1]["content"]
        self.assertIn(matching["message"], user)
        self.assertIn(undeclared["message"], user)

    def test_macro_diagnostic_preserves_expansion_context(self):
        source = ("`define BAD missing\nmodule TopModule(output y);\n"
                  "assign y=`BAD;\nendmodule")
        result = self.check(source)
        native = next(e["compiler_diagnostic"] for e in result.evidence["repair_errors"]
                      if "undeclared" in e["message"])
        self.assertIn("missing", native)
        self.assertIn("BAD", native)
        self.assertNotRegex(native, r"candidate\.sv:\d+")

    def test_budget_never_splits_an_error_from_its_note(self):
        source = ("module TopModule(input a, output logic y);\n"
                  "always_comb begin\n"
                  + "\n".join("y=(a;" for _ in range(30)) + "\nend endmodule")
        result = self.check(source)
        full = self.feedback(source, result)
        bundle = self.feedback(source, result, full.manifest["total_chars"] - 500)
        user = bundle.messages[-1]["content"]
        included = bundle.manifest["packing"]["slang_errors_included"]
        self.assertGreater(included, 0)
        self.assertLess(included, 30)
        self.assertEqual(user.count("expected ')'"), included)
        self.assertEqual(user.count("to match this '('"), included)
        self.assertEqual(len(result.evidence["repair_errors"]), 30)


if __name__ == "__main__":
    unittest.main()
