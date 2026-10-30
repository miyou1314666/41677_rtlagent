"""ROCm launcher adapted from the existing cloud-qwen38/serve_qwen38.py.

This is a userspace budget guard, not a hardware VRAM partition. It samples total
assigned-card VRAM and stops at 30 GB, leaving headroom below the 32 GB requirement.
"""
import json
import argparse
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import sysconfig
import time

from serve.operators.runtime import configure_environment, select

manifest_path = Path(__file__).resolve().parents[1] / 'manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
serving = manifest['serving']
settings = serving['llama_cpp']
parser = argparse.ArgumentParser()
parser.add_argument('--check', action='store_true')
parser.add_argument('--batch-size', type=int, default=2048)
parser.add_argument('--ubatch-size', type=int, default=2048)
parser.add_argument('--threads', type=int, default=16)
parser.add_argument('--cache-type', choices=['f16', 'q8_0'], default='f16')
parser.add_argument('--flash-attn', choices=['on', 'off'], default='on')
parser.add_argument('--mtp-draft', type=int, choices=[0, 2, 3], default=settings['mtp_draft'])
parser.add_argument('--reasoning-budget', type=int, default=settings.get('reasoning_budget_tokens', -1))
parser.add_argument('--context-per-slot', type=int,
                    default=int(os.environ.get('MAX_LEN', manifest['context']['max_model_len'])))
parser.add_argument('--parallel', type=int, choices=[1, 2, 3, 4],
                    default=settings['parallel'])
args = parser.parse_args()
if args.reasoning_budget < -1:
    parser.error('Reasoning budget must be -1 (unlimited), 0, or a positive token count')
if not (1 <= args.ubatch_size <= args.batch_size <= 4096 and 1 <= args.threads <= 16):
    parser.error('Invalid batch, microbatch or thread count')
if not 24576 <= args.context_per_slot <= 65536:
    parser.error('Per-request context must remain between 24576 and 65536')
runtime = Path(os.environ.get('LLAMA_RUNTIME_DIR',
               str(Path(os.environ.get('AGENT_TMP', '/var/tmp')) / 'fodex-llamacpp')))
model = Path(os.environ.get('MODEL', manifest['model']['local_path']))
budget = 30_000_000_000
limit = 32_000_000_000
server, operator = select(manifest, os.environ)
command = [server, '--model', str(model),
           '--alias', os.environ.get('MODEL_NAME', manifest['model']['name']),
           '--host', '127.0.0.1', '--port', str(os.environ.get('PORT', serving['port'])),
           '--n-gpu-layers', '999', '--ctx-size', str(args.context_per_slot * args.parallel), '--parallel', str(args.parallel),
           '--batch-size', str(args.batch_size), '--ubatch-size', str(args.ubatch_size), '--threads', str(args.threads),
           '--flash-attn', args.flash_attn, '--cache-type-k', args.cache_type, '--cache-type-v', args.cache_type,
           '--fit', 'off', '--jinja']
if args.reasoning_budget >= 0:
    # Server-wide: the official baseline and Agent receive the same thinking cap.
    command += ['--reasoning-budget', str(args.reasoning_budget)]
if args.mtp_draft:
    command += ['--spec-type', 'draft-mtp', '--spec-draft-n-max', str(args.mtp_draft)]
configuration = {'engine': 'llama.cpp ROCm', 'operator': operator, 'model': str(model),
                 'gpu_memory_budget_bytes': budget, 'gpu_memory_limit_bytes': limit,
                 'guard_stop_threshold_bytes': budget, 'hardware_partition': False,
                 'guard_sample_interval_seconds': 0.05, 'context_tokens': args.context_per_slot * args.parallel,
                 'context_per_slot': args.context_per_slot,
                 'parallel_requests': args.parallel, 'command': command,
                 'weights_present': model.is_file(),
                 'note': 'Userspace sampling cannot guarantee interception of every transient allocation; validate peak VRAM under the final workload.'}
