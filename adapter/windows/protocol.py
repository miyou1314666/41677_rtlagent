"""Portable evidence bundle for the same-machine Windows verification worker."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

MAX_BYTES = 512 * 1024 * 1024


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.new')
    temporary.write_text(json.dumps(value, ensure_ascii=True, indent=2), encoding='utf-8')
    temporary.replace(path)


def digest(path):
    # 新旧 Python 用不同方法计算文件校验值，但同一个文件必须得到相同结果。
    with Path(path).open('rb') as stream:
        if sys.version_info >= (3, 11):
            return hashlib.file_digest(stream, 'sha256').hexdigest()
        return _digest(stream)


def _digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        result.update(block)
    return result.hexdigest()


def export_report(report, bundle):
    """Copy only declared evidence; leave the original Windows workdir intact."""
    bundle = Path(bundle)
    bundle.mkdir()
    portable = json.loads(json.dumps(report))
    manifest, total = {}, 0

    def copy(source, name):
        nonlocal total
        source = Path(source)
        if source.is_symlink() or not source.is_file():
            raise ValueError('Evidence must be a regular file')
        total += source.stat().st_size
        if total > MAX_BYTES:
            raise ValueError('Evidence exceeds transfer budget')
        shutil.copyfile(source, bundle / name)
        manifest[name] = digest(bundle / name)
        return name

    copy(report['result_file'], 'windows-result.json')
    for index, stage in enumerate(portable.get('stages', [])):
        stage['log'] = copy(stage['log'], f'stage-{index}.log')
        stage['cwd'] = '.'
    portable['artifacts'] = {name: copy(path, f'artifact-{index}{Path(name).suffix}')
                             for index, (name, path) in enumerate(report.get('artifacts', {}).items())}
    for name in ('preflight.tcl', 'simulate.tcl', 'synthesize.tcl'):
        source = Path(report['workdir']) / name
        if source.is_file():
            copy(source, name)
    portable['windows_workdir'] = report['workdir']
    portable['workdir'] = '.'
    portable['result_file'] = 'result.json'
    return {'report': portable, 'files': manifest}


def import_report(payload, bundle, inputs):
    """Validate bytes and source identity before allowing feedback or archival."""
    bundle = Path(bundle).resolve()
    manifest = payload['files']
    if not isinstance(manifest, dict) or len(manifest) > 100:
        raise ValueError('Invalid evidence manifest')
    total = 0
    for name, expected in manifest.items():
        if not isinstance(name, str) or not name or '/' in name or '\\' in name or name in ('.', '..'):
            raise ValueError('Invalid evidence name')
        path = bundle / name
        if path.is_symlink() or not path.is_file() or path.resolve().parent != bundle:
            raise ValueError('Evidence escaped bundle')
        total += path.stat().st_size
        if total > MAX_BYTES or digest(path) != expected:
            raise ValueError('Evidence integrity mismatch')
    report = json.loads(json.dumps(payload['report']))
    expected = [(item['role'], item['sha256']) for item in inputs]
    observed = [(item['role'], item['sha256']) for item in report.get('inputs', [])]
    if observed and observed != expected:
        raise ValueError('Worker verified different inputs')
    if report.get('success') and observed != expected:
        raise ValueError('Successful report is missing input provenance')
    for actual, original in zip(report.get('inputs', []), inputs):
        if digest(original['path']) != original['sha256']:
            raise ValueError('Source changed during verification')
        actual['path'] = original['path']

    def local(name):
        if name not in manifest:
            raise ValueError('Undeclared evidence reference')
        return str(bundle / name)

    for stage in report.get('stages', []):
        stage['log'] = local(stage['log'])
        stage['cwd'] = str(bundle)
    report['artifacts'] = {name: local(path) for name, path in report.get('artifacts', {}).items()}
    report['workdir'] = str(bundle)
    report['result_file'] = str(bundle / 'result.json')
    report['transport'] = 'wsl-windows'
    report.pop('error_memory', None)  # Incidents belong to the receiving repository.
    write_json(report['result_file'], report)
    return report
