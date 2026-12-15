"""Install or check the pinned speech models. Requires Python 3.12+."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request

# Release tag prefix, folder, SHA-256 of release archive and extracted tree.
ASSETS = [
    ('asr', 'sherpa-onnx-whisper-base',
     '911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de',
     'd29c28e3ed16bb9fbaf57f9485a6c8a2ec2d2e29f92b044e3fcc289bf017ff02'),
    ('tts', 'kokoro-int8-multi-lang-v1_1',
     '259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c',
     'f3d76d51cdb78839855f4bd505b2fa225c0cc1c95fc18473e14540f7153701a5'),
]


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').digest()


def tree_digest(folder):
    """Hash sorted relative names and fixed-width content hashes, ignoring mtimes."""
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f'Expected a model directory: {folder.name}')
    result = hashlib.sha256()
    files = sorted(folder.rglob('*'), key=lambda p: p.relative_to(folder).as_posix())
    for path in files:
        if path.is_symlink():
            raise ValueError(f'Unexpected symlink in {folder.name}')
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f'Unexpected file type in {folder.name}')
        result.update(path.relative_to(folder).as_posix().encode() + b'\0')
        result.update(digest(path))
    return result.hexdigest()


def verify(folder, expected):
    if tree_digest(folder) != expected:
        raise ValueError(f'{folder.name}: model files differ from the pinned release. '
                         'Use a new MODEL_DIR to reinstall. Existing files were preserved.')


def install(root, check=False):
    if not check:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for role, name, archive_sha, tree_sha in ASSETS:
        target = root / name
        if target.exists() or target.is_symlink():
            verify(target, tree_sha)
            print(f'Verified {name}')
            continue
        if check:
            raise FileNotFoundError(f'Missing model: {name}')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            archive = Path(tmp) / 'model.tar.bz2'
            url = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/{role}-models/{name}.tar.bz2'
            print(f'Downloading {name}', flush=True)
            with urllib.request.urlopen(url, timeout=120) as src, archive.open('wb') as out:
                shutil.copyfileobj(src, out)
            if digest(archive).hex() != archive_sha:
                raise ValueError(f'{name}: archive checksum mismatch')
            with tarfile.open(archive) as tf:
                tf.extractall(tmp, filter='data')
            extracted = Path(tmp) / name
            verify(extracted, tree_sha)
            extracted.rename(target)
            print(f'Installed {name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--check', action='store_true', help='Verify locally without writing or downloading')
    args = parser.parse_args()
    try:
        install(args.folder, args.check)
    except (OSError, ValueError, tarfile.TarError) as exc:
        parser.exit(1, f'Model check failed: {exc}\n')
