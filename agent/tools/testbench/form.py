"""A task-specific fill-in form over the existing assembly compiler, without DUT access."""

from copy import deepcopy
import re

from agent.tools.testbench.assembly import RECIPES, specification_ports, stated_parameters
from agent.tools.types import ToolResult


VERSION = 'testbench-form-v1'
SYSTEM = """Return one JSON object, no reasoning or RTL. Use the supplied test form only if it
expresses ALL specified behavior. Copy values for fill fields; fixed fields are supplied by
the host. For one template omit type; otherwise include type. Do not invent missing behavior
or truth-table rows. If none fits, return {"type":"unsupported"}. The host expands and
validates the complete configuration. Output no components, wiring, stimulus or checks."""

_SEQUENTIAL = {'register', 'counter', 'qualified_filter'}
_CLOCK_FIELDS = {'clock': 'port', 'edge': 'edge', 'reset': 'reset',
                 'reset_polarity': 'polarity', 'reset_mode': 'mode', 'reset_value': 'value'}
_CLOCK_CHOICES = {'edge': ['posedge', 'negedge'], 'reset_polarity': ['active_high', 'active_low'],
                  'reset_mode': ['sync', 'async'], 'reset_value': 'integer'}
_ABOUT = {
    'truth_table': 'one input word -> explicit complete output table',
    'binary': 'one unsigned a op b: add/sub/and/or/xor',
    'segmented_carry': 'b XOR mode, add a/cin; break_mask clears outgoing carries',
    'qualified_priority': 'req XOR polarity; inhibited lanes disabled; order first-to-last; index=0 if none; multiple=at least two',
    'register': 'clocked pipeline, optional enable, hold when disabled',
    'counter': 'enabled constant-step counter with limits and wrap/hold/saturate',
    'qualified_filter': 'cmd 0 hold; 1 load decoded limit, q/streak=0; 2 qualify sample for max(1,limit); 3 q=sample/streak=0',
}
_FILTER_MODES = ('symmetric=qualify both directions; rising_qualified=qualify rise/drop immediately; '
                 'sticky_high=never drop on cmd2; evidence_integrator=decrement matching streak')


