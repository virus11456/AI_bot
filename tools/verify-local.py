"""Run the local offline acceptance suite without overwriting saved previews."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) != 1:
        sys.exit('This offline suite takes no arguments.')
    if os.getuid() == 0:
        sys.exit('Run under an unprivileged account')
    env = os.environ.copy()
    for key in ('MODEL_DIR', 'FONT_PATH'):
        if not env.get(key):
            sys.exit(f'Set {key} before running the offline suite')
        env[key] = str(Path(env[key]).resolve(strict=True))

    def run(*args, cwd=ROOT):
        print(f'Checking {args[0]}', flush=True)
        subprocess.run([sys.executable, '-B', *args], cwd=cwd, env=env, check=True)

    run('server/check_runtime.py')
    run('server/models.py', '--check', env['MODEL_DIR'])
    run('-m', 'unittest', 'discover', '-s', 'server', '-v')
    with tempfile.TemporaryDirectory() as tmp:
        run(ROOT / 'server/test_voice.py', ROOT / 'tests/tw.aiff', ROOT / 'tests/en.aiff', cwd=tmp)
    run('server/verify_gateway.py')
    print('PASS local offline suite. Real GPT, VPS, mobile network and hardware are untested.')


if __name__ == '__main__':
    main()
