"""T04 closeout discriminating tests: C1 timing seams, then C2/C3/C4 capabilities.

The expected values here are hand-derived from the frozen contract
(T02-CONTRACT-DRAFT §2.7, §3, §4, §5) **before** looking at what the evaluator
produces, and each test names the misimplementation it is designed to reject.
Configs are minimal inline builds; the six frozen examples stay in
test_testbench_evaluate.py untouched.
"""

import json
from copy import deepcopy
import unittest
from pathlib import Path

from agent.tools.testbench import evaluate as ev


ROOT = Path(__file__).resolve().parents[2]


def _clocking(assert_cycles=2):
    return {"clock_port": "clk", "active_edge": "posedge", "period_ns": 10,
            "reset": {"port": "rst_n", "polarity": "active_low", "mode": "async",
                      "assert_cycles": assert_cycles, "release_phase": "inactive_edge",
                      "value": 0},
            "drive_phase": "inactive_edge", "compare_phase": "after_active_edge_settle"}


def _ports(extra=()):
    ports = [{"name": "clk", "direction": "input", "width": 1, "signed": False},
             {"name": "rst_n", "direction": "input", "width": 1, "signed": False},
             {"name": "d", "direction": "input", "width": 8, "signed": False}]
    ports.extend(extra)
    return ports


def _reg_config(checks, drain=0, assert_cycles=2):
    """reg u_r：未连 enable → 每拍装载 d。schedule 三拍 sequence [3,7,2]。"""
    return {
        "config_id": "closeout.c1-reg",
        "interface": {"design_top": "TopModule", "ports": _ports()},
        "clocking": _clocking(assert_cycles),
        "constants": [],
        "nets": [
            {"id": "n_d", "width": 8, "signed": False,
             "driver": {"kind": "stimulus", "source": "s_d"}},
            {"id": "n_q", "width": 8, "signed": False,
             "driver": {"kind": "component_output", "instance": "u_r", "output": "q"}},
        ],
        "components": [
            {"id": "u_r", "kind": "reg", "params": {"width": 8},
             "inputs": {"d": "n_d"}, "initial": "zero",
             "reset": {"mode": "async", "polarity": "active_low", "value": "from_clocking"},
             "priority": ["reset", "enable", "hold"],
             "outputs": [{"name": "q", "timing": "committed"}]},
        ],
        "stimulus": {
            "sources": [{"id": "s_d", "port": "d"}],
            "schedule": [{"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 3}}},
                         {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 7}}},
                         {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 2}}}],
            "drain_cycles": drain,
        },
        "checks": checks,
    }


def _counter_config(step, enable="const"):
    """4 位 counter 从 0 起步；step 决定是否在 6 拍内到达 at_max（15）。

    enable="const" 时接常量 1；enable="port" 时接未驱动输入端口 en（整拍 X）。"""
    nets = [
        {"id": "n_q", "width": 4, "signed": False,
         "driver": {"kind": "component_output", "instance": "u_c", "output": "q"}},
        {"id": "n_at_max", "width": 1, "signed": False,
         "driver": {"kind": "component_output", "instance": "u_c", "output": "at_max"}},
    ]
    inputs = {}
    if enable == "const":
        nets.append({"id": "n_one", "width": 1, "signed": False,
                     "driver": {"kind": "const", "constant": "c_one"}})
        inputs["enable"] = "n_one"
    else:
        nets.append({"id": "n_en", "width": 1, "signed": False,
                     "driver": {"kind": "port_input", "port": "en"}})
        inputs["enable"] = "n_en"
    return {
        "config_id": "closeout.c1-counter",
        "interface": {"design_top": "TopModule",
                      "ports": _ports([{"name": "q", "direction": "output", "width": 4,
                                        "signed": False}])},
        "clocking": _clocking(),
        "constants": [{"id": "c_one", "value": 1}],
        "nets": nets,
        "components": [
            {"id": "u_c", "kind": "counter",
             "params": {"width": 4, "direction": "up", "step": step, "on_limit": "wrap"},
             "inputs": inputs, "initial": "zero",
             "reset": {"mode": "async", "polarity": "active_low", "value": "from_clocking"},
             "priority": ["reset", "load", "count", "hold"],
             "outputs": [{"name": "q", "timing": "committed"},
                         {"name": "at_max", "timing": "committed"}]},
        ],
        "stimulus": {"sources": [], "schedule": [{"cycles": 6, "assign": {}}],
                     "drain_cycles": 0},
        "checks": [
            {"id": "chk_at_max", "kind": "output_equals", "target_port": "q",
             "expect": {"kind": "net", "ref": "n_q"},
             "when": {"on_event": {"op": "flag", "net": "n_at_max"}},
             "latency_cycles": 0},
        ],
    }


def _expectations_for(result, check_id):
    return [item for item in result.evidence["expectations"] if item["check_id"] == check_id]


def _window_for(result, check_id):
    return next(item for item in result.evidence["event_windows"]
                if item["check_id"] == check_id)


class LatencyComparisonPointTests(unittest.TestCase):
    """C1-03：期望保持模型 t 值，比较时点 t+latency；禁止末拍 clamp。"""

    def test_expected_keeps_model_value_and_compare_point_moves_into_drain(self):
        # 手推：Q_t = d_t，模型 q 网按拍为 [3,7,2]。DUT 输出延迟一拍（latency 1），
        # 所以 DUT 在 t+1 拍应显示模型 t 拍的参考值。比较点 1/2/3，第三拍落进 drain。
        check = {"id": "chk_q", "kind": "output_equals", "target_port": "q",
                 "expect": {"kind": "net", "ref": "n_q"},
                 "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
                 "latency_cycles": 1}
        result = ev.evaluate(_reg_config([check], drain=1))
        self.assertEqual(result.status, "passed", result.summary)
        rows = _expectations_for(result, "chk_q")
        self.assertEqual([(row["cycle"], row["expected"]) for row in rows],
                         [(0, 3), (1, 7), (2, 2)],
                         "期望必须逐拍等于模型参考值 [3,7,2]；读 trace[t+latency] 或 "
                         "末拍 clamp 的旧实现会得到 [7,2,2]")
        self.assertEqual([row["compare_cycle"] for row in rows], [1, 2, 3])
        self.assertEqual([row["in_drain"] for row in rows], [False, False, True])
        self.assertEqual(result.evidence["drain_cycles"], 1)
        self.assertEqual(result.evidence["schedule_cycles"], 3)

    def test_compare_point_beyond_drain_is_reported_not_clamped(self):
        # latency 3、drain 0：三个比较点 3/4/5 全部越出，必须报不足而不是 clamp 到末拍。
        check = {"id": "chk_q", "kind": "output_equals", "target_port": "q",
                 "expect": {"kind": "net", "ref": "n_q"},
                 "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
                 "latency_cycles": 3}
        result = ev.evaluate(_reg_config([check], drain=0))
        self.assertEqual(result.status, "unknown")
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertEqual(sorted(code.split(":")[0] for code in codes),
                         ["comparison_beyond_drain"] * 3, codes)
        # 期望值本身仍逐拍保留，没有被 clamp 成同一个末拍值
        rows = _expectations_for(result, "chk_q")
        self.assertEqual([row["expected"] for row in rows], [3, 7, 2])


class EventWindowTests(unittest.TestCase):
    """C1-04：on_event 由条件 AST 驱动；零采样必须显式披露，不得假称已检查。"""

    def test_event_samples_exactly_the_flagged_cycles(self):
        # step 3：t=0 边沿即计数，模型 q = 3,6,9,12,15,2，at_max 只在 t=4（q=15）
        # 成立 → 事件恰采样 t=4。
        result = ev.evaluate(_counter_config(step=3))
        self.assertEqual(result.status, "passed", result.summary)
        window = _window_for(result, "chk_at_max")
        self.assertEqual(window["sampled_cycles"], [4])
        self.assertEqual(window["unsampled_zero_cycles"], 5)
        self.assertEqual(window["unsampled_x_cycles"], 0)
        rows = _expectations_for(result, "chk_at_max")
        self.assertEqual([row["cycle"] for row in rows], [4])
        self.assertEqual([row["expected"] for row in rows], [15])

    def test_event_never_firing_is_disclosed_not_counted_as_executed(self):
        # step 2：q = 0,2,..,10，永不等于 15 → 事件未发生；这不是 DUT 失败，
        # 也不得生成任何冒充已执行的比较点。
        result = ev.evaluate(_counter_config(step=2))
        window = _window_for(result, "chk_at_max")
        self.assertEqual(window["sampled_cycles"], [])
        self.assertEqual(window["unsampled_zero_cycles"], 6)
        self.assertEqual(_expectations_for(result, "chk_at_max"), [])
        self.assertEqual(result.evidence["findings"], [])

    def test_event_condition_x_is_counted_separately_from_zero(self):
        # enable 接未驱动端口 → 状态与 at_max 全程 x：条件为 x 既不是触发也不是 0，
        # 必须单独计数，T05 据此不得宣称检查已执行。
        result = ev.evaluate(_counter_config(step=3, enable="port"))
        window = _window_for(result, "chk_at_max")
        self.assertEqual(window["sampled_cycles"], [])
        self.assertEqual(window["unsampled_x_cycles"], 6)
        self.assertEqual(window["unsampled_zero_cycles"], 0)


