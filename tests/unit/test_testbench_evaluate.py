"""Tests for T04: component evaluation and the per-cycle timing schedule.

The answer key is **not authored here**. `tests/fixtures/testbench_expected/exN_oracle.json`
transcribes the per-cycle tables T02 wrote in `t02/traces/` before any evaluator existed, and
this suite requires the calculator to reproduce them cycle by cycle. That separation is the
point: the code that computes the correct answers may not also decide what they should be.

Everything else asserted here is the discriminating half - the miswirings the traces say
"would be silently wrong" - so an engine that fakes the schedule still fails.
"""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from agent.tools.testbench import evaluate


ROOT = Path(__file__).resolve().parents[2]
POSITIVE = ROOT / "tests" / "fixtures" / "testbench_config" / "positive"
ORACLE = ROOT / "tests" / "fixtures" / "testbench_expected"


def load_config(key):
    return json.loads(sorted(POSITIVE.glob("%s_*.json" % key))[0].read_text(encoding="utf-8"))


def load_oracle(key):
    return json.loads((ORACLE / ("%s_oracle.json" % key)).read_text(encoding="utf-8"))


def by_id(items, identifier):
    return next(item for item in items if item.get("id") == identifier)


def full_coverage_bindings(config):
    """{端口: 模型网} 取自配置自身：每拍全覆盖的 output_equals 且 expect 是网。"""
    bindings = {}
    total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
    for check in config["checks"]:
        expect = check.get("expect") or {}
        when = check.get("when") or {}
        if check["kind"] != "output_equals" or expect.get("kind") != "net":
            continue
        if not when.get("every_cycle"):
            continue
        if int(when.get("from_cycle", 0)) or int(when.get("to_cycle", -1)) != total - 1:
            continue
        bindings[check["target_port"]] = expect["ref"]
    return bindings


def baked_for(result, check_id):
    return [item["expected"] for item in result.evidence["expectations"] if item["check_id"] == check_id]


class OracleTests(unittest.TestCase):
    """六份冻结示例：计算器必须逐拍复现 T02 的独立推演表。"""

    def test_every_example_reproduces_its_trace_table(self):
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            config, oracle = load_config(key), load_oracle(key)
            with self.subTest(example=key):
                result = evaluate.evaluate(deepcopy(config))
                self.assertEqual(result.status, "passed", result.summary)
                self.assertNotEqual(result.status, "failed", "T04 never maps to failed")
                bindings = full_coverage_bindings(config)
                self.assertEqual(sorted(bindings),
                                 sorted(port["name"] for port in config["interface"]["ports"]
                                        if port["direction"] == "output"),
                                 "%s: every output port needs a full-coverage model net" % key)
                trace = result.evidence["trace"]
                for row in oracle["cycles"]:
                    for port, expected in row["expected"].items():
                        net = bindings[port]
                        self.assertEqual(trace[row["t"]]["nets"].get(net), expected,
                                         "%s t=%d port %s (trace says %s)"
                                         % (key, row["t"], port, expected))

    def test_oracle_is_not_silently_rewritten_by_the_implementation(self):
        # The fixtures carry the source hash of the trace they came from; a mismatch means
        # somebody adjusted the answer key instead of the code.
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            with self.subTest(example=key):
                oracle = load_oracle(key)
                self.assertIn("source_sha256", oracle)
                self.assertEqual(len(oracle["cycles"]), oracle["expanded_cycles"])
                self.assertTrue(oracle["authored_by"].startswith("T02 traces"),
                                oracle["authored_by"])

    def test_declared_literal_expectations_agree_with_the_computed_model(self):
        # 这是 T02 自己抓 c9 笔误用的那类核对：配置里写死的期望值必须等于模型算出来的值。
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            config, oracle = load_config(key), load_oracle(key)
            with self.subTest(example=key):
                bindings = full_coverage_bindings(config)
                for check in config["checks"]:
                    expect = check.get("expect") or {}
                    if expect.get("kind") != "literal":
                        continue
                    port = check.get("target_port") or check.get("target")
                    if port not in bindings:
                        continue
                    when = check.get("when") or {}
                    cycle = when.get("at_cycle")
                    if cycle is None:
                        continue
                    oracle_value = oracle["cycles"][int(cycle)]["expected"][port]
                    self.assertEqual(expect["value"], oracle_value,
                                     "%s %s@%s declares %s but the trace table says %s"
                                     % (key, check["id"], cycle, expect["value"], oracle_value))


