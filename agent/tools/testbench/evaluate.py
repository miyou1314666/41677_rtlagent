"""Component evaluation and per-cycle timing schedule for testbench configurations.

T04's job is narrow but consequential: given a configuration that T03 has already accepted,
build the model, run the declared stimulus, and compute the **correct answer for every cycle**
that T05 will bake into the testbench. A wrong width, reset value or prior/committed choice
here silently turns correct RTL into a failing testbench, so every judgement in this module
follows the frozen contract (T02-CONTRACT-DRAFT §3, §4, §5) rather than local preference.

The tool never calls a model, never starts a simulator, and never opens a path from config or
caller content. Like `config_validate`, its only file read is a bundled resource - none here.

Value model
-----------
An `X` means undefined (Verilog `x`/`z` folded together, since the contract forbids optimistic
simplification: any `x` input makes the output `x`, §3.2). Defined values are Python ints held
at their declared width; sign is carried per net/port/constant because §3.2 forbids implicit
sign promotion.
"""

from dataclasses import dataclass, field
import hashlib
import json

from agent.tools.types import ToolResult


VERSION = "t04-testbench-evaluate-v1"

X = "x"

# §4.1/§4.3：九类状态组件全部按契约实现；未知 kind 仍报 unsupported。
EVALUATED_COMBINATIONAL = ("arith", "logic", "compare", "reduce", "shift", "mux", "bits",
                           "decode", "encode", "priority_select", "lut")
EVALUATED_STATEFUL = ("reg", "counter", "queue", "bcd_counter", "gray_counter",
                      "shift_register", "fsm", "timer", "memory")
UNSUPPORTED_STATEFUL = ()

# §5.4 的十一种检查里，本版本能仅凭模型轨迹判定的只有这些；其余需要 DUT 侧信号
# （边沿计数、在途序列、握手），属于 T05 的真实仿真判定，不在这里假装能判。
CHECK_KINDS_EVALUATED = ("output_equals", "never_unknown", "output_stable", "final_value",
                         "queue_protocol")
CHECK_KINDS_DEFERRED = ("output_in_range", "output_changed_by", "pulse_count", "sequence_next",
                        "handshake", "fsm_path")


def config_sha256(config):
    """Identity of the JSON configuration used by evaluation and generation."""
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=True).encode("utf-8")).hexdigest()

# §4.2 大移位量与旋转规则，写死在契约里，不留给实现选择。
SHIFT_OPS = ("shl", "shr", "ashr", "rotl", "rotr")
ARITH_OPS = ("add", "sub", "mul_low", "mul_high", "neg", "min", "max")
LOGIC_OPS = ("and", "or", "xor", "nand", "nor", "xnor", "not")
COMPARE_OPS = ("eq", "ne", "lt", "le", "gt", "ge")
BITS_OPS = ("slice", "concat", "zext", "sext", "truncate")


def to_unsigned(value, width):
    return value & ((1 << width) - 1)


def to_signed(value, width):
    unsigned = to_unsigned(value, width)
    if width and unsigned >> (width - 1):
        return unsigned - (1 << width)
    return unsigned


class _Snapshot:
    """A stateful element at one instant: scalar state, plus per-kind payload.

    `prior` and `committed` (§3.3) are two views of the *same* snapshot pair: the engine keeps
    Q_{t-1} and Q_t side by side, so a `prior` output can never be read as the new state.
    Extra payload per kind: queue storage (`elements`/`dout`/`count`/`overflowed`), BCD carry
    pulse, shift-register serial output, FSM state identity and this cycle's taken transition,
    timer run/pulse bookkeeping, memory array contents.
    """

    def __init__(self, value=0, elements=(), dout=None, count=None, overflowed=0,
                 state=None, carry=0, serial_out=0, trans_from=None, trans_to=None,
                 busy=0, done_remaining=0, frozen=0, reload_pending=None,
                 memory=None, memory_default=X, pending=None):
        self.value = value
        self.elements = tuple(elements)
        self.dout = value if dout is None else dout
        self.count = len(self.elements) if count is None else count
        self.overflowed = overflowed
        self.state = state
        self.carry = carry
        self.serial_out = serial_out
        self.trans_from = trans_from
        self.trans_to = trans_to
        self.busy = busy
        self.done_remaining = done_remaining
        self.frozen = frozen
        self.reload_pending = reload_pending
        self.memory = {} if memory is None else memory
        self.memory_default = memory_default
        self.pending = {} if pending is None else pending

    def view(self, timing):
        return self


class _State:
    """One stateful element across the cycle boundary."""

    def __init__(self, component, initial):
        self.component = component
        self.id = component["id"]
        self.previous = initial
        self.current = initial

    def commit(self):
        self.previous = self.current

    def reset_to(self, snapshot):
        self.previous = snapshot
        self.current = snapshot


@dataclass
class _Model:
    """The built model: nets, components, dependency order and per-cycle engine state."""

    config: dict
    errors: list = field(default_factory=list)
    unsupported: list = field(default_factory=list)
    stimulus_errors: list = field(default_factory=list)

    @property
    def ports(self):
        return {port["name"]: port for port in self.config["interface"]["ports"]}

    @property
    def nets(self):
        return {net["id"]: net for net in self.config["nets"]}

    @property
    def components(self):
        return {item["id"]: item for item in self.config["components"]}

    @property
    def constants(self):
        return {item["id"]: item for item in self.config["constants"]}

    @property
    def sources(self):
        return {item["id"]: item for item in self.config["stimulus"]["sources"]}

    @property
    def clocking(self):
        return self.config.get("clocking") or {}

    @property
    def reset(self):
        return self.clocking.get("reset") or {}

    def net_width(self, net_id):
        net = self.nets.get(net_id) or {}
        return int(net.get("width", 1)), bool(net.get("signed", False))

    def output_net(self, instance, name):
        for net in self.config["nets"]:
            driver = net.get("driver") or {}
            if driver.get("kind") == "component_output" and driver.get("instance") == instance \
                    and driver.get("output") == name:
                return net["id"]
        return None


def expand_stimulus(model):
    """展开成有限拍序列：每拍的驱动值 + 该拍复位是否有效（§2.7、§3.4）。

    `counter` 的展开长度由所属条目的 `cycles` 决定，声明范围只用于端点，绝不枚举
    （T03 的 V05/R04 教训）。`hold`/`toggle`/`random` 是**逐拍状态化**展开：hold 取
    该槽上一拍驱动值（首拍无前值 → x + `stimulus_hold_no_prior`），toggle 每消费拍
    在 0/1 间翻转（起始值 `value`，跨条目续用），random 用规范冻结的 64 位 LCG
    （state' = state*6364136223846793005 + 1442695040888963407 mod 2^64，输出取
    state>>33；每槽独立发生器跨条目续用——见 PROPOSALS-C3）。`net`（闭环）引用
    模型网、读**上一拍**提交值，不能一次性预展开，由 `run_cycles` 逐拍注入；
    首拍无前值 → x + `stimulus_net_no_prior`（一拍延迟也使网间闭环天然无组合环）。
    """
    total = sum(entry["cycles"] for entry in model.config["stimulus"]["schedule"])
    drives = [{} for _ in range(total)]
    patterns = [{} for _ in range(total)]
    cursor = 0
    for entry in model.config["stimulus"]["schedule"]:
        cycles = int(entry["cycles"])
        for slot, pattern in sorted((entry.get("assign") or {}).items()):
            kind = pattern.get("kind")
            for offset in range(cycles):
                patterns[cursor + offset][slot] = (pattern, offset, cycles)
        cursor += cycles

    # §3.1 定死：周期号从**复位释放后的第一个有效采样边沿**起算为 0，所以
    # `clocking.reset.assert_cycles` 落在 t<0 的初始相位里，不占用 schedule 的编号空间；
    # schedule 内唯一能让复位有效的途径是 `reset_pulses`（§2.7）。六份 traces 的逐拍表
    # 与此一致（ex3 c1 装载 42、ex4 c1 入队成功，而两者 assert_cycles 都是 2）。
    reset_port = (model.reset.get("port"))
    asserted = set()
    for pulse in model.config["stimulus"].get("reset_pulses") or []:
        at, length = int(pulse["at_cycle"]), int(pulse["cycles"])
        asserted.update(range(at, min(at + length, total)))
    return drives, asserted, total, reset_port, patterns


def _pattern_value(model, pattern, slot, offset, cycles, kind,
                   toggle_state, random_state, last_value):
    """一个激励槽在第 offset 消费拍的值（net 之外的全部种类）。"""
    if kind == "const":
        return pattern.get("value")
    if kind == "sequence":
        values = list(pattern.get("values") or [])
        if len(values) != cycles:
            model.errors.append("config_invalid:stimulus_pattern_extent:%s" % slot)
            return X
        return values[offset]
    if kind == "hold":
        if slot not in last_value:
            model.stimulus_errors.append(
                ("stimulus_hold_no_prior:%s" % slot,
                 "hold has no previously driven value at its first consumed cycle"))
            return X
        return last_value[slot]
    if kind == "toggle":
        current = toggle_state.get(slot)
        if current is None:
            current = int(pattern.get("value") or 0)
        toggle_state[slot] = current ^ 1
        return current
    if kind == "random":
        if slot not in random_state:
            random_state[slot] = int(pattern.get("seed") or 0)
        random_state[slot] = (random_state[slot] * 6364136223846793005
                              + 1442695040888963407) % (1 << 64)
        draw = random_state[slot] >> 33
        values = pattern.get("values")
        if pattern.get("distribution") == "weighted":
            weights = list(pattern.get("weights") or [])
            if not values or not weights or len(values) != len(weights):
                model.stimulus_errors.append(
                    ("stimulus_random_weights:%s" % slot,
                     "weighted random requires parallel values and weights"))
                return X
            total_weight = sum(int(weight) for weight in weights)
            if total_weight <= 0:
                model.stimulus_errors.append(
                    ("stimulus_random_weights:%s" % slot,
                     "weighted random requires a positive total weight"))
                return X
            pick = draw % total_weight
            for value, weight in zip(values, weights):
                pick -= int(weight)
                if pick < 0:
                    return int(value)
            return int(values[-1])
        if values:
            return int(values[draw % len(values)])
        source = model.sources.get(slot) or {}
        port = model.ports.get(source.get("port")) or {}
        width = int(port.get("width") or 1)
        # Preserve the frozen <=31-bit sequence; wider ports consume successive
        # 31-bit draws, low chunk first, instead of permanently zero upper bits.
        for offset in range(31, width, 31):
            random_state[slot] = (random_state[slot] * 6364136223846793005
                                  + 1442695040888963407) % (1 << 64)
            draw |= (random_state[slot] >> 33) << offset
        bits = to_unsigned(draw, width)
        return to_signed(bits, width) if port.get("signed") else bits
    if kind == "counter":
        start, stop, step = (int(pattern.get("from", 0)), int(pattern.get("to", 0)),
                             int(pattern.get("step", 1)))
        if step <= 0 or stop < start:
            if step <= 0:
                model.stimulus_errors.append(
                    ("stimulus_counter_step:%s" % slot,
                     "counter stimulus requires a positive step"))
            return X
        extent = (stop - start) // step + 1
        if offset < extent:
            return start + offset * step
        if pattern.get("wrap"):
            # §2.7 `wrap` 字段（收尾提案 P-C3）：范围耗尽后从起点重新循环。
            return start + (offset % extent) * step
        # 范围耗尽且未声明 wrap：保持在末值（可判定、不外推；对六份旧例一致）。
        return start + (extent - 1) * step
    model.unsupported.append("unsupported:stimulus_pattern:%s=%s" % (slot, kind))
    return X