class PortBindingTests(unittest.TestCase):
    """C1-06：无歧义才绑定；冲突/延迟/缺失都登记原因，绝不任选一条。"""

    def _with_conflicting_checks(self):
        config = _reg_config([])
        config["nets"].append(
            {"id": "n_q_copy", "width": 8, "signed": False,
             "driver": {"kind": "component_output", "instance": "u_pass", "output": "out"}})
        config["components"].append(
            {"id": "u_pass", "kind": "bits", "params": {"op": "truncate"},
             "inputs": {"a": "n_q"}, "out_width": 8})
        config["interface"]["ports"].append(
            {"name": "q", "direction": "output", "width": 8, "signed": False})
        config["checks"] = [
            {"id": "chk_a", "kind": "output_equals", "target_port": "q",
             "expect": {"kind": "net", "ref": "n_q"},
             "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
             "latency_cycles": 0},
            {"id": "chk_b", "kind": "output_equals", "target_port": "q",
             "expect": {"kind": "net", "ref": "n_q_copy"},
             "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
             "latency_cycles": 0},
        ]
        return config

    def test_two_conflicting_full_coverage_checks_leave_the_port_unbound(self):
        config = self._with_conflicting_checks()
        result = ev.evaluate(config)
        self.assertEqual(result.evidence["port_bindings"], {})
        note = next(item for item in result.evidence["port_binding_notes"]
                    if item["port"] == "q")
        self.assertFalse(note["bound"])
        self.assertIn("ambiguous_candidates", note["reason"])
        self.assertIn("q", result.evidence["unbound_ports"][0]["port"]
                      if result.evidence["unbound_ports"] else "")

    def test_delayed_output_check_is_not_a_model_binding(self):
        # latency 1 的全覆盖检查描述的是 DUT 的延迟对应关系，不是模型自身绑定；
        # 拿它做模型自检比较会把时点错位一拍。
        check = {"id": "chk_q", "kind": "output_equals", "target_port": "q",
                 "expect": {"kind": "net", "ref": "n_q"},
                 "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
                 "latency_cycles": 1}
        config = _reg_config([check])
        config["interface"]["ports"].append(
            {"name": "q", "direction": "output", "width": 8, "signed": False})
        result = ev.evaluate(config)
        self.assertEqual(result.evidence["port_bindings"], {})
        note = next(item for item in result.evidence["port_binding_notes"]
                    if item["port"] == "q")
        self.assertEqual(note["reason"], "delayed_output_latency_1")

    def test_unambiguous_full_coverage_check_still_binds(self):
        check = {"id": "chk_q", "kind": "output_equals", "target_port": "q",
                 "expect": {"kind": "net", "ref": "n_q"},
                 "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": 2},
                 "latency_cycles": 0}
        config = _reg_config([check])
        config["interface"]["ports"].append(
            {"name": "q", "direction": "output", "width": 8, "signed": False})
        result = ev.evaluate(config)
        self.assertEqual(result.evidence["port_bindings"], {"q": "n_q"})


def _state_config(component, nets, sources_ports, schedule, checks=(), constants=(),
                  drain=0, reset_pulses=()):
    """通用单状态组件配置骨架：component 是完整组件 dict；nets 是数据面；
    sources_ports 是 [(source_id, port_name, width)]；schedule 是逐拍 assign 列表。"""
    ports = [{"name": "clk", "direction": "input", "width": 1, "signed": False},
             {"name": "rst_n", "direction": "input", "width": 1, "signed": False}]
    for _sid, name, width in sources_ports:
        ports.append({"name": name, "direction": "input", "width": width, "signed": False})
    return {
        "config_id": "closeout.c2",
        "interface": {"design_top": "TopModule", "ports": ports},
        "clocking": _clocking(),
        "constants": [{"id": item[0], "value": item[1]} for item in constants],
        "nets": nets,
        "components": [component],
        "stimulus": {"sources": [{"id": sid, "port": port} for sid, port, _w in sources_ports],
                     "schedule": schedule, "drain_cycles": drain,
                     "reset_pulses": list(reset_pulses)},
        "checks": checks,
    }


def port(name, direction, width):
    return {"name": name, "direction": direction, "width": width, "signed": False}


def _const_net(net_id, constant_id, width=1):
    return {"id": net_id, "width": width, "signed": False,
            "driver": {"kind": "const", "constant": constant_id}}


def _out_net(net_id, instance, output, width):
    return {"id": net_id, "width": width, "signed": False,
            "driver": {"kind": "component_output", "instance": instance, "output": output}}


def _trace_nets(result, net_id):
    return [row["nets"].get(net_id) for row in result.evidence["trace"]]


class InitialResetNumberingGuardTests(unittest.TestCase):
    """C1-01 推荐读法的求值侧守卫：初始复位在 t<0，schedule t=0 即正常驱动
    （六份 traces 的编号）。中途复位脉冲落在 t=0 必须压过同拍装载。"""

    def test_reset_pulse_at_cycle_zero_wins_over_same_cycle_load(self):
        config = _reg_config([], assert_cycles=2)
        config["stimulus"]["reset_pulses"] = [{"at_cycle": 0, "cycles": 1}]
        config["interface"]["ports"].append(
            {"name": "q", "direction": "output", "width": 8, "signed": False})
        config["checks"] = [
            {"id": "chk_q", "kind": "output_equals", "target_port": "q",
             "expect": {"kind": "net", "ref": "n_q"},
             "when": {"at_cycle": 0}, "latency_cycles": 0}]
        result = ev.evaluate(config)
        rows = _expectations_for(result, "chk_q")
        self.assertEqual(rows[0]["expected"], 0,
                         "t=0 的中途复位必须压过同拍的 d=3 装载（§2.7 ex3 c12 同理）")


def _bcd_config(step, initial_const=3, digits=2):
    return _state_config(
        {"id": "u_bcd", "kind": "bcd_counter",
         "params": {"digits": digits, "direction": "up", "step": "n_step", "on_limit": "wrap"},
         "inputs": {"enable": "n_one", "load": "n_zero", "load_value": "c_load",
                    "step": "n_step"},
         "initial": {"const": "c_init"},
         "reset": {"mode": "async", "polarity": "active_low", "value": initial_const},
         "priority": ["reset", "load", "count", "hold"],
         "outputs": [{"name": "q", "timing": "committed"},
                     {"name": "carry", "timing": "committed"},
                     {"name": "at_max", "timing": "committed"}]},
        [_out_net("n_q", "u_bcd", "q", 4 * digits),
         _out_net("n_c", "u_bcd", "carry", 1),
         _const_net("n_one", "c_one"), _const_net("n_zero", "c_zero"),
         _const_net("n_step", "c_step", 8)],
        [], [{"cycles": 4, "assign": {}}],
        constants=[("c_one", 1), ("c_zero", 0), ("c_init", initial_const),
                   ("c_step", step), ("c_load", 0)])


class BcdCounterTests(unittest.TestCase):
    """C2 BCD（P-C2a）：十进制级联、MSD 边界 carry 瞬态、非 BCD 装载 → x。"""

    def test_decimal_cascade_and_top_boundary_carry(self):
        # 手推（digits=2，十进制加 50，初始 03）：03+50=53→0x53；53+50=103 越顶
        # → wrap 03 且 carry=1；之后交替。个位级联 09→10 由 step=1 例覆盖。
        result = ev.evaluate(_bcd_config(step=50))
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(_trace_nets(result, "n_q"), [0x53, 0x03, 0x53, 0x03])
        self.assertEqual(_trace_nets(result, "n_c"), [0, 1, 0, 1])

    def test_units_digit_cascade_09_to_10(self):
        config = _bcd_config(step=1, initial_const=8)
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q")[:3], [0x09, 0x10, 0x11],
                         "个位 9→0 必须级联进位到十位（BCD 而非 0x0F→0x10 截断）")
        self.assertEqual(_trace_nets(result, "n_c")[:3], [0, 0, 0],
                         "未越最高位的进位被高位吸收，carry 不置位")

    def test_loading_a_non_bcd_value_is_undefined_not_truncated(self):
        config = _bcd_config(step=50)
        # c_load=0x1A（26）个位是 A：不能按 0x1A 装载继续算，整个状态必须 x。
        for const in config["constants"]:
            if const["id"] == "c_load":
                const["value"] = 0x1A
        for net in config["nets"]:
            if net["id"] == "n_zero":
                net["driver"] = {"kind": "const", "constant": "c_one"}
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q")[0], "x")
        self.assertEqual(_trace_nets(result, "n_c")[0], "x")


