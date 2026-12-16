"""Export the selected files of 78/xiaozhi to a new directory, then patch them offline."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess

REVISION = '8b965a8d3ee81131bcbd8586b85582b485ab2fb4'
FILES = {
    'LICENSE': '47059cd6143557a6489d0f30bf3fab38b3637a3475148778216d75f43764b7d5',
    'asr-server/app.js': '5e7a662edaf795f9d2dccf2c7083b4722cc6ac04926114df628c7177ba368cf4',
    'asr-server/config.js': '6f0e5aec4c630024b37e78497807d2909e5365631fdff7d623e19bc664f0d610',
    'asr-server/manager.js': '1ed2e868ba743d206754f30efbd1bdb367a74fbee9008e117e2fc1941eea2c00',
    'asr-server/package.json': 'f4211765e890cb7eeb82a4dbfbcaae110dedf06217f5febaddf031b2a1238423',
    'asr-server/worker.js': 'aae214d09227ed695b42f304f95dc4ea2458a4fbe455d53e56002783e5ca9156',
    'asr-worker/app.py': 'f2fc8653ec1e30529edcc58c381a2c5efc047b29c3f199cd75b333a3b53dc2dd',
    'asr-worker/requirements.txt': '0882125a5b71ffd95334a794cc85b3d95393a49dcfd120934dd52a7284375c72',
    'tts-server/app.js': 'cd2a0f5ccf1d461426e52d83b6ae045909a7415a40c9b9a95164c9506f6fd4fd',
    'tts-server/bytedance_tts.js': '79dcdb7bd4e6648cebba5246e22a66b43bfd4c41bcd198fae8f7cae543de501c',
    'tts-server/config.js': '1c834934e4f1c64ea37fa7aa44042d3454fb858c60c4529cf75b5c522268aa7f',
    'tts-server/package.json': 'bb5943851fc9ac8085e3312308e666c4ae4c09c2cdce6ced4e7417735f706751',
    'tts-server/tts-list.js': 'b91e4b15b09c7399870e0c20e65565d5b0afbc5cef489dd3b79788116dd0b703',
}


def export(source, destination):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.is_relative_to(source):
        raise ValueError('Choose a destination outside the source tree')
    destination.mkdir(mode=0o700)
    try:
        for name, digest in FILES.items():
            original = source / name
            if original.resolve() != original or not original.is_file():
                raise ValueError(f'Expected regular file: {name}')
            data = original.read_bytes()
            if sha256(data).hexdigest() != digest:
                raise ValueError(f'Unexpected {name}, use 78/xiaozhi {REVISION} with LF endings')
            target = destination / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)

        patch = Path(__file__).resolve().with_name('upstream.patch')
        subprocess.run(['git', 'apply', '--no-index', '-p1', str(patch)],
                       cwd=destination, check=True,
                       env={'PATH': '/usr/bin:/bin:/usr/local/bin',
                            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                            'GIT_CEILING_DIRECTORIES': str(destination.parent)})
    except BaseException:
        shutil.rmtree(destination)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    export(args.source, args.destination)
