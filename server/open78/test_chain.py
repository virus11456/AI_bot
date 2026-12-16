"""Offline two-turn test, invoked with the path to a clean 78/xiaozhi snapshot."""
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CASES = [('請記住藍色', '記住了。'), ('What color?', 'Blue!')]


def fake_cli():
    """Require a real App Server handshake, but never start a model."""
    assert sys.argv[1:3] == ['app-server', '--stdio']
    model = 'gpt-6.1-terra'

    def answer(method, **result):
        request = json.loads(input())
        assert request['method'] == method
        print(json.dumps(dict(id=request['id'], result=result)), flush=True)
        return request['params']

    answer('initialize')
    assert json.loads(input())['method'] == 'initialized'
    answer('account/read', account=dict(type='chatgpt'))
    options = answer('thread/start', model=model, modelProvider='openai',
                     thread=dict(id='h', ephemeral=True), approvalPolicy='never',
                     sandbox=dict(type='readOnly'))
    assert options['model'] == model and options['ephemeral'] is True
    turn = answer('turn/start', turn=dict(id='t'))
    assert turn['model'] == model
    prompt = turn['input'][0]['text']
    data = json.loads(prompt.split('spoken question as JSON: ', 1)[1])
    calls = Path(os.environ['HOME']) / 'calls'
    i = len(calls.read_bytes()) if calls.exists() else 0
    question, text = CASES[i]
    assert data == dict(question=question, history=[list(case) for case in CASES[:i]])
    with calls.open('ab') as f:
        f.write(b'1')

    def emit(method, **kw):
        print(json.dumps(dict(method=method, params=dict(threadId='h', turnId='t', **kw))), flush=True)

    item = dict(type='agentMessage', id='a', phase='final_answer')
    emit('item/started', item=item)
    label = ('happy', 'surprised')[i]
    for part in (label[:3], label[3:] + '|', text):
        emit('item/agentMessage/delta', itemId='a', delta=part)
    emit('item/completed', item=dict(item, text=label + '|' + text))
    emit('turn/completed', turn=dict(id='t', status='completed'))


class Pipe:
    def __init__(self, proc):
        self.proc = proc

    async def send(self, value):
        data = list(value) if isinstance(value, bytes) else value
        self.proc.stdin.write((json.dumps(data) + '\n').encode())
        await self.proc.stdin.drain()

    async def recv(self):
        data = json.loads(await self.proc.stdout.readline())
        return bytes(data) if isinstance(data, list) else data


class Device:
    def __init__(self):
        self.rx = asyncio.Queue()
        self.tx = asyncio.Queue()

    async def recv(self):
        return await self.rx.get()

    async def send(self, raw):
        self.tx.put_nowait(json.loads(raw) if isinstance(raw, str) else raw)


async def exercise(staged, node):
    from open78 import bridge
    services = {'ws://127.0.0.1:8082': 'asr-server', 'ws://127.0.0.1:8083': 'tts-server'}
    used = []

    @asynccontextmanager
    async def connect(url):
        name = services[url]
        used.append(name)
        proc = await asyncio.create_subprocess_exec(
            node, str(HERE / 'chain_fixture.cjs'), name, cwd=staged / name,
            env=dict(OPEN78_ENABLE_TTS='1', BYTEDANCE_TTS_APP_ID='fake',
                     BYTEDANCE_TTS_APP_KEY='fake'), stdin=-1, stdout=-1)
        try:
            yield Pipe(proc)
        finally:
            proc.stdin.close()
            try:
                assert await asyncio.wait_for(proc.wait(), 2) == 0
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()

    device = Device()
    task = asyncio.create_task(bridge.session(device, connect))
    try:
        device.rx.put_nowait(json.dumps(dict(type='hello', version=1, transport='websocket',
                             audio_params=dict(format='opus', sample_rate=16000, channels=1, frame_duration=60))))
        hello = await device.tx.get()
        sid = hello['session_id']
        assert hello['type'] == 'hello' and hello['audio_params']['sample_rate'] == 24000
        for question, text in CASES:
            device.rx.put_nowait(json.dumps(dict(type='listen', session_id=sid, state='start', mode='manual')))
            device.rx.put_nowait(question.encode())
            device.rx.put_nowait(json.dumps(dict(type='listen', session_id=sid, state='stop')))
            seen = []
            while True:
                packet = await device.tx.get()
                if isinstance(packet, bytes):
                    seen.append(packet)
                    continue
                assert packet['session_id'] == sid and not {'embedding', 'url'} & packet.keys()
                state = packet.get('state', packet['type'])
                if state == 'llm':
                    assert set(packet) == {'type', 'session_id', 'emotion'}
                    seen.append((state, packet['emotion']))
                else:
                    seen.append((state, packet.get('text')))
                if state == 'stop':
                    break
            assert seen == [('stt', question), ('start', None),
                            ('llm', 'happy' if question == CASES[0][0] else 'surprised'),
                            ('sentence_start', text), b'frame', ('stop', None)], seen
        assert used == ['asr-server', 'tts-server'] * 2
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def main():
    if not __debug__ or os.geteuid() == 0:
        sys.exit('Run without -O as a non-root user')
    sys.path.insert(0, str(HERE.parent))
    node = shutil.which('node')
    assert node
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        staged = root / 'upstream'
        subprocess.run([sys.executable, '-IBS', str(HERE/'apply.py'), sys.argv[1], str(staged)],
                       check=True, env=dict(HOME=tmp, PATH='/usr/bin:/bin'))
        cli = root / 'codex'
        cli.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-IBS', str(Path(__file__).resolve())])
                       + ' "$@"\n')
        cli.chmod(0o700)
        with patch.dict(os.environ, dict(HOME=tmp, PATH=tmp), clear=True):
            asyncio.run(asyncio.wait_for(exercise(staged, node), 12))
        assert (root / 'calls').read_bytes() == b'11'
    print('PASS patched ASR -> 2 fake Codex calls with history -> patched TTS, voice ID, captions and frames')


if __name__ == '__main__':
    if sys.argv[1:2] == ['app-server']:
        fake_cli()
    else:
        main()