class GrayCounterTests(unittest.TestCase):
    """C2 Gray（P-C2b）：内部二进制计数，复位/初始作用于二进制，Gray 是输出编码；
    at_max/at_min 按二进制判定。"""

    def _config(self):
        return _state_config(
            {"id": "u_g", "kind": "gray_counter",
             "params": {"width": 4, "direction": "up", "step": "n_one", "on_limit": "wrap"},
             "inputs": {"enable": "n_one", "step": "n_one"},
             "initial": "zero",
             "reset": {"mode": "async", "polarity": "active_low", "value": "from_clocking"},
             "priority": ["reset", "count", "hold"],
             "outputs": [{"name": "q_binary", "timing": "committed"},
                         {"name": "q_gray", "timing": "committed"},
                         {"name": "at_min", "timing": "prior"}]},
            [_out_net("n_bin", "u_g", "q_binary", 4),
             _out_net("n_gray", "u_g", "q_gray", 4),
             _out_net("n_at_min", "u_g", "at_min", 1),
             _const_net("n_one", "c_one")],
            [], [{"cycles": 6, "assign": {}}], constants=[("c_one", 1)])

    def test_binary_count_with_gray_output_encoding(self):
        # 手推：二进制 [1,2,3,4,5,6]，Gray = b ^ (b>>1) = [1,3,2,6,7,5]。
        result = ev.evaluate(self._config())
        self.assertEqual(_trace_nets(result, "n_bin"), [1, 2, 3, 4, 5, 6])
        self.assertEqual(_trace_nets(result, "n_gray"), [1, 3, 2, 6, 7, 5])

    def test_flags_judge_the_binary_representation(self):
        # prior at_min 在 t0 读 Q_{t-1}=0 → 1；若误按 Gray 序判定，序列 0,1,3,2,6,7
        # 的最小值判定会不同（t1 gray=1 但 binary=2，at_min(prior) 必须看 binary=1→0）。
        result = ev.evaluate(self._config())
        self.assertEqual(_trace_nets(result, "n_at_min"), [1, 0, 0, 0, 0, 0])


class ShiftRegisterTests(unittest.TestCase):
    """C2 移位（P-C2c）：右移串入高位/移出低位；serial_out 是本拍移出的端位值；
    direction left/right 是 schema 冲突点（evaluator 按 T02 实现）。"""

    def _config(self, direction="right"):
        component = {"id": "u_sr", "kind": "shift_register",
                     "params": {"stages": 3, "width": 4, "direction": direction},
                     "inputs": {"serial_in": "n_si", "parallel_load": "n_pl",
                                "parallel_in": "c_pi", "enable": "n_one"},
                     "initial": "zero",
                     "reset": {"mode": "async", "polarity": "active_low",
                               "value": "from_clocking"},
                     "priority": ["reset", "parallel_load", "enable", "hold"],
                     "outputs": [{"name": "q", "timing": "committed"},
                                 {"name": "serial_out", "timing": "committed"}]}
        return _state_config(
            component,
            [_out_net("n_q", "u_sr", "q", 12), _out_net("n_so", "u_sr", "serial_out", 4),
             _const_net("n_one", "c_one"), _const_net("c_pi", "c_pi", 4),
             {"id": "n_si", "width": 4, "signed": False,
              "driver": {"kind": "stimulus", "source": "s_si"}},
             {"id": "n_pl", "width": 1, "signed": False,
              "driver": {"kind": "stimulus", "source": "s_pl"}}],
            [("s_si", "si", 4), ("s_pl", "pl", 1)],
            [{"cycles": 1, "assign": {"s_si": {"kind": "const", "value": 15},
                                      "s_pl": {"kind": "const", "value": 1}}},
             {"cycles": 1, "assign": {"s_si": {"kind": "const", "value": 15},
                                      "s_pl": {"kind": "const", "value": 0}}},
             {"cycles": 2, "assign": {"s_si": {"kind": "const", "value": 0},
                                      "s_pl": {"kind": "const", "value": 0}}}],
            constants=[("c_one", 1), ("c_pi", 5)])

    def test_right_shift_moves_lsb_stage_out_and_serial_in_to_msb(self):
        # 手推（stages=3, cell=4）：t0 装载 0x005；t1 右移串入 F：移出 5，q=0xF00；
        # t2 移出 0，q=0x0F0；t3 移出 0，q=0x00F。
        result = ev.evaluate(self._config())
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(_trace_nets(result, "n_q"), [0x005, 0xF00, 0x0F0, 0x00F])
        self.assertEqual(_trace_nets(result, "n_so"), [0, 5, 0, 0])

    def test_left_shift_moves_msb_stage_out_and_serial_in_to_lsb(self):
        config = self._config(direction="left")
        result = ev.evaluate(config)
        # 左移（t1 串入 15）：t1 q=(5<<4|15)=0x05F（移出高位 0）；t2 q=0x5F0；
        # t3 移出的端位是 0x5F0 的高 4 位 = 5，q=0xF00。
        self.assertEqual(_trace_nets(result, "n_q")[1:4], [0x05F, 0x5F0, 0xF00])
        self.assertEqual(_trace_nets(result, "n_so")[1:4], [0, 0, 5])

    def test_missing_direction_is_reported_not_guessed(self):
        config = self._config()
        del config["components"][0]["params"]["direction"]
        result = ev.evaluate(config)
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("unsupported:shift_direction:u_sr=None", codes)


class FsmTests(unittest.TestCase):
    """C2 FSM（P-C2d）：状态输出 + of state/transition 输出；优先级小者先；
    条件 x → 次态 x；else hold。match 定位与 T03 的 `match ∈ states` 一致。"""

    def _config(self, flag_value=0):
        transitions = [
            {"from": "s0", "to": "s1", "when": {"op": "compare", "net": "n_cmd",
                                                "compare_op": "eq",
                                                "operand": {"kind": "literal", "value": 1}},
             "priority": 1},
            {"from": "s1", "to": "s2", "when": {"op": "flag", "net": "n_flag"},
             "priority": 1},
            {"from": "s2", "to": "s0", "when": {"op": "compare", "net": "n_cmd",
                                                "compare_op": "eq",
                                                "operand": {"kind": "literal", "value": 2}},
             "priority": 1},
        ]
        component = {"id": "u_f", "kind": "fsm",
                     "params": {"states": ["s0", "s1", "s2"],
                                "initial_state": "s0",
                                "encoding": {"s0": 0, "s1": 1, "s2": 2},
                                "transitions": transitions, "else": "hold",
                                "fsm_outputs": [
                                    {"name": "enter_s2", "of": "transition", "match": "s2",
                                     "value": 1, "timing": "committed"},
                                    {"name": "leave_s1", "of": "transition", "match": "s1",
                                     "value": 1, "timing": "prior"}]},
                     "inputs": {},
                     "initial": "zero",
                     "reset": {"mode": "async", "polarity": "active_low",
                               "value": "from_clocking"},
                     "priority": ["reset", "hold"],
                     "outputs": [{"name": "state", "timing": "committed"},
                                 {"name": "state_prior", "timing": "prior"},
                                 {"name": "enter_s2", "timing": "committed"},
                                 {"name": "leave_s1", "timing": "prior"}]}
        return _state_config(
            component,
            [{"id": "n_cmd", "width": 2, "signed": False,
              "driver": {"kind": "port_input", "port": "cmd"}},
             {"id": "n_flag", "width": 1, "signed": False,
              "driver": {"kind": "stimulus", "source": "s_flag"}},
             _out_net("n_state", "u_f", "state", 2),
             _out_net("n_state_prev", "u_f", "state_prior", 2),
             _out_net("n_enter2", "u_f", "enter_s2", 1),
             _out_net("n_leave1", "u_f", "leave_s1", 1)],
            [("s_cmd", "cmd", 2), ("s_flag", "flag", 1)],
            [{"cycles": 1, "assign": {"s_cmd": {"kind": "const", "value": 1},
                                      "s_flag": {"kind": "const", "value": flag_value}}},
             {"cycles": 1, "assign": {"s_cmd": {"kind": "const", "value": 1},
                                      "s_flag": {"kind": "const", "value": 1}}},
             {"cycles": 1, "assign": {"s_cmd": {"kind": "const", "value": 2},
                                      "s_flag": {"kind": "const", "value": 0}}},
             {"cycles": 1, "assign": {"s_cmd": {"kind": "const", "value": 0},
                                      "s_flag": {"kind": "const", "value": 0}}}],
            [])

    def test_state_transitions_with_hold_and_transition_outputs(self):
        # 手推：t0 s0→s1（cmd=1）；t1 s1→s2（flag=1）；t2 s2→s0（cmd=2）；
        # t3 s0 无匹配 → hold。leave_s1 prior 在离开 s1 的那一拍（t1）亮。
        result = ev.evaluate(self._config())
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(_trace_nets(result, "n_state"), [1, 2, 0, 0])
        self.assertEqual(_trace_nets(result, "n_state_prev"), [0, 1, 2, 0])
        self.assertEqual(_trace_nets(result, "n_enter2"), [0, 1, 0, 0])
        self.assertEqual(_trace_nets(result, "n_leave1"), [0, 1, 0, 0])

    def test_x_condition_makes_the_next_state_x_not_a_silent_hold(self):
        # t1 的 flag 接未驱动网 → 条件 x：不乐观当作 hold，状态必须变 x。
        config = self._config()
        config["nets"] = [net for net in config["nets"] if net["id"] != "n_flag"]
        config["nets"].append({"id": "n_flag", "width": 1, "signed": False,
                               "driver": {"kind": "port_input", "port": "flag"}})
        config["stimulus"]["sources"] = [s for s in config["stimulus"]["sources"]
                                         if s["id"] != "s_flag"]
        for entry in config["stimulus"]["schedule"]:
            entry["assign"].pop("s_flag", None)
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_state")[1], "x")


