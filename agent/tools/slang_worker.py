"""Isolated pyslang worker; stdout is a source-bound JSON report, never RTL."""

import hashlib
import json
from pathlib import Path
import re
import sys


def analyze(source: str, top: str) -> dict:
    import pyslang as slang
    from pyslang import analysis, ast, syntax

    options = ast.CompilationOptions()
    options.topModules = {top}
    options.errorLimit = 0
    compilation = ast.Compilation(slang.Bag([options]))
    tree = syntax.SyntaxTree.fromText(source, name="candidate.sv")
    compilation.addSyntaxTree(tree)
    diagnostics = list(compilation.getAllDiagnostics())
    if not compilation.hasIssuedErrors:
        analysis_options = analysis.AnalysisOptions()
        analysis_options.flags = analysis.AnalysisFlags.CheckUnused
        manager = analysis.AnalysisManager(analysis_options)
        manager.analyze(compilation)
        diagnostics.extend(manager.getDiagnostics())
    engine = slang.DiagnosticEngine(tree.sourceManager)
    engine.setErrorLimit(0)
    # Override only these native categories. setWarningOptions also changes which
    # unrelated diagnostics are enabled, including retained advisory messages.
    error_options = ("index-oob", "range-oob", "redefinition", "multiple-always-assigns")
    for option in error_options:
        codes = engine.findFromOptionName(option)
        if not codes:
            raise RuntimeError(f"pyslang does not support the {option} diagnostic option")
        for diagnostic_code in codes:
            engine.setSeverity(diagnostic_code, slang.DiagnosticSeverity.Error)
    # The Python binding does not expose Diagnostic.notes. Rendering one
    # diagnostic at a time preserves its native notes and source associations.
    client = slang.TextDiagnosticClient()
    client.showColors(False)
    client.showLocation(False)
    client.showSourceLine(True)
    client.showIncludeStack(False)
    client.showOptionName(False)
    engine.addClient(client)
    records = []
    original = next((b for b in tree.sourceManager.getAllBuffers()
                     if tree.sourceManager.getSourceText(b) == source + "\0"), None)
    encoded = source.encode("utf-8")

    def source_offset(location):
        if original is None or location.buffer != original:
            return None
        return len(encoded[:location.offset].decode("utf-8"))

    for diagnostic in diagnostics:
        # Macro expansions / included buffers must not masquerade as offsets
        # in the original candidate. Compare buffer identity before projecting.
        location = diagnostic.location
        offset = source_offset(location)
        severity = engine.getSeverity(diagnostic.code, location)
        if severity == slang.DiagnosticSeverity.Ignored:
            continue
        record = {"code": str(diagnostic.code),
                        "severity": ("error" if severity in (slang.DiagnosticSeverity.Error,
                                                            slang.DiagnosticSeverity.Fatal) else "note"
                                     if severity == slang.DiagnosticSeverity.Note else "warning"),
                        "message": engine.formatMessage(diagnostic), "offset": offset}
        ranges = []
        for region in diagnostic.ranges:
            start, end = source_offset(region.start), source_offset(region.end)
            if start is not None and end is not None and 0 <= start < end <= len(source):
                ranges.append({"start": start, "end": end})
        record["ranges"] = ranges
        record["arguments"] = [str(arg) for arg in diagnostic.args]
        client.clear()
        engine.issue(diagnostic)
        record["compiler_diagnostic"] = client.getString().rstrip("\n")
        # Resolve only a compiler-marked identifier in its compiler-provided scope.
        # A diagnostic's symbol can be the containing scope, not the faulty net.
        if (str(diagnostic.code) == "DiagCode(AssignToNet)" and len(ranges) == 1
                and diagnostic.symbol is not None and diagnostic.symbol.isScope):
            region = ranges[0]
            name = source[region["start"]:region["end"]]
            if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_$]*", name):
                symbol = diagnostic.symbol.lookupName(name)
                if symbol is not None and symbol.kind == ast.SymbolKind.Net:
                    declaration = source_offset(symbol.location)
                    if declaration is not None:
                        record["declaration_offset"] = declaration
                        record["identifier"] = name
                        port = (diagnostic.symbol.findPort(name)
                                if isinstance(diagnostic.symbol, ast.InstanceBodySymbol) else None)
                        if (port is not None and port.internalSymbol == symbol
                                and port.direction == ast.ArgumentDirection.Out):
                            record["output_net"] = True
        records.append(record)
    return {"schema_version": 1, "tool": "pyslang", "version": slang.__version__,
            "warning_options": ["error=" + option for option in error_options],
            "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "top": top, "fatal_errors": compilation.hasFatalErrors, "diagnostics": records}


def main():
    source = Path(sys.argv[1]).read_bytes().decode("utf-8")
    print(json.dumps(analyze(source, sys.argv[2]), ensure_ascii=True))


if __name__ == "__main__":
    main()
