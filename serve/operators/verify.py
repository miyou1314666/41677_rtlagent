"""Compare stock and installed HIP outputs on the assigned cloud GPU, offline."""

import argparse
import array
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time

from serve.operators.runtime import DISABLED_FLAGS, PROFILE, ROOT, select, sha


def verify(output, runtime):
    output.mkdir(parents=True, exist_ok=False)
    manifest = {'serving': {'llama_cpp': {'operator_profile': PROFILE}}}
    _, operator = select(manifest, {'FODEX_OPERATOR_RUNTIME': str(runtime)}, validate=True)
    profile = json.loads((ROOT / 'profile.json').read_text())
    archive = ROOT / 'vendor/ggml-f114f91.tar.gz'
    if sha(archive) != profile['source_archive_sha256']:
        raise ValueError('Pinned GGML source archive checksum mismatch')
    if operator['hip_sha256'] != profile['historical_hip_sha256']:
        raise ValueError('Verification expects the delivered validated HIP artifact')
    compiler = shutil.which('g++') or shutil.which('clang++')
    if not compiler:
        raise ValueError('A C++ compiler is needed for this optional GPU check')
    headers = output / 'headers'
    with tarfile.open(archive) as packed:
        for member in packed:
            path = Path(member.name)
            if member.isfile() and path.parts[:2] == ('ggml', 'include') and '..' not in path.parts:
                target = headers / path.relative_to('ggml/include')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(packed.extractfile(member).read())
    env = {key: value for key, value in os.environ.items()
           if key not in (*DISABLED_FLAGS, 'FODEX_DENSE_Q4_UNROLL')}
    for item in Path('/proc/1/environ').read_bytes().split(b'\0'):
        key, separator, value = item.partition(b'=')
        if separator and key in (b'LD_LIBRARY_PATH', b'ROCM_PATH', b'ROCM_HOME', b'HIP_PATH'):
            env.setdefault(key.decode(), value.decode())
    env['LD_LIBRARY_PATH'] = '/opt/llamacpp:' + env.get('LD_LIBRARY_PATH', '')
    env['ROCBLAS_TENSILE_LIBPATH'] = '/opt/llamacpp/rocblas/library'
    env['HIP_VISIBLE_DEVICES'] = '0'
    probe = output / 'probe'
    command = [compiler, '-O2', '-std=c++17', '-I' + str(headers), str(ROOT / 'verify.cpp'),
               '-L/opt/llamacpp', '-Wl,-rpath,/opt/llamacpp', '-lggml', '-lggml-base', '-ldl',
               '-o', str(probe)]
    with (output / 'compile.log').open('wb') as log:
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=60)
    runs = []
    for name, library in [('stock', Path('/opt/llamacpp/libggml-hip.so')),
                          ('optimized', runtime / 'libggml-hip.so')]:
        selected = dict(env)
        if name == 'optimized':
            selected['FODEX_DENSE_Q4_UNROLL'] = '2'
        with (output / (name + '.jsonl')).open('wb') as stdout, (output / (name + '.log')).open('wb') as stderr:
            started = time.monotonic()
            subprocess.run([str(probe), str(library), str(output / (name + '.bin'))],
                           env=selected, stdout=stdout, stderr=stderr, check=True, timeout=180)
        rows = [json.loads(line) for line in (output / (name + '.jsonl')).read_text().splitlines()]
        runs.append({'name': name, 'library_sha256': sha(library), 'cases': len(rows),
                     'elements': sum(row['elements'] for row in rows),
                     'elapsed_s': time.monotonic() - started})
    reference, candidate = (array.array('f') for _ in range(2))
    reference.frombytes((output / 'stock.bin').read_bytes())
    candidate.frombytes((output / 'optimized.bin').read_bytes())
    if len(reference) != len(candidate) or len(reference) != 1_024_000:
        raise ValueError('Incomplete numerical probe output')
    bitwise_equal = (output / 'stock.bin').read_bytes() == (output / 'optimized.bin').read_bytes()
    result = {'status': 'passed' if bitwise_equal else 'failed', 'profile': PROFILE,
              'runs': runs, 'elements': len(reference), 'bitwise_equal': bitwise_equal,
              'output_sha256': {name: sha(output / (name + '.bin')) for name in ('stock', 'optimized')},
              'scope': 'Five K/N shapes, batches 1..4, plain and gated graphs; numerical correctness, not model throughput or official score.'}
    (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True, help='Fresh evidence directory outside the source tree')
    parser.add_argument('--runtime', type=Path, default=ROOT / 'runtime')
    args = parser.parse_args()
    result = verify(args.out.resolve(), args.runtime.resolve())
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