class TimerTests(unittest.TestCase):
    """C2 timer（P-C2e）：down 计到 0、done 脉宽 2、reload 占下一拍、busy 全程；
    暂停不停 done 倒计时；on_done stop 与零长度启动单独判别。"""

    def _config(self, reload_value=3, on_done="reload", pulse=2):
        component = {"id": "u_t", "kind": "timer",
                     "params": {"width": 8, "mode": "down", "reload_value": reload_value,
                                "on_done": on_done, "done_pulse_width": pulse},
                     "inputs": {"start": "n_start", "pause": "n_pause"},
                     "initial": "zero",
                     "reset": {"mode": "async", "polarity": "active_low",
                               "value": "from_clocking"},
                     "priority": ["reset", "start", "pause", "tick", "hold"],
                     "outputs": [{"name": "value", "timing": "committed"},
                                 {"name": "done", "timing": "committed"},
                                 {"name": "busy", "timing": "committed"}]}
        return _state_config(
            component,
            [_out_net("n_v", "u_t", "value", 8), _out_net("n_d", "u_t", "done", 1),
             _out_net("n_b", "u_t", "busy", 1),
             {"id": "n_start", "width": 1, "signed": False,
              "driver": {"kind": "stimulus", "source": "s_start"}},
             {"id": "n_pause", "width": 1, "signed": False,
              "driver": {"kind": "stimulus", "source": "s_pause"}}],
            [("s_start", "start", 1), ("s_pause", "pause", 1)],
            [{"cycles": 1, "assign": {"s_start": {"kind": "const", "value": 1},
                                      "s_pause": {"kind": "const", "value": 0}}},
             {"cycles": 7, "assign": {"s_start": {"kind": "const", "value": 0},
                                      "s_pause": {"kind": "const", "value": 0}}}],
            [])

    def test_down_count_done_pulse_and_reload_cycle(self):
        # 手推：t0 启动 → 3；t1..t3 计到 0（完成，done 亮 2 拍）；t4 重装 3（done
        # 倒计时第 2 拍）；t5..t7 再计。done 在 t3/t4 与 t7/t8 成对。
        result = ev.evaluate(self._config())
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(_trace_nets(result, "n_v"), [3, 2, 1, 0, 3, 2, 1, 0])
        self.assertEqual(_trace_nets(result, "n_d"), [0, 0, 0, 1, 1, 0, 0, 1])
        self.assertEqual(_trace_nets(result, "n_b"), [1] * 8)

    def test_pause_holds_the_count_but_not_the_done_pulse(self):
        # reload=1：t1 计到 0（done 第 1 拍），t2 暂停——值停 0、done 倒计时继续
        # （第 2 拍）；t3 重装 1 且 done 灭。若暂停冻结 done 脉宽，t2 会算错。
        config = self._config(reload_value=1)
        config["stimulus"]["schedule"] = [
            {"cycles": 1, "assign": {"s_start": {"kind": "const", "value": 1},
                                     "s_pause": {"kind": "const", "value": 0}}},
            {"cycles": 1, "assign": {"s_start": {"kind": "const", "value": 0},
                                     "s_pause": {"kind": "const", "value": 0}}},
            {"cycles": 1, "assign": {"s_start": {"kind": "const", "value": 0},
                                     "s_pause": {"kind": "const", "value": 1}}},
            {"cycles": 1, "assign": {"s_start": {"kind": "const", "value": 0},
                                     "s_pause": {"kind": "const", "value": 0}}}]
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_v"), [1, 0, 0, 1])
        self.assertEqual(_trace_nets(result, "n_d"), [0, 1, 1, 0])

    def test_on_done_stop_drops_busy(self):
        result = ev.evaluate(self._config(reload_value=2, on_done="stop", pulse=1))
        self.assertEqual(_trace_nets(result, "n_b"), [1, 1, 0, 0, 0, 0, 0, 0],
                         "stop 在完成拍即落 busy（与 hold 语义的判别点）")
        self.assertEqual(_trace_nets(result, "n_d"), [0, 0, 1, 0, 0, 0, 0, 0])
        self.assertEqual(_trace_nets(result, "n_v"), [2, 1, 0, 0, 0, 0, 0, 0])

    def test_zero_length_start_completes_immediately(self):
        # reload=0 的 down timer：启动拍即为完成拍（提案 P-C2e 的判别例）。
        result = ev.evaluate(self._config(reload_value=0))
        self.assertEqual(_trace_nets(result, "n_d")[0], 1)
        self.assertEqual(_trace_nets(result, "n_b")[0], 1)


class MemoryTests(unittest.TestCase):
    """C2 memory（P-C2f）：1r1w 组合读（latency 0）、read_first 同拍冲突、
    未写地址 x、r_en=0 保持、复位不清阵列；latency 1 与 rw_single 单独判别。"""

    def _config(self, read_latency=0, write_mode="read_first", ports="1r1w",
                write_mode_param=True):
        params = {"depth": 4, "width": 8, "ports": ports, "read_latency": read_latency,
                  "collision": "defined_by_write_mode"}
        if write_mode_param:
            params["write_mode"] = write_mode
        inputs = ({"w_en": "n_wen", "w_addr": "n_wa", "w_data": "n_wd",
                   "r_en": "n_ren", "r_addr": "n_ra"} if ports == "1r1w"
                  else {"en": "n_en", "we": "n_we", "addr": "n_a", "data": "n_d"})
        timing = "prior" if read_latency == 0 else "committed"
        component = {"id": "u_m", "kind": "memory", "params": params,
                     "inputs": inputs, "initial": "zero",
                     "reset": {"mode": "async", "polarity": "active_low",
                               "value": "from_clocking"},
                     "priority": ["reset", "hold"],
                     "outputs": [{"name": "q", "timing": timing}]}
        slot_nets = (
            [("n_wen", "s_wen"), ("n_wa", "s_wa"), ("n_wd", "s_wd"),
             ("n_ren", "s_ren"), ("n_ra", "s_ra")]
            if ports == "1r1w" else
            [("n_en", "s_wen"), ("n_we", "s_ren"), ("n_a", "s_wa"), ("n_d", "s_wd")])
        widths = {"n_wen": 1, "n_ren": 1, "n_wa": 2, "n_ra": 2,
                  "n_wd": 8, "n_en": 1, "n_we": 1, "n_a": 2, "n_d": 8}
        slot_nets = [{"id": nid, "width": widths[nid], "signed": False,
                      "driver": {"kind": "stimulus", "source": sid}}
                     for nid, sid in slot_nets]
        source_ports = ({"s_wen": "wen", "s_wa": "wa", "s_wd": "wd",
                         "s_ren": "ren", "s_ra": "ra"}
                        if ports == "1r1w" else
                        {"s_wen": "en", "s_ren": "we", "s_wa": "addr", "s_wd": "data"})
        sources_ports = [(sid, port, 1 if sid in ("s_wen", "s_ren") else
                          (2 if sid in ("s_wa", "s_ra") else 8))
                         for sid, port in source_ports.items()]
        return _state_config(
            component,
            [_out_net("n_q", "u_m", "q", 8)] + slot_nets,
            sources_ports,
            [{"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                      "s_wa": {"kind": "const", "value": 2},
                                      "s_wd": {"kind": "const", "value": 0xAB},
                                      "s_ren": {"kind": "const", "value": 0},
                                      "s_ra": {"kind": "const", "value": 0}}},
             {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 0},
                                      "s_wa": {"kind": "const", "value": 0},
                                      "s_wd": {"kind": "const", "value": 0},
                                      "s_ren": {"kind": "const", "value": 1},
                                      "s_ra": {"kind": "const", "value": 2}}},
             {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                      "s_wa": {"kind": "const", "value": 2},
                                      "s_wd": {"kind": "const", "value": 0x5A},
                                      "s_ren": {"kind": "const", "value": 1},
                                      "s_ra": {"kind": "const", "value": 2}}},
             {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 0},
                                      "s_wa": {"kind": "const", "value": 0},
                                      "s_wd": {"kind": "const", "value": 0},
                                      "s_ren": {"kind": "const", "value": 1},
                                      "s_ra": {"kind": "const", "value": 2}}},
             {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 0},
                                      "s_wa": {"kind": "const", "value": 0},
                                      "s_wd": {"kind": "const", "value": 0},
                                      "s_ren": {"kind": "const", "value": 1},
                                      "s_ra": {"kind": "const", "value": 2}}},
             {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 0},
                                      "s_wa": {"kind": "const", "value": 0},
                                      "s_wd": {"kind": "const", "value": 0},
                                      "s_ren": {"kind": "const", "value": 0},
                                      "s_ra": {"kind": "const", "value": 0}}}],
            [])

    def test_one_r_one_w_comb_read_with_read_first_collision(self):
        # 手推：t0 写 2←AB；t1 组合读 2 → AB；t2 同地址写 5A + 读 → read_first
        # 返回旧值 AB；t3 → 5A；t4 再读确认；t5 r_en=0 → 保持 5A。
        result = ev.evaluate(self._config())
        self.assertEqual(result.status, "passed", result.summary)
        self.assertEqual(_trace_nets(result, "n_q"), [0, 0xAB, 0xAB, 0x5A, 0x5A, 0x5A])

    def test_unwritten_address_reads_x(self):
        config = self._config()
        config["components"][0]["initial"] = "x"       # 初始 x：阵列整阵未定义
        config["stimulus"]["schedule"][1]["assign"]["s_ra"]["value"] = 3
        config["stimulus"]["schedule"][3]["assign"]["s_ra"]["value"] = 3
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q")[1], "x", "未写单元必须读出 x")
        self.assertEqual(_trace_nets(result, "n_q")[2], 0xAB,
                         "写过的单元不受 initial x 影响")

    def test_registered_read_lags_one_cycle(self):
        result = ev.evaluate(self._config(read_latency=1))
        # 寄存读：t1 边沿捕获 t0 写后的阵列 → t1 提交后 q=AB；t2 冲突拍按
        # read_first 捕获旧值 AB；t3 捕获 5A。
        self.assertEqual(_trace_nets(result, "n_q"), [0, 0xAB, 0xAB, 0x5A, 0x5A, 0x5A])

    def test_reset_keeps_the_array_contents(self):
        # latency 1：复位清输出寄存器 q（t4=0），但阵列内容保留（t5 再读仍是 0x5A）。
        config = self._config(read_latency=1)
        config["stimulus"]["reset_pulses"] = [{"at_cycle": 4, "cycles": 1}]
        config["stimulus"]["schedule"][5]["assign"]["s_ren"]["value"] = 1
        config["stimulus"]["schedule"][5]["assign"]["s_ra"]["value"] = 2
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q")[4], 0, "复位清输出寄存器 q")
        self.assertEqual(_trace_nets(result, "n_q")[5], 0x5A,
                         "复位不得清除阵列：t5 再读 2 号单元仍是 0x5A")

    def test_rw_single_write_first(self):
        config = self._config(write_mode="write_first", ports="rw_single")
        # rw_single 槽名不同：直接改 schedule 的 assign 槽（en/we/addr/data）。
        config["stimulus"]["schedule"] = [
            {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                     "s_ren": {"kind": "const", "value": 1},
                                     "s_wa": {"kind": "const", "value": 1},
                                     "s_wd": {"kind": "const", "value": 0x77}}},
            {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                     "s_ren": {"kind": "const", "value": 0},
                                     "s_wa": {"kind": "const", "value": 1}}}]
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q"), [0x77, 0x77],
                         "write_first：同拍写读返回新数据，下一拍读到同值")

    def test_rw_single_read_first_returns_old_data(self):
        config = self._config(write_mode="read_first", ports="rw_single")
        config["stimulus"]["schedule"] = [
            {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                     "s_ren": {"kind": "const", "value": 1},
                                     "s_wa": {"kind": "const", "value": 1},
                                     "s_wd": {"kind": "const", "value": 0x77}}},
            {"cycles": 1, "assign": {"s_wen": {"kind": "const", "value": 1},
                                     "s_ren": {"kind": "const", "value": 0},
                                     "s_wa": {"kind": "const", "value": 1}}}]
        result = ev.evaluate(config)
        self.assertEqual(_trace_nets(result, "n_q"), [0, 0x77],
                         "read_first：同拍返回旧数据 0，下一拍才是 0x77")

    def test_collision_error_mode_is_reported(self):
        config = self._config()
        config["components"][0]["params"]["collision"] = "error"
        result = ev.evaluate(config)
        self.assertEqual(result.status, "unknown")
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("memory_collision:u_m", codes)


