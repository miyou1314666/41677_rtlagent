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
    loop_contexts = []

    def implicit_operand(expression):
        while isinstance(expression, ast.ConversionExpression) and expression.isImplicit:
            expression = expression.operand
        return expression

    def loop_condition_detail(node, symbol):
        """Prove a constant comparison over the control variable's full range.

        Do not claim the body cannot exit (break/return may do so). Mixed
        signedness, explicit casts and narrowed comparisons need separate
        analysis and are deliberately left as ordinary source excerpts.
        """
        condition = node.stopExpr
        variable_type = symbol.type
        if (not isinstance(condition, ast.BinaryExpression)
                or not variable_type.isIntegral or not 0 < variable_type.bitWidth <= 64):
            return None
        left = implicit_operand(condition.left)
        bound = condition.right.constant
        if (not isinstance(left, ast.NamedValueExpression) or left.symbol != symbol
                or bound is None or bound.hasUnknown()
                or not condition.left.type.isIntegral or not condition.right.type.isIntegral
                or condition.left.type.isSigned != variable_type.isSigned
                or condition.right.type.isSigned != variable_type.isSigned
                or condition.left.type.bitWidth < variable_type.bitWidth):
            return None
        width = variable_type.bitWidth
        low = -(1 << (width - 1)) if variable_type.isSigned else 0
        high = (1 << (width - (1 if variable_type.isSigned else 0))) - 1
        limit = int(bound.value)
        comparisons = {
            ast.BinaryOperator.LessThan: high < limit,
            ast.BinaryOperator.LessThanEqual: high <= limit,
            ast.BinaryOperator.GreaterThan: low > limit,
            ast.BinaryOperator.GreaterThanEqual: low >= limit,
        }
        if not comparisons.get(condition.op, False):
            return None
        body_exits = []
        node.body.visit(lambda item: body_exits.append(item)
                        if str(getattr(item, "kind", "")) in (
                            "StatementKind.Break", "StatementKind.Return",
                            "StatementKind.Disable") else None)
        if body_exits:
            return None
        instruction = (f"Correct `{symbol.name}`'s declaration or loop exit condition so the condition "
                       f"can become false, accounting for its {width}-bit "
                       f"{'signed' if variable_type.isSigned else 'unsigned'} range {low}..{high}.")
        if len(node.steps) == 1:
            step = node.steps[0]
            if (isinstance(step, ast.AssignmentExpression) and step.op is None
                    and isinstance(step.left, ast.NamedValueExpression)
                    and step.left.symbol == symbol):
                value = implicit_operand(step.right)
                if isinstance(value, ast.BinaryExpression):
                    operand = implicit_operand(value.left)
                    amount = value.right.constant
                    if (isinstance(operand, ast.NamedValueExpression) and operand.symbol == symbol
                            and amount is not None and not amount.hasUnknown()
                            and int(amount.value) == 1):
                        if value.op == ast.BinaryOperator.Add:
                            instruction += f" Prevent the increment from wrapping {high} to {low} before exit."
                        elif value.op == ast.BinaryOperator.Subtract:
                            instruction += f" Prevent the decrement from wrapping {low} to {high} before exit."
        return instruction + " Preserve the required computation and iteration coverage; do not expand the repair scope."

    def collect_loop(node):
        # Reuse compiler binding; a same-name declaration in another scope is
        # not evidence. Inline loop declarations are already in the header.
        if (not isinstance(node, ast.ForLoopStatement) or node.bad
                or node.syntax is None or len(node.initializers) != 1):
            return
        initializer = node.initializers[0]
        if (not isinstance(initializer, ast.AssignmentExpression)
                or not isinstance(initializer.left, ast.NamedValueExpression)):
            return
        declaration = initializer.left.symbol.syntax
        if declaration is None or declaration.parent is None:
            return
        declaration = declaration.parent
        if declaration.kind != syntax.SyntaxKind.DataDeclaration:
            return
        ranges = (node.syntax.forKeyword.range, node.syntax.closeParen.range,
                  declaration.sourceRange)
        offsets = [(source_offset(region.start), source_offset(region.end)) for region in ranges]
        if any(start is None or end is None for start, end in offsets):
            return
        header = {"start": offsets[0][0], "end": offsets[1][1]}
        declared = {"start": offsets[2][0], "end": offsets[2][1]}
        if any(not 0 <= span["start"] < span["end"] <= len(source)
               or span["end"] - span["start"] > 600 for span in (header, declared)):
            return
        record = {"header_span": header, "declaration_span": declared}
        detail = loop_condition_detail(node, initializer.left.symbol)
        if detail is not None:
            record["termination_instruction"] = detail
        if record not in loop_contexts:
            loop_contexts.append(record)

    if not compilation.hasIssuedErrors:
        compilation.getRoot().visit(collect_loop)
    return {"schema_version": 1, "tool": "pyslang", "version": slang.__version__,
            "warning_options": ["error=" + option for option in error_options],
            "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "top": top, "fatal_errors": compilation.hasFatalErrors, "diagnostics": records,
            "loop_contexts": loop_contexts}


def main():
    source = Path(sys.argv[1]).read_bytes().decode("utf-8")
    print(json.dumps(analyze(source, sys.argv[2]), ensure_ascii=True))


if __name__ == "__main__":
    main()