def reset_value(model, component):
    """复位值先解析 `from_clocking`，再按组件位宽取模（§4.3 规则 1、R-VAL-RST-VALUE）。"""
    declared = (component.get("reset") or {}).get("value")
    value = (model.reset.get("value") if declared == "from_clocking" else declared)
    if value == "from_clocking" or value is None:
        value = 0
    return value


def initial_value(model, component):
    """§3.5：`initial` 只能是 zero / x / 常量引用，没有默认值可依赖。"""
    initial = component.get("initial")
    width = _state_width(model, component)
    if initial == "x":
        return X
    if isinstance(initial, dict):
        constant = model.constants.get(initial.get("const")) or {}
        return X if not constant else to_unsigned(constant.get("value", 0), width)
    if initial == "zero":
        return 0
    return X


def _state_width(model, component):
    params = component.get("params") or {}
    kind = component["kind"]
    if kind == "bcd_counter":
        return 4 * int(params.get("digits") or 0)
    if kind == "shift_register":
        return int(params.get("stages") or 0) * int(params.get("width") or 0)
    if kind == "queue":
        return int(params.get("count_width") or 0)
    if kind == "fsm":
        return _fsm_state_width(params)
    return int(params.get("width") or 0)


def _fsm_state_width(params):
    """与 T03 `_fsm_state_width` 同一口径：容纳声明的最大编码值。"""
    encodings = [value for value in (params.get("encoding") or {}).values()
                 if isinstance(value, int) and not isinstance(value, bool)]
    if encodings:
        top = max(encodings)
        return max(1, top.bit_length())
    return max(1, (max(len(params.get("states") or []), 2) - 1).bit_length())


def undefined(value):
    """`x`/`z` 的各种形态：内部哨兵与序列化后的字符串都当成未定义（§3.2 折叠）。"""
    return value is X or value == "x" or value == "z"


def any_x(values):
    return any(undefined(value) for value in values)


def extend(value, from_width, from_signed, to_width):
    """§3.2：操作数按各自 signed 标志符号扩展或零扩展到运算宽度。"""
    source = to_signed(value, from_width) if from_signed else to_unsigned(value, from_width)
    return to_unsigned(source, to_width)


def comb_value(model, component, context, output=None):
    """Evaluate one combinational component; `context` resolves net ids to values.

    `output` 选择导出端：主输出（arith 的 out、encode 的 out）或辅助输出
    （`emit_overflow` 的 `ovf`、encode 的 `valid`）——同一组件的多个输出网
    由 `build_net_context` 按 driver.output 区分，不再一律返回主输出值。"""
    kind = component["kind"]
    params = component.get("params") or {}
    out_width = int(component.get("out_width") or 1)
    signed = bool(component.get("signed", False))
    inputs = component.get("inputs") or {}

    def net(name):
        return context.get(inputs.get(name), X)

    if kind == "lut":
        table = params.get("table") or []
        index = net("a")
        if index is X:
            return X
        if not (0 <= index < len(table)):
            return X
        return to_unsigned(table[index], out_width)

    if kind == "logic":
        op = params.get("op")
        a = net("a")
        if op == "not":
            return X if a is X else to_unsigned(~a, out_width)
        b = net("b")
        if any_x((a, b)):
            return X
        width_a, _ = model.net_width(inputs.get("a"))
        width_b, _ = model.net_width(inputs.get("b"))
        a = extend(a, width_a, False, out_width)
        b = extend(b, width_b, False, out_width)
        result = {"and": a & b, "or": a | b, "xor": a ^ b,
                  "nand": ~(a & b), "nor": ~(a | b), "xnor": ~(a ^ b)}[op]
        return to_unsigned(result, out_width)

    if kind == "reduce":
        a = net("a")
        if a is X:
            return X
        width, _ = model.net_width(inputs.get("a"))
        bits = [to_unsigned(a, width) >> index & 1 for index in range(width)]
        op = params.get("op")
        result = all(bits) if op == "and" else (0 if not any(bits) else 1)
        if op == "xor":
            result = 0
            for bit in bits:
                result ^= bit
        return result

    if kind == "compare":
        a_raw, b_raw = net("a"), net("b")
        if any_x((a_raw, b_raw)):
            return X
        width_a, sign_a = model.net_width(inputs.get("a"))
        width_b, sign_b = model.net_width(inputs.get("b"))
        a = to_signed(a_raw, width_a) if sign_a else to_unsigned(a_raw, width_a)
        b = to_signed(b_raw, width_b) if sign_b else to_unsigned(b_raw, width_b)
        op = params.get("op")
        outcome = {"eq": a == b, "ne": a != b, "lt": a < b,
                   "le": a <= b, "gt": a > b, "ge": a >= b}[op]
        return 1 if outcome else 0

    if kind == "arith":
        op = params.get("op")
        a_raw = net("a")
        if op == "neg":
            if a_raw is X:
                return X
            width_a, sign_a = model.net_width(inputs.get("a"))
            value = -a_raw if sign_a else -(to_signed(a_raw, width_a) if width_a else a_raw)
            return to_unsigned(value, out_width)
        b_raw = net("b")
        if any_x((a_raw, b_raw)):
            return X
        width_a, sign_a = model.net_width(inputs.get("a"))
        width_b, sign_b = model.net_width(inputs.get("b"))
        a = to_signed(a_raw, max(width_a, out_width)) if sign_a else to_unsigned(a_raw, max(width_a, out_width))
        b = to_signed(b_raw, max(width_b, out_width)) if sign_b else to_unsigned(b_raw, max(width_b, out_width))
        if op in ("min", "max"):
            return to_unsigned(a if (a < b) == (op == "min") else b, out_width)
        if op in ("mul_low", "mul_high"):
            product = a * b
            if op == "mul_low":
                if output == "ovf":
                    return 1 if product >= (1 << out_width) else 0
                return to_unsigned(product, out_width)
            return to_unsigned(product >> out_width, out_width)
        total = a + b if op == "add" else a - b
        if output == "ovf":
            # `emit_overflow`（§3.2）：add=进位、sub=借位、mul_low=高位非零，
            # 其余恒 0；不声明 emit_overflow 时校验器负责拦截 ovf 输出。
            if op == "add":
                return (total >> out_width) & 1 if total >= 0 else 0
            if op == "sub":
                return 1 if a < b else 0
            return 0
        result = to_unsigned(total, out_width)
        return result

    if kind == "shift":
        op = params.get("op")
        a = net("a")
        if a is X:
            return X
        width_a, sign_a = model.net_width(inputs.get("a"))
        amount = params.get("amount")
        if isinstance(amount, str):
            amount = net(amount)
            if amount is X:
                return X
        amount = int(amount or 0)
        value = to_unsigned(a, out_width)
        if op in ("rotl", "rotr"):
            if not out_width:
                return X
            step = amount % out_width
            if op == "rotr":
                step = (-step) % out_width
            return ((value << step) | (value >> (out_width - step))) & ((1 << out_width) - 1)
        if amount >= out_width:
            return (to_unsigned(-1 if (sign_a and value >> (width_a - 1)) else 0, out_width)
                    if op == "ashr" else 0)
        if op == "shl":
            return to_unsigned(value << amount, out_width)
        if op == "shr":
            return to_unsigned(value >> amount, out_width)
        source = to_signed(value, width_a) if sign_a else value
        return to_unsigned(source >> amount, out_width)

    if kind == "bits":
        op = params.get("op")
        a = net("a")
        width_a, sign_a = model.net_width(inputs.get("a"))
        if op == "concat":
            # §4.2：拼接顺序 = 输入数组顺序，左到右为高位到低位。
            parts = [("a", width_a)]
            for name in sorted(key for key in inputs if key != "a"):
                parts.append((name, model.net_width(inputs[name])[0]))
            values = [net(name) for name, _width in parts]
            if any_x(values):
                return X
            result = 0
            for value, (_name, width) in zip(values, parts):
                result = (result << width) | to_unsigned(value, width)
            return to_unsigned(result, out_width)
        if a is X:
            return X
        value = to_unsigned(a, width_a)
        if op == "slice":
            high, low = int(params.get("high", width_a - 1)), int(params.get("low", 0))
            return to_unsigned(value >> low, high - low + 1)
        if op == "truncate":
            return to_unsigned(value, out_width)
        if op in ("zext", "sext"):
            source = to_signed(value, width_a) if (op == "sext" and sign_a) else value
            return to_unsigned(source, out_width)
        return X

    if kind == "mux":
        select = net("sel")
        if select is X:
            return X
        count = 1 << int(params.get("select_width") or 1)
        if select >= count:
            return X                                # §4.2：选择越界 → x，不做默认选择
        return net("in%d" % select)

    if kind == "priority_select":
        count = int(params.get("n") or 0)
        high = params.get("polarity") == "high"
        for index in range(count):
            condition = net("c%d" % index)
            if condition is X:
                return X
            if bool(condition) == high:
                return net("in%d" % index)
        return net("else")

    if kind == "decode":
        a = net("a")
        count = int(params.get("n") or 0)
        if a is X:
            return X
        return (1 << a) if a < count else 0          # §4.2：越界 → 全 0，明确不产生 x

    if kind == "encode":
        a = net("a")
        count = int(params.get("n") or 0)
        if a is X:
            return X
        if output == "valid":
            return 1 if a != 0 else 0               # 全 0 → valid=0（§4.2）
        width = max(1, (count - 1).bit_length())
        if a == 0:
            return 0                                # valid=0 由 `valid` 输出表达
        order = range(count) if params.get("priority") == "low" else reversed(range(count))
        for index in order:
            if a >> index & 1:
                return to_unsigned(index, width)
        return 0
    model.unsupported.append("unsupported:component_kind:%s=%s" % (component["id"], kind))
    return X