class CloseoutFixtureTests(unittest.TestCase):
    """C2 夹具：五类新组件各一份配置。测试只读仓库夹具：T03 校验必须通过，
    evaluate 必须复现手推逐拍 oracle（oracle 先于实现冻结，来源见各 _source.md）。"""

    def test_closeout_fixtures_validate_and_reproduce_their_oracles(self):
        from agent.tools.testbench.validate import validate_config
        cfg_dir = ROOT / "tests" / "fixtures" / "testbench_config" / "positive" / "closeout"
        oracle_dir = ROOT / "tests" / "fixtures" / "testbench_expected" / "closeout"
        for cfg_path in sorted(cfg_dir.glob("*.json")):
            name = cfg_path.stem
            with self.subTest(fixture=name):
                config = json.loads(cfg_path.read_text(encoding="utf-8"))
                prompt = (cfg_dir / "prompts" / ("%s_prompt.txt" % name)).read_text(
                    encoding="utf-8")
                self.assertEqual(validate_config(config, prompt).status, "passed",
                                 "%s must pass the T03 validator" % name)
                oracle = json.loads((oracle_dir / ("%s_oracle.json" % name)).read_text(
                    encoding="utf-8"))
                self.assertEqual(len(oracle["cycles"]), oracle["expanded_cycles"])
                result = ev.evaluate(config)
                self.assertEqual(result.status, "passed", result.summary)
                total = sum(entry["cycles"] for entry in config["stimulus"]["schedule"])
                bindings = {}
                for check in config["checks"]:
                    expect = check.get("expect") or {}
                    when = check.get("when") or {}
                    if (check["kind"] == "output_equals" and expect.get("kind") == "net"
                            and when.get("every_cycle")
                            and not int(check.get("latency_cycles") or 0)
                            and not int(when.get("from_cycle", 0))
                            and int(when.get("to_cycle", -1)) == total - 1):
                        bindings[check["target_port"]] = expect["ref"]
                trace = result.evidence["trace"]
                for row in oracle["cycles"]:
                    for port, expected in row["expected"].items():
                        self.assertEqual(trace[row["t"]]["nets"].get(bindings[port]),
                                         expected,
                                         "%s t=%d port %s" % (name, row["t"], port))


def _stim_config(schedule, width=8, extra_nets=(), components=(), checks=(),
                 constants=()):
    """reg u_r 每拍装载 d（或纯激励观测）；schedule 直接给定。"""
    config = {
        "config_id": "closeout.c3-stim",
        "interface": {"design_top": "TopModule",
                      "ports": [port("clk", "input", 1), port("rst_n", "input", 1),
                                port("d", "input", width)]},
        "clocking": _clocking(), "constants": list(constants),
        "nets": [{"id": "n_d", "width": width, "signed": False,
                  "driver": {"kind": "stimulus", "source": "s_d"}}] + list(extra_nets),
        "components": list(components) or
                      [{"id": "u_r", "kind": "reg", "params": {"width": width},
                        "inputs": {"d": "n_d"}, "initial": "zero",
                        "reset": {"mode": "async", "polarity": "active_low",
                                  "value": "from_clocking"},
                        "priority": ["reset", "enable", "hold"],
                        "outputs": [{"name": "q", "timing": "committed"}]}],
        "stimulus": {"sources": [{"id": "s_d", "port": "d"}],
                     "schedule": schedule, "drain_cycles": 0, "reset_pulses": []},
        "checks": list(checks),
    }
    return config


def _lcg(state):
    """PROPOSALS-C3 冻结的 64 位 LCG——独立复算，不从实现读数。"""
    state = (state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
    return state, state >> 33


def _drive_sequence(result, cycles):
    return [row["inputs"].get("d") for row in result.evidence["trace"][:cycles]]


class StimulusHoldTests(unittest.TestCase):
    """C3 hold：保持该槽上一拍驱动值；首拍无前值 → x + 显式 finding。"""

    def test_hold_keeps_the_previous_cycle_value_across_entries(self):
        config = _stim_config([
            {"cycles": 2, "assign": {"s_d": {"kind": "const", "value": 5}}},
            {"cycles": 2, "assign": {"s_d": {"kind": "const", "value": 9}}},
            {"cycles": 2, "assign": {"s_d": {"kind": "hold"}}}])
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 6), [5, 5, 9, 9, 9, 9],
                         "hold 必须保持上一拍值且跨条目续用，不得补 0")

    def test_hold_without_a_prior_value_is_an_error_not_zero(self):
        config = _stim_config([{"cycles": 2, "assign": {"s_d": {"kind": "hold"}}}])
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 2), ["x", "x"])
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("stimulus_hold_no_prior:s_d", codes)
        self.assertEqual(result.status, "unknown")


class StimulusToggleTests(unittest.TestCase):
    """C3 toggle：每消费拍翻转，起始值 value，跨条目续用。"""

    def test_toggle_alternates_every_consumed_cycle_across_entries(self):
        config = _stim_config([
            {"cycles": 3, "assign": {"s_d": {"kind": "toggle", "value": 1}}},
            {"cycles": 2, "assign": {"s_d": {"kind": "toggle"}}}])
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 5), [1, 0, 1, 0, 1])


