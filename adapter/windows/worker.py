"""One-shot Windows validation service, launched by adapter.windows.bridge.

Request and response use a private shared directory. Vivado scratch stays on a
Windows local disk. This is a trusted same-user bridge, not a network server.
"""
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

# Windows Python can read this script through the WSL UNC share.
from adapter.windows.protocol import digest, export_report, write_json
from adapter.windows.job import contain_current_process


def watch_request(folder, timeout):
    """Lease expiry also handles a Linux supervisor killed without a finally."""
    deadline = time.monotonic() + timeout
    last_value, last_change = None, time.monotonic()
    while True:
        try:
            value = (folder / 'heartbeat').read_text()
            if value != last_value:
                last_value, last_change = value, time.monotonic()
            reason = ('cancelled' if (folder / 'cancel').exists() else
                      'deadline' if time.monotonic() >= deadline else
                      'lease_expired' if time.monotonic() - last_change > 5 else None)
            if reason:
                write_json(folder / 'termination.json', {'reason': reason})
                os._exit(124)  # Windows closes the job handle, killing its descendants.
        except OSError:
            os._exit(125)
        time.sleep(0.1)


def serve_request(folder):
    request = json.loads((folder / 'request.json').read_text(encoding='utf-8'))
    timeout = request['timeout']
    limit = request.get('max_log_bytes')
    if (request.get('schema_version') != 1 or type(timeout) not in (int, float)
            or not math.isfinite(timeout) or not 0 < timeout <= 3600
            or not isinstance(request.get('allow_latches', False), bool)
            or (limit is not None and (type(limit) is not int or limit < 1000))):
        raise ValueError('Invalid bridge request')
    mode = request['mode']
    if mode not in ('probe', 'candidate', 'full'):
        raise ValueError('Unsupported verification mode')
    # Refuse to launch any tools unless Windows can contain the whole process tree.
    job_handle = contain_current_process()
    write_json(folder / 'worker.json', {'pid': os.getpid(), 'job_contained': bool(job_handle),
                                       'request_id': request['request_id']})
    threading.Thread(target=watch_request, args=(folder, timeout), daemon=True).start()
    os.environ['FODEX_VIVADO_BACKEND'] = 'native'
    os.environ['FODEX_VIVADO_ROOT'] = request['vivado_root']
    os.environ.pop('FODEX_MANAGED_PROCESS_GROUP', None)
    # No Linux scratch directory or credentials are used for Windows EDA work.
    scratch = Path(tempfile.mkdtemp(prefix='fodex-bridge-'))
    os.environ['EDA_TMP'] = str(scratch)
    groups = {'rtl': [], 'tb': [], 'xdc': []}
    for item in request['inputs']:
        name = item['name']
        if Path(name).name != name or '/' in name or '\\' in name or item['role'] not in groups:
            raise ValueError('Invalid input manifest')
        source = folder / 'inputs' / name
        if source.is_symlink() or digest(source) != item['sha256']:
            raise ValueError('Input integrity mismatch')
        groups[item['role']].append(source)
    from agent.tools.vivado.flow import discover_tools, run_flow
    if mode == 'probe':
        return {'tools': discover_tools(request['vivado_root']),
                'scope': 'discovery only; version, part and license unverified'}
    if mode == 'candidate':
        if len(groups['rtl']) != 1 or groups['tb'] or groups['xdc']:
            raise ValueError('Candidate mode requires one RTL source')
        from agent.tools.vivado.candidate import verify_candidate
        from dataclasses import asdict
        result = verify_candidate(groups['rtl'][0], top=request['top'], timeout=timeout,
                                  part=request['part'],
                                  required_version=request['required_version'],
                                  timing_report=request.get('timing_report', False),
                                  allow_latches=request.get('allow_latches', False))
        response = {'observation': {k: v for k, v in asdict(result).items() if k != 'evidence'}}
        report = result.evidence.get('report')
        if report is not None:
            response.update(export_report(report, folder / 'bundle'))
        return response
    report = run_flow(rtl=groups['rtl'], testbench=groups['tb'], constraints=groups['xdc'],
                      top=request['top'], tb_top=request['tb_top'], part=request['part'],
                      vivado_root=request['vivado_root'], timeout=min(timeout, request['stage_timeout']),
                      total_timeout=timeout, pass_marker=request['pass_marker'],
                      required_version=request['required_version'],
                      allow_latches=request.get('allow_latches', False),
                      max_log_bytes=request.get('max_log_bytes'))
    return export_report(report, folder / 'bundle')


def main():
    if os.name != 'nt':
        raise SystemExit('This worker requires Windows Python')
    folder = Path(sys.argv[1]).resolve()
    try:
        # 请求文件用 UTF-8 保存，也按 UTF-8 读取，避免 Windows 按其他编码读取时报错。
        response = {
            **serve_request(folder),
            'request_id': json.loads((folder / 'request.json').read_text(encoding='utf-8'))['request_id'],
            'schema_version': 1,
        }
        write_json(folder / 'response.json', response)
        return 0
    except Exception as exc:
        write_json(folder / 'worker-error.json', {'type': type(exc).__name__, 'message': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