def state_output(model, component, state, name, nets=None):
    """导出状态组件的一个输出：`timing` 由配置显式声明，无默认（§3.3）。

    `nets` 是惰性网络视图：memory 的组合读（read_latency 0）需要本拍 `r_addr`，
    FSM 的 `of: transition` prior 输出需要本拍转移条件——两者都按 §3.3 属于 S2
    可用的 prior 函数，但依赖当前输入，因此通过视图按需解析而不是吃死快照。
    """
    params = component.get("params") or {}
    kind = component["kind"]
    declared = {output.get("name"): output.get("timing") for output in component.get("outputs") or []}
    prior = declared.get(name) == "prior"
    snapshot = state.previous if prior else state.current
    width = _state_width(model, component)

    if name in ("full", "empty", "at_max", "at_min", "ovf", "carry", "valid", "done", "busy"):
        return flag_value(model, component, snapshot, name, params, kind)
    if kind == "queue":
        if name == "dout":
            return snapshot.dout
        if name in ("count", "q"):
            return snapshot.count if name == "count" else snapshot.dout
        return snapshot.dout
    if kind == "counter" and name == "q_gray":
        return _gray(snapshot.value) if snapshot.value is not X else X
    if kind == "gray_counter":
        if name == "q_gray":
            return _gray(snapshot.value) if snapshot.value is not X else X
        if name == "q_binary":
            return X if snapshot.value is X else to_unsigned(snapshot.value, width)
    if kind == "shift_register" and name == "serial_out":
        cell = int(params.get("width") or 1)
        return X if snapshot.serial_out is X else to_unsigned(snapshot.serial_out or 0, cell)
    if kind == "fsm":
        return _fsm_output(model, component, state, snapshot, name, params, prior, nets)
    if kind == "memory" and name == "q":
        if prior and int(params.get("read_latency") or 0) == 0:
            return _memory_comb_read(model, component, state.previous, params, nets)
        return snapshot.value
    if snapshot.value is X:
        return X
    return to_unsigned(snapshot.value, width)


def _fsm_output(model, component, state, snapshot, name, params, prior, nets):
    """FSM 输出：`state` 与 `fsm_outputs`（of state / of transition）。

    of state：编码值的匹配解码，未匹配输出 0。of transition（match 是状态名，
    与 T03 的 `match ∈ states` 规则一致）：prior = 本拍转移的**源**状态是 match
    （Mealy 语义，条件只读输入与 prior 输出，故 S2 可得）；committed = 本拍转移
    的**目标**状态是 match。未发生转移（else hold）时 transition 输出为 0。
    """
    width = _fsm_state_width(params)
    if name in ("state", "state_prior"):
        # 命名约定（P-C2d）：`state` 按声明 timing 取编码；需要同时导出两种
        # timing 时，prior 版本命名为 `state_prior`（输出名不能重复）。
        if snapshot.value is X or snapshot.state is None:
            return X
        return to_unsigned(snapshot.value, width)
    entry = next((item for item in params.get("fsm_outputs") or []
                  if item.get("name") == name), None)
    if entry is None:
        return X
    if prior and state.previous.value is X:
        return X
    if not prior and snapshot.value is X:
        return X
    active = state.previous.state if prior else snapshot.state
    if entry.get("of") == "state":
        matched = active is not None and active == entry.get("match")
    else:
        taken_from, taken_to = _fsm_taken(model, component, state, params, prior, nets, snapshot)
        stage = taken_from if prior else taken_to
        if stage is _UNKNOWN:
            return X
        matched = stage is not None and stage == entry.get("match")
    if not matched:
        return 0
    value = int(entry.get("value") or 0)
    return to_unsigned(value, max(1, value.bit_length()))


def _fsm_taken(model, component, state, params, prior, nets, snapshot):
    """本拍被采纳的转移 (源, 目标)：committed 用 S3 已写进快照的结果；prior 在
    S2 按 `when` 只读输入与 prior 输出的限制即时求解（Mealy）。未知（条件含 x）
    以 _UNKNOWN 哨兵返回，输出按 x 处理，不当成未命中。"""
    if not prior:
        return snapshot.trans_from, snapshot.trans_to
    current = state.previous.state
    if current is None or nets is None:
        return None, None
    outcome = _fsm_take(model, params, current, nets)
    if outcome == "unknown":
        return _UNKNOWN, _UNKNOWN
    if outcome is None:
        return None, None
    return current, outcome[1]


_UNKNOWN = object()


def _fsm_take(model, params, current, nets):
    """从 current 状态按优先级（数值小者优先，通配与具名同池竞争）选转移。

    返回 (源, 目标)、None（else hold）或 "unknown"（无 True 但条件含 x）。"""
    candidates = [item for item in params.get("transitions") or []
                  if item.get("from") in (current, "*")]
    candidates.sort(key=lambda item: int(item.get("priority") or 0))
    for item in candidates:
        outcome = _condition_holds(model, item.get("when"), nets)
        if outcome is True:
            return current, item.get("to")
        if outcome is None:
            return "unknown"
    return None


class _LazyNets:
    """build_net_context 的按需解析视图：memo 化 + 环保护，接口同 dict.get。"""

    def __init__(self, resolver):
        self._resolve = resolver

    def get(self, key, default=None):
        return self._resolve(key)


def _memory_comb_read(model, component, snapshot, params, nets):
    """read_latency 0 的组合读（prior）：读 Q_{t-1} 阵列 + 本拍读地址；
    同拍同地址写按 write_mode 定义（write_first/read_first/no_change）。"""
    if nets is None:
        return X
    depth = int(params.get("depth") or 0)
    width = int(params.get("width") or 1)
    array = snapshot.memory
    ports = params.get("ports") or "1r1w"
    if ports == "1r1w":
        r_en, r_addr = nets.get(_slot_net(model, component, "r_en"), X), nets.get(_slot_net(model, component, "r_addr"), X)
        w_en = nets.get(_slot_net(model, component, "w_en"), X)
        w_addr = nets.get(_slot_net(model, component, "w_addr"), X)
        w_data = nets.get(_slot_net(model, component, "w_data"), X)
    else:
        enable = nets.get(_slot_net(model, component, "en"), X)
        we = nets.get(_slot_net(model, component, "we"), X)
        addr = nets.get(_slot_net(model, component, "addr"), X)
        if undefined(enable) or undefined(we):
            return X
        w_en, w_addr = (1 if (enable == 1 and we == 1) else 0), addr
        w_data = nets.get(_slot_net(model, component, "data"), X)
        r_en, r_addr = (1 if enable == 1 else 0), addr
    if r_en is X or undefined(r_en):
        return X
    if r_en != 1:
        return snapshot.value if not undefined(snapshot.value) else X
    if undefined(r_addr):
        return X
    address = int(r_addr)
    if not 0 <= address < depth:
        return X
    if w_en == 1 and not undefined(w_addr) and int(w_addr) == address:
        mode = params.get("write_mode") or "write_first"
        if mode == "write_first":
            return X if undefined(w_data) else to_unsigned(w_data, width)
        if mode == "no_change":
            return snapshot.value if not undefined(snapshot.value) else X
        cell = array.get(address, snapshot.memory_default)
        return X if undefined(cell) else to_unsigned(cell, width)
    cell = array.get(address, snapshot.memory_default)
    return X if undefined(cell) else to_unsigned(cell, width)


def _slot_net(model, component, slot):
    return (component.get("inputs") or {}).get(slot)


def flag_value(model, component, snapshot, name, params, kind):
    """§4.3：`at_max`/`at_min` 与方向解耦，只按 limit 判定；队列 full/empty 按占用数。"""
    width = _state_width(model, component)
    if kind == "queue":
        depth = int(params.get("depth") or 0)
        if name == "full":
            return 1 if snapshot.count >= depth else 0
        if name == "empty":
            return 1 if snapshot.count == 0 else 0
        return snapshot.overflowed if name == "ovf" else 0
    if kind == "counter":
        high = int(params.get("limit_high", (1 << width) - 1))
        low = int(params.get("limit_low", 0))
        value = snapshot.value
        if value is X:
            return X
        current = to_unsigned(value, width)
        if name == "at_max":
            return 1 if current == high else 0
        if name == "at_min":
            return 1 if current == low else 0
    if kind == "gray_counter":
        value = snapshot.value
        if value is X:
            return X
        if name == "at_max":
            return 1 if to_unsigned(value, width) == (1 << width) - 1 else 0
        if name == "at_min":
            return 1 if to_unsigned(value, width) == 0 else 0
    if kind == "bcd_counter":
        if name == "carry":
            return snapshot.carry
        value = snapshot.value
        if value is X:
            return X
        modulus = 10 ** int(params.get("digits") or 1)
        decimal = _bcd_to_dec(value, int(params.get("digits") or 1))
        if decimal is None:
            return X
        if name == "at_max":
            return 1 if decimal == modulus - 1 else 0
        if name == "at_min":
            return 1 if decimal == 0 else 0
    if kind == "timer":
        if name == "done":
            return X if undefined(snapshot.done_remaining) else int(snapshot.done_remaining > 0)
        if name == "busy":
            return X if undefined(snapshot.busy) else int(bool(snapshot.busy))
    return 0