class StimulusRandomTests(unittest.TestCase):
    """C3 random：冻结 LCG（独立复算）；uniform 于端口全宽；weighted 按平行权重。"""

    def test_uniform_uses_the_frozen_lcg_over_the_port_width(self):
        config = _stim_config([
            {"cycles": 5, "assign": {"s_d": {"kind": "random", "seed": 7,
                                             "distribution": "uniform"}}}])
        state, expected = 7, []
        for _ in range(5):
            state, draw = _lcg(state)
            expected.append(draw % 256)
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 5), expected,
                         "同配置同种子必须可复现冻结序列（独立 LCG 复算）")
        # 序列可复现性：两次求值一致
        again = ev.evaluate(config)
        self.assertEqual(_drive_sequence(again, 5), expected)

    def test_weighted_pairs_values_with_parallel_weights(self):
        config = _stim_config([
            {"cycles": 6, "assign": {"s_d": {"kind": "random", "seed": 1,
                                             "distribution": "weighted",
                                             "values": [10, 20],
                                             "weights": [1, 3]}}}])
        state, expected = 1, []
        for _ in range(6):
            state, draw = _lcg(state)
            pick = draw % 4
            expected.append(10 if pick < 1 else 20)
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 6), expected)


class StimulusNetTests(unittest.TestCase):
    """C3 net 闭环激励：读上一拍提交值，逐拍交织；首拍无前值显式报错。"""

    def _config(self):
        counter = {"id": "u_c", "kind": "counter",
                   "params": {"width": 8, "direction": "up", "step": "n_one",
                              "on_limit": "wrap"},
                   "inputs": {"enable": "n_one", "step": "n_one"}, "initial": "zero",
                   "reset": {"mode": "async", "polarity": "active_low",
                             "value": "from_clocking"},
                   "priority": ["reset", "count", "hold"],
                   "outputs": [{"name": "q", "timing": "committed"}]}
        reg = {"id": "u_r", "kind": "reg", "params": {"width": 8},
               "inputs": {"d": "n_d"}, "initial": "zero",
               "reset": {"mode": "async", "polarity": "active_low",
                         "value": "from_clocking"},
               "priority": ["reset", "enable", "hold"],
               "outputs": [{"name": "q", "timing": "committed"}]}
        return _stim_config(
            [{"cycles": 4, "assign": {"s_d": {"kind": "net", "ref": "n_cnt"}}}],
            extra_nets=[_const_net("n_one", "c_one", 8),
                        _out_net("n_cnt", "u_c", "q", 8),
                        _out_net("n_rq", "u_r", "q", 8)],
            components=[counter, reg],
            checks=[])
        # 注意：n_one 常量网宽度 8 供 8 位 step 引用。

    def test_closed_loop_reads_the_previous_committed_value(self):
        config = self._config()
        for const in config.get("constants", []):
            pass
        config["constants"] = [{"id": "c_one", "value": 1, "width": 8, "signed": False}]
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        # reg 每拍装载 d=s(net n_cnt)：Q_t = cnt_{t-1} → [x, 1, 2, 3]；
        # 一次性预展开全部输入算不出这个结果。
        self.assertEqual([row["nets"].get("n_rq") for row in trace], ["x", 1, 2, 3])
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertIn("stimulus_net_no_prior:s_d", codes)
        self.assertEqual(result.status, "unknown")


class StimulusCounterWrapTests(unittest.TestCase):
    """C3 counter 审计：wrap 字段两种读法必须可区分；范围耗尽按消费拍展开。"""

    def test_wrap_true_cycles_back_to_the_start(self):
        config = _stim_config([
            {"cycles": 6, "assign": {"s_d": {"kind": "counter", "from": 0, "to": 3,
                                             "step": 1, "wrap": True}}}])
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 6), [0, 1, 2, 3, 0, 1])

    def test_wrap_false_holds_the_last_value(self):
        config = _stim_config([
            {"cycles": 6, "assign": {"s_d": {"kind": "counter", "from": 0, "to": 3,
                                             "step": 1}}}])
        result = ev.evaluate(config)
        self.assertEqual(_drive_sequence(result, 6), [0, 1, 2, 3, 3, 3],
                         "未声明 wrap 时保持末值（解释选择，PROPOSALS-C3）")


def _comb_component(kind, params, inputs, out_width=8):
    """inputs: {slot: (const_value, width, signed)} → 常量网直连。"""
    constants, nets, merged_inputs = [], [], {}
    for index, (slot, (value, width, signed)) in enumerate(sorted(inputs.items())):
        cid, nid = "c_%s" % slot, "n_%s" % slot
        constants.append({"id": cid, "value": value, "width": width, "signed": signed})
        nets.append({"id": nid, "width": width, "signed": signed,
                     "driver": {"kind": "const", "constant": cid}})
        merged_inputs[slot] = nid
    component = dict(kind=kind, params=params, inputs=merged_inputs,
                     out_width=out_width, id="u_comb")
    if "out_width" in params.get("_raw", {}):
        pass
    return component, constants, nets


def _comb_config(components, constants, nets, output_net_id, out_width=8, extra_ports=()):
    return {
        "config_id": "closeout.c4-comb",
        "interface": {"design_top": "TopModule",
                      "ports": [port("clk", "input", 1), port("rst_n", "input", 1),
                                port("y", "output", out_width)] + list(extra_ports)},
        "clocking": _clocking(), "constants": constants, "nets": nets + [
            _out_net(output_net_id[0], output_net_id[1], output_net_id[2], out_width)],
        "components": components,
        "stimulus": {"sources": [], "schedule": [{"cycles": 1, "assign": {}}],
                     "drain_cycles": 0, "reset_pulses": []},
        "checks": []}


def _comb_value(kind, params, inputs, out_width=8, output=None, signed_out=False):
    component, constants, nets = _comb_component(kind, params, inputs, out_width)
    nets.append({"id": "n_y", "width": out_width, "signed": signed_out,
                 "driver": {"kind": "component_output", "instance": "u_comb",
                            "output": output or "out"}})
    # 常量网驱动：comb 组件的输入网 id 是 n_<slot>，由 const 网承担
    config = _comb_config([component], constants, nets, ("y", "u_comb", output or "out"),
                          out_width)
    result = ev.evaluate(config)
    return result, result.evidence["trace"][0]["nets"].get("n_y")


