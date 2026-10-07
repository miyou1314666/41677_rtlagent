"""Configuration-to-SV integration; real XSim requires explicit Windows settings."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from agent.tools.testbench.validate import validate_config
from agent.tools.testbench.build import build_testbench
from agent.tools.testbench.evaluate import evaluate

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'tests/fixtures'
PROPERTY = FIXTURES / 'testbench_config/positive/t05_properties'


def monitor_cases():
    """Expectations authored from the synthetic specification, never tool output."""
    base = json.loads((PROPERTY / 'config.json').read_text())
    prompt = (PROPERTY / 'prompt.txt').read_text()
    source = (FIXTURES / 'testbench_dut/properties.sv').read_text()
    cases = [('properties', base, prompt, source, 'passed', None),
             ('sequence_drain_fault', deepcopy(base), prompt,
              source.replace('ack<=req;', 'ack<=req && !ack;'), 'rejected', 'sequence')]
    edits = {
        'handshake': ('ack<=req;', "ack<=1'b0;"),
        'pulses': ('assign pulse=q[0];', "assign pulse=1'b0;"),
        'stable': ('if(en)', "if(1'b1)"),
        'increment': ('q<=d;', "q<=3'b0;"),
        'known': ('assign pulse=q[0];', "assign pulse=1'bx;"),
        'final': ('q<=d;', "q<=d+3'd1;"),
    }
    for check_id, (old, new) in edits.items():
        value = deepcopy(base)
        value['checks'] = [c for c in value['checks'] if c['id'] == check_id]
        assert source.count(old) == 1
        cases.append((check_id+'_positive', value, prompt, source, 'passed', None))
        cases.append((check_id+'_fault', deepcopy(value), prompt,
                      source.replace(old, new), 'rejected', check_id))
    # Signed bit patterns 0, -1, -2, +1 fit [-2, +1]. Adding one breaches +1.
    value = deepcopy(base)
    value['checks'] = [c for c in value['checks'] if c['id'] == 'range']
    value['checks'][0].update(min=-2, max=1,
                             when={'every_cycle': True, 'from_cycle': 0, 'to_cycle': 3})
    value['stimulus']['schedule'][0] = {'cycles': 4, 'assign': {
        's_d': {'kind': 'sequence', 'values': [0, 7, 6, 1]},
        's_en': {'kind': 'const', 'value': 1},
        's_req': {'kind': 'const', 'value': 0}}}
    cases += [('signed_range_positive', value, prompt, source, 'passed', None),
              ('signed_range_fault', deepcopy(value), prompt,
               source.replace('q<=d;', "q<=d+3'd1;"), 'rejected', 'range')]
    folder = FIXTURES / 'testbench_config/positive/closeout'
    value = json.loads((folder / 'fsm.json').read_text())
    check = deepcopy(value['checks'][0])
    for key in ('target_port', 'expect'):
        del check[key]
    check.update(id='path', kind='fsm_path', fsm_instance='u_f',
                 expected_states=['s1', 's2', 's0', 's0'], allow_repeats=False)
    value['checks'].insert(0, check)
    prompt = (folder / 'prompts/fsm_prompt.txt').read_text()
    source = (FIXTURES / 'testbench_dut/fsm.sv').read_text()
    cases += [('fsm_path_positive', value, prompt, source, 'passed', None),
              ('fsm_path_fault', deepcopy(value), prompt,
               source.replace('state<=2;', 'state<=1;'), 'rejected', 'path')]
    value = json.loads(next((FIXTURES / 'testbench_config/positive').glob('ex4_*.json')).read_text())
    check = next(c for c in value['checks'] if c['kind'] == 'queue_protocol')
    value['checks'].remove(check)
    value['checks'].insert(0, check)
    prompt = (FIXTURES / 'testbench_config/positive/prompts/ex4_prompt.txt').read_text()
    source = (FIXTURES / 'testbench_dut/ex4.sv').read_text()
    cases += [('queue_protocol_positive', value, prompt, source, 'passed', None),
              ('queue_protocol_fault', deepcopy(value), prompt,
               source.replace('q<=storage[rd]', "q<=storage[wr-2'd1]"),
               'rejected', check['id'])]
    return cases


class TestbenchPipelineTests(unittest.TestCase):
    def test_clocked_memory_dut_uses_committed_synchronous_read_reference(self):
        # memory.sv captures storage[ra] at the clock edge. Calling that a
        # combinational prior read would overstate what this RTL control proves.
        value = json.loads((FIXTURES/'testbench_config/positive/closeout/memory.json').read_text())
        self.assertEqual(value['components'][0]['params']['read_latency'], 1)
        self.assertEqual(value['components'][0]['outputs'][0]['timing'], 'committed')

    def test_every_monitor_control_validates_and_builds(self):
        kinds = set()
        for name, value, prompt, _, _, _ in monitor_cases():
            with self.subTest(name=name):
                validated = validate_config(value, prompt)
                self.assertEqual(validated.status, 'passed', validated.evidence)
                reference = evaluate(value)
                self.assertEqual(reference.status, 'passed', reference.summary)
                built = build_testbench(value, reference, tb_top='tb_fodex')
                self.assertEqual(built.status, 'passed', built.summary)
                kinds.update(c['kind'] for c in value['checks'])
        self.assertEqual(len(kinds), 11)

    def test_property_oracle_covers_schedule_and_drain_independently(self):
        value = json.loads((PROPERTY / 'config.json').read_text())
        result = evaluate(value)
        oracle = json.loads((PROPERTY / 'oracle.json').read_text())['cycles']
        actual = [{'t': row['t'], 'q': row['nets']['n_q'],
                   'ack': row['nets']['n_ack'], 'pulse': row['nets']['n_pulse']}
                  for row in result.evidence['trace'] + result.evidence['drain_trace']]
        self.assertEqual(actual, oracle)
        built = build_testbench(value, result, tb_top='tb_fodex')
        self.assertIn('id=sequence req=R2 cycle=4 compare_cycle=5', built.evidence['source'])
        self.assertIn('id=final req=R2 cycle=6 compare_cycle=6', built.evidence['source'])

    def test_input_request_output_ack_is_a_valid_handshake(self):
        value = json.loads((PROPERTY / 'config.json').read_text())
        self.assertEqual(validate_config(value, (PROPERTY / 'prompt.txt').read_text()).status, 'passed')
        next(c for c in value['checks'] if c['id'] == 'handshake')['ack_port'] = 'missing'
        self.assertEqual(validate_config(value, (PROPERTY / 'prompt.txt').read_text()).status, 'unknown')

    def test_handshake_of_only_driven_inputs_cannot_verify_dut(self):
        value = json.loads((PROPERTY / 'config.json').read_text())
        value['checks'] = [c for c in value['checks'] if c['id'] == 'handshake']
        value['checks'][0]['ack_port'] = 'en'
        result = build_testbench(value, evaluate(value), tb_top='tb_fodex')
        self.assertEqual(result.status, 'unknown')
        self.assertIn('DUT output', result.summary)

    @unittest.skipUnless(all(os.environ.get(k) for k in (
        'FODEX_TEST_WINDOWS_PYTHON', 'FODEX_TEST_VIVADO_ROOT', 'FODEX_TEST_XSIM_SCRATCH')),
        'real Windows XSim requires explicit Python, Vivado and scratch configuration')
    def test_real_xsim_monitor_controls(self):
        # All task data lives outside the source tree. Windows copies UNC inputs
        # into the explicitly configured local scratch before invoking EDA tools.
        def win(path):
            return subprocess.check_output(['wslpath', '-w', str(path)], text=True).strip()
        with tempfile.TemporaryDirectory(prefix='fodex-t05-') as temp:
            folder = Path(temp)
            jobs = []
            for name, value, prompt, dut, expected, check_id in monitor_cases():
                self.assertEqual(validate_config(value, prompt).status, 'passed')
                built = build_testbench(value, evaluate(value), tb_top='tb_fodex')
                self.assertEqual(built.status, 'passed', built.summary)
                rtl, tb = folder / (name+'.sv'), folder / (name+'_tb.sv')
                rtl.write_text(dut); tb.write_text(built.evidence['source'])
                jobs.append({'name': name, 'rtl': win(rtl), 'tb': win(tb),
                             'expected': expected, 'check_id': check_id,
                             'sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (rtl, tb)}})
            request = folder / 'request.json'
            output = folder / 'results.json'
            request.write_text(json.dumps({'jobs': jobs, 'result': win(output),
                'vivado_root': os.environ['FODEX_TEST_VIVADO_ROOT'],
                'scratch': os.environ['FODEX_TEST_XSIM_SCRATCH']}))
            completed = subprocess.run([os.environ['FODEX_TEST_WINDOWS_PYTHON'], '-B',
                '-m', 'tests.fixtures.testbench_dut.xsim_worker', win(request)],
                cwd=ROOT, capture_output=True, text=True, timeout=1800)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            results = json.loads(output.read_text())
            self.assertEqual(len(results), len(jobs))
            self.assertTrue(all(r['accepted'] for r in results), results)


if __name__ == '__main__':
    unittest.main()