def _bcd_to_dec(value, digits):
    decimal = 0
    for index in range(digits):
        digit = (value >> (4 * index)) & 0xF
        if digit > 9:
            return None
        decimal += digit * (10 ** index)
    return decimal


def _dec_to_bcd(decimal, digits):
    packed = 0
    for index in range(digits):
        packed |= (decimal // (10 ** index)) % 10 << (4 * index)
    return packed


def _gray(value):
    return (value & 0xFFFFFFFF) ^ ((value & 0xFFFFFFFF) >> 1)


def next_state(model, component, state, context, reset_active):
    """S3：按 `priority` 顺序求 Q_t，前者成立时后者不生效（§3.6，不看声明顺序）。"""
    kind = component["kind"]
    params = component.get("params") or {}
    width = _state_width(model, component)
    handler = _STATE_HANDLERS.get(kind)
    model._fsm_context = context               # FSM 转移条件在 S3 读完整 S2 上下文
    if handler is None:
        model.unsupported.append("unsupported:component_kind:%s=%s" % (component["id"], kind))
        return state.current

    def read(slot):
        if kind == "queue":
            if slot in ("enq", "deq") and params.get(slot + "_latency") == 1:
                return state.previous.pending.get(slot, 0)
            if slot == "data_in" and params.get("enq_latency") == 1 and action != "clear_and_load":
                return state.previous.pending.get(slot, X)
        net_id = (component.get("inputs") or {}).get(slot)
        if net_id is None:
            return None
        return context.get(net_id, X)

    def with_pending(outcome):
        if kind == "queue":
            incoming = {slot: context.get(net, X)
                        for slot, net in (component.get("inputs") or {}).items()
                        if slot in ("enq", "deq", "data_in")}
            if any(context.get((component.get("inputs") or {}).get(slot)) == 1
                   for slot in ("clear", "clear_and_load")):
                incoming = {}
            outcome.pending = incoming
        return outcome

    resolved_reset = reset_value(model, component)
    mode = (component.get("reset") or {}).get("mode") or model.reset.get("mode")
    reset_now = bool(reset_active) and mode in ("sync", "async")

    for action in component.get("priority") or []:
        if action == "reset":
            if reset_now:
                return _cleared(model, component, resolved_reset, width, state)
            continue
        control_slot = {"load": "reload_trigger" if kind == "timer" else "load",
                        "start": "start", "pause": "pause", "enable": "enable",
                        "parallel_load": "parallel_load"}.get(action)
        if control_slot is not None and undefined(read(control_slot)):
            return _Snapshot(value=X, state=None, busy=X, carry=X, serial_out=X,
                             done_remaining=X)
        if action == "hold":
            # memory 没有操作槽，它的提交逻辑挂在 priority 的 hold 项上；
            # 其它种类的 hold 处理函数返回 None，落回默认保持。
            result = handler(model, component, state, read, "hold", params, width, reset_now)
            if result is not None:
                return with_pending(result)
            break
        result = handler(model, component, state, read, action, params, width, reset_now)
        if result is not None:
            return with_pending(result)
    if kind == "queue":
        previous = state.current
        return with_pending(_Snapshot(value=previous.value, elements=previous.elements,
            dout=previous.dout, count=previous.count, overflowed=previous.overflowed))
    return state.current


def _cleared(model, component, reset_value_, width, state=None):
    """复位：标量状态取复位值；队列同时清空并复位 `dout`（§4.4「复位清空队列并清 q」）。

    其余各类（收尾语义提案 P-C2）：FSM 回到 initial_state；timer 停止运行并清除
    done 脉冲；memory 只清输出寄存器 q，**不清**阵列内容（存储器不复位是常见
    语义，逐拍表见夹具来源说明）；BCD/Gray/shift 与标量一致取复位值。
    """
    kind = component["kind"]
    if kind == "queue":
        return _Snapshot(value=to_unsigned(reset_value_, width), elements=(),
                         dout=to_unsigned(reset_value_, int((component.get("params") or {})
                                                            .get("width") or 1)), count=0)
    if kind == "fsm":
        params = component.get("params") or {}
        target = params.get("initial_state")
        encoding = params.get("encoding") or {}
        if target is None or target not in encoding:
            return _Snapshot(value=X, state=None)
        return _Snapshot(value=to_unsigned(encoding[target], width), state=target)
    if kind == "timer":
        return _Snapshot(value=to_unsigned(reset_value_, width), busy=0, done_remaining=0)
    if kind == "memory":
        previous = state.previous if state is not None else _Snapshot()
        return _Snapshot(value=to_unsigned(reset_value_, width), memory=previous.memory,
                         memory_default=previous.memory_default)
    return _Snapshot(value=to_unsigned(reset_value_, width))


def _bcd_action(model, component, state, read, action, params, width, reset_now):
    """BCD 计数（提案 P-C2a）：十进制逐位级联；carry 只在**越过最高位边界**
    （99..9→00..0 或反向借位）的提交拍为 1，其余进位被高位吸收；装载非 BCD
    值按 X 传播（不乐观截断）；步长/方向/direction_sel 与 counter 同口径。"""
    digits = int(params.get("digits") or 1)
    modulus = 10 ** digits
    if action == "hold":
        return _Snapshot(value=state.previous.value, carry=0)
    if action == "load":
        if read("load") == 1:
            value = read("load_value")
            if value is X:
                return _Snapshot(value=X, carry=X)
            packed = to_unsigned(value, width)
            if _bcd_to_dec(packed, digits) is None:
                return _Snapshot(value=X, carry=X)
            return _Snapshot(value=packed, carry=0)
        return None
    if action == "count":
        enable = read("enable")
        if enable in (None, 0):
            return None
        current = state.previous.value
        if enable is X or current is X:
            return _Snapshot(value=X, carry=X)
        decimal = _bcd_to_dec(to_unsigned(current, width), digits)
        if decimal is None:
            return _Snapshot(value=X, carry=X)
        step = params.get("step")
        if isinstance(step, str):
            step = model.current_nets.get(step, X)
        if step is X:
            return _Snapshot(value=X, carry=X)
        step = int(step if step is not None else 1)
        direction = params.get("direction") or "up"
        selector = read("direction_sel")
        if selector is X:
            return _Snapshot(value=X, carry=X)
        if selector not in (None, X) and int(selector) == 1:
            direction = "down" if direction == "up" else "up"
        candidate = decimal + step if direction == "up" else decimal - step
        on_limit = params.get("on_limit", "wrap")
        carry = 0
        if candidate > modulus - 1 or candidate < 0:
            if on_limit == "wrap":
                candidate %= modulus
                carry = 1
            elif on_limit == "hold":
                candidate = decimal
            else:                                     # saturate
                candidate = modulus - 1 if direction == "up" else 0
        return _Snapshot(value=_dec_to_bcd(candidate, digits), carry=carry)
    return None


def _shift_action(model, component, state, read, action, params, width, reset_now):
    """移位寄存器（提案 P-C2c）：stages×width 打包状态；direction left/right 是
    T02 与冻结 schema 的枚举冲突点，evaluator 按 T02 实现并在缺省/非法时报
    unsupported；serial_out（committed）= 本拍移出的端位值，无移位发生的提交
    置 0；serial_in 为 x 时移入位未知 → 整个状态 x（不移出位仍可观测）。"""
    stages = int(params.get("stages") or 1)
    cell = int(params.get("width") or 1)
    if action == "hold":
        return _Snapshot(value=state.previous.value, serial_out=0)
    if action == "parallel_load":
        if read("parallel_load") == 1:
            value = read("parallel_in")
            return _Snapshot(value=X if value is X else to_unsigned(value, width), serial_out=0)
        return None
    if action == "enable":
        enable = read("enable")
        if enable in (None, 0):
            return None
        direction = params.get("direction")
        if direction not in ("left", "right"):
            model.unsupported.append("unsupported:shift_direction:%s=%s"
                                     % (component["id"], direction))
            return _Snapshot(value=X, serial_out=X)
        value = state.previous.value
        if enable is X or value is X:
            return _Snapshot(value=X, serial_out=X)
        serial = read("serial_in")
        if direction == "right":
            serial_out = to_unsigned(value, width) & ((1 << cell) - 1)
            shifted = to_unsigned(value, width) >> cell
        else:
            serial_out = (to_unsigned(value, width) >> ((stages - 1) * cell)) & ((1 << cell) - 1)
            shifted = (to_unsigned(value, width) << cell) & ((1 << width) - 1)
        if serial is X:
            return _Snapshot(value=X, serial_out=serial_out)
        if direction == "right":
            return _Snapshot(value=shifted | (to_unsigned(serial, cell) << ((stages - 1) * cell)),
                             serial_out=serial_out)
        return _Snapshot(value=shifted | to_unsigned(serial, cell), serial_out=serial_out)
    return None


def _fsm_action(model, component, state, read, action, params, width, reset_now):
    """FSM（提案 P-C2d）：优先级数值小者优先，通配 `from` 与具名转移同池竞争；
    首个条件为 True 的转移胜出；无 True 但有 x → 状态未知（不乐观 hold）；
    全 False → else hold。enable 连接后为 0 时保持。"""
    if action == "enable":
        enable = read("enable")
        if enable is X:
            return _Snapshot(value=X, state=None)
        if enable != 1:
            return _Snapshot(value=state.previous.value, state=state.previous.state)
        return None                                # enable==1 → 转移在 hold 项求解
    if action != "hold":
        return None
    current = state.previous.state
    if current is None:
        return _Snapshot(value=X, state=None)
    taken = _fsm_take(model, params, current, getattr(model, "_fsm_context", None))
    if taken is None:
        return _Snapshot(value=state.previous.value, state=current)
    if taken == "unknown":
        return _Snapshot(value=X, state=None)
    source, target = taken
    encoding = params.get("encoding") or {}
    return _Snapshot(value=to_unsigned(encoding.get(target, 0), width), state=target,
                     trans_from=source, trans_to=target)


def _timer_action(model, component, state, read, action, params, width, reset_now):
    """timer（提案 P-C2e）：down 从 reload_value 计到 0，up 从 0 计到 reload_value；
    完成拍置 done 脉冲（宽 done_pulse_width），on_done reload 在**下一拍**重装；
    pause 只停计数，不停 done 脉宽倒计时；运行中 start 重装并中止当前计时；
    零长度启动（reload=0 down）在启动拍立即完成。"""
    mode = params.get("mode") or "down"
    reload = int(params.get("reload_value") or 0)
    on_done = params.get("on_done") or "hold"
    pulse = int(params.get("done_pulse_width") or 1)
    prev = state.previous

    def snap(value, busy, done_remaining, frozen=0, reload_pending=None):
        return _Snapshot(value=value, busy=busy, done_remaining=done_remaining,
                         frozen=frozen, reload_pending=reload_pending)

    countdown = X if undefined(prev.done_remaining) else max(prev.done_remaining - 1, 0)
    if action in ("start", "load"):
        if read("start" if action == "start" else "reload_trigger") == 1:
            if reload == 0:
                return snap(0, int(on_done != "stop"), pulse,
                            frozen=int(on_done == "hold"),
                            reload_pending=(on_done if on_done == "reload" else None))
            return snap(0 if mode == "up" else reload, 1, 0)
        return None
    if action == "pause":
        if read("pause") == 1:
            return snap(prev.value, prev.busy, countdown, prev.frozen, prev.reload_pending)
        return None
    if action in ("tick", "count"):
        tick = read("tick_enable")
        if tick == 0:
            return snap(prev.value, prev.busy, countdown, prev.frozen, prev.reload_pending)
        if tick is X:
            return snap(X, prev.busy, countdown)
        if prev.reload_pending == "reload":
            return snap(0 if mode == "up" else reload, 1, countdown)
        elif prev.frozen or not prev.busy:
            return snap(prev.value, prev.busy, countdown, prev.frozen)
        else:
            step = params.get("step")
            if isinstance(step, str):
                step = model.current_nets.get(step, X)
            if step is X or prev.value is X:
                return snap(X, prev.busy, countdown)
            step = int(step if step is not None else 1)
            candidate = prev.value - step if mode == "down" else prev.value + step
        if mode == "down" and candidate <= 0 or mode == "up" and candidate >= reload:
            candidate = 0 if mode == "down" else reload
            if on_done == "reload":
                return snap(to_unsigned(candidate, width), 1, pulse, reload_pending="reload")
            if on_done == "hold":
                return snap(to_unsigned(candidate, width), 1, pulse, frozen=1)
            return snap(to_unsigned(candidate, width), 0, pulse)
        return snap(to_unsigned(candidate, width), prev.busy, countdown)
    if action == "hold":
        return snap(prev.value, prev.busy, countdown, prev.frozen, prev.reload_pending)
    return None


def _memory_action(model, component, state, read, action, params, width, reset_now):
    """memory（提案 P-C2f）：写使能地址为 x → 整阵未知（不乐观）；读延迟 1 的
    q 在这里寄存（写 First/读 First/不变 同拍冲突按 write_mode），延迟 0 的组合
    读在 state_output 的 prior 分支；collision: error 时动态检测到冲突报错。"""
    if action != "hold":
        return None
    depth = int(params.get("depth") or 0)
    ports = params.get("ports") or "1r1w"
    array = dict(state.previous.memory)
    default = state.previous.memory_default
    if ports == "1r1w":
        w_en, w_addr, w_data = read("w_en"), read("w_addr"), read("w_data")
        r_en, r_addr = read("r_en"), read("r_addr")
        if undefined(w_en) or w_en == 1 and undefined(w_addr):
            array, default = {}, X
    else:
        enable, we = read("en"), read("we")
        addr, data = read("addr"), read("data")
        if undefined(enable) or enable == 1 and undefined(we):
            return _Snapshot(value=X, memory={}, memory_default=X)
        w_en = 1 if (enable == 1 and we == 1) else 0
        w_addr, w_data = addr, data
        r_en = 1 if enable == 1 else 0      # rw_single 同口：读使能不看 we，
        r_addr = addr                        # 同拍同址行为由 write_mode 定义
    pre_write = dict(array)
    collision = (w_en == 1 and r_en == 1 and not undefined(w_addr) and not undefined(r_addr)
                 and 0 <= int(w_addr) < depth and int(w_addr) == int(r_addr))
    if collision and params.get("collision") == "error":
        model.errors.append("memory_collision:%s" % component["id"])
    if w_en == 1:
        if w_addr is X:
            array, default = {}, X
        elif 0 <= int(w_addr) < depth:
            array[int(w_addr)] = X if w_data is X else to_unsigned(w_data, width)
    nets_view = {}
    for slot in component.get("inputs") or {}:
        nets_view[_slot_net(model, component, slot)] = read(slot)
    if int(params.get("read_latency") or 0) == 1:
        if r_en == 1 and r_addr is not X:
            address = int(r_addr)
            if collision:
                mode = params.get("write_mode") or "write_first"
                if mode == "write_first":
                    value = X if w_data is X else to_unsigned(w_data, width)
                elif mode == "no_change":
                    value = state.previous.value
                else:
                    value = pre_write.get(address, default)
            elif 0 <= address < depth:
                value = pre_write.get(address, default)
            else:
                value = X
        elif undefined(r_en) or r_en == 1 and undefined(r_addr):
            value = X
        else:
            value = state.previous.value
        return _Snapshot(value=value, memory=array, memory_default=default)
    # latency 0：提交值 = 本拍组合读（与 state_output 的 prior 分支同一计算），
    # 供下一拍 r_en=0 时保持。
    comb = _memory_comb_read(model, component, state.previous, params, nets_view)
    return _Snapshot(value=comb, memory=array, memory_default=default)


def _reg_action(model, component, state, read, action, params, width, reset_now):
    if action == "load":
        if read("load") == 1:
            value = read("load_value")
            return _Snapshot(value=X if value is X else to_unsigned(value, width))
        return None
    if action == "enable":
        enable = read("enable")
        if enable is None:                        # 未连接 enable 的 reg 每拍装载
            enable = 1
        if enable == 1:
            value = read("d")
            return _Snapshot(value=X if value is X else to_unsigned(value, width))
        return None
    return None


def _counter_action(model, component, state, read, action, params, width, reset_now):
    if action == "load":
        if read("load") == 1:
            value = read("load_value")
            return _Snapshot(value=X if undefined(value) else to_unsigned(value, width))
        return None
    if action == "count":
        enable = read("enable")
        if enable in (None, 0):
            return None
        if enable is X:
            return _Snapshot(value=X)
        current = state.current.value if state.current.value is not X else read("initial_unused")
        step = params.get("step")
        if isinstance(step, str):
            step = model.current_nets.get(step, X)
        if step is X or current is X:
            return _Snapshot(value=X)
        step = int(step if step is not None else 1)
        direction = params.get("direction") or "up"
        selector = read("direction_sel")
        if selector is X:
            return _Snapshot(value=X)
        if selector not in (None, X) and int(selector) == 1:
            direction = "down" if direction == "up" else "up"
        high, low = int(params.get("limit_high", (1 << width) - 1)), int(params.get("limit_low", 0))
        span = high - low + 1
        base = state.previous.value
        if base is X:
            return _Snapshot(value=X)
        candidate = base + step if direction == "up" else base - step
        if candidate > high or candidate < low:
            on_limit = params.get("on_limit", "wrap")
            if on_limit == "wrap":
                return _Snapshot(value=to_unsigned(low + (candidate - low) % span, width))
            if on_limit == "hold":
                return _Snapshot(value=to_unsigned(base, width))
            if on_limit == "saturate":
                return _Snapshot(value=to_unsigned(high if direction == "up" else low, width))
            return _Snapshot(value=X)
        return _Snapshot(value=to_unsigned(candidate, width))
    return None


def _queue_action(model, component, state, read, action, params, width, reset_now):
    """Queue operations consume captured commands after their declared latency.

    `both` and `enq_first` execute push then pop; `deq_first` reverses that order.
    The simultaneous-operation policy applies regardless of the declaration order
    of the two operation slots. Reset and clear discard pending commands.
    """
    if any(params.get(key) not in (0, 1) for key in ("enq_latency", "deq_latency")):
        model.unsupported.append("unsupported:queue_latency:%s" % component["id"])
        return None
    depth, word_width = int(params["depth"]), int(params["width"])
    elements, dout = list(state.previous.elements), state.previous.dout
    overflowed = 0

    def snapshot():
        return _Snapshot(value=dout, elements=elements, dout=dout,
                         count=len(elements), overflowed=overflowed)

    if action in ("clear", "clear_and_load"):
        if read(action) != 1:
            return None
        elements = []
        if action == "clear_and_load":
            value = read("data_in")
            elements = [X if undefined(value) else to_unsigned(value, word_width)]
        return snapshot()
    if action not in ("enq", "deq"):
        return None
    if read(action) == 0 or read(action) is None:
        return None
    if undefined(read("enq")) or undefined(read("deq")):
        model.errors.append("queue_control_unknown:%s" % component["id"])
        return _Snapshot(value=X, elements=elements, dout=X, count=len(elements))
    enq, deq = read("enq") == 1, read("deq") == 1
    policy = params["same_cycle_rw"]
    if enq and deq and policy == "reject":
        return snapshot()

    def push():
        nonlocal elements, dout, overflowed
        value = read("data_in")
        value = X if undefined(value) else to_unsigned(value, word_width)
        if len(elements) < depth:
            elements.append(value)
        elif params["on_full_enq"] == "clear_reload":
            elements = [value]
            return                   # clear/reload preserves the last popped word
        elif params["on_full_enq"] == "error":
            model.errors.append("queue_overflow:%s" % component["id"])
            dout = X
        else:
            overflowed = 1
        if params["dout_semantics"] == "head_after_commit" and elements:
            dout = elements[0]

    def pop():
        nonlocal elements, dout
        if not elements:
            if params["on_empty_deq"] == "error":
                model.errors.append("queue_underflow:%s" % component["id"])
                dout = X
            return
        dout = elements.pop(0)
        if params["dout_semantics"] == "head_after_commit":
            dout = elements[0] if elements else (dout if params["output_hold"] else X)

    if enq and deq:
        for operation in ((pop, push) if policy == "deq_first" else (push, pop)):
            operation()
    elif action == "enq" and enq:
        push()
    elif action == "deq" and deq:
        pop()
    else:
        return None
    return snapshot()


_STATE_HANDLERS = {"reg": _reg_action, "counter": _counter_action, "queue": _queue_action,
                   "bcd_counter": _bcd_action, "gray_counter": _counter_action,
                   "shift_register": _shift_action, "fsm": _fsm_action,
                   "timer": _timer_action, "memory": _memory_action}


def combinational_order(model):
    """§2.6 规则 4 的拓扑序：只按 net 依赖排序，组件在数组里的位置不产生延迟。"""
    combinational = [item for item in model.config["components"]
                     if item["kind"] in EVALUATED_COMBINATIONAL]
    ordered, seen, visiting = [], set(), set()

    def inputs_of(component):
        for net_id in (component.get("inputs") or {}).values():
            driver = (model.nets.get(net_id) or {}).get("driver") or {}
            if driver.get("kind") == "component_output":
                yield driver.get("instance")

    def visit(identifier, stack):
        if identifier in seen or identifier in stack:
            return
        stack = stack + [identifier]
        component = model.components.get(identifier)
        if component is None or component["kind"] not in EVALUATED_COMBINATIONAL:
            return
        for dependency in sorted(set(inputs_of(component))):
            visit(dependency, stack)
        seen.add(identifier)
        ordered.append(component)

    for component in combinational:
        visit(component["id"], [])
    return ordered


def state_dependency_order(model, states):
    """S3 的求解序：A 的次态引用 B 的 committed 输出 ⇒ A 依赖 B（§3.1）。"""
    edges = {}
    for component in model.config["components"]:
        if component["id"] not in states:
            continue
        edges[component["id"]] = set()
        for net_id in _referenced_nets(component):
            driver = (model.nets.get(net_id) or {}).get("driver") or {}
            if driver.get("kind") != "component_output":
                continue
            owner = model.components.get(driver.get("instance"))
            if owner is None:
                continue
            # 自环（读自身 committed 输出）同样是环：Q_t 依赖 Q_t 无法求解。
            if owner["id"] not in states:
                continue
            timing = {output.get("name"): output.get("timing") for output in owner.get("outputs") or []}
            if timing.get(driver.get("output")) == "committed":
                edges[component["id"]].add(owner["id"])
    order, done = [], set()
    while len(order) < len(edges):
        progressed = False
        for identifier in sorted(edges):
            if identifier in done:
                continue
            if edges[identifier] <= done:
                done.add(identifier)
                order.append(identifier)
                progressed = True
                break
        if not progressed:                        # T03 已保证无环；真出现就报错而不是猜序
            model.errors.append("next_state_cycle:%s" % ",".join(sorted(set(edges) - done)))
            order.extend(sorted(set(edges) - done))
            break
    return order


def _referenced_nets(component):
    found = []
    for net_id in (component.get("inputs") or {}).values():
        found.append(net_id)
    params = component.get("params") or {}
    for name in ("step", "amount"):
        if isinstance(params.get(name), str):
            found.append(params[name])
    for transition in params.get("transitions") or []:
        found.extend(_condition_net(transition.get("when")))
    return found


def _condition_net(node):
    if not isinstance(node, dict):
        return []
    found = [node["net"]] if isinstance(node.get("net"), str) else []
    operand = node.get("operand")
    if isinstance(operand, dict) and operand.get("kind") == "net":
        found.append(operand.get("ref"))
    for key in ("terms", "term"):
        child = node.get(key)
        if isinstance(child, list):
            for item in child:
                found.extend(_condition_net(item))
        elif isinstance(child, dict):
            found.extend(_condition_net(child))
    return found


def build_net_context(model, inputs, states, combinational):
    """一次求值整张组合网：端口/激励/常量来自 inputs，状态输出按各自声明的 timing 取。"""
    values = {}
    memo = {}

    def net_value(net_id):
        if net_id in memo:
            return memo[net_id]
        net = model.nets.get(net_id)
        if net is None:
            memo[net_id] = X
            return X
        memo[net_id] = X                          # 环保护：不应发生，T03 已拦组合环
        driver = net.get("driver") or {}
        kind = driver.get("kind")
        if kind == "port_input":
            value = inputs.get(driver.get("port"), X)
        elif kind == "stimulus":
            value = inputs.get(model.sources.get(driver.get("source"), {}).get("port"), X)
        elif kind == "const":
            constant = model.constants.get(driver.get("constant"))
            raw = None if constant is None else constant["value"]
            # 常量值按 == 判定 x（外部输入可能是任意的字符串对象，不得依赖对象同一性）
            value = X if raw is None or undefined(raw) else to_unsigned(raw, net["width"])
        elif kind == "component_output":
            component = model.components.get(driver.get("instance"))
            if component is None:
                value = X
            elif component["id"] in states:
                view = _LazyNets(net_value)
                value = state_output(model, component, states[component["id"]],
                                     driver.get("output"), nets=view)
            else:
                # 组合件的输入按**网 id** 传给它：槽名（a/b/sel）是端口别名，不是网名；
                # 同一组件的多个输出网按 driver.output 取对应值。
                value = comb_value(model, component,
                                   {net_id: net_value(net_id)
                                    for net_id in (component.get("inputs") or {}).values()},
                                   output=driver.get("output"))
        else:
            value = X
        if isinstance(value, int):
            value = to_unsigned(value, net.get("width", 1))
        memo[net_id] = value
        return value

    for net in model.config["nets"]:
        net_value(net["id"])
    model.current_nets = dict(memo)
    return memo


def _cycle_inputs(model, drive, reset_active_now):
    """本拍全部 DUT 输入 `I_t`：激励端口取展开值，复位端口按极性给出，其余为 X。"""
    inputs = {}
    for source_id, value in drive.items():
        port = model.sources.get(source_id, {}).get("port")
        if port is not None:
            inputs[port] = value
    reset = model.reset
    port = reset.get("port")
    if port:
        active_high = reset.get("polarity") == "active_high"
        level = 1 if active_high else 0
        released = 0 if active_high else 1
        inputs[port] = level if reset_active_now else released
    for name, spec in model.ports.items():
        inputs.setdefault(name, X if spec["direction"] == "input" else 0)
    return inputs


def run_cycles(model):
    """§3.1 的每拍四阶段：S1 快照 → S2 前向组合 → S3 次态（依赖序）+ S2′ → S4 提交。"""
    drives, asserted, total, _reset_port, patterns = expand_stimulus(model)
    order_hint = combinational_order(model)        # 拓扑序只用于依赖检查，不求值顺序无关
    states = {}
    for component in model.config["components"]:
        if (component["kind"] not in EVALUATED_STATEFUL
                and component["kind"] not in EVALUATED_COMBINATIONAL):
            model.unsupported.append("unsupported:component_kind:%s=%s"
                                     % (component["id"], component["kind"]))
        if component["kind"] not in EVALUATED_STATEFUL:
            continue
        width = _state_width(model, component)
        start = initial_value(model, component)
        start = X if start is X else to_unsigned(start, width)
        if component["kind"] == "queue":
            states[component["id"]] = _State(component, _Snapshot(value=0, elements=(),
                                                                   dout=start if start is not X else X,
                                                                   count=0))
        elif component["kind"] == "fsm":
            params = component.get("params") or {}
            target = params.get("initial_state")
            encoding = params.get("encoding") or {}
            if start is X or target not in encoding:
                states[component["id"]] = _State(component, _Snapshot(value=X, state=None))
            else:
                states[component["id"]] = _State(component, _Snapshot(
                    value=to_unsigned(encoding[target], width), state=target))
        elif component["kind"] == "memory":
            params = component.get("params") or {}
            states[component["id"]] = _State(component, _Snapshot(value=start,
                                                                  memory_default=start))
        elif component["kind"] == "timer":
            states[component["id"]] = _State(component, _Snapshot(value=start, busy=0,
                                                                   done_remaining=0))
        else:
            states[component["id"]] = _State(component, _Snapshot(value=start))
    # The initial reset phase precedes schedule t=0. Apply it to the model as
    # well as to the emitted DUT waveform; memory reset retains its array.
    if int(model.reset.get("assert_cycles") or 0) > 0:
        for state in states.values():
            component = state.component
            mode = (component.get("reset") or {}).get("mode") or model.reset.get("mode")
            if mode in ("sync", "async") and "reset" in component.get("priority", []):
                value = reset_value(model, component)
                state.reset_to(_cleared(model, component, value,
                                        _state_width(model, component), state))
    order = state_dependency_order(model, states)

    trace = []
    previous_nets = None
    toggle_state, random_state, last_value = {}, {}, {}
    drain = int(model.config["stimulus"].get("drain_cycles") or 0)
    drives.extend({} for _ in range(drain))
    for t in range(total + drain):
        drives[t] = dict(last_value)
        for slot, (pattern, offset, cycles) in (patterns[t] if t < total else {}).items():
            kind = pattern.get("kind")
            if kind == "net":
                if previous_nets is None:
                    model.stimulus_errors.append(("stimulus_net_no_prior:%s" % slot,
                        "closed-loop stimulus has no model value before the first cycle"))
                    value = X
                else:
                    value = previous_nets.get(pattern.get("ref"), X)
            else:
                value = _pattern_value(model, pattern, slot, offset, cycles, kind,
                                       toggle_state, random_state, last_value)
            drives[t][slot] = value
            last_value[slot] = value
        reset_now = t in asserted
        inputs = _cycle_inputs(model, drives[t], reset_now)
        previous_nets = None
        for state in states.values():
            state.current = state.previous                # S1：先落在 Q_{t-1}，hold 分支即取它
        context = build_net_context(model, inputs, states, order_hint)
        for identifier in order:                          # S3 + S2′
            component = model.components[identifier]
            state = states[identifier]
            outcome = next_state(model, component, state, context, reset_now)
            if outcome is None:
                outcome = _Snapshot(value=X)
            state.current = outcome
            context = build_net_context(model, inputs, states, order_hint)
        snapshot = {"t": t, "inputs": dict(inputs), "nets": dict(context)}
        for identifier, state in states.items():
            component = model.components[identifier]
            for output in component.get("outputs") or []:
                net_id = model.output_net(identifier, output.get("name"))
                if net_id:
                    snapshot["nets"][net_id] = to_unsigned(context.get(net_id, X),
                                                           model.nets[net_id]["width"]) \
                        if context.get(net_id) is not X else X
            snapshot.setdefault("states", {})[identifier] = {
                "value": _serialisable(state.current.value),
                "elements": _serialisable(state.current.elements),
                "dout": _serialisable(state.current.dout),
                "count": state.current.count,
            } if component["kind"] == "queue" else _serialisable(state.current.value)
        for state in states.values():
            state.commit()                                # S4
        snapshot["states"] = snapshot.get("states", {})
        trace.append(snapshot)
        model.current_nets = snapshot["nets"]
        previous_nets = snapshot["nets"]
    return trace, drives, total


def expectation_table(model, trace, total):
    """构建期把每条检查的预期值固化成字面量（§5.1 第 3b 步）。

    预期值只从模型侧算：`expect.kind == "net"` 就是那条模型网在**模型拍 t** 的求值
    结果（§3.1 的参考 Q_t）。`latency_cycles` 只推迟**比较时点**（`compare_cycle`
    = t + latency，可落入 drain），绝不改写期望值本身——DUT 输出比题面语义多打
    一拍时，它在 t+latency 应等于模型在 t 的参考值，所以禁止取 `min(t+latency, last)`
    这样的末拍 clamp，也不允许读偏移后的模型网。比较点越出 schedule 时由 drain
    覆盖（`in_drain: true`）；连 drain 都盖不住的比较报 `comparison_beyond_drain`。
    """
    drain = int((model.config["stimulus"].get("drain_cycles")) or 0)
    baked = []
    unresolved = []
    for index, check in enumerate(model.config["checks"]):
        for cycle in _check_cycles(model, check, trace, total):
            expected = _expected_value(model, check, trace, cycle)
            latency = int(check.get("latency_cycles") or 0)
            compare_cycle = cycle + latency
            in_drain = compare_cycle >= total
            entry = {"check_index": index, "check_id": check["id"], "kind": check["kind"],
                     "requirement_id": check.get("requirement_id"), "cycle": cycle,
                     "compare_cycle": compare_cycle, "in_drain": in_drain,
                     "target": check.get("target_port") or check.get("target")
                             or check.get("ports"),
                     "expected": None if undefined(expected) else expected,
                     "expected_x": undefined(expected),
                     "net": _expect_net(check),
                     "latency_cycles": latency}
            if in_drain and compare_cycle >= total + drain:
                unresolved.append({"rule_id": "T04-SCHEDULE",
                                  "error_code": "comparison_beyond_drain:%s@%d"
                                                % (check["id"], cycle),
                                  "path": "/checks/%d" % index,
                                  "diagnostic_class": "config_invalid",
                                  "detail": "compare point t+%d needs drain coverage; "
                                            "declared drain is %d" % (compare_cycle, drain)})
            baked.append(entry)
            expect = check.get("expect") or {}
            if expected is X and expect.get("kind") == "net":
                unresolved.append({"rule_id": "T04-UNDEFINED-EXPECTED",
                                  "error_code": "undefined_expected_value:%s@%d"
                                                % (check["id"], cycle),
                                  "path": "/checks/%d/expect" % index,
                                  "diagnostic_class": "build_defect",
                                  "detail": "model net %s is x at this comparison point"
                                            % expect.get("ref")})
    return baked, unresolved


def _check_cycles(model, check, trace, total):
    """检查的采样拍。`on_event` 由条件 AST 在模型轨迹上逐拍判定（C1-04）：
    条件为真才算采样；为 0 不触发；为 x 既不触发也不能宣称已检查（调用方
    通过 `_event_windows` 如实披露，不得把事件未发生判给 DUT）。"""
    when = check.get("when") or {}
    if check["kind"] == "final_value":
        return [len(trace) - 1] if trace else []
    if "at_cycle" in when:
        return [int(when["at_cycle"])]
    if when.get("every_cycle"):
        start = int(when.get("from_cycle", 0))
        stop = int(when.get("to_cycle", total - 1))
        return [cycle for cycle in range(start, min(stop, total - 1) + 1)]
    if "on_event" in when:
        return [cycle for cycle in range(total)
                if _condition_holds(model, when["on_event"], trace[cycle]["nets"]) is True]
    return []


def _event_windows(model, trace, total):
    """每条 `on_event` 检查的采样披露：触发拍、按 0 未触发的拍数、条件为 x 的拍数。"""
    windows = []
    for index, check in enumerate(model.config["checks"]):
        when = check.get("when") or {}
        if "on_event" not in when:
            continue
        sampled, zero, unknown_x = [], 0, 0
        for cycle in range(total):
            outcome = _condition_holds(model, when["on_event"], trace[cycle]["nets"])
            if outcome is True:
                sampled.append(cycle)
            elif outcome is None:
                unknown_x += 1
            else:
                zero += 1
        windows.append({"check_index": index, "check_id": check["id"],
                        "sampled_cycles": sampled, "unsampled_zero_cycles": zero,
                        "unsampled_x_cycles": unknown_x})
    return windows


def _condition_holds(model, node, nets):
    """条件 AST 的三值判定：True / False / None（条件含 x，不能当 False 乐观化）。"""
    if not isinstance(node, dict):
        return False
    op = node.get("op")
    if op == "true":
        return True
    if op == "false":
        return False
    if op in ("all_of", "any_of"):
        results = [_condition_holds(model, item, nets) for item in node.get("terms") or []]
        if op == "all_of":
            if any(item is False for item in results):
                return False
            return None if any(item is None for item in results) else True
        if any(item is True for item in results):
            return True
        return None if any(item is None for item in results) else False
    if op == "not":
        inner = _condition_holds(model, node.get("term"), nets)
        return None if inner is None else (not inner)
    if op == "flag":
        value = nets.get(node.get("net"), X)
        if undefined(value):
            return None
        return value != 0
    if op == "compare":
        left = nets.get(node.get("net"), X)
        operand = node.get("operand") or {}
        if operand.get("kind") == "literal":
            right = operand.get("value")
        elif operand.get("kind") == "net":
            right = nets.get(operand.get("ref"), X)
        else:
            constant = model.constants.get(operand.get("constant"))
            right = constant.get("value") if constant else X
        if undefined(left) or undefined(right):
            return None
        width, signed = model.net_width(node.get("net"))
        left = to_signed(left, width) if signed else to_unsigned(left, width)
        return {"eq": left == right, "ne": left != right, "lt": left < right,
                "le": left <= right, "gt": left > right, "ge": left >= right}[node.get("compare_op")]
    return False


def _expect_net(check):
    expect = check.get("expect") or {}
    return expect.get("ref") if expect.get("kind") == "net" else None


def _expected_value(model, check, trace, cycle):
    """期望值 = 模型在**模型拍 cycle** 的参考值（§3.1 的 Q_t / S2 结果）。

    `latency_cycles` 只推迟比较时点（见 `expectation_table`），不参与期望值的求取，
    所以这里既不 clamp 到末拍、也不读 trace[cycle+latency]。"""
    expect = check.get("expect") or {}
    kind = expect.get("kind")
    if kind == "net":
        value = trace[cycle]["nets"].get(expect.get("ref"), X)
        return X if undefined(value) else value
    if kind == "literal":
        value = int(expect.get("value", 0))
        port = model.ports.get(check.get("target_port") or check.get("target"))
        return to_unsigned(value, port["width"]) if port else value
    if kind == "const":
        constant = model.constants.get(expect.get("constant"))
        if constant is None:
            return X
        port = model.ports.get(check.get("target_port") or check.get("target"))
        return to_unsigned(constant["value"], port["width"]) if port else constant["value"]
    if kind in ("x", "z"):
        return X
    if check["kind"] == "output_stable":
        return X
    return X



def evaluate(config):
    """T04 入口：配置 → 逐拍模型轨迹 + 构建期固化的期望表。

    返回 `passed` 表示该配置的每一步正确输出都算得出来且没有任何 `x` 落进比较点；
    组件种类超出已实现范围、或依赖图上算不动，返回 `unknown` + unsupported 证据。
    **绝不**返回 `failed`：这里没有 DUT，把算不出来当成 RTL 失败会触发无谓修复（契约 §7.1）。
    """
    model = _Model(config=config)
    trace, _drives, total = run_cycles(model)
    baked, unresolved = expectation_table(model, trace, total)
    self_test_findings, bindings, binding_notes = self_test(model, trace, total)
    event_windows = _event_windows(model, trace, total)
    drain = int((config.get("stimulus") or {}).get("drain_cycles") or 0)
    unsupported = sorted(set(model.unsupported))
    errors = sorted(set(model.errors))
    findings = [{"rule_id": rule, "error_code": code, "path": path,
                 "diagnostic_class": kind, "detail": detail}
                for rule, code, path, kind, detail in
                [("T04-UNSUPPORTED-KIND", item, "/components", "unsupported",
                  "component semantics are not implemented in this version")
                 for item in unsupported] +
                [("T04-DEPENDENCY", item, "/components", "config_invalid",
                  "the next-state dependency graph cannot be ordered") for item in errors] +
                [("T04-STIMULUS", code, "/stimulus", "config_invalid", detail)
                 for code, detail in sorted(model.stimulus_errors)] +
                [(item["rule_id"], item["error_code"], item["path"], item["diagnostic_class"],
                  item["detail"]) for item in unresolved] +
                [(item["rule_id"], item["error_code"], item["path"], item["diagnostic_class"],
                  item["detail"]) for item in self_test_findings]]
    findings.sort(key=lambda item: (item["rule_id"], item["path"], item["error_code"]))
    status = "unknown" if findings else "passed"
    summary = ("Expanded %d cycle(s), %d net(s), %d baked expectation(s)"
               % (total, len(config.get("nets") or []), len(baked)))
    if status != "passed":
        summary = "Configuration cannot be fully evaluated: %s" % ", ".join(
            sorted({item["error_code"] for item in findings}))[:180]
    evidence = {
        "version": VERSION,
        "config_sha256": config_sha256(config),
        "cycles": total,
        "schedule_cycles": total,
        "drain_cycles": drain,
        "trace": _serialisable(trace[:total]),
        "drain_trace": _serialisable(trace[total:]),
        "expectations": baked,
        "findings": findings,
        "unsupported_kinds": unsupported,
        "port_bindings": bindings,
        "unbound_ports": [item for item in binding_notes if not item["bound"]],
        "port_binding_notes": binding_notes,
        "event_windows": event_windows,
        "check_schedule": [
            {"check_index": index, "check_id": check["id"],
             "cycles": _check_cycles(model, check, trace, total),
             "while_true_cycles": [t for t in _check_cycles(model, check, trace, total)
                                   if _condition_holds(model, check.get("while"), trace[t]["nets"]) is True],
             "while_unknown_cycles": [t for t in _check_cycles(model, check, trace, total)
                                      if check.get("while") is not None and
                                      _condition_holds(model, check["while"], trace[t]["nets"]) is None],
             "start_cycles": [t for t in _check_cycles(model, check, trace, total)
                              if _condition_holds(model, check.get("start_event"), trace[t]["nets"]) is True],
             "start_unknown_cycles": [t for t in _check_cycles(model, check, trace, total)
                                      if check.get("start_event") is not None and
                                      _condition_holds(model, check["start_event"], trace[t]["nets"]) is None]}
            for index, check in enumerate(config["checks"])],
        "checks_self_test": len(self_test_findings),
        "check_kinds_evaluated": list(CHECK_KINDS_EVALUATED),
        "check_kinds_deferred_to_t05": [kind for kind in CHECK_KINDS_DEFERRED
                                        if any(item["kind"] == kind
                                               for item in config.get("checks") or [])],
        "evaluated_kinds": list(EVALUATED_COMBINATIONAL) + list(EVALUATED_STATEFUL),
    }
    return ToolResult(status=status, summary=summary, retryable=False,
                      evidence=_serialisable(evidence))


def _serialisable(value):
    """证据只用标准库类型：`X` 变成字符串 "x"，元组变列表，可 JSON 序列化。"""
    if value is X:
        return "x"
    if isinstance(value, dict):
        return {str(key): _serialisable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialisable(item) for item in value]
    if isinstance(value, _Snapshot):
        return {"value": _serialisable(value.value), "elements": _serialisable(value.elements),
                "dout": _serialisable(value.dout), "count": value.count,
                "overflowed": value.overflowed, "state": _serialisable(value.state),
                "carry": _serialisable(value.carry), "serial_out": _serialisable(value.serial_out),
                "busy": value.busy, "done_remaining": value.done_remaining}
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)


