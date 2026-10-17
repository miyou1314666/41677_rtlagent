"""Run a hash-bound local Vivado judge for a frozen Skill-ablation run.

Each task fixture is a ``reference.sv`` containing ``ReferenceModule`` with the
same public ports as ``TopModule``.  The judge derives a differential,
self-checking testbench from the frozen ``interface.txt``, validates the fixture
with a renamed copy of the reference, and then grades the initial and final
candidate hashes recorded by ``grading-manifest.json``.  Results use the
official RTL L0-L3 progression, but remain a local equivalent rather than a
formal competition result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

from agent.tools.vivado.candidate import license_failure
from agent.tools.vivado.flow import run_flow


LEVELS = ("L0", "L1", "L2", "L3")
PASS_MARKER = "FODEX_TB_PASS"
TB_TOP = "FodexJudgeTb"
_PORT = re.compile(
    r"\b(?P<direction>input|output)\s+"
    r"(?:(?:wire|reg|logic)\s+)?"
    r"(?P<signed>signed\s+)?"
    r"(?P<width>\[[^\]]+\]\s+)?"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_$]*)\b")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object: {path}")
    return value


def merge_grading_manifest(base: dict, overlay_paths: tuple[Path, ...]) -> dict:
    """Replace task records by ID while preserving the frozen 30-task order."""
    if not overlay_paths:
        return base
    rows = base.get("tasks", [])
    if not isinstance(rows, list):
        raise ValueError("base grading manifest tasks must be a list")
    merged = [dict(row) for row in rows if isinstance(row, dict)]
    positions = {row.get("task_id"): index for index, row in enumerate(merged)}
    if len(positions) != len(merged) or None in positions:
        raise ValueError("base grading manifest has missing or duplicate task IDs")
    for path in overlay_paths:
        overlay = read_json(path)
        overlay_rows = overlay.get("tasks", [])
        if not isinstance(overlay_rows, list):
            raise ValueError(f"overlay grading manifest tasks must be a list: {path}")
        seen: set[str] = set()
        for row in overlay_rows:
            if not isinstance(row, dict) or not isinstance(row.get("task_id"), str):
                raise ValueError(f"overlay has an invalid task record: {path}")
            task_id = row["task_id"]
            if task_id in seen:
                raise ValueError(f"overlay has duplicate task ID {task_id}: {path}")
            seen.add(task_id)
            if task_id not in positions:
                raise ValueError(f"overlay has unknown task ID {task_id}: {path}")
            original = merged[positions[task_id]]
            if row.get("prompt_sha256") != original.get("prompt_sha256"):
                raise ValueError(f"overlay prompt hash mismatch for {task_id}: {path}")
            merged[positions[task_id]] = dict(row)
    return {**base, "tasks": merged}


def load_grading_manifest(*, experiment_root: Path, arm_name: str,
                          frozen_task_ids: list[str],
                          overlay_paths: tuple[Path, ...],
                          selected: re.Pattern | None) -> dict:
    """Load an arm, or a hash-frozen diagnostic subset of a prepared input pack."""
    manifest_path = experiment_root / arm_name / "grading-manifest.json"
    if manifest_path.is_file():
        return merge_grading_manifest(read_json(manifest_path), overlay_paths)
    if selected is None or not overlay_paths:
        raise ValueError(
            f"{arm_name} has no complete grading manifest; prepared-input "
            "diagnostics require --task-filter and --manifest-overlay")

    snapshot = read_json(experiment_root / "frozen-inputs.json")
    if snapshot.get("task_ids") != frozen_task_ids:
        raise ValueError("prepared diagnostic snapshot does not match frozen task order")
    rows = []
    for task_id in frozen_task_ids:
        prompt_path = f"tasks/{task_id}/prompt.txt"
        hashes = [item.get("sha256") for item in snapshot.get("files", [])
                  if isinstance(item, dict) and item.get("path") == prompt_path]
        if (len(hashes) != 1 or not isinstance(hashes[0], str) or
                re.fullmatch(r"[0-9a-f]{64}", hashes[0]) is None):
            raise ValueError(f"missing or ambiguous frozen prompt hash for {task_id}")
        # Unselected rows only establish identity/order. They are never graded.
        rows.append({"task_id": task_id, "prompt_sha256": hashes[0]})
    manifest = merge_grading_manifest({"tasks": rows}, overlay_paths)
    phase_fields = {"initial_candidate_sha256", "initial_candidate_ref",
                    "final_solution_sha256", "final_solution_ref"}
    for row in manifest["tasks"]:
        if not selected.search(row["task_id"]):
            continue
        if not phase_fields.issubset(row):
            raise ValueError(
                f"diagnostic overlay has no complete candidate record for {row['task_id']}")
        for phase in ("initial_candidate", "final_solution"):
            identity, source = row[f"{phase}_sha256"], row[f"{phase}_ref"]
            if (identity is None) != (source is None):
                raise ValueError(f"incomplete {phase} evidence for {row['task_id']}")
            if source is not None and not Path(source).is_file():
                raise ValueError(f"missing {phase} source for {row['task_id']}: {source}")
    return manifest


def parse_ports(interface: str) -> list[dict[str, str]]:
    ports = []
    for match in _PORT.finditer(interface):
        ports.append({
            "direction": match.group("direction"),
            "signed": "signed " if match.group("signed") else "",
            "width": (match.group("width") or "").strip(),
            "name": match.group("name"),
        })
    names = [port["name"] for port in ports]
    if not ports or len(names) != len(set(names)):
        raise ValueError("fixture interface must contain unique simple ANSI ports")
    return ports


def _declaration(port: dict, name: str) -> str:
    width = f" {port['width']}" if port["width"] else ""
    return f"logic {port['signed'].strip()}{width} {name};".replace("logic  ", "logic ")


def _stimulus_overrides(task_id: str) -> list[str]:
    """Bias generic vectors toward task boundaries without reading a candidate."""
    rules = {
        "t03_sync_low_mod10_counter": [
            "load = ((i % 17) == 0);", "en = !load;",
            "dir = ((i / 29) % 2);", "load_value = i[3:0];"],
        "t04_sync_high_saturating_accumulator": [
            "en = ((i % 7) != 0);", "subtract = ((i / 11) % 2);",
            "operand = (i * 37);"],
        "t05_async_low_reloadable_downcounter": [
            "load = ((i % 31) == 0);", "en = !load;", "load_value = (i % 9);"],
        "t06_async_high_shift_valid": ["en = ((i % 3) != 0);", "serial_in = i[0];"],
        "t07_sync_depth5_memory": [
            "we = ((i % 3) != 0);", "waddr = (i % 8);", "raddr = ((i * 3) % 8);",
            "wdata = (i * 29);",
            "if (i < 5) begin we = 1'b1; waddr = i; raddr = i; end"],
        "t09_async_low_elastic_buffer": [
            "in_valid = ((i % 5) != 0);", "out_ready = ((i % 7) != 0);",
            "in_data = i;"],
        "t10_sync_overlapping_1011_detector": [
            "en = ((i % 9) != 0);", "bit_in = ((i % 7)==0 || (i % 7)==2 || "
            "(i % 7)==3 || (i % 7)==5 || (i % 7)==6);"],
        "t11_sync_retry_controller": [
            "start = ((i % 13) == 0);", "attempt_done = ((i % 5) == 0);",
            "success = ((i % 17) == 0);", "cancel = ((i % 31) == 0);",
            "max_retries = (i % 4);"],
        "t12_sync_gated_rise_counter": [
            "sample_en = ((i % 4) != 0);", "level_in = ((i % 5) >= 2);"],
        "t16_sync_loadable_updown_counter": [
            "load = ((i % 67) == 0);", "en = !load;", "dir = ((i / 263) % 2);",
            "load_value = (i % 2) ? 8'hfe : 8'h01;"],
        "t17_async_low_sampled_edge_detector": [
            "sample_en = ((i % 4) != 0);", "signal_in = ((i % 5) >= 2);"],
        "t18_sync_retriggerable_pulse_stretcher": [
            "trigger = ((i % 11) == 0);", "length = (i % 8);"],
        "t19_async_high_toggle_register": [
            "en = ((i % 3) != 0);", "toggle = ((i % 4) < 2);"],
        "t20_sync_four_state_controller": [
            "start = ((i % 13) == 0);", "step = ((i % 3) == 0);",
            "abort = ((i % 29) == 0);"],
        "t21_sync_binary_gray_counter": ["en = ((i % 5) != 0);"],
        "t22_sync_running_parity": [
            "clear = ((i % 521) == 0);", "valid = ((i % 4) != 0);", "data = i * 53;"],
        "t23_async_low_watchdog": [
            "en = 1'b1;", "kick = ((i % 37) == 0);", "limit = (i % 8);"],
        "t24_sync_minmax_tracker": [
            "clear = ((i % 131) == 0);", "valid = ((i % 4) != 0);", "data = i * 73;"],
        "t25_sync_round_robin_arbiter": [
            "request = ((i * 7) ^ (i >> 2));", "advance = ((i % 3) != 0);"],
        "t26_sync_serial_transmitter": [
            "start = ((i % 13) == 0);", "data = i * 41;"],
        "t28_sync_moving_sum_four": [
            "sample_valid = ((i % 4) != 0);", "sample = i * 61;"],
        "t29_async_low_saturating_event_counter": [
            "clear = ((i % 521) == 0);", "event_valid = ((i % 7) != 0);"],
        "t30_sync_handshake_timeout": [
            "start = ((i % 19) == 0);", "ack = ((i % 17) == 0);",
            "timeout_limit = (i % 8);"],
    }
    return rules.get(task_id, [])


def render_testbench(task_id: str, interface: str, reference_source: str,
                     *, cycles: int = 2048) -> str:
    ports = parse_ports(interface)
    inputs = [port for port in ports if port["direction"] == "input"]
    outputs = [port for port in ports if port["direction"] == "output"]
    if not outputs:
        raise ValueError(f"task {task_id} has no output ports")
    clocked = any(port["name"] == "clk" for port in inputs)
    reset = next((port for port in inputs if port["name"] in ("rst", "rst_n")), None)
    declarations = []
    for port in inputs:
        declarations.append(_declaration(port, port["name"]))
    for port in outputs:
        declarations.append(_declaration(port, "dut_" + port["name"]))
        declarations.append(_declaration(port, "ref_" + port["name"]))
    dut_connections = ",\n        ".join(
        f".{port['name']}({port['name'] if port['direction'] == 'input' else 'dut_' + port['name']})"
        for port in ports)
    ref_connections = ",\n        ".join(
        f".{port['name']}({port['name'] if port['direction'] == 'input' else 'ref_' + port['name']})"
        for port in ports)
    dut_values = ", ".join("dut_" + port["name"] for port in outputs)
    ref_values = ", ".join("ref_" + port["name"] for port in outputs)
    random_assignments = [
        f"{port['name']} = $urandom();"
        for port in inputs if port["name"] not in ("clk", "rst", "rst_n")]
    # Passing a seed to every call restarts xsim's stream, silently producing
    # the same input forever. Seed once, then advance it for every assignment.
    seed_initialization = "seed = 32'h5a17c0de; seed = $urandom(seed);"
    exhaustive = ""
    if not clocked and inputs:
        widths = []
        for port in inputs:
            bounds = re.fullmatch(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", port["width"])
            if not port["width"]:
                widths.append(1)
            elif bounds:
                widths.append(abs(int(bounds[1]) - int(bounds[2])) + 1)
            else:
                break
        if len(widths) == len(inputs) and 0 < sum(widths) <= 12:
            input_vector = ", ".join(port["name"] for port in inputs)
            exhaustive = f"""
    // Exhaust every small input vector before varied transition/random checks.
    for (i = 0; i < {1 << sum(widths)}; i = i + 1) begin
        {{{input_vector}}} = i;
        #1; check_outputs();
    end