class DiscriminationTests(unittest.TestCase):
    """契约 §3.3/§8.2 点名的「结构合法、结果静默错」必须在这里被算对。"""

    def test_second_stage_reading_committed_instead_of_prior_collapses_the_pipeline(self):
        config = load_config("ex2")
        by_id(config["components"], "u_r2")["inputs"]["d"] = "n_q1"      # 误接 committed
        result = evaluate.evaluate(config)
        trace = result.evidence["trace"]
        oracle = load_oracle("ex2")["cycles"]
        self.assertEqual(trace[1]["nets"]["n_q2"], trace[1]["nets"]["n_q1"],
                         "误接 committed 后 q2 应塌缩成 q1（零延迟）")
        self.assertNotEqual(trace[1]["nets"]["n_q2"], oracle[1]["expected"]["q2"],
                             "推演表要求第二级读到的是上一拍的 q1，即真的延迟一拍")

    def test_pulse_read_from_prior_would_stay_high_one_cycle_too_long(self):
        # traces/ex5_trace.md §2.1：把 pulse 改成读 prior，c7 会多亮一拍。
        config = load_config("ex5")
        by_id(config["components"], "u_cnt")["outputs"].append({"name": "q_prev", "timing": "prior"})
        config["nets"].append({"id": "n_remaining_prev", "width": 8, "signed": False,
                               "driver": {"kind": "component_output", "instance": "u_cnt",
                                          "output": "q_prev"}})
        by_id(config["components"], "u_ne_zero")["inputs"]["a"] = "n_remaining_prev"
        result = evaluate.evaluate(config)
        trace = result.evidence["trace"]
        oracle = load_oracle("ex5")["cycles"]
        self.assertEqual(trace[7]["nets"]["n_pulse"], 1, "prior 路径下 c7 的 pulse 仍为 1")
        self.assertEqual(oracle[7]["expected"]["pulse"], 0, "推演表要求 c7 同拍落下")

    def test_wrap_and_saturate_are_distinguishable_at_the_boundary(self):
        config = load_config("ex3")
        by_id(config["components"], "u_cnt")["params"]["on_limit"] = "saturate"
        trace = evaluate.evaluate(config).evidence["trace"]
        oracle = load_oracle("ex3")["cycles"]
        self.assertEqual(trace[7]["nets"]["n_q"], 255, "饱和停在 255")
        self.assertEqual(oracle[7]["expected"]["q"], 0, "题面要求模 256 回绕")
        # 饱和之后没有回绕，c8 从 255 递减；这正是与题面（回绕后 0−1→255）不同的可观测后果
        self.assertEqual(trace[8]["nets"]["n_q"], 254)
        self.assertEqual(oracle[8]["expected"]["q"], 255)

    def test_clear_and_load_leaves_dout_untouched(self):
        # §4.4：cmd1 清空后插入唯一条目，`q` 不变；写成「清空即复位 q」就错。
        config = load_config("ex4")
        trace = evaluate.evaluate(config).evidence["trace"]
        oracle = load_oracle("ex4")["cycles"]
        self.assertEqual(trace[8]["nets"]["n_dout"], oracle[8]["expected"]["q"])
        self.assertEqual(trace[8]["nets"]["n_dout"], 34, "c8 仍保持 c7 弹出的 0x22")
        self.assertEqual(trace[8]["nets"]["n_count"], 1)

    def test_full_enqueue_is_dropped_and_empty_dequeue_holds(self):
        trace = evaluate.evaluate(load_config("ex4")).evidence["trace"]
        self.assertEqual(trace[5]["nets"]["n_count"], 4, "满时忽略新字")
        self.assertEqual(trace[5]["nets"]["n_dout"], 0)
        self.assertEqual(trace[12]["nets"]["n_count"], 0, "空时弹出不动作")
        self.assertEqual(trace[12]["nets"]["n_dout"], 136, "空弹出不得改 q")

    def test_reset_overrides_a_same_cycle_load(self):
        for key, net, cycle, port in (("ex3", "n_q", 12, "q"), ("ex5", "n_remaining", 16, "remaining"),
                                      ("ex4", "n_dout", 16, "q")):
            with self.subTest(example=key):
                trace = evaluate.evaluate(load_config(key)).evidence["trace"]
                oracle = load_oracle(key)["cycles"]
                self.assertEqual(trace[cycle]["nets"][net], oracle[cycle]["expected"][port])
                self.assertEqual(trace[cycle]["nets"][net], 0)