def port_bindings(model, trace, total):
    """DUT 输出端口 ↔ 模型网：只从配置自身推断（每拍全覆盖的 `output_equals` 且 expect 是网）。

    绑定判据（C1-06）：一个端口的全部候选检查指向**同一条**模型网、且 `latency_cycles`
    为 0 时才绑定——延迟输出相对模型多打一拍，拿它当模型自身的参考绑定会把自检
    比较错位。候选冲突（多条检查指向不同网）或没有候选时如实登记原因，绝不任选一条。
    """
    candidates = {}
    for check in model.config["checks"]:
        expect = check.get("expect") or {}
        when = check.get("when") or {}
        port = check.get("target_port")
        if (check["kind"] == "output_equals" and expect.get("kind") == "net"
                and when.get("every_cycle") and port):
            start, stop = int(when.get("from_cycle", 0)), int(when.get("to_cycle", total - 1))
            if start == 0 and stop >= total - 1:
                candidates.setdefault(port, []).append(
                    (expect["ref"], int(check.get("latency_cycles") or 0), check["id"]))
    bindings, notes = {}, []
    for name, spec in model.ports.items():
        if spec["direction"] != "output":
            continue
        found = candidates.get(name) or []
        refs = {ref for ref, _latency, _check in found}
        if not found:
            notes.append({"port": name, "bound": False,
                          "reason": "no_full_coverage_output_equals"})
        elif len(refs) > 1:
            notes.append({"port": name, "bound": False,
                          "reason": "ambiguous_candidates:%s" % ",".join(sorted(refs))})
        elif any(latency != 0 for _ref, latency, _check in found):
            notes.append({"port": name, "bound": False,
                          "reason": "delayed_output_latency_%d" %
                          max(latency for _ref, latency, _check in found)})
        else:
            bindings[name] = found[0][0]
            notes.append({"port": name, "bound": True, "net": found[0][0]})
    unbound = sorted(set(spec["name"] for spec in model.ports.values()
                         if spec["direction"] == "output") - set(bindings))
    return bindings, unbound, notes


