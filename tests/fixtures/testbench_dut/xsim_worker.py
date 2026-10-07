"""Explicitly invoked Windows integration-test worker; uses core EDA stages."""

import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from agent.tools.vivado.flow import discover_tools, run_stage


def main():
    request = json.loads(Path(sys.argv[1]).read_text())
    tools = discover_tools(request['vivado_root'], use_environment=False)
    scratch = Path(request['scratch'])
    scratch.mkdir(parents=True, exist_ok=True)

    def run(job):
        work = Path(tempfile.mkdtemp(prefix=job['name']+'-', dir=scratch))
        for key, target in [('rtl', 'rtl.sv'), ('tb', 'tb.sv')]:
            source = Path(job[key])
            shutil.copyfile(source, work / target)
            assert hashlib.sha256((work / target).read_bytes()).hexdigest() == job['sha256'][source.name]
        (work / 'simulate.tcl').write_text('log_wave -r /\nopen_vcd simulation.vcd\n'
            'log_vcd -level 1 /tb_fodex/*\nrun all\nclose_vcd\nquit\n')
        commands = [
            ('compile', 'xvlog', ['-sv', 'rtl.sv', 'tb.sv']),
            ('elaborate', 'xelab', ['tb_fodex', '-s', 'fodex_sim', '-debug', 'typical', '-timescale', '1ps/1ps']),
            ('simulate', 'xsim', ['fodex_sim', '-tclbatch', 'simulate.tcl', '-onerror', 'quit', '-wdb', 'simulation.wdb']),
        ]
        stages = []
        for name, tool, args in commands:
            stage = run_stage(name, tools[tool], args, work, 60,
                pass_marker='FODEX_TB_PASS' if name == 'simulate' else None, max_log_bytes=1_000_000)
            stages.append(stage)
            if not stage['success']:
                break
        simulated = next((s for s in stages if s['name'] == 'simulate'), {})
        marker = simulated.get('marker_found', False)
        prepared = len(stages) == 3 and all(s['success'] and type(s['returncode']) is int
            and s['returncode'] == 0 for s in stages[:2])
        completed = not any(s['timed_out'] or s['cleanup_error'] for s in stages)
        if job['expected'] == 'passed':
            accepted = prepared and completed and simulated['success'] and marker
            accepted = accepted and all((work / name).is_file() for name in ('simulation.wdb', 'simulation.vcd'))
        else:
            diagnostic = simulated.get('first_check') or {}
            accepted = prepared and completed and not simulated['success'] and not marker
            accepted = accepted and bool(simulated.get('first_error'))
            accepted = accepted and ('id='+job['check_id']+' ') in diagnostic.get('text', '')
        result = {'name': job['name'], 'expected': job['expected'], 'accepted': bool(accepted),
                  'classification': 'expected_fault_injection' if accepted and job['expected'] != 'passed'
                  else 'positive_control' if accepted else 'unexpected_regression',
                  'scope': 'XSim compile/elaborate/simulate; no synthesis',
                  'workdir': str(work), 'stages': stages, 'input_sha256': job['sha256']}
        (work / 'result.json').write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps({'name': job['name'], 'accepted': bool(accepted), 'workdir': str(work)}), flush=True)
        return result

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, request['jobs']))
    Path(request['result']).write_text(json.dumps(results, indent=2)+'\n')
    return 0 if all(r['accepted'] for r in results) else 1


if __name__ == '__main__':
    sys.exit(main())
