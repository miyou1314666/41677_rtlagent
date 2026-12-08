---
name: verification-plots
description: Generate and check archived Vivado simulation waveform PNGs and synthesized primitive-count charts with scripts.visualize. Use for waveform, zoomed waveform, or synthesis resource-summary images; native RTL connectivity schematics use vivado-schematic-export.
---

# Verification Plots

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../AGENTS.md).

Use this skill after a Vivado attempt has been archived in `runs/<task_id>/`.
Run commands from the repository root. The executable renderer is
`scripts/visualize.py`. Reuse this command for existing archives. Future code
ownership follows [the architecture](../../../AGENTS.md); this
path is not a requirement to add developer plotting code to platform adapters.

1. Identify the attempt whose evidence the user wants. Omit `--attempt` to use
   `final/selection.json`, or pass a specific successful attempt. Check its
   `verification/vivado-result.json` and the testbench origin before describing
   what the waveform proves. If referring to the final RTL, confirm that this
   attempt's RTL hash matches `final/selection.json`.
2. For a continuous staircase waveform, use an archived VCD with actual signal
   transitions. Inspect the VCD's signal names and pass one or more
   `--signal <hierarchical-name>` options; use `--vcd` if the attempt contains
   multiple VCDs. If only `TRACE` log samples exist, the renderer produces
   point samples: label them as samples and do not connect them or claim
   unobserved transitions. If the selected attempt lacks a VCD, either use a
   clearly identified successful attempt with VCD or obtain a fresh Vivado
   simulation through `vivado-verify`.
3. Run `python -B -m scripts.visualize --run-dir runs/<task_id>` with the
   chosen `--attempt`, `--signal`, `--vcd`, and optional
   `--zoom-end-ns <positive-ns>`. Install `matplotlib` only if this environment
   lacks it. One call creates `waveform_full.png`,
   `synthesis_summary.png`, and optionally `waveform_zoom.png`.
4. Check `visualizations/manifest.json`: `source_attempt`, `source_kind`
   (`vcd_transitions` or `trace_samples`), source paths and hashes,
   selected signals, renderer hash, and every image hash. Check that the
   named PNGs exist and are readable. A second identical call should return
   `cached`.

`synthesis_summary.png` counts recognized Xilinx primitive instances in the
archived `synthesized.v`; it is not a wiring diagram or Vivado RTL schematic.
The archived VCD/WDB, netlist, and reports remain the underlying evidence.
If input evidence is missing or rendering fails, preserve the error and use
`vivado-verify` for any required fresh tool run. For a Vivado failure, follow
`verilog-error-memory` and `vivado-error-repair-loop`.

Report the attempt, waveform source kind, signal selection, output paths,
manifest status, and any limits of the image evidence.
