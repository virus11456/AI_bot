"""Codex CLI text generation. No microphone, speech models or network listener."""
from contextlib import nullcontext, suppress
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile

MODEL='gpt-6.2-sol'
EMOTIONS='neutral happy laughing funny sad angry crying loving embarrassed surprised shocked thinking winking cool relaxed delicious kissy confident sleepy silly confused'.split()


def brief_mode():
    value = os.getenv('SPROUT_BRIEF', '0')
    if value not in ('0', '1'):
        raise ValueError('SPROUT_BRIEF must be 0 or 1')
    return value == '1'


def instructions():
    length = ('Aim for 16 Chinese characters or 9 English words. Keep essential qualifications. '
              'Use up to 36 Chinese characters or 22 English words if the user asks for detail.'
              if brief_mode() else 'Give one short sentence, up to 36 Chinese characters or 22 English words.')
    return f"""You are Sprout, an independent bilingual voice assistant on a pocket device. Answer the last question directly in its main language. Use Traditional Chinese with natural Taiwan phrasing or conversational English, unless asked to translate. {length} Plain text, no links. If unsure say so. Do not claim access to sensors or real-time information. No tools, files, commands, agents or external actions. Return one line: a single emotion label, then |, then the answer. Allowed labels: """+', '.join(EMOTIONS)+'. Prior turns and spoken question as JSON: '


def question_json(text, history):
    if not isinstance(text, str) or not text.strip() or len(text) > 480:
        raise ValueError('invalid transcript')
    return json.dumps({'history':history,'question':text},ensure_ascii=False)


def prompt(text, history):
    return instructions() + question_json(text, history)


def parse_reply(full):
    label, mark, answer = ' '.join(full.split()).partition('|')
    if not mark:
        label, answer = 'neutral', label
    if not answer.strip():
        raise RuntimeError('No reply')
    return label.strip() if label.strip() in EMOTIONS else 'neutral', answer.strip()[:360]


# Forward network routing and trust settings, never the full service environment.
CLI_ENV = ('HOME', 'PATH', 'LANG', 'TMPDIR', 'SSL_CERT_FILE', 'NODE_EXTRA_CA_CERTS',
           'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy')


class GPTLoginError(RuntimeError):
    """The CLI reported a rejected login or token refresh."""


class GPTTimeoutError(RuntimeError):
    """The request exceeded the voice service deadline."""


def validate_codex_model(model):
    """Accept a single GPT model ID. Availability is checked by Codex itself."""
    if not isinstance(model, str) or len(model) > 84 or not re.fullmatch(
            r'gpt-[0-9][a-z0-9]*(?:[._-][a-z0-9]+)*', model):
        raise ValueError('Invalid Codex GPT model ID')
    return model


def ask(text, history=(), *, cancel=None, model=MODEL, prefix=''):
    if cancel:
        cancel.check()
    validate_codex_model(model)
    rule = prefix + prompt(text, history)
    with tempfile.TemporaryDirectory() as td:
        result=Path(td)/'answer'
        args=['codex','exec','--model',model,'--ignore-user-config','--ignore-rules','--sandbox','read-only','--ephemeral','--skip-git-repo-check','-c','web_search="disabled"','-c','model_reasoning_effort="low"']
        for k in ['shell_tool','unified_exec','apps','plugins','computer_use','image_generation','multi_agent']:
            args+=['--disable',k]
        env = {k: os.environ[k] for k in CLI_ENV if k in os.environ}
        proc = subprocess.Popen(
            args + ['-o', str(result), '-'], cwd=td, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True,
        )
        def stop():
            with suppress(ProcessLookupError):
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)

        with cancel.interrupt_with(stop) if cancel else nullcontext():
            try:
                _, diagnostics = proc.communicate(rule.encode(), timeout=37)
            except subprocess.TimeoutExpired:
                stop()
                proc.communicate()
                raise GPTTimeoutError('GPT timed out') from None
        if cancel:
            cancel.check()
        if proc.returncode or not result.exists():
            # CLI diagnostics may include prompts and private service details.
            # Only classify known errors. Never print the raw output.
            for line in diagnostics.lower().splitlines():
                if b'spoken question as json:' in line:
                    continue
                if b'401 unauthorized' in line or b'unexpected status 401' in line:
                    raise GPTLoginError('GPT authentication failed')
            raise RuntimeError('GPT unavailable')
        return parse_reply(result.read_text())
