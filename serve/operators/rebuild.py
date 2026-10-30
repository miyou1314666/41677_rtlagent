"""Offline build of the pinned f114f91 HIP kernel; never opens a GPU device."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile

from serve.operators.runtime import PROFILE, ROOT, fingerprints, sha


def build(output, jobs):
    profile = json.loads((ROOT / 'profile.json').read_text())
    archive = ROOT / 'vendor/ggml-f114f91.tar.gz'
    if sha(archive) != profile['source_archive_sha256']:
        raise ValueError('Pinned GGML source archive checksum mismatch')
    if output.exists():
        raise ValueError('Output already exists; build into a fresh runtime directory')
    base = Path('/opt/llamacpp')
    if not (base / 'llama-server').is_file():
        raise ValueError('The official /opt/llamacpp runtime is required')
    sdk = Path(sysconfig.get_path('purelib'))
    if not (sdk / '_rocm_sdk_devel').is_dir():
        sdk = Path('/opt/python/lib/python3.14/site-packages')
    devel, core, libraries = (sdk / name for name in
                             ('_rocm_sdk_devel', '_rocm_sdk_core', '_rocm_sdk_libraries'))
    clang = devel / 'lib/llvm/bin/clang++'
    cmake = shutil.which('cmake')
    if not clang.is_file() or not cmake or not shutil.which('ninja') or not shutil.which('patch'):
        raise ValueError('Build requires the platform ROCm SDK, CMake, Ninja and patch')
    env = os.environ.copy()
    # Container images already set these; SSH sessions may need PID 1 paths.
    for item in Path('/proc/1/environ').read_bytes().split(b'\0'):
        key, separator, value = item.partition(b'=')
        if separator and key in (b'LD_LIBRARY_PATH', b'ROCM_PATH', b'ROCM_HOME', b'HIP_PATH'):
            env.setdefault(key.decode(), value.decode())
    env.update(ROCM_PATH=str(devel), HIP_PATH=str(devel), HIP_PLATFORM='amd',
               HIP_VISIBLE_DEVICES='-1', ROCR_VISIBLE_DEVICES='-1', PYTHONDONTWRITEBYTECODE='1')
    env['LD_LIBRARY_PATH'] = ':'.join(str(p / 'lib') for p in (devel, core, libraries)) + ':' + env.get('LD_LIBRARY_PATH', '')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fodex-hip-build-', dir=output.parent) as scratch:
        work = Path(scratch)
        source = work / 'source'
        source.mkdir()
        with tarfile.open(archive) as tar:
            # Only the GGML subtree is needed from the archived source snapshot.
            members = [member for member in tar if Path(member.name).parts[0] == 'ggml']
            tar.extractall(source, members=members, filter='data')
        for item in profile['changes']:
            if sha(source / 'ggml' / item['source']) != item['original_sha256']:
                raise ValueError('Original GGML source mismatch: ' + item['source'])
        for name in ('mmvq.cu.patch', 'ggml-cuda.cu.patch'):
            subprocess.run(['patch', '--batch', '--fuzz=0', '-p1', '-i', str(ROOT / 'patches' / name)],
                           cwd=source, env=env, check=True)
        for item in profile['changes']:
            if sha(source / 'ggml' / item['source']) != item['candidate_sha256']:
                raise ValueError('Patched GGML source mismatch: ' + item['source'])
        shutil.copy2(ROOT / 'fodex-dense-q4.cuh', source / 'ggml/src/ggml-cuda/fodex-dense-q4.cuh')
        (source / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.21)\n'
            'project(fodex_ggml_kernel LANGUAGES C CXX)\n'
            'set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")\nadd_subdirectory(ggml)\n')
        directory = work / 'build'
        command = [cmake, '-S', str(source), '-B', str(directory), '-G', 'Ninja',
                   '-DCMAKE_BUILD_TYPE=Release', '-DGGML_HIP=ON', '-DGGML_HIP_GRAPHS=ON',
                   '-DGGML_CUDA_FA=ON', '-DGGML_HIP_MMQ_MFMA=ON', '-DGGML_HIP_NO_VMM=ON',
                   '-DGGML_BACKEND_DL=ON', '-DGGML_CPU=OFF', '-DGGML_BUILD_TESTS=OFF',
                   '-DGGML_BUILD_EXAMPLES=OFF', '-DGGML_CCACHE=OFF', '-DGPU_TARGETS=gfx1100',
                   '-DCMAKE_HIP_ARCHITECTURES=gfx1100', '-DCMAKE_HIP_COMPILER=' + str(clang),
                   '-DCMAKE_C_COMPILER=' + str(devel / 'lib/llvm/bin/clang'),
                   '-DCMAKE_CXX_COMPILER=' + str(clang),
                   '-DCMAKE_PREFIX_PATH=' + ';'.join(map(str, (devel, core, libraries))),
                   '-DCMAKE_HIP_COMPILER_ROCM_ROOT=' + str(devel)]
        subprocess.run(command, env=env, check=True)
        subprocess.run([cmake, '--build', str(directory), '--target', 'ggml-hip', '--parallel', str(jobs)],
                       env=env, check=True)
        candidates = list(directory.rglob('libggml-hip.so'))
        if len(candidates) != 1:
            raise ValueError('Expected one newly built HIP library')
        staged = work / 'runtime'
        staged.mkdir()
        artifacts = {}
        for path in base.iterdir():
            if path.name.startswith('libggml-hip'):
                continue
            if path.name == 'llama-server':
                shutil.copy2(path, staged / path.name)
                artifacts[str(path)] = sha(path)
            else:
                (staged / path.name).symlink_to(path, target_is_directory=path.is_dir())
                if path.is_file() and path.name.startswith('lib') and '.so' in path.name:
                    artifacts[str(path)] = sha(path)
        shutil.copy2(candidates[0], staged / 'libggml-hip.so')
        (staged / 'libggml-hip.so.0').symlink_to('libggml-hip.so')
        record = {'profile': PROFILE, 'origin': 'source-rebuild', 'llama_cpp': profile['llama_cpp'], 'gpu_target': 'gfx1100',
                  'sources': fingerprints(), 'base_artifacts': artifacts,
                  'server_sha256': sha(staged / 'llama-server'), 'hip_sha256': sha(staged / 'libggml-hip.so'),
                  'configure_command': command, 'build_jobs': jobs}
        (staged / 'build.json').write_text(json.dumps(record, indent=2) + '\n')
        staged.rename(output)
    print(json.dumps({'runtime': str(output), 'hip_sha256': record['hip_sha256']}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'runtime')
    parser.add_argument('--jobs', type=int, choices=range(1, 17), default=4)
    args = parser.parse_args()
    build(args.output.resolve(), args.jobs)


if __name__ == '__main__':
    main()