def self_test(model, trace, total):
    """把每条检查当作对**模型自身**的断言：配置写错的期望值必须在这里暴露。"""
    findings = []
    bindings, _unbound, binding_notes = port_bindings(model, trace, total)

    def value_at(port, cycle):
        net = bindings.get(port)
        if net is None:
            return None
        return trace[cycle]["nets"].get(net, X)

    for index, check in enumerate(model.config["checks"]):
        kind = check["kind"]
        port = check.get("target_port") or check.get("target")
        cycles = _check_cycles(model, check, trace, total)

        if kind == "output_equals":
            expect = check.get("expect") or {}
            if expect.get("kind") == "net" and bindings.get(port) == expect.get("ref"):
                continue                    # 端口与该网就是同一条断言，没有信息量
            for cycle in cycles:
                observed = value_at(port, cycle)
                if observed is None:
                    continue
                want = _expected_value(model, check, trace, cycle)
                if undefined(want) or undefined(observed) or want == observed:
                    continue
                findings.append(_finding("T04-CHECK-FAILED", "check_violated:%s@%d" % (check["id"], cycle),
                                        "/checks/%d" % index, "build_defect",
                                        "declared %s, model computes %s on port %s"
                                        % (want, observed, port)))
        elif kind == "never_unknown":
            for name in check.get("ports") or []:
                for cycle in cycles:
                    observed = value_at(name, cycle)
                    if observed is not None and undefined(observed):
                        findings.append(_finding("T04-CHECK-FAILED",
                                                 "unknown_value:%s@%d" % (check["id"], cycle),
                                                 "/checks/%d" % index, "build_defect",
                                                 "port %s is x at t=%d" % (name, cycle)))
        elif kind == "output_stable":
            # §5.4：条件成立期间值不变。判据只看**后一拍**条件是否成立——保持的要求针对的
            # 正是这一拍的更新，前一拍在装载也属于「条件刚开始成立」的正常变化（ex2 的 c14：
            # c13 装载、c14 en=0 且 d 改成 0xB3，q1 必须仍是 178）。
            while_node = check.get("while")
            for position in range(1, len(cycles)):
                earlier, later = cycles[position - 1], cycles[position]
                observed = value_at(port, later)
                previous = value_at(port, earlier)
                if observed is None or previous is None:
                    continue
                if while_node is not None and _condition_holds(model, while_node,
                                                               trace[later]["nets"]) is not True:
                    continue
                if previous != observed:
                    findings.append(_finding("T04-CHECK-FAILED", "unstable:%s@%d" % (check["id"], later),
                                            "/checks/%d" % index, "build_defect",
                                            "port %s changed %s -> %s while the hold condition held"
                                            % (port, previous, observed)))
        elif kind == "final_value":
            observed = value_at(port, len(trace) - 1)
            want = _expected_value(model, check, trace, len(trace) - 1)
            if observed is not None and want is not X and want != observed:
                findings.append(_finding("T04-CHECK-FAILED", "final_value_mismatch:%s" % check["id"],
                                        "/checks/%d" % index, "build_defect",
                                        "declared %s, model ends at %s" % (want, observed)))
        elif kind == "queue_protocol":
            findings.extend(_queue_protocol(model, check, index, trace, total))
    return findings, bindings, binding_notes


