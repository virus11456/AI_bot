"""One ephemeral, text-only Codex App Server per strict speech turn."""
from concurrent.futures import Future
from contextlib import suppress
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
from threading import Event, Timer
from time import monotonic

from . import brain, stream

TIMEOUT = 37
FINAL = 'final_answer'
_DISABLED = ('shell_tool', 'unified_exec', 'apps', 'plugins', 'computer_use',
             'image_generation', 'multi_agent')


def _require(condition):
    if not condition:
        raise RuntimeError('Unexpected Codex App Server response')


def _id(value):
    _require(isinstance(value, str) and 0 < len(value) <= 256 and value.strip())
    return value


def _messages(pipe, check):
    # Bound handshake and generation together. Never echo diagnostics or payloads.
    remaining = 4 * 1024 * 1024
    for _ in range(8192):
        check()
        line = pipe.readline(1024 * 1024)
        check()
        remaining -= len(line)
        _require(remaining >= 0 and line.endswith(b'\n'))
        data = json.loads(line)
        _require(isinstance(data, dict) and 'error' not in data)
        if 'method' in data:
            method = data['method']
            _require('id' not in data and isinstance(method, str)
                     and method not in ('error', 'model/rerouted', 'serverRequest/resolved')
                     and not method.startswith(('item/commandExecution/', 'item/fileChange/',
                                                'item/mcpToolCall/', 'item/tool/')))
        yield data
    raise RuntimeError('Too many Codex events')


def _events(messages, thread, turn):
    """Only forward deltas from a positively identified final message."""
    items = {}
    closed = set()
    chosen = answer = None
    for data in messages:
        method = data['method']
        if method not in ('item/started', 'item/agentMessage/delta', 'item/completed', 'turn/completed'):
            continue
        params = data['params']
        if params['threadId'] != thread:
            continue
        if method == 'turn/completed':
            ended = params['turn']
            if ended['id'] != turn:
                continue
            _require(ended['status'] == 'completed' and answer is not None)
            yield dict(type='response.completed', response=answer)
            return
        if params['turnId'] != turn:
            continue
        if method == 'item/agentMessage/delta':
            key = _id(params['itemId'])
            _require(key in items and key not in closed)
            phase, raw = items[key]
            if phase not in (None, FINAL):
                continue
            part = params['delta']
            _require(isinstance(part, str) and len(raw) + len(part) <= 4096)
            items[key] = phase, raw + part
            if phase == FINAL:
                yield dict(type='response.output_text.delta', item_id=key, delta=part)
            continue
        item = params['item']
        key = _id(item['id'])
        if item['type'] != 'agentMessage':
            _require(key not in items and item['type'] in ('userMessage', 'reasoning'))
            continue
        phase = item.get('phase')
        if method == 'item/started':
            _require(key not in items and len(items) < 64)
            items[key] = phase, ''
            if phase == FINAL:
                _require(chosen is None)
                chosen = key
                yield dict(type='response.output_item.added',
                           item=dict(id=key, type='message', role='assistant'))
            continue
        _require(key in items and key not in closed)
        closed.add(key)
        initial, raw = items[key]
        if phase != FINAL:
            _require(initial != FINAL)
            continue
        _require(initial in (None, FINAL) and chosen in (None, key))
        chosen = key
        answer = item['text']
        _require(isinstance(answer, str) and answer.strip() and len(answer) <= 4096)
        _require(not raw or raw == answer)
        # Without a starting phase, release text only at successful turn completion.
    raise RuntimeError('Missing Codex completion')


def _run(proc, check, cwd, get_prompt, model, on_emotion, mark):
    messages = _messages(proc.stdout, check)

    def send(method, number=None, **params):
        check()
        payload = dict(method=method, params=params)
        if number is not None:
            payload['id'] = number
        proc.stdin.write((json.dumps(payload) + '\n').encode())
        proc.stdin.flush()
        if number is not None:
            for data in messages:
                if 'id' in data:
                    _require(type(data['id']) is int and data['id'] == number)
                    return data['result']
                # Never skip early output while waiting for an RPC response.
                _require(not data['method'].startswith(('item/', 'turn/completed')))

    send('initialize', 1, clientInfo=dict(name='sprout', version='1'))
    send('initialized')
    account = send('account/read', 2, refreshToken=False)
    _require(account['account']['type'] == 'chatgpt')
    config = send('thread/start', 3, model=model, modelProvider='openai', sandbox='read-only',
                  approvalPolicy='never', ephemeral=True, cwd=cwd,
                  baseInstructions='Text only. No tools or actions.')
    _require(config['model'] == model and config['modelProvider'] == 'openai'
             and config['thread']['ephemeral'] is True and config['approvalPolicy'] == 'never'
             and config['sandbox']['type'] == 'readOnly')
    thread = _id(config['thread']['id'])
    if mark is not None:
        mark('ready')
    prompt = get_prompt()
    check()
    if mark is not None:
        mark('submit')
    response = send('turn/start', 4, threadId=thread, input=[dict(type='text', text=prompt)],
                    model=model, effort='low')
    turn = _id(response['turn']['id'])
    yield from stream.answer_chunks(_events(messages, thread, turn), lambda text: text, on_emotion=on_emotion)


def _environment(cwd):
    env = {key: os.environ[key] for key in ('HOME', 'PATH')}
    home = Path(env['HOME'])
    _require(os.geteuid() != 0 and home.is_absolute() and home.is_dir())
    # Dedicated service account only. Do not load local provider or MCP overrides.
    paths = [home / '.codex/config.toml', Path('/etc/codex/config.toml')]
    paths.extend(p / '.codex/config.toml' for p in Path(cwd).resolve().parents)
    for path in paths:
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        raise RuntimeError('Custom Codex settings are not supported')
    return env


def chunks(text, history, *, cancel, model, prefix, on_emotion=None, mark=None):
    """A transcript Future allows setup during ASR, never speculative generation."""
    cancel.check()
    _require(model == 'gpt-6.1-terra')
    if isinstance(text, Future):
        wake = Event()
        text.add_done_callback(lambda _: wake.set())
        def get_prompt():
            wake.wait(max(0, deadline - monotonic()))
            check()
            _require(text.done())
            return prefix + brain.prompt(text.result(), history)
    else:
        prompt = prefix + brain.prompt(text, history)
        wake = None
        def get_prompt():
            return prompt
    args = ['codex', 'app-server', '--stdio', '-c', 'web_search="disabled"']
    for feature in _DISABLED:
        args.extend(['--disable', feature])
    with tempfile.TemporaryDirectory() as cwd:
        with subprocess.Popen(args, cwd=cwd, env=_environment(cwd), start_new_session=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            # Keep the group leader unreaped until all stop hooks are detached.
            def stop():
                if wake is not None:
                    wake.set()
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    # Darwin can return EPERM when the group is already dead.
                    with suppress(ProcessLookupError):
                        os.kill(proc.pid, signal.SIGKILL)

            expired = False

            def timeout():
                nonlocal expired
                expired = True
                stop()

            def check():
                cancel.check()
                if expired or monotonic() >= deadline:
                    raise brain.GPTTimeoutError('GPT timed out') from None

            deadline = monotonic() + TIMEOUT
            timer = Timer(TIMEOUT, timeout)
            try:
                with cancel.interrupt_with(stop):
                    timer.start()
                    try:
                        first = True
                        for chunk in _run(proc, check, cwd, get_prompt, model, on_emotion, mark):
                            check()
                            if first and mark is not None:
                                mark('delta')
                                first = False
                            yield chunk
                    finally:
                        timer.cancel()
                        timer.join()
            finally:
                stop()
            check()