class CombOpsAuditTests(unittest.TestCase):
    """C4 组合件参数级审计：每个 op 的数值断言（工作包 §7）。"""

    def test_ashr_sign_fills_and_big_shifts_are_defined(self):
        _, value = _comb_value("shift", {"op": "ashr", "amount": 2},
                               {"a": (0xFC, 8, True)}, 8)
        self.assertEqual(value, 0xFF)
        _, value = _comb_value("shift", {"op": "shl", "amount": 8},
                               {"a": (0xAB, 8, False)}, 8)
        self.assertEqual(value, 0, "移位量 ≥ 宽度 → 0（§3.2）")
        _, value = _comb_value("shift", {"op": "ashr", "amount": 8},
                               {"a": (0xAB, 8, True)}, 8)
        self.assertEqual(value, 0xFF, "ashr 大移位量按符号填充")
        _, value = _comb_value("shift", {"op": "rotl", "amount": 4},
                               {"a": (0xAB, 8, False)}, 8)
        self.assertEqual(value, 0xBA)
        _, value = _comb_value("shift", {"op": "rotr", "amount": 4},
                               {"a": (0xAB, 8, False)}, 8)
        self.assertEqual(value, 0xBA)

    def test_mul_high_and_low_split_the_full_product(self):
        _, low = _comb_value("arith", {"op": "mul_low"}, {"a": (0xFF, 8, False),
                                                          "b": (0xFF, 8, False)}, 8)
        _, high = _comb_value("arith", {"op": "mul_high"}, {"a": (0xFF, 8, False),
                                                            "b": (0xFF, 8, False)}, 8)
        self.assertEqual((low, high), (0x01, 0xFE))

    def test_arith_overflow_flag_covers_carry_borrow_and_mul(self):
        result, ovf = _comb_value("arith", {"op": "add", "emit_overflow": True},
                                  {"a": (0xFF, 8, False), "b": (0x01, 8, False)}, 8,
                                  output="ovf")
        self.assertEqual(ovf, 1)
        _, ovf = _comb_value("arith", {"op": "sub", "emit_overflow": True},
                             {"a": (0x01, 8, False), "b": (0x02, 8, False)}, 8,
                             output="ovf")
        self.assertEqual(ovf, 1, "sub 的借位必须置 ovf")
        _, ovf = _comb_value("arith", {"op": "mul_low", "emit_overflow": True},
                             {"a": (0x10, 8, False), "b": (0x10, 8, False)}, 8,
                             output="ovf")
        self.assertEqual(ovf, 1)

    def test_sext_zext_and_concat_composition(self):
        _, value = _comb_value("bits", {"op": "sext"}, {"a": (0xFF, 8, True)}, 16)
        self.assertEqual(value, 0xFFFF)
        _, value = _comb_value("bits", {"op": "zext"}, {"a": (0xFF, 8, True)}, 16)
        self.assertEqual(value, 0x00FF)
        component, constants, nets = _comb_component(
            "bits", {"op": "concat"},
            {"a": (0x1, 4, False), "b": (0x2, 4, False), "c": (0x3, 4, False)}, 12)
        nets.append({"id": "n_y", "width": 12, "signed": False,
                     "driver": {"kind": "component_output", "instance": "u_comb",
                                "output": "out"}})
        config = _comb_config([component], constants, nets, ("y", "u_comb", "out"), 12)
        value = ev.evaluate(config).evidence["trace"][0]["nets"].get("n_y")
        self.assertEqual(value, 0x123, "concat 按输入名序左到右高位到低位")

    def test_encode_priority_direction_and_valid(self):
        _, value = _comb_value("encode", {"n": 4, "priority": "low"},
                               {"a": (0b0110, 4, False)}, 2)
        self.assertEqual(value, 1)
        _, value = _comb_value("encode", {"n": 4, "priority": "high"},
                               {"a": (0b0110, 4, False)}, 2)
        self.assertEqual(value, 2)
        _, value = _comb_value("encode", {"n": 4, "priority": "high"},
                               {"a": (0, 4, False)}, 2, output="valid")
        self.assertEqual(value, 0, "全 0 → valid=0")
        _, value = _comb_value("encode", {"n": 4, "priority": "high"},
                               {"a": (0b0100, 4, False)}, 2, output="valid")
        self.assertEqual(value, 1)

    def test_decode_overflow_gives_zero_not_x(self):
        _, value = _comb_value("decode", {"n": 4}, {"a": (4, 3, False)}, 4)
        self.assertEqual(value, 0, "a ≥ n → 全 0，明确不产生 x")
        _, value = _comb_value("decode", {"n": 4}, {"a": (3, 3, False)}, 4)
        self.assertEqual(value, 0b1000)

    def test_signed_min_and_neg(self):
        _, value = _comb_value("arith", {"op": "min"}, {"a": (0xFE, 8, True),
                                                        "b": (0x01, 8, True)}, 8)
        self.assertEqual(value, 0xFE, "signed min 取 -2")
        _, value = _comb_value("arith", {"op": "neg"}, {"a": (0x01, 8, True)}, 8)
        self.assertEqual(value, 0xFF)

    def test_reduce_priority_select_low_polarity_and_mux_out_of_range(self):
        _, value = _comb_value("reduce", {"op": "xor"}, {"a": (0b101, 3, False)}, 1)
        self.assertEqual(value, 0)
        component, constants, nets = _comb_component(
            "priority_select", {"n": 2, "polarity": "low"},
            {"c0": (1, 1, False), "c1": (0, 1, False),
             "in0": (11, 8, False), "in1": (22, 8, False), "else": (33, 8, False)})
        nets.append({"id": "n_y", "width": 8, "signed": False,
                     "driver": {"kind": "component_output", "instance": "u_comb",
                                "output": "out"}})
        config = _comb_config([component], constants, nets, ("y", "u_comb", "out"), 8)
        self.assertEqual(ev.evaluate(config).evidence["trace"][0]["nets"].get("n_y"), 22,
                         "polarity low：第一个为 0 的条件胜出")
        _, value = _comb_value("mux", {"select_width": 1},
                               {"sel": (2, 2, False), "in0": (1, 8, False),
                                "in1": (2, 8, False)}, 8)
        self.assertEqual(value, "x", "sel 越界 → x，不做默认选择")

    def test_x_is_never_optimised_through_bool_or_identity(self):
        _, value = _comb_value("logic", {"op": "and"},
                               {"a": (0, 8, False), "b": ("x", 8, False)}, 8)
        self.assertEqual(value, "x", "0 AND x 必须是 x（以 == 判定字符串 x，"
                                     "不依赖 Python 对象同一性）")
        _, value = _comb_value("logic", {"op": "and"},
                               {"a": ("z", 8, False), "b": (1, 8, False)}, 8)
        self.assertEqual(value, "x", "z 与 x 同一处理（§3.2）")


