"""Install the team's validated optimized HIP artifact without GPU or network."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
import tempfile

from serve.operators.runtime import PROFILE, ROOT, sha


def build(output):
    profile = json.loads((ROOT / 'profile.json').read_text())
    base = Path('/opt/llamacpp')
    archive = ROOT / 'vendor/optimized-hip-gfx1100.tar.gz'
    if output.exists():
        raise ValueError('Output already exists; choose a fresh runtime directory')
    if sha(base / 'llama-server') != profile['base_server_sha256']:
        raise ValueError('This artifact requires the pinned f114f91 platform runtime')
    if sha(archive) != profile['prebuilt_archive_sha256']:
        raise ValueError('Optimized artifact archive checksum mismatch')
    with tarfile.open(archive) as packed:
        library = packed.extractfile('libggml-hip.so').read()
    digest = hashlib.sha256(library).hexdigest()
    if digest != profile['historical_hip_sha256']:
        raise ValueError('HIP artifact differs from the validated optimization')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='fodex-runtime-', dir=output.parent) as scratch:
        staged = Path(scratch) / 'runtime'
        staged.mkdir()
        for path in base.iterdir():
            if path.name.startswith('libggml-hip'):
                continue
            if path.name == 'llama-server':
                shutil.copy2(path, staged / path.name)
            else:
                (staged / path.name).symlink_to(path, target_is_directory=path.is_dir())
        (staged / 'libggml-hip.so').write_bytes(library)
        (staged / 'libggml-hip.so.0').symlink_to('libggml-hip.so')
        record = {'profile': PROFILE, 'origin': 'validated-prebuilt',
                  'llama_cpp': 'f114f91', 'gpu_target': 'gfx1100',
                  'server_sha256': sha(staged / 'llama-server'), 'hip_sha256': digest}
        (staged / 'build.json').write_text(json.dumps(record, indent=2) + '\n')
        staged.rename(output)
    print(json.dumps({'runtime': str(output), **record}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'runtime')
    parser.add_argument('--jobs', type=int, default=4, help='Retained for existing deployment commands')
    args = parser.parse_args()
    build(args.output.resolve())


if __name__ == '__main__':
    main()
