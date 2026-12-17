"""Fake local voice + GPT, exercising real loopback WebSockets and quotas."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1].endswith('.whl'):
    sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prime_lab as lab
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosedError

INPUT = b'ab' * 4800
AUDIO = b'cd' * 1600
SECRET = 'private_failing_payload'


class Cases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token = secrets.token_hex(32)
        self.dispatch = []
        self.answers = []
        self.log = []
        self.mode = 'ok'
        self.started = threading.Event()
        self.interrupted = threading.Event()
        self.enterContext(patch.object(lab.b.app_server, 'chunks', self.chunks))

    def chunks(self, question, history, *, model, prefix, cancel, on_emotion):
        self.dispatch.append((question, history, model, prefix))
        if self.mode == 'fail':
            raise RuntimeError(SECRET)
        on_emotion('happy')
        yield '第一句。'
        if self.mode == 'block':
            with cancel.interrupt_with(self.interrupted.set):
                self.started.set()
                self.interrupted.wait(3)
            cancel.check()
        if self.mode == 'truncated':
            raise ValueError(SECRET)
        yield 'Next!'

    def voice(self, text):
        self.answers.append(text)
        if self.mode == 'mute':
            return bytes(len(AUDIO))
        return AUDIO

    def transcribe(self, raw):
        if self.mode == 'empty':
            return '。'
        return {lab.sample('tw'): '為什麼海水是鹹的？',
                lab.sample('en'): 'Why is the sky blue?'}.get(raw, '問句')

    @asynccontextmanager
    async def server(self, mode='serve'):
        self.engine = lab.Lab(self.root, mode, self.transcribe, self.voice, self.log.append)
        async with lab.listener(self.engine, self.token, 0) as s:
            self.port = s.sockets[0].getsockname()[1]
            self.address = f'ws://127.0.0.1:{self.port}/voice'
            async with asyncio.timeout(7):
                yield

    def connect(self, path='', token=None, origin=None):
        return connect(self.address + path, proxy=None, compression=None, origin=origin,
                       additional_headers={'Authorization': 'Bearer ' + (token or self.token)})

    async def send(self, ws, raw=INPUT):
        await ws.send(raw)
        events = []
        while True:
            msg = await ws.recv()
            event = msg if isinstance(msg, bytes) else json.loads(msg)
            events.append(event)
            if event == {'type': 'stop'}:
                return events

    def test_atomic_limits(self):
        slots = self.root / '.prime-usage'
        for mode, n in [('selftest', 2), ('serve', 4)]:
            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(sum(pool.map(lambda _: lab.claim(slots, mode), range(30))), n)
        self.assertEqual(len(list(slots.iterdir())), 6)
        self.assertTrue(all(x.stat().st_size == 0 for x in slots.iterdir()))

    async def test_safety(self):
        for token in ('a' * 64, secrets.token_hex(31), secrets.token_hex(32).upper(), ''):
            with self.assertRaises(ValueError):
                lab.listener(None, token, 0)
        async with self.server():
            for kwargs in (dict(token='wrong'), dict(origin='https://example.org'), dict(path='?anything')):
                with self.assertRaises(InvalidStatus) as error:
                    async with self.connect(**kwargs):
                        self.fail()
                self.assertEqual(error.exception.response.status_code, 401)
            async with self.connect() as first, self.connect() as second:
                with self.assertRaises(ConnectionClosedError):
                    await second.recv()
                for raw in (bytes(9598), bytes(9601)):
                    self.assertEqual((await self.send(first, raw))[0]['type'], 'error')
                await first.send(bytes(384002))
                with self.assertRaises(ConnectionClosedError):
                    await first.recv()
        self.assertFalse(self.dispatch)
        self.assertFalse(self.engine.directory.exists())

    async def test_preflight_and_selftest(self):
        async with self.server('preflight'):
            await lab.check(self.port, self.token, self.log.append)
        self.assertFalse(self.dispatch)
        self.assertEqual(self.answers, ['海水有鹽分，', '所以是鹹的。', 'Blue light scatters more in the air.'])
        self.assertFalse(self.engine.directory.exists())
        async with self.server('selftest'):
            await lab.check(self.port, self.token, self.log.append)
        self.assertEqual(len(self.dispatch), 2)
        self.assertEqual(len(self.log), 4)
        self.assertTrue(all('FIRST_PCM_MS=' in s and 'SAMPLES=' in s for s in self.log))
        self.assertNotIn('海水', repr(self.log))
        async with self.server('selftest'), self.connect() as ws:
            self.assertEqual((await self.send(ws, lab.sample('tw')))[0]['text'], lab.LIMIT)
        self.assertEqual(len(self.dispatch), 2)

    async def test_wrong_recording_or_transcription(self):
        for lang, mode in [('en', 'ok'), ('tw', 'empty')]:
            self.mode = mode
            async with self.server('selftest'), self.connect() as ws:
                self.assertEqual((await self.send(ws, lab.sample(lang)))[0]['type'], 'error')
        self.assertFalse(self.dispatch)

    async def test_audio_and_text_independently_checked(self):
        for lang, transcript in [('en', '為什麼海水是鹹的？'), ('tw', '今天幾點？')]:
            async with self.server('selftest'), self.connect() as ws:
                self.engine.recognize = lambda data: transcript
                self.assertEqual((await self.send(ws, lab.sample(lang)))[0]['type'], 'error')
        self.assertFalse(self.dispatch)

    def test_fixture_hash(self):
        for lang in ('tw', 'en'):
            original = (lab.HERE.parents[1] / 'tests' / (lang + '.aiff')).read_bytes()
            with patch.object(Path, 'read_bytes', return_value=original + b'x'):
                with self.assertRaises(ValueError):
                    lab.sample(lang)

    async def test_session_restart_and_errors(self):
        async with self.server(), self.connect() as ws:
            events = await self.send(ws)
            self.assertEqual(events, [
                {'type':'stt','text':'問句'}, {'type':'emotion','emotion':'happy'},
                {'type':'caption','text':'第一句。'}, AUDIO,
                {'type':'caption','text':'Next!'}, AUDIO, {'type':'stop'}])
            for self.mode in ('fail', 'mute', 'truncated'):
                events = await self.send(ws)
                self.assertEqual(events[-2], {'type':'error','text':lab.b.ERROR})
                self.assertNotIn(SECRET, repr(events))
        self.assertEqual(len(self.dispatch), 4)
        for n, (question, history, model, prefix) in enumerate(self.dispatch):
            self.assertEqual(model, 'gpt-6.1-terra')
            self.assertEqual(prefix, lab.b.DISCUSSION)
            self.assertEqual(history, [['問句', '第一句。Next!']] if n else [])
        async with self.server(), self.connect() as ws:
            self.assertEqual((await self.send(ws))[0]['text'], lab.LIMIT)
        self.assertEqual(len(self.dispatch), 4)

    async def test_abort_and_recovery(self):
        async with self.server(), self.connect() as ws:
            self.mode = 'block'
            await ws.send(INPUT)
            while await ws.recv() != AUDIO:
                pass
            self.assertTrue(await asyncio.to_thread(self.started.wait, 1))
            await ws.send('abort')
            self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})
            self.assertTrue(self.interrupted.is_set())
            self.mode = 'ok'
            self.assertEqual((await self.send(ws))[0]['text'], '問句')
            self.assertEqual(self.dispatch[1][1], [])
            await ws.send('abort')
            self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})

    async def check_busy(self, stage):
        release = threading.Event()
        async with self.server(), self.connect() as ws:
            prior = lab.sample('tw')
            first = await self.send(ws, prior)
            self.assertEqual(first.count(AUDIO), 2)
            self.assertEqual(self.dispatch[0][1], [])
            self.assertEqual(len(list(self.engine.directory.iterdir())), 1)
            expected = [['為什麼海水是鹹的？', '第一句。Next!']]
            original = getattr(self.engine, stage)
            def blocked(value):
                self.started.set()
                if not release.wait(4):
                    raise TimeoutError()
                return original(value)
            setattr(self.engine, stage, blocked)
            try:
                await ws.send(INPUT)
                self.assertTrue(await asyncio.to_thread(self.started.wait, 1))
                await ws.send('abort')
                if stage == 'voice':
                    self.assertEqual(json.loads(await ws.recv())['type'], 'stt')
                    self.assertEqual(json.loads(await ws.recv())['type'], 'emotion')
                self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})
                for _ in range(2):
                    self.assertEqual(await self.send(ws), [
                        {'type':'error','text':lab.BUSY}, {'type':'stop'}])
                self.assertEqual(len(self.dispatch), 1 + int(stage == 'voice'))
                if stage == 'voice':
                    self.assertEqual(self.dispatch[1][1], expected)
                self.assertEqual(len(list(self.engine.directory.iterdir())), 2)
            finally:
                release.set()
            async with asyncio.timeout(1):
                while self.engine.asr_job.busy() or self.engine.tts_job.busy():
                    await asyncio.sleep(.001)
            setattr(self.engine, stage, original)
            events = await self.send(ws)
            self.assertEqual(events.count(AUDIO), 2)
            self.assertEqual(len(self.dispatch), 2 + int(stage == 'voice'))
            self.assertEqual(self.dispatch[-1][1], expected)
            self.assertEqual(len(list(self.engine.directory.iterdir())), 3)

    async def test_busy_recognition(self):
        await self.check_busy('recognize')

    async def test_busy_synthesis(self):
        await self.check_busy('voice')

    async def test_cancel_queued(self):
        gate = lab.Inference()
        calls = []
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(1) as pool:
            release = threading.Event()
            pool.submit(release.wait, 3)
            try:
                with patch.object(loop, 'run_in_executor',
                                  lambda _, fn: asyncio.wrap_future(pool.submit(fn))):
                    task = asyncio.create_task(gate.run(calls.append, 'stale'))
                    await asyncio.sleep(0)
                    self.assertTrue(gate.busy())
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    self.assertTrue(gate.busy())
            finally:
                release.set()
        async with asyncio.timeout(1):
            while gate.busy():
                await asyncio.sleep(.001)
        self.assertEqual(calls, [])
        await gate.run(calls.append, 'new')
        self.assertEqual(calls, ['new'])

    async def test_timeout(self):
        async with self.server(), self.connect() as ws:
            self.mode = 'block'
            with patch.object(lab, 'TIMEOUT', .3):
                events = await self.send(ws)
            self.assertEqual(events[-2]['type'], 'error')
            self.assertTrue(self.interrupted.is_set())
            self.mode = 'ok'
            self.assertEqual((await self.send(ws))[0]['type'], 'stt')
            self.assertEqual(self.dispatch[-1][1], [])


if __name__ == '__main__':
    unittest.main()