if args.check:
    print(json.dumps(configuration, indent=2))
    raise SystemExit(0)
if not model.is_file() or model.stat().st_size != manifest['model']['size_bytes']:
    raise SystemExit('Local GGUF is missing or has the wrong size; verify MODEL against manifest.json')
server, operator = select(manifest, os.environ, validate=True)
configuration['operator'] = operator
if not Path(command[0]).is_file():
    raise SystemExit('llama-server not found; set LLAMA_SERVER to the installed executable')
devices = list(Path('/dev/dri').glob('renderD*'))
if len(devices) != 1:
    raise SystemExit('Expected exactly one assigned GPU render device')
gpu_root = Path('/sys/class/drm') / devices[0].name / 'device'
usage_path = gpu_root / 'mem_info_vram_used'
total = int((gpu_root / 'mem_info_vram_total').read_text())
initial = int(usage_path.read_text())
if initial > 1_000_000_000:
    raise SystemExit('Assigned GPU already has substantial memory use; refusing to start')
env = os.environ.copy()
# Copy only GPU runtime settings. Never persist or print the process environment.
allowed = {b'LD_LIBRARY_PATH', b'ROCM_PATH', b'ROCM_HOME', b'HIP_PATH', b'PYTHONPATH'}
for item in Path('/proc/1/environ').read_bytes().split(b'\0'):
    key, separator, value = item.partition(b'=')
    if separator and key in allowed:
        env[key.decode()] = value.decode()
sp = sysconfig.get_path('purelib')
libraries = [f'{sp}/_rocm_sdk_devel/lib', f'{sp}/_rocm_sdk_core/lib',
             f'{sp}/_rocm_sdk_libraries/lib', f'{sp}/_rocm_sdk_devel/lib/rocm_sysdeps/lib',
             f'{sp}/_rocm_sdk_core/lib/rocm_sysdeps/lib', env.get('LD_LIBRARY_PATH', '')]
env['LD_LIBRARY_PATH'] = ':'.join(filter(None, libraries))
env['ROCBLAS_TENSILE_LIBPATH'] = os.environ.get(
    'ROCBLAS_TENSILE_LIBPATH', '/opt/llamacpp/rocblas/library')
env['HIP_VISIBLE_DEVICES'] = '0'
env['OMP_NUM_THREADS'] = str(args.threads)
configure_environment(env, operator)
# Reduce the free memory reported by HIP. This helps capacity planning, but is
# not a hard allocator limit; the guard below independently monitors card usage.
env['HIP_HIDDEN_FREE_MEM'] = str(max(0, math.ceil((total - budget) / 1024**2)))
state = {'peak_vram_bytes': initial, 'stop_reason': None,
         'budget_bytes': budget, 'limit_bytes': limit, 'configuration': configuration}
stopping = False
def request_stop(signum, frame):
    global stopping
    stopping = True
    state['stop_reason'] = f'signal_{signum}'
signal.signal(signal.SIGTERM, request_stop)
signal.signal(signal.SIGINT, request_stop)
runtime.mkdir(parents=True, exist_ok=True)
process = subprocess.Popen(command, env=env, cwd=runtime, start_new_session=True)
(runtime/'server-supervisor.pid').write_text(str(os.getpid()))
(runtime/'active-config.json').write_text(json.dumps(configuration, indent=2) + '\n')
try:
    while process.poll() is None and not stopping:
        used = int(usage_path.read_text())
        state['peak_vram_bytes'] = max(state['peak_vram_bytes'], used)
        if used >= budget:
            state['stop_reason'] = 'vram_budget_exceeded'
            break
        time.sleep(0.05)
finally:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    state['server_exit_code'] = process.returncode
    state['sampled_peak_within_32GB'] = state['peak_vram_bytes'] < limit
    (runtime/'last-memory-report.json').write_text(json.dumps(state, indent=2) + '\n')
    print(json.dumps(state), flush=True)
raise SystemExit(1 if state['stop_reason'] == 'vram_budget_exceeded' else process.returncode)
