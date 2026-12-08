"""WSL client for the same-user, one-shot Windows Vivado verification service."""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import uuid

from adapter.windows.protocol import digest, import_report, write_json
from agent.tools.types import ToolResult

ROOT = Path(__file__).resolve().parents[2]


class BridgeError(RuntimeError):
    pass


def selected():
    return os.environ.get('FODEX_VIVADO_BACKEND', 'native') == 'windows'


def translate(path, target):
    result = subprocess.run(['wslpath', '-' + target, str(path)], capture_output=True,
                            text=True, timeout=5, check=True)
    return result.stdout.strip()


@dataclass(frozen=True)
class WindowsConfig:
    python: Path
    vivado_root: str

    @classmethod
    def from_env(cls, root=None, python=None, *, read_environment=True):
        if not shutil.which('wslpath'):
            raise BridgeError('Windows backend requires WSL with Windows interoperability')
        configured_python = (python if python is not None else
                             os.environ.get('FODEX_WINDOWS_PYTHON', '/mnt/c/Windows/py.exe')
                             if read_environment else '/mnt/c/Windows/py.exe')
        python_path = Path(configured_python)
        if not python_path.is_file() or python_path.suffix.lower() != '.exe':
            raise BridgeError('Set FODEX_WINDOWS_PYTHON to a WSL-accessible Windows Python executable')
        configured = (root if root is not None else
                      os.environ.get('FODEX_WINDOWS_VIVADO_ROOT') if read_environment else None)
        if not configured:
            raise BridgeError('Set FODEX_WINDOWS_VIVADO_ROOT to the Windows Vivado installation')
        windows = translate(Path(configured).resolve(), 'w') if str(configured).startswith('/') else str(configured)
        if not re.match(r'^[A-Za-z]:[\\/]', windows):
            raise BridgeError('Vivado installation must be on a Windows local drive')
        return cls(python_path, windows)

    def command(self, folder):
        selector = ['-3'] if self.python.name.lower() == 'py.exe' else []
        executable = str(self.python)
        if executable.startswith('\\mnt\\'):
            executable = executable.replace('\\', '/')
        translated = translate(folder, 'w')
        if translated.startswith(('\\tmp\\', '\\mnt\\')):
            translated = translated.replace('\\', '/')
        return [executable, *selector, '-B', '-m', 'adapter.windows.worker', translated]


def availability(*, vivado_root=None, windows_python=None, read_environment=True):
    try:
        WindowsConfig.from_env(vivado_root, windows_python,
                               read_environment=read_environment)
        return ToolResult('passed', 'Windows bridge configured; run a probe/full flow to verify tools and license',
                          evidence={'backend': 'windows', 'verification': 'not_run'})
    except (BridgeError, OSError, subprocess.SubprocessError) as exc:
        return ToolResult('unavailable', str(exc))


