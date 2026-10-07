"""Repair two diagnosed ANSI output declaration errors without changing logic."""

from dataclasses import dataclass
import re

from agent.tools.rtl import IDENT, code_tokens, module_ports


VERSION = "rtl-declaration-repair-v1"
_DIAGNOSTIC = re.compile(
    r"^\s*ERROR:\s*\[VRFC (10-1280|10-9336)\]\s*(?:"
    r"procedural assignment to a non-register (" + IDENT + r") is not permitted|"
    r"redeclaration of ANSI port '(" + IDENT + r")' is not allowed)", re.M)
_RANGE = r"(?:\[\s*\d+\s*:\s*\d+\s*\]\s*)?"


@dataclass(frozen=True)
class DeclarationRepair:
    """A proposed complete child, never a claim that compilation passed."""

    source: str | None = None
    edits: tuple[dict, ...] = ()
    reason: str = "unsupported diagnostic or declaration"


def repair_declarations(source: str, diagnostic: str, *, top: str) -> DeclarationRepair:
    """Change only explicitly named, simple ANSI outputs in the requested module.

    Numeric packed ranges only. Macros, tasks/functions/generate scopes, shared
    declarations, initializers, mixed drivers and conflicting redeclarations
    are left to the existing model repair path. No file, model or EDA access.
    """
    diagnosed = {(m[1], m[2] or m[3]) for m in _DIAGNOSTIC.finditer(diagnostic)}
    if not diagnosed:
        return DeclarationRepair()
    clean = code_tokens(source)
    modules = list(re.finditer(
        r"\bmodule\s+" + re.escape(top) + r"\s*\((?P<header>.*?)\)\s*;"
        r"(?P<body>.*?)\bendmodule\b", clean, re.S))
    ports = module_ports(source, top)
    if len(modules) != 1 or ports is None or "`" in clean:
        return DeclarationRepair(reason="requires one simple ANSI module without macros")
    module = modules[0]
    body = module['body']
    if re.search(r"\b(?:function|task|generate)\b", body):
        return DeclarationRepair(reason="nested declaration scopes require model repair")
    edits = []
    for name in sorted({name for _, name in diagnosed}):
        port = ports.get(name)
        if port is None or port.direction != 'output':
            return DeclarationRepair(reason="diagnostic does not identify an output port")
        # A standalone entry prevents changing the inherited type of another port.
        entry = re.search(
            r"(?:^|,)\s*(?P<declaration>output\s+(?:(?P<type>wire|reg|logic)\s+)?"
            r"(?:(?:signed|unsigned)\s+)?" + _RANGE + re.escape(name) + r")\s*(?=,|$)",
            module['header'])
        if entry is None:
            return DeclarationRepair(reason="output declaration is not independently editable")
        following = module['header'][entry.end():].lstrip()
        if following.startswith(',') and not re.match(
                r",\s*(?:input|output|inout)\b", following):
            return DeclarationRepair(reason="output shares its declaration with another port")
        if not re.search(r"\b" + re.escape(name) + r"\s*(?:<=|=(?!=))", body):
            return DeclarationRepair(reason="no procedural assignment to the diagnosed output")
        if re.search(r"\bassign\s+" + re.escape(name) + r"\b", body):
            return DeclarationRepair(reason="output has a continuous driver")
        declarations = [item for item in re.finditer(r"\b(?:reg|logic|wire)\b[^;]*;", body)
                        if re.search(r"\b" + re.escape(name) + r"\b", item[0].split('=')[0])]
        redundant = []
        for declaration in declarations:
            match = re.fullmatch(
                r"(?:reg|logic)\s+(?P<signed>signed\s+|unsigned\s+)?"
                r"(?P<range>\[\s*(?P<left>\d+)\s*:\s*(?P<right>\d+)\s*\]\s*)?"
                + re.escape(name) + r"\s*;", declaration[0])
            rng = ((int(match['left']), int(match['right']))
                   if match and match['range'] else None)
            signed = bool(match and match['signed'] and match['signed'].strip() == 'signed')
            if match is None or rng != port.packed_range or signed != port.signed:
                return DeclarationRepair(reason="redeclaration changes type, range or signedness")
            redundant.append(declaration)
        codes = {code for code, target in diagnosed if target == name}
        if len(redundant) > 1 or ('10-9336' in codes and not redundant):
            return DeclarationRepair(reason="redeclaration is missing or ambiguous")
        typ = entry['type']
        if typ not in ('reg', 'logic'):
            start = module.start('header') + entry.start('type' if typ else 'declaration')
            if typ:
                end = start + len(typ)
                replacement = 'reg'
            else:
                start += len('output')
                end, replacement = start, ' reg'
            edits.append({'start': start, 'end': end, 'replacement': replacement,
                          'port': name, 'operation': 'declare_output_variable'})
        for declaration in redundant:
            start = module.start('body') + declaration.start()
            end = module.start('body') + declaration.end()
            # Keep comments and line numbering; erase only declaration code.
            original = source[start:end]
            masked = clean[start:end]
            replacement = ''.join(' ' if c not in '\r\n' and m != ' ' else c
                                  for c, m in zip(original, masked))
            edits.append({'start': start, 'end': end, 'replacement': replacement,
                          'port': name, 'operation': 'remove_redundant_declaration'})
    if not edits:
        return DeclarationRepair(reason="no supported declaration change needed")
    repaired = source
    for edit in sorted(edits, key=lambda item: item['start'], reverse=True):
        repaired = repaired[:edit['start']] + edit['replacement'] + repaired[edit['end']:]
    if module_ports(repaired, top) != ports:
        return DeclarationRepair(reason="public interface would change")
    return DeclarationRepair(repaired, tuple(sorted(edits, key=lambda item: item['start'])),
                             "proposed declaration repair; fresh verification required")