class StatefulAuditTests(unittest.TestCase):
    """C4 状态组件参数级审计（工作包 §7：reg/counter/queue 的剩余缺口）。"""

    def test_reg_nonzero_reset_wins_over_same_cycle_load(self):
        config = _reg_config([])
        config["clocking"]["reset"]["value"] = 5
        config["stimulus"]["reset_pulses"] = [{"at_cycle": 1, "cycles": 1}]
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        self.assertEqual(trace[1]["nets"]["n_q"], 5,
                         "中途复位取非零复位值 5，压过同拍 d=7 的装载")

    def test_reg_prior_and_committed_views_of_one_state(self):
        config = _reg_config([])
        config["components"][0]["outputs"].append({"name": "q_prev", "timing": "prior"})
        config["nets"].append(_out_net("n_q_prev", "u_r", "q_prev", 8))
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        # q_prev(prior)=Q_{t-1}，q(committed)=Q_t：t1 时 [3, 7]——同一份状态两个视图
        self.assertEqual(trace[1]["nets"]["n_q_prev"], 3)
        self.assertEqual(trace[1]["nets"]["n_q"], 7)

    def test_counter_dynamic_direction_sel_flips_direction(self):
        config = _stim_config(
            [{"cycles": 4, "assign": {"s_d": {"kind": "const", "value": 0},
                                      "s_dir": {"kind": "sequence",
                                                "values": [0, 1, 0, 1]}}}],
            constants=[{"id": "c_one", "value": 1, "width": 8, "signed": False}],
            extra_nets=[_const_net("n_one", "c_one", 8),
                        {"id": "n_dir", "width": 1, "signed": False,
                         "driver": {"kind": "stimulus", "source": "s_dir"}}],
            components=[{"id": "u_c", "kind": "counter",
                         "params": {"width": 8, "direction": "up", "step": "n_one",
                                    "on_limit": "wrap"},
                         "inputs": {"enable": "n_one", "step": "n_one",
                                    "direction_sel": "n_dir"},
                         "initial": "zero",
                         "reset": {"mode": "async", "polarity": "active_low",
                                   "value": "from_clocking"},
                         "priority": ["reset", "count", "hold"],
                         "outputs": [{"name": "q", "timing": "committed"}]}])
        config["stimulus"]["sources"].append({"id": "s_dir", "port": "dir"})
        config["interface"]["ports"].append(port("dir", "input", 1))
        result = ev.evaluate(config)
        self.assertEqual([row["nets"].get("n_d") if False else None for row in []], [])
        # 需要看 counter 的 q：加一个输出网
        config["nets"].append(_out_net("n_cnt", "u_c", "q", 8))
        result = ev.evaluate(config)
        # direction_sel=1 → 与 up 相反：[1, 0, 1, 0]
        self.assertEqual([row["nets"].get("n_cnt") for row in result.evidence["trace"]],
                         [1, 0, 1, 0])

    def test_counter_non_full_range_wrap_hold_saturate_differ(self):
        def limited(on_limit):
            config = _stim_config(
                [{"cycles": 3, "assign": {"s_d": {"kind": "const", "value": 0}}}],
                extra_nets=[_const_net("n_one", "c_one", 8)],
                components=[{"id": "u_c", "kind": "counter",
                             "params": {"width": 8, "direction": "up", "step": "n_one",
                                        "limit_low": 10, "limit_high": 13,
                                        "on_limit": on_limit},
                             "inputs": {"enable": "n_one", "step": "n_one",
                                        "load": "n_load", "load_value": "c_load"},
                             "initial": "zero",
                             "reset": {"mode": "async", "polarity": "active_low",
                                       "value": "from_clocking"},
                             "priority": ["reset", "load", "count", "hold"],
                             "outputs": [{"name": "q", "timing": "committed"}]}])
            # 装载 12 起步（limit_low=10 未连接 load 网则不装载——改用 initial）
            config["components"][0]["initial"] = {"const": "c_init"}
            config["components"][0]["reset"]["value"] = 12
            config["constants"] = [{"id": "c_init", "value": 12, "width": 8,
                                    "signed": False},
                                   {"id": "c_one", "value": 1, "width": 8,
                                    "signed": False},
                                   {"id": "c_load", "value": 0, "width": 8,
                                    "signed": False}]
            config["nets"] = [net for net in config["nets"]
                              if net["id"] not in ("n_load",)]
            config["components"][0]["inputs"] = {"enable": "n_one", "step": "n_one"}
            config["nets"].append(_out_net("n_cnt", "u_c", "q", 8))
            return [row["nets"].get("n_cnt") for row in
                    ev.evaluate(config).evidence["trace"]]
        # 从 12 起每拍 +1：Q0=13；Q1 候选 14 越界(>13) → wrap low+(14-10)%4=10；Q2=11。
        self.assertEqual(limited("wrap"), [13, 10, 11],
                         "非满量程 wrap 回到区间另一端（对满量程 0..255 的判别扩展）")
        self.assertEqual(limited("hold"), [13, 13, 13])
        self.assertEqual(limited("saturate"), [13, 13, 13],
                         "向上饱和停在 limit_high")

    def test_queue_same_cycle_both_pushes_then_pops(self):
        config = _stim_config(
            [{"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 7}}},
             {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 8}}},
             {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 9}}}],
            extra_nets=[_out_net("n_cnt_q", "u_q", "dout", 8),
                        _out_net("n_cnt_c", "u_q", "count", 4)],
            components=[{"id": "u_q", "kind": "queue",
                         "params": {"depth": 4, "width": 8, "count_width": 3,
                                    "enq_latency": 0, "deq_latency": 0,
                                    "same_cycle_rw": "both",
                                    "on_full_enq": "drop", "on_empty_deq": "hold",
                                    "dout_semantics": "last_popped_hold",
                                    "output_hold": True},
                         "inputs": {"enq": "n_enq", "deq": "n_deq",
                                    "data_in": "n_d"},
                         "initial": "zero",
                         "reset": {"mode": "async", "polarity": "active_low",
                                   "value": "from_clocking"},
                         "priority": ["reset", "clear_and_load", "enq", "deq", "hold"],
                         "outputs": [{"name": "dout", "timing": "committed"},
                                     {"name": "count", "timing": "committed"}]}])
        # enq/deq 由常量网恒 1 驱动：t0 入队 7，t1 入队 8 且同拍弹出 7，t2 入队 9 弹出 8
        config["constants"] = [{"id": "c_one", "value": 1, "width": 1, "signed": False}]
        config["nets"].extend([_const_net("n_enq", "c_one"),
                               _const_net("n_deq", "c_one")])
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        self.assertEqual([row["nets"].get("n_cnt_c") for row in trace], [0, 0, 0],
                         "both：先入后出，占用数恒 0")
        self.assertEqual([row["nets"].get("n_cnt_q") for row in trace], [7, 8, 9],
                         "both：dout=当拍弹出的本拍入队字")
        # 判别：deq_first 在 t0 空队列先弹（不动）再入队 → count=1、dout 保持 0。
        config["components"][0]["params"]["same_cycle_rw"] = "deq_first"
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        self.assertEqual([row["nets"].get("n_cnt_c") for row in trace], [1, 1, 1])
        self.assertEqual([row["nets"].get("n_cnt_q") for row in trace], [0, 7, 8])

    def test_queue_empty_error_deq_is_undefined(self):
        config = _stim_config(
            [{"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 7}}},
             {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 0}}},
             {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 0}}}],
            constants=[{"id": "c_one", "value": 1, "width": 1, "signed": False}],
            extra_nets=[_out_net("n_qd", "u_q", "dout", 8),
                        _const_net("n_enq", "c_one"),
                        {"id": "n_deq", "width": 1, "signed": False,
                         "driver": {"kind": "stimulus", "source": "s_deq"}}],
            components=[{"id": "u_q", "kind": "queue",
                         "params": {"depth": 1, "width": 8, "count_width": 2,
                                    "enq_latency": 0, "deq_latency": 0,
                                    "same_cycle_rw": "reject",
                                    "on_full_enq": "drop", "on_empty_deq": "error",
                                    "dout_semantics": "last_popped_hold",
                                    "output_hold": True},
                         "inputs": {"enq": "n_enq", "deq": "n_deq",
                                    "data_in": "n_d"},
                         "initial": "zero",
                         "reset": {"mode": "async", "polarity": "active_low",
                                   "value": "from_clocking"},
                         "priority": ["reset", "enq", "deq", "hold"],
                         "outputs": [{"name": "dout", "timing": "committed"}]}])
        config["stimulus"]["sources"].extend([{"id": "s_deq", "port": "deq"},
                                              {"id": "s_enq", "port": "enq"}])
        config["interface"]["ports"].extend([port("deq", "input", 1),
                                             port("enq", "input", 1)])
        config["nets"].append({"id": "n_enq", "width": 1, "signed": False,
                               "driver": {"kind": "stimulus", "source": "s_enq"}})
        config["stimulus"]["schedule"] = [
            {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 7},
                                     "s_deq": {"kind": "const", "value": 0},
                                     "s_enq": {"kind": "const", "value": 1}}},
            {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 0},
                                     "s_deq": {"kind": "const", "value": 1},
                                     "s_enq": {"kind": "const", "value": 0}}},
            {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 0},
                                     "s_deq": {"kind": "const", "value": 1},
                                     "s_enq": {"kind": "const", "value": 0}}}]
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        # t0 入队 7；t1 弹出（dout=7）；t2 空弹出且 on_empty_deq=error → x。
        self.assertEqual([row["nets"].get("n_qd") for row in trace], [0, 7, "x"])

    def test_queue_error_enq_on_full_is_undefined(self):
        config = _stim_config(
            [{"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 7}}},
             {"cycles": 1, "assign": {"s_d": {"kind": "const", "value": 8}}}],
            extra_nets=[_out_net("n_qd", "u_q", "dout", 8)],
            components=[{"id": "u_q", "kind": "queue",
                         "params": {"depth": 1, "width": 8, "count_width": 2,
                                    "enq_latency": 0, "deq_latency": 0,
                                    "same_cycle_rw": "reject",
                                    "on_full_enq": "error", "on_empty_deq": "hold",
                                    "dout_semantics": "last_popped_hold",
                                    "output_hold": True},
                         "inputs": {"enq": "n_enq", "deq": "n_zero",
                                    "data_in": "n_d"},
                         "initial": "zero",
                         "reset": {"mode": "async", "polarity": "active_low",
                                   "value": "from_clocking"},
                         "priority": ["reset", "enq", "deq", "hold"],
                         "outputs": [{"name": "dout", "timing": "committed"}]}])
        config["constants"] = [{"id": "c_one", "value": 1, "width": 1, "signed": False},
                               {"id": "c_zero", "value": 0, "width": 1, "signed": False}]
        config["nets"].extend([_const_net("n_enq", "c_one"),
                               _const_net("n_zero", "c_zero")])
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        self.assertEqual(trace[1]["nets"]["n_qd"], "x",
                         "on_full_enq=error：满时入队 → 状态未定义")


class DependencyGraphAuditTests(unittest.TestCase):
    """C4 次态依赖图：step/amount/条件 AST 的引用都产生边；环被拒绝。"""

    def test_counter_step_referencing_own_committed_output_is_a_cycle(self):
        config = _stim_config(
            [{"cycles": 2, "assign": {"s_d": {"kind": "const", "value": 0}}}],
            constants=[{"id": "c_one", "value": 1, "width": 8, "signed": False}],
            extra_nets=[_const_net("n_one", "c_one", 8),
                        _out_net("n_cnt", "u_c", "q", 8)],
            components=[{"id": "u_c", "kind": "counter",
                         "params": {"width": 8, "direction": "up", "step": "n_cnt",
                                    "on_limit": "wrap"},
                         "inputs": {"enable": "n_one", "step": "n_cnt"},
                         "initial": "zero",
                         "reset": {"mode": "async", "polarity": "active_low",
                                   "value": "from_clocking"},
                         "priority": ["reset", "count", "hold"],
                         "outputs": [{"name": "q", "timing": "committed"}]}])
        result = ev.evaluate(config)
        self.assertEqual(result.status, "unknown")
        codes = [item["error_code"] for item in result.evidence["findings"]]
        self.assertTrue(any(code.startswith("next_state_cycle:") for code in codes),
                        codes)

    def test_committed_chain_through_two_counters_is_computed_in_order(self):
        # r_cnt1 committed q → cnt2 的 step：cnt2 依赖 cnt1，同拍链式求解合法。
        config = _stim_config(
            [{"cycles": 3, "assign": {"s_d": {"kind": "const", "value": 0}}}],
            constants=[{"id": "c_one", "value": 1, "width": 8, "signed": False}],
            extra_nets=[_const_net("n_one", "c_one", 8),
                        _out_net("n_cnt1", "u_c1", "q", 8),
                        _out_net("n_cnt2", "u_c2", "q", 8)],
            components=[
                {"id": "u_c1", "kind": "counter",
                 "params": {"width": 8, "direction": "up", "step": "n_one",
                            "on_limit": "wrap"},
                 "inputs": {"enable": "n_one", "step": "n_one"}, "initial": "zero",
                 "reset": {"mode": "async", "polarity": "active_low",
                           "value": "from_clocking"},
                 "priority": ["reset", "count", "hold"],
                 "outputs": [{"name": "q", "timing": "committed"}]},
                {"id": "u_c2", "kind": "counter",
                 "params": {"width": 8, "direction": "up", "step": "n_cnt1",
                            "on_limit": "wrap"},
                 "inputs": {"enable": "n_one", "step": "n_cnt1"}, "initial": "zero",
                 "reset": {"mode": "async", "polarity": "active_low",
                           "value": "from_clocking"},
                 "priority": ["reset", "count", "hold"],
                 "outputs": [{"name": "q", "timing": "committed"}]}])
        result = ev.evaluate(config)
        trace = result.evidence["trace"]
        # c1 = [1,2,3]；c2 每拍加 c1 的 committed 值：[1, 3, 6]
        self.assertEqual([row["nets"].get("n_cnt1") for row in trace], [1, 2, 3])
        self.assertEqual([row["nets"].get("n_cnt2") for row in trace], [1, 3, 6],
                         "依赖图决定求解序：cnt2 用同拍已解出的 cnt1 committed 值")


if __name__ == "__main__":
    unittest.main()