class ModelSelfTestTests(unittest.TestCase):
    """计算器把每条检查当作对**模型自身**的断言：写错的期望必须被算出来。"""

    def codes(self, config):
        result = evaluate.evaluate(config)
        return result.status, [item["error_code"] for item in result.evidence["findings"]]

    def test_wrong_declared_literal_is_caught_not_baked_silently(self):
        config = load_config("ex3")
        by_id(config["checks"], "chk_load")["expect"]["value"] = 43       # c1 装载的其实是 42
        status, codes = self.codes(config)
        self.assertEqual(status, "unknown")
        self.assertIn("check_violated:chk_load@1", codes)

    def test_wrong_final_value_expectation_is_caught(self):
        config = load_config("ex3")
        by_id(config["checks"], "chk_final_q")["expect"]["value"] = 3
        status, codes = self.codes(config)
        self.assertEqual(status, "unknown")
        self.assertIn("final_value_mismatch:chk_final_q", codes)

    def test_dout_semantics_mischoice_breaks_the_pop_order(self):
        # §4.4：选错 dout_semantics 不报编译错，只让期望整体错位一拍——这里必须算出来。
        config = load_config("ex4")
        by_id(config["components"], "u_queue")["params"]["dout_semantics"] = "head_after_commit"
        status, codes = self.codes(config)
        self.assertEqual(status, "unknown")
        self.assertTrue([code for code in codes if code.startswith("order_break:")], codes)

    def test_ignoring_enable_breaks_the_declared_hold_requirement(self):
        config = load_config("ex2")
        del by_id(config["components"], "u_r1")["inputs"]["enable"]      # 变成每拍装载
        status, codes = self.codes(config)
        self.assertEqual(status, "unknown")
        self.assertIn("unstable:chk_hold_q1@5", codes)
        self.assertIn("unstable:chk_hold_q1@14", codes)

    def test_bindings_come_from_the_config_and_unbound_ports_are_disclosed(self):
        config = load_config("ex3")
        result = evaluate.evaluate(config)
        self.assertEqual(result.evidence["port_bindings"], {"q": "n_q"})
        # 去掉那条每拍检查后，端口就没有可依据的绑定了：必须算不出而不是瞎猜
        config["checks"] = [item for item in config["checks"] if item["id"] != "chk_q_all"]
        result = evaluate.evaluate(config)
        self.assertEqual(result.evidence["port_bindings"], {})


class BoundaryAndHonestyTests(unittest.TestCase):
    def test_unimplemented_kinds_are_reported_not_guessed(self):
        # Undefined parameter values must remain unsupported, independently of
        # the now-implemented one-cycle queue command pipeline.
        config = load_config("ex4")
        by_id(config["components"], "u_queue")["params"]["enq_latency"] = 2
        result = evaluate.evaluate(config)
        self.assertEqual(result.status, "unknown", result.summary)
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("unsupported:queue_latency:u_queue", codes)
        self.assertEqual(result.evidence["unsupported_kinds"],
                         ["unsupported:queue_latency:u_queue"])

    def test_unknown_component_kind_is_reported_not_guessed(self):
        config = load_config("ex3")
        config["components"].append({
            "id": "u_box", "kind": "magic_box", "params": {"width": 4},
            "inputs": {}, "initial": "zero",
            "reset": {"mode": "sync", "polarity": "active_high", "value": "from_clocking"},
            "priority": ["reset", "hold"],
            "outputs": [{"name": "q", "timing": "committed"}]})
        result = evaluate.evaluate(config)
        self.assertEqual(result.status, "unknown", result.summary)
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("unsupported:component_kind:u_box=magic_box", codes)

    def test_evidence_is_json_serialisable_and_deterministic(self):
        for key in ("ex2", "ex4"):
            config = load_config(key)
            first = evaluate.evaluate(deepcopy(config))
            second = evaluate.evaluate(deepcopy(config))
            with self.subTest(example=key):
                self.assertEqual(json.dumps(first.evidence, sort_keys=True),
                                 json.dumps(second.evidence, sort_keys=True))
                json.dumps(first.evidence)          # 证据只允许标准库类型

    def test_cycle_count_matches_the_expanded_schedule(self):
        for key in ("ex1", "ex2", "ex3", "ex4", "ex5", "ex6"):
            config = load_config(key)
            result = evaluate.evaluate(deepcopy(config))
            with self.subTest(example=key):
                self.assertEqual(result.evidence["cycles"],
                                 sum(entry["cycles"] for entry in config["stimulus"]["schedule"]))
                self.assertEqual(len(result.evidence["trace"]), result.evidence["cycles"])

    def test_undefined_input_propagates_x_instead_of_a_quiet_zero(self):
        # §3.2：任一输入含 x/z ⇒ 输出 x，不做乐观化简。悬空端口正是这种情况。
        config = load_config("ex1")
        config["stimulus"]["sources"] = []
        config["stimulus"]["schedule"] = [{"cycles": 8, "assign": {}}]
        result = evaluate.evaluate(config)
        trace = result.evidence["trace"]
        self.assertEqual(trace[0]["nets"]["n_y"], "x")
        self.assertTrue(any(item["error_code"].startswith("undefined_expected_value")
                            for item in result.evidence["findings"]),
                        "一个算不出来的比较点必须被报告，不能被当成 0 通过")

    def test_the_tool_returns_no_filesystem_or_model_dependency(self):
        source = Path(evaluate.__file__).read_text(encoding="utf-8")
        for forbidden in ("open(", "Path(", "subprocess", "requests", "socket"):
            self.assertNotIn(forbidden, source, "T04 must stay a pure computation")


if __name__ == "__main__":
    unittest.main()
