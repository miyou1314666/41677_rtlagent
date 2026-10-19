"""Real slang diagnostics through closure-knowledge retrieval and repair input."""

from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, static_observation
from agent.tools.slang import check_source
from agent.tools.types import ToolResult


LESSON = "slang-missing-structure-closer"
# Independently authored complete examples; remove exactly the marked closer.
CASES = {
    "end": """module TopModule(input clk, rst, a, output reg y);
always @(posedge clk) begin
    if (rst) begin y <= 0; end
    else begin
        case (a)
            0: begin y <= 0; end
            default: begin y <= 1; end
        endcase
    end
/*missing*/end
endmodule
""",
    "endcase": """module TopModule(input a, output reg y);
always @* begin
    casez (a)
        0: begin y=0; end
        default: begin y=1; end
    /*missing*/endcase
end
endmodule
""",
    "endmodule": "module TopModule(input a, output y); assign y=a; /*missing*/endmodule\n",
    "endfunction": """module TopModule(input a, output y);
function automatic f(input b);
    begin f=b; end
/*missing*/endfunction
assign y=f(a);
endmodule
""",
    "endtask": """module TopModule(input a, output reg y);
task automatic t(input b);
    begin y=b; end
/*missing*/endtask
always @* t(a);
endmodule
""",
    "endgenerate": """module TopModule(input a, output y);
generate
    if (1) begin : g
        assign y=a;
    end
/*missing*/endgenerate
endmodule
""",
}


@unittest.skipUnless(os.environ.get("FODEX_TEST_STATIC_PYTHON"), "Real pyslang not configured")
class ClosureKnowledgeTests(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.sv"
            path.write_text(source, encoding="utf-8")
            return check_source(path, top="TopModule", timeout=10,
                                python=os.environ["FODEX_TEST_STATIC_PYTHON"])

    def observation(self, source):
        result = self.check(source)
        observation = static_observation(
            "attempt_001", result.evidence["source_sha256"],
            ToolResult("passed", "source support checked"), None,
            semantic_results=(("slang", result),), source=source)
        return result, observation

    def routed(self, observation):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        return error_guidance(observation, {}, catalog, snapshot)

    def has_lesson(self, guidance):
        return any(LESSON in item["memory_ids"] for item in guidance["guidance"])

    def test_all_closers_compile_and_route_into_actual_repair_input(self):
        for closer, marked in CASES.items():
            with self.subTest(closer=closer):
                good = marked.replace("/*missing*/", "")
                bad = marked.replace("/*missing*/" + closer, "")
                result, observation = self.observation(bad)
                self.assertEqual(result.status, "failed")
                self.assertIn(f"expected '{closer}'", result.summary)
                guidance = self.routed(observation)
                self.assertTrue(self.has_lesson(guidance), guidance)
                bundle = build_messages("Preserve the specified output behavior.", "",
                                        bad, "", 16000, repair_response=True,
                                        observation=observation, guidance=guidance)
                text = "\n".join(m["content"] for m in bundle.messages)
                self.assertIn("Match nested blocks from the innermost outward", text)
                self.assertIn(f"expected '{closer}'", text)
                self.assertIn(bad.strip(), text)
                plain = build_messages("Preserve the specified output behavior.", "",
                                       bad, "", 16000, repair_response=True,
                                       observation=observation)
                self.assertNotIn("Match nested blocks from the innermost outward",
                                 str(plain.messages))
                passed, clean_observation = self.observation(good)
                self.assertEqual(passed.status, "passed", passed.summary)
                self.assertFalse(self.has_lesson(self.routed(clean_observation)))

    def test_other_expected_tokens_and_legal_single_statement_blocks(self):
        sources = [
            "module TopModule(input a, output y); assign y=a endmodule",
            "module TopModule(input a, output y); assign y=(a; endmodule",
            "module TopModule(input a, output reg y); always @* if(a) y=1; else y=0; endmodule",
        ]
        for source in sources:
            with self.subTest(source=source):
                _, observation = self.observation(source)
                self.assertFalse(self.has_lesson(self.routed(observation)))

    def test_wrong_owner_tool_and_stage_do_not_load(self):
        _, observation = self.observation(CASES["end"].replace("/*missing*/end", ""))
        for field in ("owner", "tool", "stage"):
            changed = deepcopy(observation)
            if field == "owner":
                changed["cause"]["owner"] = "environment"
            elif field == "tool":
                changed["producer"]["tool"] = "other"
            else:
                changed.pop("gates")
                changed["stages"] = [{"name": "simulate", "outcome": "failed"}]
            with self.subTest(field=field):
                self.assertFalse(self.has_lesson(self.routed(changed)))