"""
    overrides = _stimulus_overrides(task_id)
    init_inputs = [f"{port['name']} = '0;" for port in inputs]
    if clocked:
        active = "1'b0" if reset and reset["name"] == "rst_n" else "1'b1"
        inactive = "1'b1" if reset and reset["name"] == "rst_n" else "1'b0"
        reset_name = reset["name"] if reset else None
        reset_init = f"{reset_name} = {active};" if reset_name else ""
        reset_release = f"{reset_name} = {inactive};" if reset_name else ""
        reset_interval = (
            1021 if task_id in {
                "t22_sync_running_parity",
                "t29_async_low_saturating_event_counter",
            } else 251)
        reset_periodic = (
            f"if ((i % {reset_interval}) == 0) {reset_name} = {active}; "
            f"else {reset_name} = {inactive};" if reset_name else "")
        asynchronous_reset_tasks = {
            "t05_async_low_reloadable_downcounter",
            "t06_async_high_shift_valid",
            "t09_async_low_elastic_buffer",
            "t17_async_low_sampled_edge_detector",
            "t19_async_high_toggle_register",
            "t23_async_low_watchdog",
            "t29_async_low_saturating_event_counter",
        }
        asynchronous_release_check = (
            " #1; check_outputs();" if task_id in asynchronous_reset_tasks else "")
        asynchronous_loop_check = (
            "\n        #1; check_outputs();"
            if task_id in asynchronous_reset_tasks else "")
        body = f"""
    {' '.join(init_inputs)}
    {seed_initialization}
    {reset_init}
    repeat (2) begin @(posedge clk); #1; check_outputs(); end
    @(negedge clk); {reset_release}{asynchronous_release_check}
    for (i = 0; i < {cycles}; i = i + 1) begin
        @(negedge clk);
        {' '.join(random_assignments)}
        {' '.join(overrides)}
        {reset_periodic}{asynchronous_loop_check}
        @(posedge clk); #1; check_outputs();
    end
