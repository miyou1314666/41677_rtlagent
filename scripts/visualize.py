"""Render optional, source-labelled figures from one archived Vivado attempt.

The Vivado WDB, log, netlist, and DCP remain the authoritative artifacts. This
module only makes repeatable PNG summaries and records their provenance.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re


TRACE_LINE = re.compile(r"^TRACE\s+(.+)$")
PRIMITIVE = re.compile(
    r"^\s*(LUT[1-6](?:_2)?|FD[A-Z0-9]+|I(?:O)?BUF[A-Z0-9_]*|OBUF[A-Z0-9_]*|"
    r"BUFG[A-Z0-9_]*|CARRY[0-9]+|MUXF[0-9]+|DSP[A-Z0-9_]*|"
    r"RAM[A-Z0-9_]*|URAM[A-Z0-9_]*|SRL[A-Z0-9_]*|VCC|GND)\s+(?:#\s*\(|\S+)",
    re.MULTILINE
)
TIME_UNITS_NS = {
    "s": Decimal("1000000000"), "ms": Decimal("1000000"),
    "us": Decimal("1000"), "ns": Decimal("1"),
    "ps": Decimal("0.001"), "fs": Decimal("0.000001"),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_trace(path: Path, signals: list[str] | None) -> dict[str, list[tuple[float, float]]]:
    """Read testbench lines of the form TRACE time_ns=10 name=0 bus=12."""
    series: dict[str, list[tuple[float, float]]] = {}
    names: list[str] | None = None
    previous_time = -math.inf
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            match = TRACE_LINE.match(line.strip())
            if not match:
                continue
            fields = {}
            for item in match.group(1).split():
                if "=" not in item:
                    raise ValueError(f"Invalid TRACE field: {item}")
                key, value = item.split("=", 1)
                fields[key] = value
            if "time_ns" not in fields:
                raise ValueError("TRACE line has no time_ns field")
            time = float(fields.pop("time_ns"))
            if not math.isfinite(time) or time < previous_time:
                raise ValueError("TRACE times must be finite and nondecreasing")
            previous_time = time
            if names is None:
                names = signals or list(fields)
                if not names or len(set(names)) != len(names):
                    raise ValueError("Choose at least one distinct signal")
                series = {name: [] for name in names}
            for name in names:
                if name not in fields:
                    raise ValueError(f"TRACE signal {name!r} is absent at {time} ns")
                raw = fields[name]
                value = math.nan if re.search(r"[xXzZ]", raw) else float(raw)
                series[name].append((time, value))
    if not series:
        raise ValueError(f"No TRACE time_ns=... samples in {path}")
    return series


def _resolve_vcd_signals(variables: dict[str, list[str]], requested: list[str]) -> dict[str, list[str]]:
    selected: dict[str, list[str]] = {}
    for request in requested:
        matches = [(code, name) for code, names in variables.items() for name in names
                   if name == request or name.rsplit(".", 1)[-1] == request]
        if len(matches) != 1:
            raise ValueError(f"VCD signal {request!r} has {len(matches)} matches; use its full hierarchical name")
        selected.setdefault(matches[0][0], []).append(request)
    return selected


def parse_vcd(path: Path, signals: list[str] | None) -> dict[str, list[tuple[float, float]]]:
    """Stream selected scalar/vector VCD changes; timestamps are converted to ns."""
    if not signals or len(set(signals)) != len(signals):
        raise ValueError("VCD input requires one or more distinct --signal values")
    scopes: list[str] = []
    variables: dict[str, list[str]] = {}
    selected: dict[str, list[str]] = {}
    series = {name: [] for name in signals}
    scale: Decimal | None = None
    header = ""
    timestamp = 0
    body = False
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            stripped = line.strip()
            if not body:
                if not header and not stripped.startswith("$"):
                    continue
                header = (header + " " + stripped).strip()
                end_marker = re.search(r"\$end(?:\s|$)", header)
                if end_marker is None:
                    continue
                statement, header = header[:end_marker.start()], header[end_marker.end():]
                parts = statement.split()
                if not parts:
                    continue
                if parts[0] == "$timescale":
                    match = re.search(r"(\d+)\s*(s|ms|us|ns|ps|fs)\b", statement)
                    if not match:
                        raise ValueError("Unsupported VCD timescale")
                    scale = Decimal(match.group(1)) * TIME_UNITS_NS[match.group(2)]
                elif parts[0] == "$scope" and len(parts) >= 3:
                    scopes.append(parts[2])
                elif parts[0] == "$upscope":
                    if not scopes:
                        raise ValueError("Unbalanced VCD scopes")
                    scopes.pop()
                elif parts[0] == "$var" and len(parts) >= 5:
                    variables.setdefault(parts[3], []).append(".".join([*scopes, parts[4]]))
                elif parts[0] == "$enddefinitions":
                    if scale is None:
                        raise ValueError("VCD has no timescale")
                    selected = _resolve_vcd_signals(variables, signals)
                    body = True
                continue
            if stripped.startswith("#"):
                timestamp = int(stripped[1:])
                continue
            if not stripped or stripped.startswith("$"):
                continue
            code = ""
            raw = ""
            if stripped[0] in "bB":
                parts = stripped[1:].split()
                if len(parts) == 2:
                    raw, code = parts
            elif stripped[0] in "01xXzZ":
                raw, code = stripped[0], stripped[1:]
            if code not in selected:
                continue
            if scale is None:
                raise ValueError("VCD has no timescale")
            value = math.nan if re.search(r"[xXzZ]", raw) else float(int(raw, 2))
            time_ns = float(Decimal(timestamp) * scale)
            for name in selected[code]:
                series[name].append((time_ns, value))
    if scale is None or not body or not any(series.values()):
        raise ValueError(f"No selected VCD transitions in {path}")
    final_time_ns = float(Decimal(timestamp) * scale)
    for points in series.values():
        if points and final_time_ns > points[-1][0]:
            points.append((final_time_ns, points[-1][1]))
    return series


def primitive_counts(path: Path) -> Counter[str]:
    counts = Counter(PRIMITIVE.findall(path.read_text(encoding="utf-8", errors="replace")))
    if not counts:
        raise ValueError(f"No recognized Xilinx primitive instances in {path}")
    return counts


def _plot_waveform(series: dict[str, list[tuple[float, float]]], kind: str,
                   destination: Path, end_ns: float | None) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = list(series)
    figure, axes = plt.subplots(len(names), 1, sharex=True,
                                figsize=(15, max(3.5, 1.55 * len(names) + 1.5)),
                                squeeze=False, layout="constrained")
    colors = plt.get_cmap("tab10")
    for index, name in enumerate(names):
        axis = axes[index][0]
        points = series[name]
        times = [item[0] for item in points]
        values = [item[1] for item in points]
        if kind == "vcd_transitions":
            axis.step(times, values, where="post", color=colors(index % 10), linewidth=1.7)
        else:
            axis.plot(times, values, linestyle="none", marker="o", markersize=2.8,
                      color=colors(index % 10))
        finite = [value for value in values if math.isfinite(value)]
        if finite and set(finite) <= {0, 1}:
            axis.set_ylim(-0.25, 1.25)
            axis.set_yticks([0, 1])
        axis.set_ylabel(name, rotation=0, labelpad=25, ha="right")
        axis.grid(True, alpha=0.25)
    axes[-1][0].set_xlabel("Simulation time (ns)")
    if end_ns is not None:
        axes[-1][0].set_xlim(left=0, right=end_ns)
    figure.suptitle("VCD signal transitions" if kind == "vcd_transitions"
                   else "Testbench TRACE samples (points between samples are unknown)")
    figure.savefig(destination, dpi=140)
    plt.close(figure)


def _plot_primitives(counts: Counter[str], destination: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = sorted(counts, key=lambda name: (-counts[name], name))
    figure, axis = plt.subplots(figsize=(11, max(3.5, 0.5 * len(names) + 1.8)), layout="constrained")
    axis.barh(names, [counts[name] for name in names], color="#2563eb")
    axis.invert_yaxis()
    axis.set_xlim(0, max(counts.values()) * 1.15 + 0.5)
    axis.set_xlabel("Instances in synthesized.v")
    axis.set_title("Synthesized Xilinx primitive instances")
    for position, name in enumerate(names):
        axis.text(counts[name] + 0.08, position, str(counts[name]), va="center")
    figure.savefig(destination, dpi=150)
    plt.close(figure)


def _source_record(path: Path, run_dir: Path) -> dict[str, str]:
    return {"path": path.relative_to(run_dir).as_posix(), "sha256": sha256(path)}


def _archived_files(run_dir: Path, verification: Path) -> dict[Path, str]:
    try:
        entries = json.loads((verification / "files.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Archived file manifest cannot be read: {exc}") from exc
    if not isinstance(entries, list):
        raise ValueError("Archived file manifest must be a list")
    records: dict[Path, str] = {}
    for item in entries:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ValueError("Archived file manifest has an invalid path record")
        path = (run_dir / item["path"]).resolve(strict=True)
        if not path.is_relative_to(run_dir):
            raise ValueError(f"Archived file escapes run directory: {item['path']}")
        digest = item.get("sha256")
        if not isinstance(digest, str) or path in records:
            raise ValueError(f"Archived file manifest has an invalid or duplicate record: {item['path']}")
        records[path] = digest
    return records


def _require_archived_source(path: Path, records: dict[Path, str]) -> None:
    expected = records.get(path)
    if expected is None:
        raise ValueError(f"Source is not listed in archived verification files: {path}")
    if sha256(path) != expected:
        raise ValueError(f"Archived verification source hash changed: {path}")


def render_archive(run_dir: Path, attempt: int | None = None, signals: list[str] | None = None,
                   zoom_end_ns: float | None = None, vcd: Path | None = None) -> tuple[Path, bool]:
    """Return (manifest path, cache hit)."""
    run_dir = run_dir.resolve(strict=True)
    if attempt is None:
        selection = run_dir / "final" / "selection.json"
        if not selection.is_file():
            raise ValueError("No selected attempt; pass --attempt")
        attempt = int(json.loads(selection.read_text(encoding="utf-8"))["attempt"])
    if attempt < 1:
        raise ValueError("Attempt must be positive")
    attempt_dir = run_dir / "attempts" / f"attempt_{attempt:03d}"
    verification = attempt_dir / "verification"
    if not verification.is_dir():
        raise FileNotFoundError(verification)
    try:
        result = json.loads((verification / "vivado-result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Vivado result cannot be read: {exc}") from exc
    if not isinstance(result, dict) or result.get("success") is not True:
        raise ValueError("A successful Vivado attempt is required for visualization")
    archived_files = _archived_files(run_dir, verification)
    netlist = verification / "synth" / "synthesized.v"
    if not netlist.is_file():
        raise FileNotFoundError(netlist)
    if vcd is None:
        candidates = sorted((verification / "sim").glob("*.vcd"))
        if len(candidates) > 1:
            raise ValueError("Multiple VCD files; choose one with --vcd")
        vcd = candidates[0] if candidates else None
    if vcd is not None:
        source = (vcd if vcd.is_absolute() or vcd.is_file() else run_dir / vcd).resolve()
        kind = "vcd_transitions"
    else:
        source = verification / "logs" / "simulate.console.log"
        kind = "trace_samples"
    if not source.is_file():
        raise FileNotFoundError(source)
    if kind == "vcd_transitions" and not source.is_relative_to(verification / "sim"):
        raise ValueError("VCD must belong to the selected attempt's verification/sim directory")
    if kind == "trace_samples" and source != verification / "logs" / "simulate.console.log":
        raise ValueError("TRACE samples must belong to the selected attempt")
    _require_archived_source(source, archived_files)
    _require_archived_source(netlist, archived_files)
    if zoom_end_ns is not None and (not math.isfinite(zoom_end_ns) or zoom_end_ns <= 0):
        raise ValueError("--zoom-end-ns must be positive and finite")
    out_dir = run_dir / "visualizations"
    renderer = Path(__file__).resolve()
    options = {"signals": signals, "zoom_end_ns": zoom_end_ns}
    sources = {"waveform": _source_record(source, run_dir),
               "synthesized_netlist": _source_record(netlist, run_dir)}
    image_names = ["waveform_full.png", "synthesis_summary.png"]
    if zoom_end_ns is not None:
        image_names.insert(1, "waveform_zoom.png")
    stale_image_names = {"waveform_zoom.png"} - set(image_names)
    manifest_path = out_dir / "manifest.json"
    renderer_record = {"path": renderer.relative_to(Path(__file__).resolve().parents[1]).as_posix(),
                       "sha256": sha256(renderer)}
    if manifest_path.is_file():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (old.get("source_attempt") == attempt and old.get("source_kind") == kind
                    and old.get("renderer") == renderer_record and old.get("sources") == sources
                    and old.get("options") == options and set(old.get("images", {})) == set(image_names)
                    and all((out_dir / name).is_file()
                            and sha256(out_dir / name) == old["images"][name] for name in image_names)):
                for name in stale_image_names:
                    (out_dir / name).unlink(missing_ok=True)
                return manifest_path, True
        except (OSError, ValueError, TypeError, KeyError):
            pass
    series = parse_vcd(source, signals) if kind == "vcd_transitions" else parse_trace(source, signals)
    counts = primitive_counts(netlist)
    out_dir.mkdir(parents=True, exist_ok=True)
    _plot_waveform(series, kind, out_dir / "waveform_full.png", None)
    if zoom_end_ns is not None:
        _plot_waveform(series, kind, out_dir / "waveform_zoom.png", zoom_end_ns)
    _plot_primitives(counts, out_dir / "synthesis_summary.png")
    for name in stale_image_names:
        (out_dir / name).unlink(missing_ok=True)
    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_attempt": attempt, "source_kind": kind,
        "renderer": renderer_record, "sources": sources, "options": options,
        "waveform_note": ("Signal changes decoded from VCD; original VCD and WDB remain in verification/sim."
                          if kind == "vcd_transitions" else
                          "Only testbench TRACE sample points are shown; WDB contains the full Vivado waveform."),
        "synthesis_note": "Primitive instance counts from synthesized.v; this is not a Vivado schematic export or a connectivity diagram.",
        "primitive_counts": dict(sorted(counts.items())),
        "images": {name: sha256(out_dir / name) for name in image_names},
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest_path, False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True, help="Archived runs/<task_id> directory")
    parser.add_argument("--attempt", type=int, help="Attempt number; defaults to final/selection.json")
    parser.add_argument("--signal", action="append", dest="signals", help="Signal to plot; repeat for several")
    parser.add_argument("--zoom-end-ns", type=float, help="Also render waveform_zoom.png to this time")
    parser.add_argument("--vcd", type=Path, help="VCD inside the archive; otherwise auto-detect one")
    args = parser.parse_args()
    try:
        manifest, cached = render_archive(args.run_dir, args.attempt, args.signals,
                                          args.zoom_end_ns, args.vcd)
    except (ImportError, OSError, ValueError) as exc:
        parser.exit(1, f"visualize: {exc}\n")
    print(f"{'cached' if cached else 'rendered'}: {manifest}")


if __name__ == "__main__":
    main()
