# Diagnostic replay fixture

`set02_ansi_redeclaration.txt` retains the five diagnostic lines from SET2,
Skill v2, Groq round 1, Prob090, evidence `round_1_Prob090_seq21`,
`compile.console.log`. Only the absolute source path was replaced with
`solution.sv`; message order, diagnostic codes, port names and line numbers
are unchanged. It contains no reference RTL or testbench.

The first rejection concerns `q` at line 11. The second concerns `streak` at
line 12; the module-ignored message is subsequent fallout. The test checks
message identity and retained evidence, not whether any RTL repair is correct.
Synthetic tests separately cover missing metadata, multi-line checker output,
unrelated diagnostic codes/phrases and prompt projection.