"""
        clock = "always #5 clk = ~clk;"
    else:
        body = f"""
    {' '.join(init_inputs)}
    {seed_initialization}
    #1; check_outputs();
    {' '.join(f"{port['name']} = '1;" for port in inputs)}
    #1; check_outputs();
    {exhaustive}
    for (i = 0; i < {cycles}; i = i + 1) begin
        {' '.join(random_assignments)}
        #1; check_outputs();
    end
"""
        clock = ""
    return f"""`timescale 1ps/1ps
// FODEX_LOCAL_JUDGE_STIMULUS_V2: seed once; exhaustive small input spaces.
{reference_source.rstrip()}

module {TB_TOP};
    {' '.join(declarations)}
    integer i;
    integer seed;
    integer mismatches = 0;
    integer checks = 0;

    TopModule dut(
        {dut_connections}
    );
    ReferenceModule reference_model(
        {ref_connections}
    );

    task automatic check_outputs;
    begin
        checks = checks + 1;
        if ({{{dut_values}}} !== {{{ref_values}}}) begin
            mismatches = mismatches + 1;
            $display("FODEX_CHECK task={task_id} cycle=%0d dut=%h ref=%h", i,
                     {{{dut_values}}}, {{{ref_values}}});
        end
    end
    endtask

    {clock}

    initial begin
{body}
        $display("Mismatches: %0d", mismatches);
        $display("Checks: %0d", checks);
        if (mismatches != 0) $fatal(1, "differential mismatch");
        $display("{PASS_MARKER}");
        $finish;
    end
endmodule
"""


def _failed_stage_text(report: dict) -> str:
    chunks = [str(report.get("error") or "")]
    for stage in report.get("stages", []):
        if not isinstance(stage, dict) or stage.get("success") is True:
            continue
        log = Path(str(stage.get("log") or ""))
        try:
            data = log.read_bytes()
        except OSError:
            continue
        chunks.append(data[-2_000_000:].decode("utf-8", errors="replace"))
    return "\n".join(chunks)


def level_from_report(report: dict) -> tuple[str | None, str | None]:
    if report.get("status") == "running":
        return None, None
    failed_text = _failed_stage_text(report)
    if license_failure(failed_text):
        return None, "LICENSE_ERROR"
    if re.search(
            r"\b(?:part|device)\b.{0,120}\b(?:not licensed|not installed|"
            r"not found|unknown|invalid)\b|\b(?:not licensed|not installed)\b"
            r".{0,120}\b(?:part|device)\b", failed_text, re.I | re.S):
        return None, "PART_NOT_LICENSED"
    stages = {
        stage.get("name"): stage
        for stage in report.get("stages", []) if isinstance(stage, dict)
    }
    preflight = stages.get("preflight")
    if not preflight or preflight.get("success") is not True:
        return None, "FIXTURE_ERROR"
    compile_ok = stages.get("compile", {}).get("success") is True
    elaborate_ok = stages.get("elaborate", {}).get("success") is True
    if not (compile_ok and elaborate_ok):
        return "L0", None
    simulate_ok = stages.get("simulate", {}).get("success") is True
    if not simulate_ok:
        simulation = stages.get("simulate", {})
        if simulation.get("returncode") == 0 and not simulation.get("marker_found", False):
            if re.search(
                    r"\bFODEX_CHECK\b|\bMismatches:\s*[1-9][0-9]*\b|"
                    r"\bdifferential mismatch\b", failed_text, re.I):
                return "L1", None
            return None, "FIXTURE_ERROR"
        return "L1", None
    synthesize_ok = stages.get("synthesize", {}).get("success") is True
    return ("L3" if synthesize_ok else "L2"), None


def _candidate_record(path: Path | None, expected_hash: str | None) -> tuple[Path | None, str]:
    if expected_hash is None or path is None or not path.is_file():
        return None, "empty"
    actual = sha256_file(path)
    if actual != expected_hash:
        raise ValueError(f"candidate hash mismatch: {path}: {actual} != {expected_hash}")
    if not path.read_bytes().strip():
        return None, "empty"
    return path, actual


def gold_source(reference_source: str) -> str:
    replaced, count = re.subn(
        r"\bmodule\s+ReferenceModule\b", "module TopModule", reference_source,
        count=1)
    if count != 1:
        raise ValueError("reference.sv must define exactly one ReferenceModule declaration")
    return replaced


def prepare_fixture(*, task_root: Path, fixtures_root: Path, output_root: Path,
                    task_id: str, vivado_root: Path, part: str,
                    required_version: str, timeout: float) -> tuple[Path, str, str]:
    """Build and independently validate one task's frozen judge fixture."""
    interface_path = task_root / task_id / "interface.txt"
    reference_path = fixtures_root / task_id / "reference.sv"
    if not interface_path.is_file():
        raise ValueError(f"local judge requires frozen interface.txt for {task_id}")
    reference_source = reference_path.read_text(encoding="utf-8")
    testbench_source = render_testbench(
        task_id, interface_path.read_text(encoding="utf-8"), reference_source)
    fixture_dir = output_root / "fixtures" / task_id
    fixture_dir.mkdir(parents=True, exist_ok=True)
    testbench = fixture_dir / "judge_tb.sv"
    testbench.write_text(testbench_source, encoding="utf-8")
    gold = fixture_dir / "gold.sv"
    gold.write_text(gold_source(reference_source), encoding="utf-8")
    gold_report = run_flow(
        rtl=[gold], testbench=[testbench], top="TopModule", tb_top=TB_TOP,
        part=part, vivado_root=vivado_root, timeout=timeout,
        total_timeout=min(timeout * 5, 3600), pass_marker=PASS_MARKER,
        required_version=required_version,
        allow_latches=task_id == "t08_async_low_transparent_latch",
        scratch=output_root / "fixture-validation" / task_id)
    gold_level, gold_exclusion = level_from_report(gold_report)
    if gold_level != "L3" or gold_exclusion is not None:
        raise RuntimeError(
            f"judge fixture failed validation for {task_id}: "
            f"level={gold_level}, exclusion={gold_exclusion}, "
            f"result={gold_report.get('result_file')}")
    return testbench, sha256_file(reference_path), sha256_file(testbench)


def find_validated_fixture(*, task_root: Path, fixtures_root: Path,
                           output_root: Path, task_id: str,
                           required_version: str, part: str) -> tuple[Path, str, str] | None:
    """Find retained L3 evidence for the exact current fixture inputs."""
    reference_path = fixtures_root / task_id / "reference.sv"
    interface_path = task_root / task_id / "interface.txt"
    if not reference_path.is_file() or not interface_path.is_file():
        return None
    reference_source = reference_path.read_text(encoding="utf-8")
    testbench_source = render_testbench(
        task_id, interface_path.read_text(encoding="utf-8"), reference_source)
    expected_gold_source = gold_source(reference_source)
    fixture_dir = output_root / "fixtures" / task_id
    testbench = fixture_dir / "judge_tb.sv"
    gold = fixture_dir / "gold.sv"
    if (not testbench.is_file() or not gold.is_file()
            or testbench.read_text(encoding="utf-8") != testbench_source
            or gold.read_text(encoding="utf-8") != expected_gold_source):
        return None
    testbench_hash = sha256_file(testbench)
    gold_hash = sha256_file(gold)
    validation_root = output_root / "fixture-validation" / task_id
    reports = sorted(
        validation_root.rglob("result.json") if validation_root.is_dir() else (),
        key=lambda item: item.stat().st_mtime_ns, reverse=True)
    for report_path in reports:
        report = read_json(report_path)
        level, exclusion = level_from_report(report)
        inputs = {
            item.get("role"): item.get("sha256")
            for item in report.get("inputs", []) if isinstance(item, dict)
        }
        if (level != "L3" or exclusion is not None
                or report.get("vivado_version") != required_version
                or report.get("part") != part
                or inputs.get("rtl") != gold_hash
                or inputs.get("tb") != testbench_hash):
            continue
        return testbench, sha256_file(reference_path), testbench_hash
    return None


def validate_fixtures(*, experiment_root: Path, fixtures_root: Path,
                      vivado_root: Path, part: str, required_version: str,
                      timeout: float, output_root: Path) -> Path:
    """Validate all 30 reference/testbench pairs without grading candidates."""
    frozen = read_json(experiment_root / "frozen-scoring.json")
    task_ids = [
        item.get("task_id") for item in frozen.get("tasks", [])
        if isinstance(item, dict)
    ]
    if len(task_ids) != 30 or len(set(task_ids)) != 30:
        raise ValueError("fixture validation requires exactly 30 frozen task IDs")
    records = []
    path = output_root / "fixture-validation.json"
    for task_id in task_ids:
        prepared = find_validated_fixture(
            task_root=experiment_root / "tasks", fixtures_root=fixtures_root,
            output_root=output_root, task_id=task_id,
            required_version=required_version, part=part)
        if prepared is None:
            prepared = prepare_fixture(
                task_root=experiment_root / "tasks", fixtures_root=fixtures_root,
                output_root=output_root, task_id=task_id, vivado_root=vivado_root,
                part=part, required_version=required_version, timeout=timeout)
        testbench, reference_hash, testbench_hash = prepared
        records.append({
            "task_id": task_id,
            "reference_sha256": reference_hash,
            "testbench_sha256": testbench_hash,
            "testbench": str(testbench),
            "validation": "L3",
        })
        result = {
            "schema_version": 1,
            "status": "complete" if len(records) == len(task_ids) else "partial",
            "task_count": len(records),
            "vivado_version": required_version,
            "part": part,
            "tasks": records,
        }
        path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_validated_fixtures(*, experiment_root: Path, fixtures_root: Path,
                            output_root: Path) -> dict[str, tuple[Path, str, str]]:
    """Reuse a complete validation gate only when all current fixture hashes match."""
    validation_path = output_root / "fixture-validation.json"
    if not validation_path.is_file():
        return {}
    validation = read_json(validation_path)
    rows = validation.get("tasks", [])
    if validation.get("status") != "complete" or len(rows) != 30:
        return {}
    task_root = experiment_root / "tasks"
    cached = {}
    for row in rows:
        task_id = row.get("task_id")
        reference_path = fixtures_root / str(task_id) / "reference.sv"
        interface_path = task_root / str(task_id) / "interface.txt"
        testbench = Path(str(row.get("testbench", "")))
        if not (task_id and reference_path.is_file() and interface_path.is_file()
                and testbench.is_file()):
            return {}
        reference_hash = sha256_file(reference_path)
        testbench_hash = sha256_file(testbench)
        expected_source = render_testbench(
            str(task_id), interface_path.read_text(encoding="utf-8"),
            reference_path.read_text(encoding="utf-8"))
        if (reference_hash != row.get("reference_sha256") or
                testbench_hash != row.get("testbench_sha256") or
                testbench.read_text(encoding="utf-8") != expected_source or
                row.get("validation") != "L3"):
            return {}
        cached[str(task_id)] = (testbench, reference_hash, testbench_hash)
    return cached if len(cached) == 30 else {}


def find_candidate_report(*, scratch: Path, candidate: Path, testbench: Path,
                          required_version: str, part: str,
                          reuse_non_l3: bool = True) -> dict | None:
    """Reuse a completed candidate result only for the exact graded inputs."""
    if not scratch.is_dir():
        return None
    expected = {
        "rtl": sha256_file(candidate),
        "tb": sha256_file(testbench),
    }
    reports = sorted(
        scratch.rglob("result.json"),
        key=lambda item: item.stat().st_mtime_ns, reverse=True)
    for report_path in reports:
        report = read_json(report_path)
        level, exclusion = level_from_report(report)
        inputs = {
            item.get("role"): item.get("sha256")
            for item in report.get("inputs", []) if isinstance(item, dict)
        }
        if (report.get("status") != "running"
                and level in LEVELS and exclusion is None
                and (reuse_non_l3 or level == "L3")
                and report.get("vivado_version") == required_version
                and report.get("part") == part
                and inputs.get("rtl") == expected["rtl"]
                and inputs.get("tb") == expected["tb"]):
            return {**report, "result_file": str(report_path)}
    return None


def judge_experiment(*, experiment_root: Path, fixtures_root: Path,
                     vivado_root: Path, part: str, required_version: str,
                     timeout: float, output_root: Path,
                     arms: tuple[str, ...] = ("skill-off", "skill-on"),
                     retry_non_l3: bool = False,
                     manifest_overlays: dict[str, tuple[Path, ...]] | None = None,
                     task_filter: str | None = None,
                     fixture_cache_root: Path | None = None) -> dict[str, Path]:
    task_root = experiment_root / "tasks"
    output_root.mkdir(parents=True, exist_ok=True)
    results = {}
    fixture_cache = load_validated_fixtures(
        experiment_root=experiment_root, fixtures_root=fixtures_root,
        output_root=fixture_cache_root or output_root)
    if len(fixture_cache) != 30:
        raise RuntimeError(
            "all 30 fixtures must pass --validate-fixtures-only before judging")
    frozen = read_json(experiment_root / "frozen-scoring.json")
    frozen_task_ids = [
        item.get("task_id") for item in frozen.get("tasks", [])
        if isinstance(item, dict)
    ]
    if len(frozen_task_ids) != 30 or len(set(frozen_task_ids)) != 30:
        raise ValueError("candidate judging requires exactly 30 frozen task IDs")
    unknown_arms = set(arms) - {"skill-off", "skill-on"}
    if unknown_arms:
        raise ValueError(f"unknown judge arms: {sorted(unknown_arms)}")
    selected = re.compile(task_filter) if task_filter else None
    overlays = manifest_overlays or {}
    for arm_name in arms:
        manifest = load_grading_manifest(
            experiment_root=experiment_root, arm_name=arm_name,
            frozen_task_ids=frozen_task_ids,
            overlay_paths=overlays.get(arm_name, ()), selected=selected)
        manifest_task_ids = [
            item.get("task_id") for item in manifest.get("tasks", [])
            if isinstance(item, dict)
        ]
        if manifest_task_ids != frozen_task_ids:
            raise ValueError(
                f"{arm_name} grading manifest does not match frozen task order")
        selected_tasks = [
            task for task in manifest.get("tasks", [])
            if selected is None or selected.search(str(task.get("task_id", "")))
        ]
        if not selected_tasks:
            raise ValueError(f"task filter selected no {arm_name} tasks")
        judged_tasks = []
        result_path = output_root / f"{arm_name}-judge-results.json"
        for task in selected_tasks:
            task_id = task["task_id"]
            prompt = task_root / task_id / "prompt.txt"
            interface_path = task_root / task_id / "interface.txt"
            if sha256_file(prompt) != task["prompt_sha256"]:
                raise ValueError(f"prompt hash mismatch for {task_id}")
            if not interface_path.is_file():
                raise ValueError(f"local judge requires frozen interface.txt for {task_id}")
            if task_id not in fixture_cache:
                fixture_cache[task_id] = prepare_fixture(
                    task_root=task_root, fixtures_root=fixtures_root,
                    output_root=output_root, task_id=task_id,
                    vivado_root=vivado_root, part=part,
                    required_version=required_version, timeout=timeout)
            testbench, reference_hash, testbench_hash = fixture_cache[task_id]
            phase_records = {}
            phase_specs = (
                ("initial", task.get("initial_candidate_ref"),
                 task.get("initial_candidate_sha256")),
                ("final", task.get("final_solution_ref"),
                 task.get("final_solution_sha256")),
            )
            by_hash: dict[str, dict] = {}
            for phase, candidate_ref, candidate_hash in phase_specs:
                candidate_path = Path(candidate_ref) if candidate_ref else None
                candidate, identity = _candidate_record(candidate_path, candidate_hash)
                if candidate is None:
                    phase_records[phase] = {"level": "L0", "reason": identity,
                                            "candidate_sha256": candidate_hash}
                    continue
                if identity in by_hash:
                    phase_records[phase] = {**by_hash[identity], "reused": True}
                    continue
                scratch = output_root / arm_name / task_id / phase
                scratch.mkdir(parents=True, exist_ok=True)
                report = find_candidate_report(
                    scratch=scratch, candidate=candidate, testbench=testbench,
                    required_version=required_version, part=part,
                    reuse_non_l3=not retry_non_l3)
                if report is None:
                    report = run_flow(
                        rtl=[candidate], testbench=[testbench], top="TopModule",
                        tb_top=TB_TOP, part=part, vivado_root=vivado_root,
                        timeout=timeout, total_timeout=min(timeout * 5, 3600),
                        pass_marker=PASS_MARKER, required_version=required_version,
                        allow_latches=task_id == "t08_async_low_transparent_latch",
                        scratch=scratch)
                level, exclusion = level_from_report(report)
                record = {
                    "level": level,
                    "exclusion": exclusion,
                    "candidate_sha256": identity,
                    "result_file": report.get("result_file"),
                }
                by_hash[identity] = record
                phase_records[phase] = record
            judged = {
                "task_id": task_id,
                "prompt_sha256": task["prompt_sha256"],
                "initial_candidate_sha256": task.get("initial_candidate_sha256"),
                "final_solution_sha256": task.get("final_solution_sha256"),
                "fixture": {
                    "reference_sha256": reference_hash,
                    "testbench_sha256": testbench_hash,
                },
            }
            for phase in ("initial", "final"):
                record = phase_records[phase]
                if record.get("exclusion"):
                    judged[f"{phase}_exclusion"] = record["exclusion"]
                else:
                    judged[f"{phase}_level"] = record["level"]
                judged[f"{phase}_evidence"] = record.get("result_file")
            judged_tasks.append(judged)
            result = {
                "schema_version": 2,
                "status": ("complete" if selected is None and
                           len(judged_tasks) == len(manifest.get("tasks", []))
                           else "partial"),
                "judge": "local_vivado_official_formula_equivalent",
                "vivado_version": required_version,
                "part": part,
                "diagnostic_subset": selected is not None,
                "selected_task_count": len(selected_tasks),
                "tasks": judged_tasks,
            }
            result_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        results[arm_name] = result_path
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-root", type=Path, required=True)
    parser.add_argument("--fixtures-root", type=Path, required=True)
    parser.add_argument("--vivado-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--part", default="xczu3eg-sbva484-1-e")
    parser.add_argument("--required-version", default="2026.1")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument(
        "--validate-fixtures-only", action="store_true",
        help="validate all 30 frozen judge fixtures and do not grade candidates")
    parser.add_argument(
        "--arm", choices=("both", "skill-off", "skill-on"), default="both",
        help="grade both arms or one arm; useful for safe parallel execution")
    parser.add_argument(
        "--retry-non-l3", action="store_true",
        help=("reuse hash-matched L3 evidence but rerun every hash-matched "
              "non-L3 candidate with fresh retained Vivado evidence"))
    parser.add_argument(
        "--manifest-overlay", action="append", default=[], metavar="ARM=PATH",
        help=("replace matching task records from a partial or complete grading "
              "manifest; with --task-filter, also supports prepared input packs "
              "without a complete arm manifest; repeat for additional overlays"))
    parser.add_argument(
        "--task-filter",
        help=("judge only task IDs matching this regular expression; the result is "
              "marked as a diagnostic subset and is not a task-set score"))
    parser.add_argument(
        "--validated-fixtures-root", type=Path,
        help=("reuse a complete, hash-checked fixture-validation gate from this "
              "judge output directory"))
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    manifest_overlays: dict[str, list[Path]] = {}
    for spec in args.manifest_overlay:
        arm, separator, raw_path = spec.partition("=")
        if separator != "=" or arm not in {"skill-off", "skill-on"} or not raw_path:
            parser.error("--manifest-overlay must be skill-off=PATH or skill-on=PATH")
        manifest_overlays.setdefault(arm, []).append(
            Path(raw_path).resolve(strict=True))
    experiment = args.experiment_root.resolve(strict=True)
    output = (args.output_root.resolve() if args.output_root else
              experiment / "independent-judge")
    common = {
        "experiment_root": experiment,
        "fixtures_root": args.fixtures_root.resolve(strict=True),
        "vivado_root": args.vivado_root.resolve(strict=True),
        "part": args.part,
        "required_version": args.required_version,
        "timeout": args.timeout,
        "output_root": output,
    }
    if args.validate_fixtures_only:
        if args.manifest_overlay or args.task_filter or args.validated_fixtures_root:
            parser.error(
                "diagnostic judging options cannot be used with fixture validation")
        print(validate_fixtures(**common))
    else:
        arms = (("skill-off", "skill-on") if args.arm == "both" else (args.arm,))
        results = judge_experiment(
            **common, arms=arms, retry_non_l3=args.retry_non_l3,
            manifest_overlays={key: tuple(value)
                               for key, value in manifest_overlays.items()},
            task_filter=args.task_filter,
            fixture_cache_root=(args.validated_fixtures_root.resolve(strict=True)
                                if args.validated_fixtures_root else None))
        print(json.dumps({key: str(value) for key, value in results.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
