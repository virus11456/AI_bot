"""Exercise the actual gateway process with local models and a temporary stand-in CLI."""
import json
import os
from pathlib import Path
import select
import shlex
import subprocess
import sys
import tempfile

from device_client import read_file, request
from setup_keys import init

SERVER = Path(__file__).resolve().parent
CLI = '''
import os, sys
from pathlib import Path

home = Path(os.environ['HOME'])
(home / 'prompt').write_bytes(sys.stdin.buffer.read())
if not (home / 'reply').exists():
    sys.exit(1)
Path(sys.argv[sys.argv.index('-o') + 1]).write_bytes((home / 'reply').read_bytes())
'''


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run_turns(root, address):
    history = []
    saved = {}
    for lang, reply in [('tw', 'happy|海水平均含鹽量約為3.5%。'), ('en', 'happy|Air scatters sunlight.'),
                        ('tw', None), ('tw', 'neutral|海水平均含鹽量約為3.5%。'),
                        ('en', 'neutral|Air scatters sunlight.')]:
        pcm = read_file(SERVER.parent / 'tests' / f'{lang}.aiff')
        prompt = root / 'prompt'
        prompt.unlink(missing_ok=True)
        if reply is None:
            (root / 'reply').unlink()
            try:
                request(root / 'keys', address, pcm)
            except ValueError as exc:
                require('could not process' in str(exc), 'Unexpected gateway error')
            else:
                raise RuntimeError('An unavailable CLI must not return a cached answer')
        else:
            (root / 'reply').write_text(reply)
            emotion, pages, audio, elapsed = request(root / 'keys', address, pcm)
        data = json.loads(prompt.read_text().split('spoken question as JSON: ', 1)[1])
        require(data['history'] == history, 'Incorrect two-turn history')
        question = data['question']
        require(('海水' if lang == 'tw' else 'sky') in question.lower(), 'Unexpected transcript')
        if reply is None:
            print('PASS simulated CLI failure with existing audio')
            continue
        label, answer = reply.split('|')
        require(emotion == (1 if label == 'happy' else 0), 'Unexpected emotion')
        require(len(audio) > 10000 and any(audio), 'Missing synthesized audio')
        output = ([page.tobytes() for page in pages], audio)
        if lang in saved:
            require(output == saved[lang], 'Repeated caption or audio changed')
        saved[lang] = output
        history = (history + [[question, answer]])[-2:]
        print(f'PASS {lang} {label} {elapsed:.2f}s', flush=True)


def main():
    if os.getuid() == 0:
        sys.exit('Run under an unprivileged account')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        init(root / 'keys', 'localhost')
        # Only this executable is on the child's PATH. Never use a real CLI login.
        (root / 'fixture.py').write_text(CLI)
        exe = root / 'codex'
        exe.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-I', str(root / 'fixture.py')])
                       + ' "$@"\n')
        exe.chmod(0o700)
        env = {k: os.environ[k] for k in ('MODEL_DIR', 'FONT_PATH', 'FONT_INDEX', 'SPROUT_THREADS', 'SPROUT_PARALLEL_TTS', 'SPROUT_BRIEF')
               if k in os.environ}
        env.update(PATH=tmp, HOME=tmp, TMPDIR=tmp, SPROUT_CONFIG=str(root / 'keys'),
                   BIND='127.0.0.1', PORT='0')
        with subprocess.Popen([sys.executable, '-B', str(SERVER / 'gateway.py')],
                              env=env, stdout=subprocess.PIPE, text=True) as process:
            try:
                ready, _, _ = select.select([process.stdout], [], [], 90)
                require(ready, 'Gateway startup timed out')
                line = process.stdout.readline()
                require(line.startswith('Listening on port '), 'Gateway failed to start')
                run_turns(root, ('127.0.0.1', int(line.split()[-1])))
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
    print('PASS gateway stopped and temporary directory removed')


if __name__ == '__main__':
    main()
