---
name: vivado-schematic-export
description: Export and verify native Vivado RTL and post-synthesis connectivity schematics as SVGs from an archived successful attempt. Use when the user requests an RTL circuit diagram, synthesized schematic, or genuine Vivado schematic; primitive-count charts use verification-plots.
---

# Vivado Schematic Export

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../AGENTS.md).

Use this skill after a successful Vivado attempt has been archived in
`runs/<task_id>/`. Follow `vivado-verify` for the verification contract.
The executable exporter is `scripts/schematic_export.py`; run it from the
repository root in an environment that can start the Vivado IDE.

1. Identify the requested attempt. By default, `final/selection.json`
   selects the final candidate; pass `--attempt <number>` only when another
   successful attempt is intended. Confirm the selected RTL source and
   `verification/synth/synthesized.dcp` belong to that attempt. Use the same
   Vivado installation/version as the verification run when available.
2. Run `python -B -m scripts.schematic_export --run-dir runs/<task_id>`.
   Supply `--attempt <number>` when needed, and `--vivado-root <install>`
   if the install cannot be found through configuration or `PATH`.
   `--timeout` may be increased for a measured larger design.
3. The exporter uses `synth_design -rtl` on the archived RTL for
   `visualizations/rtl_schematic.svg`, then opens the archived synthesized
   DCP for `visualizations/synthesis_schematic.svg`. It uses Vivado GUI
   `show_schematic` and `write_schematic`; batch-only
   `show_schematic` does not create the requested diagram. Do not substitute
   `synthesis_summary.png` or a self-drawn block illustration for these SVGs.
4. Confirm both SVGs are present and show cells and connections. Check
   `visualizations/schematic_manifest.json` against the selected attempt,
   source RTL, archived DCP, exporter and output hashes. Retain
   `schematic_export.tcl` and `schematic_export.console.log` with the SVGs.
   An unchanged repeat should return `cached`. If claiming the diagram is
   for `final/`, confirm the manifest's RTL hash matches the selected final RTL.

If GUI export fails, inspect its console log and the original Vivado result.
Preserve the failure evidence; follow `verilog-error-memory` and
`vivado-error-repair-loop` when Vivado diagnostics need correction. Never
report a native schematic from a generated script or a successful batch
simulation alone.

Report the Vivado version, source attempt, both SVG paths, manifest and
script/log paths, and any unverified physical stages. The SVGs show elaborated
RTL and synthesized connectivity respectively; they do not prove placement,
routing, timing closure, bitstream readiness, or board behavior.
