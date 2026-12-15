"""Check the XiaoZhi GPT backend with no device, microphone or speech models."""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time

from sprout_gpt import brain
from sprout_gpt.backend import XiaoZhiGPT

# A second question depends on the previous turn. Each language starts fresh.
CASES = (
    ('zh', '我有七顆蘋果，吃掉兩顆，還剩幾顆？只用阿拉伯數字加上顆回答。', '5顆'),
    ('zh', '又買了三顆，現在有幾顆？只用阿拉伯數字加上顆回答。', '8顆'),
    ('en', 'I have 11 apples and eat 4. How many remain? Reply with a digit and the word apples.', '7 apples'),
    ('en', 'I give away 4 more. How many remain? Reply with a digit and the word apples.', '3 apples'),
)


def check_cli():
    env = {k: os.environ[k] for k in brain.CLI_ENV if k in os.environ}
    with tempfile.TemporaryDirectory() as tmp:
        for args in (['--version'], ['exec', '--help'], ['login', 'status']):
            result = subprocess.run(['codex', *args], cwd=tmp, env=env, timeout=10,
                                    stdin=subprocess.DEVNULL, capture_output=True)
            if args[0] == 'login':
                if result.returncode:
                    raise brain.GPTLoginError('Codex login unavailable')
            elif result.returncode:
                raise RuntimeError('Codex CLI unavailable')
            elif args[0] == 'exec':
                required = (b'--ephemeral', b'--ignore-user-config', b'--ignore-rules',
                            b'--disable', b'--sandbox', b'--skip-git-repo-check', b'--output-last-message')
                if not all(flag in result.stdout for flag in required):
                    raise RuntimeError('Missing Codex CLI options')


def probe(backend, bilingual):
    history = []
    previous = None
    for index, (language, question, expected) in enumerate(CASES if bilingual else CASES[:1], 1):
        if language != previous:
            history = []
        start = time.monotonic()
        _, answer = backend.ask(question, history)
        elapsed = time.monotonic() - start
        normalized = re.sub(r'\s+', '', answer.lower().rstrip('。.!！'))
        if normalized != expected.replace(' ', ''):
            print(f'FAIL turn={index} language={language} reason=answer_format_or_value')
            return 1
        print(f'PASS turn={index} language={language} seconds={elapsed:.2f}', flush=True)
        history = history + [[question, answer]]
        previous = language
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--live', choices=('codex', 'openai'),
                        help='Send one test using the named backend. OpenAI API usage is billed separately.')
    parser.add_argument('--bilingual', action='store_true', help='Run two turns per language with --live')
    args = parser.parse_args(argv)
    if args.bilingual and not args.live:
        parser.error('--bilingual requires --live')
    try:
        backend = XiaoZhiGPT()
        if args.live and args.live != backend.name:
            print('FAIL backend_mismatch')
            return 1
        if backend.name == 'codex':
            check_cli()
        print(f'LOCAL backend={backend.name} configuration_checked', flush=True)
        if not args.live:
            print('No GPT requests sent. Account access and model availability remain unverified.')
            return 0
        return probe(backend, args.bilingual)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        # Do not print account details, command output, exceptions or model replies.
        print(f'FAIL {type(exc).__name__}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