def _literal_expect(expect):
    if expect.get("kind") == "literal":
        return int(expect.get("value", 0))
    if expect.get("kind") in ("x", "z"):
        return X
    return X


def _finding(rule, code, path, kind, detail):
    return {"rule_id": rule, "error_code": code, "path": path,
            "diagnostic_class": kind, "detail": detail}


def _queue_protocol(model, check, index, trace, total):
    """§4.4 的四性质按模型回放核对：弹出值必须是队首、count 必须等于队长、顺序保持。"""
    found = []
    instance = check.get("queue_instance")
    for cycle in range(total):
        snapshot = (trace[cycle].get("states") or {}).get(instance)
        before = (trace[cycle - 1].get("states") or {}).get(instance) if cycle else None
        if not isinstance(snapshot, dict):
            continue
        if snapshot["count"] != len(snapshot["elements"]):
            found.append(_finding("T04-CHECK-FAILED", "count_mismatch:%s@%d" % (check["id"], cycle),
                                  "/checks/%d" % index, "build_defect",
                                  "count %s but %d element(s)" % (snapshot["count"], len(snapshot["elements"]))))
        after, was = list(snapshot["elements"]), list(before["elements"]) if before else []
        if was and after == was[1:]:
            # 真正的「弹出最旧」：新内容必须是旧内容去掉队首，且 dout 等于去掉的那个字。
            if check.get("order_preserved") and snapshot["dout"] != was[0]:
                found.append(_finding("T04-CHECK-FAILED", "order_break:%s@%d" % (check["id"], cycle),
                                      "/checks/%d" % index, "build_defect",
                                      "popped %s but dout is %s" % (was[0], snapshot["dout"])))
        # 其余的长度变化都是策略性重建（clear_and_load、复位、满时丢弃），不是弹出：
        # §4.4 明确要求这些情形不得改动 dout，因此不能按弹出推断，否则就是误判。
        if check.get("value_integrity") and any(element is X for element in snapshot["elements"]):
            found.append(_finding("T04-CHECK-FAILED", "undefined_word:%s@%d" % (check["id"], cycle),
                                  "/checks/%d" % index, "build_defect", "a stored word is x"))
    return found