def invoke(mode, *, rtl=(), testbench=(), constraints=(), top='', tb_top='', part='',
           vivado_root=None, timeout=180, total_timeout=None, pass_marker='FODEX_TB_PASS',
           required_version=None, allow_latches=False, max_log_bytes=None, windows_python=None,
           read_environment=True, timing_report=False):
    """Supervise one request. Retain evidence even after failure or cancellation."""
    budget = total_timeout if total_timeout is not None else timeout
    if type(budget) not in (int, float) or not math.isfinite(budget) or not 0 < budget <= 3600:
        raise ValueError('Bridge timeout must be finite, positive and at most 3600 seconds')
    if not isinstance(allow_latches, bool):
        raise ValueError('allow_latches must be an explicit boolean policy')
    if type(timing_report) is not bool or (timing_report and mode != 'candidate'):
        raise ValueError('timing_report requires a boolean and candidate mode')
    if max_log_bytes is not None and (type(max_log_bytes) is not int or max_log_bytes < 1000):
        raise ValueError('Log retention budget must be an integer of at least 1000 bytes')
    config = WindowsConfig.from_env(vivado_root, windows_python,
                                    read_environment=read_environment)
    folder = Path(tempfile.mkdtemp(prefix='fodex-windows-'))
    (folder / 'inputs').mkdir()
    inputs, transmitted = [], []
    for role, files in (('rtl', rtl), ('tb', testbench), ('xdc', constraints)):
        for index, filename in enumerate(files):
            source = Path(filename).resolve(strict=True)
            if source.suffix.lower() not in (('.xdc',) if role == 'xdc' else ('.v', '.sv')):
                raise ValueError('Unsupported bridge input suffix')
            if source.stat().st_size > 1024 * 1024:
                raise ValueError('Bridge source exceeds 1 MiB')
            name = f'{role}_{index}{source.suffix.lower()}'
            shutil.copyfile(source, folder / 'inputs' / name)
            fingerprint = digest(folder / 'inputs' / name)
            inputs.append({'role': role, 'path': str(source), 'sha256': fingerprint})
            transmitted.append({'role': role, 'name': name, 'sha256': fingerprint})
    request_id = uuid.uuid4().hex
    request = {'schema_version': 1, 'request_id': request_id, 'mode': mode,
               'inputs': transmitted, 'vivado_root': config.vivado_root, 'timeout': budget,
               'stage_timeout': timeout, 'top': top, 'tb_top': tb_top, 'part': part,
               'pass_marker': pass_marker, 'required_version': required_version,
               'allow_latches': allow_latches}
    # Omitted unless chosen, so an unset limit keeps the previous full-log meaning on the wire.
    if max_log_bytes is not None:
        request['max_log_bytes'] = max_log_bytes
    if timing_report:
        request['timing_report'] = True
    write_json(folder / 'request.json', request)
    heartbeat = folder / 'heartbeat'
    heartbeat.write_text('0')
    command = config.command(folder)
    started = time.monotonic()
    process = None
    try:
        with (folder / 'transport.log').open('wb') as log:
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            counter = 0
            while process.poll() is None:
                if time.monotonic() - started >= budget:
                    raise BridgeError(f'Windows verification deadline exceeded; evidence: {folder}')
                counter += 1
                heartbeat.write_text(str(counter))
                time.sleep(0.1)
        response_path = folder / 'response.json'
        if process.returncode != 0 or not response_path.is_file():
            raise BridgeError(f'Windows worker did not return evidence (exit {process.returncode}); inspect {folder}')
        response = json.loads(response_path.read_text(encoding='utf-8'))
        if response.get('request_id') != request_id or response.get('schema_version') != 1:
            raise BridgeError('Windows response identity mismatch')
        if 'report' in response:
            response['report'] = import_report(response, folder / 'bundle', inputs)
        response['transport_dir'] = str(folder)
        return response
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise BridgeError(f'Windows transport failed; evidence: {folder}; {type(exc).__name__}') from exc
    finally:
        if process is not None and process.poll() is None:
            # The Windows watcher exits its job on cancellation or lease expiry.
            (folder / 'cancel').touch()
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                write_json(folder / 'cleanup-error.json', {'error': 'Windows worker exit not confirmed'})
                # Never claim Linux kill alone terminated a Windows process tree.


def verify_candidate(source, *, top, timeout, part='xczu3eg-sbva484-1-e',
                     required_version='2026.1', vivado_root=None,
                     windows_python=None, read_environment=True, timing_report=False,
                     allow_latches=False):
    try:
        response = invoke('candidate', rtl=[source], top=top, timeout=timeout,
                          part=part, required_version=required_version,
                          vivado_root=vivado_root, windows_python=windows_python,
                          read_environment=read_environment, timing_report=timing_report,
                          allow_latches=allow_latches)
        observation = response['observation']
        report = response.get('report')
        evidence = {'report': report, 'result_file': report['result_file']} if report else {}
        evidence['transport_dir'] = response['transport_dir']
        return ToolResult(**observation, evidence=evidence)
    except BridgeError as exc:
        return ToolResult('unavailable', str(exc))


def run_flow(**kwargs):
    try:
        return invoke('full', **kwargs)['report']
    except BridgeError as exc:
        folder = Path(tempfile.mkdtemp(prefix='fodex-bridge-failure-'))
        report = {'schema_version': 1, 'success': False, 'status': 'unavailable',
                  'current_stage': 'preflight', 'stages': [], 'inputs': [],
                  'error': str(exc), 'workdir': str(folder),
                  'result_file': str(folder / 'result.json'), 'transport': 'wsl-windows',
                  'scope': 'transport failed; no verification conclusion',
                  'top': kwargs.get('top'), 'part': kwargs.get('part')}
        write_json(report['result_file'], report)
        return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Probe the WSL to Windows Vivado bridge')
    parser.add_argument('--vivado-root', help='Windows Vivado path, or use FODEX_WINDOWS_VIVADO_ROOT')
    args = parser.parse_args()
    try:
        response = invoke('probe', vivado_root=args.vivado_root, timeout=20)
    except BridgeError as exc:
        print(str(exc))
        return 1
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
