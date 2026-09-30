"""Export real Vivado RTL and synthesis schematics from a verified run archive.

Vivado's schematic commands require GUI mode. The GUI is started by a Tcl script,
exports two SVG files, and exits without asking the user to operate the IDE.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import tempfile
import xml.etree.ElementTree as ET

from agent.tools.vivado.flow import tcl_quote, discover_tools, run_stage
from scripts.visualize import sha256


OUTPUTS = ("rtl_schematic.svg", "synthesis_schematic.svg",
           "schematic_export.tcl", "schematic_export.console.log")
RTL_MARKER = "FODEX_RTL_SCHEMATIC_PASS"
SYNTH_MARKER = "FODEX_SYNTH_SCHEMATIC_PASS"


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _inside(run_dir: Path, relative: str) -> Path:
    path = (run_dir / relative).resolve(strict=True)
    if not path.is_relative_to(run_dir):
        raise ValueError(f"Archive path escapes run directory: {relative}")
    return path


def _source(path: Path, run_dir: Path) -> dict[str, str]:
    return {"path": path.relative_to(run_dir).as_posix(), "sha256": sha256(path)}


def _read_inputs(run_dir: Path, attempt_dir: Path) -> list[Path]:
    inputs = _json(attempt_dir / "inputs.json")
    rtl = []
    for item in inputs:
        path = _inside(run_dir, item["path"])
        if sha256(path) != item["sha256"]:
            raise ValueError(f"Archived source hash changed: {path}")
        if item["role"] == "rtl":
            rtl.append(path)
    if not rtl:
        raise ValueError("Attempt has no archived RTL sources")
    return rtl


def _check_checkpoint(run_dir: Path, attempt_dir: Path) -> Path:
    dcp = attempt_dir / "verification" / "synth" / "synthesized.dcp"
    expected_path = dcp.relative_to(run_dir).as_posix()
    matches = [item for item in _json(attempt_dir / "verification" / "files.json")
               if item["path"] == expected_path]
    if len(matches) != 1 or not dcp.is_file() or sha256(dcp) != matches[0]["sha256"]:
        raise ValueError("Synthesized checkpoint is absent or differs from the archived verification")
    return dcp


def _validate_svg(path: Path) -> None:
    if not path.is_file() or path.stat().st_size < 100:
        raise ValueError(f"Vivado did not create a usable schematic: {path}")
    root = ET.parse(path).getroot()
    if root.tag != "{http://www.w3.org/2000/svg}svg" or not root.findall(".//{http://www.w3.org/2000/svg}text"):
        raise ValueError(f"Vivado schematic has no drawable labels: {path}")


def _script(rtl: list[Path], dcp: Path, top: str, part: str) -> str:
    rtl_reads = "\n".join(f"    read_verilog -sv {tcl_quote(path)}" for path in rtl)
    return f'''if {{[catch {{
{rtl_reads}
    synth_design -rtl -top {tcl_quote(top)} -part {tcl_quote(part)}
    show_schematic -name FODEX_RTL [get_nets]
    write_schematic -name FODEX_RTL -format svg -scope all -force rtl_schematic.svg
    puts "{RTL_MARKER}"
    close_design
    open_checkpoint {tcl_quote(dcp)}
    show_schematic -name FODEX_SYNTH [get_nets]
    write_schematic -name FODEX_SYNTH -format svg -scope all -force synthesis_schematic.svg
    puts "{SYNTH_MARKER}"
}} message]}} {{puts stderr "ERROR: $message"; exit 1}}
exit 0
'''


def export_archive(run_dir: Path, attempt: int | None = None,
                   vivado_root: str | None = None, timeout: int = 180) -> tuple[Path, bool]:
    """Return (schematic manifest path, cache hit)."""
    run_dir = run_dir.resolve(strict=True)
    if attempt is None:
        selection = run_dir / "final" / "selection.json"
        if not selection.is_file():
            raise ValueError("No selected attempt; pass --attempt")
        attempt = int(_json(selection)["attempt"])
    if attempt < 1 or timeout <= 0 or timeout > 3600:
        raise ValueError("Attempt must be positive and timeout must be 1-3600 seconds")
    attempt_dir = run_dir / "attempts" / f"attempt_{attempt:03d}"
    if not attempt_dir.is_dir():
        raise FileNotFoundError(attempt_dir)
    verification = _json(attempt_dir / "verification" / "vivado-result.json")
    if not verification.get("success"):
        raise ValueError("A successful Vivado attempt is required for schematic export")
    rtl = _read_inputs(run_dir, attempt_dir)
    dcp = _check_checkpoint(run_dir, attempt_dir)
    sources = {"rtl": [_source(path, run_dir) for path in rtl],
               "synthesized_checkpoint": _source(dcp, run_dir)}
    exporter = Path(__file__).resolve()
    tool_record = {"path": exporter.relative_to(Path(__file__).resolve().parents[1]).as_posix(),
                   "sha256": sha256(exporter)}
    output_dir = run_dir / "visualizations"
    manifest_path = output_dir / "schematic_manifest.json"
    identity = {"source_attempt": attempt, "vivado_version": verification.get("vivado_version"),
                "top": verification["top"], "part": verification["part"],
                "exporter": tool_record, "sources": sources}
    if manifest_path.is_file():
        try:
            old = _json(manifest_path)
            if (all(old.get(key) == value for key, value in identity.items())
                    and set(old.get("outputs", {})) == set(OUTPUTS)
                    and all((output_dir / name).is_file()
                            and sha256(output_dir / name) == old["outputs"][name]
                            for name in OUTPUTS)):
                return manifest_path, True
        except (OSError, ValueError, TypeError, KeyError):
            pass
    tools = discover_tools(vivado_root)
    workdir = Path(tempfile.mkdtemp(prefix="fodex-schematic-"))
    script = workdir / "schematic_export.tcl"
    script.write_text(_script(rtl, dcp, verification["top"], verification["part"]), encoding="utf-8")
    record = run_stage("schematic_export", tools["vivado"],
                       ["-mode", "gui", "-nojournal", "-nolog", "-source", script.name],
                       workdir, timeout)
    log = Path(record["log"])
    if not record["success"]:
        raise RuntimeError(f"Vivado schematic export failed; see {log}")
    for name in OUTPUTS[:2]:
        _validate_svg(workdir / name)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, source in ((OUTPUTS[0], workdir / OUTPUTS[0]),
                         (OUTPUTS[1], workdir / OUTPUTS[1]),
                         (OUTPUTS[2], script), (OUTPUTS[3], log)):
        temporary = output_dir / (name + ".tmp")
        shutil.copy2(source, temporary)
        temporary.replace(output_dir / name)
    manifest = {**identity, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "source_kind": "vivado_native_gui_schematic",
                "rtl_note": "Elaborated RTL schematic from synth_design -rtl; this is a Vivado SVG export.",
                "synthesis_note": "Synthesis schematic from the archived Vivado DCP; this is a Vivado SVG export.",
                "outputs": {name: sha256(output_dir / name) for name in OUTPUTS}}
    temporary_manifest = manifest_path.with_suffix(".json.tmp")
    temporary_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary_manifest.replace(manifest_path)
    return manifest_path, False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--attempt", type=int, help="Defaults to final/selection.json")
    parser.add_argument("--vivado-root", help="Vivado installation directory")
    parser.add_argument("--timeout", type=int, default=180, help="GUI export timeout in seconds")
    args = parser.parse_args()
    try:
        manifest, cached = export_archive(args.run_dir, args.attempt, args.vivado_root, args.timeout)
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        parser.exit(1, f"schematic_export: {exc}\n")
    print(f"{'cached' if cached else 'exported'}: {manifest}")


if __name__ == "__main__":
    main()
