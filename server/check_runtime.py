"""Check installed package files without importing native extensions or using the network."""
import base64
import csv
import hashlib
from importlib import metadata
from pathlib import Path
import sys


def check_package(package, version=None):
    try:
        dist = metadata.distribution(package)
    except metadata.PackageNotFoundError:
        return 'not installed'
    if version and dist.version != version:
        return f'expected {version}, found {dist.version}'
    checked = 0
    # Distribution.files skips missing entries in Python 3.12.
    records = dist.read_text('RECORD') or ''
    for row in csv.reader(records.splitlines()):
        if len(row) != 3:
            return 'invalid RECORD'
        entry = Path(row[0])
        algorithm, _, expected = row[1].partition('=')
        # Console scripts may be rewritten on installation. Check package files only.
        if algorithm != 'sha256' or entry.is_absolute() or '..' in entry.parts:
            continue
        try:
            with dist.locate_file(entry).open('rb') as src:
                digest = hashlib.file_digest(src, 'sha256').digest()
        except OSError:
            return f'missing or unreadable {entry.name}'
        if base64.urlsafe_b64encode(digest).decode().rstrip('=') != expected:
            return f'checksum mismatch for {entry.name}'
        checked += 1
    if not checked:
        return 'no SHA-256 records'


def main():
    requirements = Path(__file__).with_name('requirements.txt')
    packages = dict(line.split('==') for line in requirements.read_text().splitlines()
                    if line.strip() and not line.startswith('#'))
    # The pinned Sherpa wheel requires the matching native core.
    packages['sherpa-onnx-core'] = packages['sherpa-onnx']
    failed = False
    for name, version in packages.items():
        problem = check_package(name, version)
        if problem:
            failed = True
            print(f'{name}: {problem}', file=sys.stderr)
    if failed:
        sys.exit('Check the virtual environment before loading the voice models.')
    print(f'Verified {len(packages)} installed packages against local SHA-256 records.')


if __name__ == '__main__':
    main()