def _unique(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def _clock_facts(prompt, ports):
    """Recognize explicit edge/reset phrases; signal spelling never supplies reset semantics."""
    facts = {}
    for role, names in (('clock', ('clk', 'clock')), ('reset', ('reset', 'rst', 'rst_n', 'reset_n', 'areset'))):
        found = [p['name'] for p in ports if p['direction'] == 'input' and p['width'] == 1
                 and p['name'] in names]
        value = _unique(found)
        if value is not None:
            facts[role] = value
    edges = []
    for port in ports:
        if port['direction'] != 'input' or port['width'] != 1:
            continue
        name = re.escape(port['name'])
        for edge, phrase in (('posedge', 'rising'), ('negedge', 'falling')):
            pattern = (r'\b(?:' + edge + r'\s+|' + phrase +
                       r'[ -]edge(?: of| on)?\s+)[`\"]?' + name + r'\b')
            if re.search(pattern, prompt, re.I):
                edges.append((port['name'], edge))
    clock_edge = _unique(edges)
    if clock_edge is not None and facts.get('clock', clock_edge[0]) == clock_edge[0]:
        facts.update(clock=clock_edge[0], edge=clock_edge[1])
    polarities = re.findall(r'\bactive[ -](high|low)[ -]+reset\b', prompt, re.I)
    polarity = _unique(value.lower() for value in polarities)
    if polarity is not None:
        facts['reset_polarity'] = 'active_' + polarity
    modes = re.findall(r'\b(asynchronous|synchronous)\s+(?:active[ -](?:high|low)\s+)?reset\b',
                       prompt, re.I)
    mode = _unique(value.lower() for value in modes)
    if mode is not None:
        facts['reset_mode'] = 'async' if mode == 'asynchronous' else 'sync'
    values = re.findall(r'\breset\s+(?:value\s*[:=]\s*|to\s+)(zero|\d+)\b', prompt, re.I)
    value = _unique(0 if v.lower() == 'zero' else int(v) for v in values)
    if value is not None:
        facts['reset_value'] = value
    return facts


def prepare_testbench_form(*, prompt_text, host_interface='', design_top):
    """Keep every template compatible with interface counts; do not guess its behavior."""
    ports = specification_ports(prompt_text, host_interface, design_top)
    forms = {}
    if not ports or any(p['signed'] or not 1 <= p['width'] <= 1024 for p in ports):
        return {'version': VERSION, 'templates': forms}
    inputs = sum(p['direction'] == 'input' for p in ports)
    outputs = sum(p['direction'] == 'output' for p in ports)
    if inputs + outputs != len(ports):
        return {'version': VERSION, 'templates': forms}
    clock_facts = _clock_facts(prompt_text, ports)
    for kind, (roles, parameters) in RECIPES.items():
        roles = dict(roles)
        expected_inputs = sum(value == 'input' for value in roles.values())
        if kind in _SEQUENTIAL:
            expected_inputs += 2
        if kind == 'register' and inputs == expected_inputs + 1:
            roles['enable'] = 'input'
            expected_inputs += 1
        if inputs != expected_inputs or outputs != sum(value == 'output' for value in roles.values()):
            continue
        scalar_inputs = sum(p['direction'] == 'input' and p['width'] == 1 for p in ports)
        if kind in _SEQUENTIAL and scalar_inputs < 2 + int('enable' in roles):
            continue
        directions = {**roles, **({'clock': 'input', 'reset': 'input'} if kind in _SEQUENTIAL else {})}
        fixed = {key: value for key, value in clock_facts.items()} if kind in _SEQUENTIAL else {}
        used = {fixed[key] for key in ('clock', 'reset') if key in fixed}
        for role, direction in roles.items():
            # Signal names alone do not establish a-b versus b-a.
            if kind == 'binary' and role in ('a', 'b'):
                continue
            matches = [p['name'] for p in ports if p['direction'] == direction and p['name'] == role
                       and p['name'] not in used]
            if matches:
                fixed[role] = matches[0]
                used.add(matches[0])
        # Unique remaining direction identifies a role without ordering arbitrary signals.
        for direction in ('input', 'output'):
            fields = [key for key, value in directions.items() if value == direction and key not in fixed]
            names = [p['name'] for p in ports if p['direction'] == direction and p['name'] not in used]
            if len(fields) == len(names) == 1:
                fixed[fields[0]] = names[0]
                used.add(names[0])
        params_fixed = {key: value for key, value in stated_parameters(kind, prompt_text).items()
                        if value is not None}
        fixed.update(params_fixed)
        fill = {key: [p['name'] for p in ports if p['direction'] == direction and p['name'] not in used]
                for key, direction in directions.items() if key not in fixed}
        fill.update({key: deepcopy(value) for key, value in parameters.items() if key not in fixed})
        if kind in _SEQUENTIAL:
            fill.update({key: deepcopy(value) for key, value in _CLOCK_CHOICES.items() if key not in fixed})
        form = {'about': _ABOUT[kind], 'fixed': fixed, 'fill': fill}
        if kind == 'qualified_filter':
            form['modes'] = _FILTER_MODES
        forms[kind] = form
    return {'version': VERSION, 'templates': forms}


def complete_testbench_form(reply, form):
    """Restore legacy assembly shape, rejecting invented keys and conflicting fixed facts."""
    def refused(detail, path):
        return ToolResult('unknown', 'Test form refused: ' + detail, evidence={
            'version': VERSION, 'findings': [{'rule_id': 'ASSEMBLY', 'error_code': 'invalid_form',
                'path': path, 'diagnostic_class': 'config_invalid', 'detail': detail}]})

    if reply.get('type') == 'unsupported':
        return ToolResult('passed', 'Model declined available templates', evidence={
            'request': {'type': 'unsupported', 'reason': reply.get('reason', 'No template covers the specification')}})
    templates = form['templates']
    kind = reply.get('type')
    if 'type' not in reply and len(templates) == 1:
        kind = next(iter(templates))
    if not isinstance(kind, str) or kind not in templates:
        return refused('Choose one available template or unsupported', ['type'])
    chosen = templates[kind]
    fixed, fill = chosen['fixed'], chosen['fill']
    values = dict(fixed)
    for key, value in reply.items():
        if key == 'type':
            continue
        if key not in fixed and key not in fill:
            return refused('Unknown field ' + key, [key])
        if key in fixed:
            matches = (sorted(value) == sorted(fixed[key]) if key == 'inhibited'
                       and isinstance(value, list) and all(type(item) is int for item in value)
                       else type(value) is type(fixed[key]) and value == fixed[key])
            if not matches:
                return refused('Field contradicts the host specification facts', [key])
        values[key] = deepcopy(value)
    missing = sorted(set(fill) - set(values))
    if missing:
        return refused('Missing fields: ' + ', '.join(missing), [missing[0]])
    roles, parameters = RECIPES[kind]
    request = {'type': kind, 'ports': {key: values[key] for key in roles},
               'params': {key: values[key] for key in parameters}}
    if kind == 'register' and 'enable' in values:
        request['ports']['enable'] = values['enable']
    if kind in _SEQUENTIAL:
        request['clock'] = {target: values[key] for key, target in _CLOCK_FIELDS.items()}
    return ToolResult('passed', 'Completed assembly fields; full expansion still required',
                      evidence={'version': VERSION, 'request': request})
