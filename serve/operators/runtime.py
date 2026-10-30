"""Select and verify the shared optimized llama.cpp runtime."""

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PROFILE = 'dense-q4-unroll2'
DISABLED_FLAGS = ('FODEX_FFN_BATCH_FUSION', 'FODEX_MMVQ_REUSE_Q4',
                  'FODEX_MMVQ_REUSE_Q6', 'LLAMA_ARG_OVERRIDE_TENSOR', 'GGML_SCHED_DEBUG')


def sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def fingerprints():
    names = ['profile.json', 'build.py', 'fodex-dense-q4.cuh',
             'patches/mmvq.cu.patch', 'patches/ggml-cuda.cu.patch',
             'vendor/ggml-f114f91.tar.gz', 'vendor/optimized-hip-gfx1100.tar.gz', 'rebuild.py']
    return {name: sha(ROOT / name) for name in names}


def selected_profile(manifest, environment):
    profile = environment.get('FODEX_OPERATOR_PROFILE') or manifest['serving']['llama_cpp'].get(
        'operator_profile', 'stock')
    if profile not in ('stock', PROFILE):
        raise ValueError('Unknown FODEX_OPERATOR_PROFILE: ' + profile)
    return profile


def select(manifest, environment, *, validate=False):
    profile = selected_profile(manifest, environment)
    if profile == 'stock':
        return environment.get('LLAMA_SERVER', '/opt/llamacpp/llama-server'), {'profile': 'stock'}
    runtime = Path(environment.get('FODEX_OPERATOR_RUNTIME') or ROOT / 'runtime').resolve()
    server = runtime / 'llama-server'
    override = environment.get('LLAMA_SERVER')
    if override and Path(override).resolve() != server:
        raise ValueError('LLAMA_SERVER conflicts with the optimized runtime; unset it, or explicitly select stock')
    record = {'profile': profile, 'runtime': str(runtime), 'unroll': 2,
              'new_batch_fusion': False, 'verified': False}
    if validate:
        try:
            build = json.loads((runtime / 'build.json').read_text())
            if build['profile'] != PROFILE:
                raise ValueError('Runtime operator profile mismatch')
            if not server.is_file():
                raise ValueError('Optimized llama-server is missing')
            if sha(runtime / 'libggml-hip.so') != build['hip_sha256']:
                raise ValueError('Optimized HIP library checksum mismatch')
            record.update(verified=True, hip_sha256=build['hip_sha256'])
        except (OSError, KeyError, json.JSONDecodeError) as error:
            raise ValueError('Optimized runtime missing or incomplete; run python3 -B -m serve.operators.build') from error
    return str(server), record


def configure_environment(environment, record):
    """Use exactly the selected research configuration for both solve modes."""
    if record['profile'] == PROFILE:
        for name in DISABLED_FLAGS:
            environment.pop(name, None)
        environment['FODEX_DENSE_Q4_UNROLL'] = '2'
        environment['LD_LIBRARY_PATH'] = record['runtime'] + ':' + environment.get('LD_LIBRARY_PATH', '')
    else:
        for name in ('FODEX_DENSE_Q4_UNROLL', *DISABLED_FLAGS[:3]):
            environment.pop(name, None)


def verify_running(manifest, environment, *, proc_root=Path('/proc')):
    """Reject an existing stock or differently configured process on our port."""
    server, record = select(manifest, environment, validate=True)
    if record['profile'] == 'stock':
        return record
    port = str(environment.get('PORT') or manifest['serving']['port'])
    matches = []
    for process in proc_root.iterdir():
        if not process.name.isdigit():
            continue
        try:
            arguments = (process / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
            if (not arguments or Path(arguments[0].decode()).resolve() != Path(server)
                    or b'--port' not in arguments):
                continue
            index = arguments.index(b'--port')
            if arguments[index + 1].decode() != port:
                continue
            mapped = {line.split()[-1] for line in (process / 'maps').read_text().splitlines()
                      if 'libggml-hip.so' in line}
            expected = Path(record['runtime']) / 'libggml-hip.so'
            if not mapped or any(Path(path).resolve() != expected.resolve() for path in mapped):
                raise ValueError('Running model has not loaded the selected optimized HIP library')
            values = dict(item.split(b'=', 1) for item in (process / 'environ').read_bytes().split(b'\0')
                          if b'=' in item)
            if values.get(b'FODEX_DENSE_Q4_UNROLL') != b'2' or any(name.encode() in values for name in DISABLED_FLAGS):
                raise ValueError('Running model operator flags differ from the selected configuration')
            matches.append(int(process.name))
        except (OSError, UnicodeError, IndexError):
            continue
    if len(matches) != 1:
        raise ValueError('Expected one optimized model process on port ' + port + '; an existing stock service cannot be reused')
    return {**record, 'model_pid': matches[0]}
