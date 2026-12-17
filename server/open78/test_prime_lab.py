"""Fake local voice + GPT, exercising real loopback WebSockets and quotas."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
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
        self.ready = threading.Event()
        self.released = threading.Event()
        self.warm = []
        self.enterContext(patch.object(lab.b.app_server, 'chunks', self.chunks))

    def chunks(self, question, history, *, model, prefix, cancel, on_emotion, mark=None):
        if mark:
            mark('ready')
        if isinstance(question, Future):
            self.warm.append((question, cancel))
            self.ready.set()
            try:
                question = question.result(2)
            finally:
                self.released.set()
            cancel.check()
        if mark:
            mark('submit')
        self.dispatch.append((question, history, model, prefix))
        if self.mode == 'fail':
            raise RuntimeError(SECRET)
        on_emotion('happy')
        if mark and self.mode != 'no_delta':
            mark('delta')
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
    async def server(self, mode='serve', *, overlap=False, resident=False):
        self.engine = lab.Lab(self.root, mode, self.transcribe, self.voice,
                              self.log.append, overlap=overlap, resident=resident)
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

    def test_cli_smoke_without_models(self):
        # -S removes third-party modules. Reach the ASR boundary, then fail closed.
        for overlap, resident in [('0', '0'), ('1', '0'), ('1', '1')]:
            env = dict(HOME=str(self.root), TMPDIR=str(self.root), PATH=str(self.root),
                       PRIME_LAB_ENABLE='1', PRIME_TEST_EPHEMERAL_PORT='1',
                       PRIME_OVERLAP=overlap, PRIME_RESIDENT=resident)
            result = subprocess.run(
                [sys.executable, '-IBS', str(Path(lab.__file__).resolve()), '--selftest'],
                cwd=self.root, env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout.splitlines(), ['ASR_LOAD', 'STOPPED ModuleNotFoundError'])
            self.assertEqual(result.stderr, '')
            self.assertFalse((self.root / '.prime-usage').exists())

    def test_resident_options(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(lab.use_resident('serve', True))
            for mode in ('serve', 'selftest'):
                os.environ['PRIME_RESIDENT'] = '1'
                self.assertTrue(lab.use_resident(mode, True))
                with self.assertRaises(ValueError):
                    lab.use_resident(mode, False)
                with self.assertRaises(ValueError):
                    lab.use_resident('preflight', True)
                os.environ['PRIME_RESIDENT'] = '2'
                with self.assertRaises(ValueError):
                    lab.use_resident(mode, True)

    def fake_residents(self, prepare=None):
        pool = []
        outer = self
        class Fake:
            def __init__(self):
                self.trace = []
                self.closed = threading.Event()
                pool.append(self)
            def prepare(self):
                self.trace.append('prepare')
                outer.started.set()
                if prepare:
                    prepare(self)
            def close(self):
                self.trace.append('close')
                self.closed.set()
            def chunks(self, *args, **kwargs):
                self.trace.append('turn')
                return outer.chunks(*args, **kwargs)
        self.enterContext(patch.object(lab, 'new_resident', Fake))
        return pool

    async def test_resident_timing(self):
        pool = self.fake_residents(lambda _: threading.Event().wait(.05))
        async with self.server('selftest', overlap=True, resident=True):
            await lab.check(self.port, self.token, self.log.append,
                            self.engine.times, self.engine.prepared)
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0].trace, ['prepare', 'turn', 'turn', 'close'])
        self.assertEqual(len(self.warm), 2)
        self.assertEqual(len(self.dispatch), 2)
        self.assertEqual(self.dispatch[1][1], [[self.dispatch[0][0], '第一句。Next!']])
        fields = dict(p.split('=') for p in self.log[0].split()[1:])
        self.assertGreaterEqual(int(fields['PREP_MS']), 35)
        self.assertGreaterEqual(int(fields['COLD_MS']),
                                int(fields['PREP_MS']) + int(fields['FIRST_PCM_MS']) - 1)
        self.assertNotIn('COLD_MS', self.log[1])
        self.assertNotIn('海水', repr(self.log))

    async def test_resident_reconnect(self):
        pool = self.fake_residents()
        for _ in range(2):
            async with self.server(overlap=True, resident=True), self.connect() as ws:
                for _ in range(2):
                    self.assertEqual((await self.send(ws)).count(AUDIO), 2)
                self.assertEqual(self.dispatch[-2][1], [])
            self.assertEqual(pool[-1].trace, ['prepare', 'turn', 'turn', 'close'])
        async with self.server(overlap=True, resident=True), self.connect() as ws:
            self.assertEqual((await self.send(ws))[0]['text'], lab.LIMIT)
        self.assertEqual(len(pool), 2)
        self.assertEqual(len(self.dispatch), 4)

    async def test_resident_disconnect_during_setup(self):
        pool = self.fake_residents(lambda r: r.closed.wait(3))
        async with self.server(overlap=True, resident=True):
            async with self.connect() as ws:
                self.assertTrue(await asyncio.to_thread(self.started.wait, 1))
            self.assertTrue(await asyncio.to_thread(pool[0].closed.wait, 1))
        self.assertEqual(pool[0].trace, ['prepare', 'close'])
        self.assertFalse(self.dispatch)
        self.assertFalse(list(self.engine.directory.iterdir()))

    async def test_resident_setup_failure(self):
        def fail(_):
            raise RuntimeError(SECRET)
        pool = self.fake_residents(fail)
        async with self.server('selftest', overlap=True, resident=True):
            with self.assertRaises(ExceptionGroup):
                await lab.check(self.port, self.token, self.log.append,
                                self.engine.times, self.engine.prepared)
        self.assertEqual(pool[0].trace, ['prepare', 'close'])
        self.assertFalse(self.dispatch)
        self.assertFalse(self.log)
        self.assertFalse(list(self.engine.directory.iterdir()))

    async def test_resident_abort_before_transcript(self):
        pool = self.fake_residents()
        async with self.server(overlap=True, resident=True), self.connect() as ws:
            try:
                await self.in_parallel(ws)
                await ws.send('abort')
                self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})
                self.assertTrue(await asyncio.to_thread(self.released.wait, 1))
                self.assertTrue(self.warm[0][0].cancelled())
                self.assertTrue(self.warm[0][1].cancelled)
                self.assertFalse(self.dispatch)
            finally:
                self.gate.set()
        self.assertEqual(pool[0].trace, ['prepare', 'turn', 'close'])

    async def test_resident_abort(self):
        pool = self.fake_residents()
        async with self.server(overlap=True, resident=True), self.connect() as ws:
            self.mode = 'block'
            await ws.send(INPUT)
            while await ws.recv() != AUDIO:
                pass
            self.assertTrue(await asyncio.to_thread(self.started.wait, 1))
            await ws.send('abort')
            self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})
            self.assertTrue(self.interrupted.is_set())
            self.mode = 'ok'
            self.assertEqual((await self.send(ws)).count(AUDIO), 2)
            self.assertEqual(self.dispatch[-1][1], [])
        self.assertEqual(pool[0].trace, ['prepare', 'turn', 'turn', 'close'])

    def test_options(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(lab.options('serve'), (False, lab.PORT))
            os.environ['PRIME_OVERLAP'] = '1'
            self.assertEqual(lab.options('preflight'), (False, lab.PORT))
            self.assertEqual(lab.options('serve'), (True, lab.PORT))
            os.environ['PRIME_TEST_EPHEMERAL_PORT'] = '1'
            self.assertEqual(lab.options('selftest'), (True, 0))
            for mode in ('preflight', 'serve'):
                with self.assertRaises(ValueError):
                    lab.options(mode)
            for key in ('PRIME_OVERLAP', 'PRIME_TEST_EPHEMERAL_PORT'):
                with patch.dict(os.environ, {key:'2'}), self.assertRaises(ValueError):
                    lab.options('selftest')

    def hold_asr(self, raw):
        self.started.set()
        if not self.gate.wait(3):
            raise TimeoutError()
        return self.transcribe(raw)

    async def in_parallel(self, ws, raw=INPUT):
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.engine.recognize = self.hold_asr
        await ws.send(raw)
        self.assertTrue(await asyncio.to_thread(self.started.wait, 1))
        self.assertTrue(await asyncio.to_thread(self.ready.wait, 1))
        self.assertFalse(self.dispatch)
        self.assertFalse(self.warm[0][0].done())

    async def test_overlapped_history(self):
        async with self.server(overlap=True), self.connect() as ws:
            await self.in_parallel(ws)
            self.gate.set()
            events = [await ws.recv() for _ in range(7)]
            self.assertEqual(json.loads(events[0]), {'type':'stt', 'text':'問句'})
            self.assertEqual(events[3], AUDIO)
            self.assertEqual(json.loads(events[-1]), {'type':'stop'})
            self.assertEqual(self.dispatch[0][:2], ('問句', []))
            for _ in range(3):
                self.assertEqual((await self.send(ws)).count(AUDIO), 2)
            self.assertEqual(self.dispatch[-1][1], [['問句','第一句。Next!']]*3)
            self.assertEqual((await self.send(ws))[0]['text'], lab.LIMIT)
            self.assertEqual(len(self.warm), 4)

    async def test_parallel_failed_transcript(self):
        async with self.server('selftest', overlap=True), self.connect() as ws:
            await self.in_parallel(ws, lab.sample('tw'))
            self.transcribe = lambda _: '錯誤問題'
            self.gate.set()
            self.assertEqual(json.loads(await ws.recv()), {'type':'error','text':lab.b.ERROR})
            self.assertEqual(json.loads(await ws.recv()), {'type':'stop'})
            self.assertTrue(await asyncio.to_thread(self.released.wait, 1))
            self.assertTrue(self.warm[0][0].cancelled())
            self.assertTrue(self.warm[0][1].cancelled)
            self.assertFalse(self.dispatch)

    async def test_parallel_abort(self):
        async with self.server(overlap=True), self.connect() as ws:
            await self.in_parallel(ws)
            try:
                await ws.send('abort')
                self.assertEqual(json.loads(await ws.recv()), {'type':'stop','aborted':True})
                self.assertTrue(await asyncio.to_thread(self.released.wait, 1))
                self.assertTrue(self.warm[0][0].cancelled())
                self.assertTrue(self.warm[0][1].cancelled)
                self.assertEqual((await self.send(ws))[0]['text'], lab.BUSY)
                self.assertFalse(self.dispatch)
                self.assertEqual(len(self.warm), 1)
            finally:
                self.gate.set()

    async def test_parallel_failed_stt(self):
        send = lab.b.send
        async def reject(ws, kind, **fields):
            if kind == 'stt':
                self.assertFalse(self.warm[0][0].done())
                raise OSError(SECRET)
            await send(ws, kind, **fields)
        async with self.server(overlap=True), self.connect() as ws:
            with patch.object(lab.b, 'send', reject):
                await self.in_parallel(ws)
                self.gate.set()
                self.assertEqual(json.loads(await ws.recv()), {'type':'error','text':lab.b.ERROR})
                self.assertEqual(json.loads(await ws.recv()), {'type':'stop'})
                self.assertTrue(await asyncio.to_thread(self.released.wait, 1))
                self.assertTrue(self.warm[0][0].cancelled())
                self.assertTrue(self.warm[0][1].cancelled)
                self.assertFalse(self.dispatch)

    async def test_parallel_asr_timeout(self):
        async with self.server(overlap=True), self.connect() as ws:
            try:
                with patch.object(lab, 'TIMEOUT', .3):
                    await self.in_parallel(ws)
                    self.assertEqual(json.loads(await ws.recv()), {'type':'error','text':lab.b.ERROR})
                    self.assertEqual(json.loads(await ws.recv()), {'type':'stop'})
                    self.assertTrue(await asyncio.to_thread(self.released.wait, 1))
                    self.assertTrue(self.warm[0][0].cancelled())
                    self.assertTrue(self.warm[0][1].cancelled)
                    self.assertFalse(self.dispatch)
            finally:
                self.gate.set()

    async def test_overlapped_measurements(self):
        async with self.server('preflight', overlap=True):
            await lab.check(self.port, self.token, self.log.append)
        self.assertFalse(self.warm)
        self.assertFalse(self.dispatch)
        self.log.clear()
        async with self.server('selftest', overlap=True):
            await lab.check(self.port, self.token, self.log.append, self.engine.times)
        self.assertEqual(len(self.warm), 2)
        self.assertEqual(len(self.log), 2)
        for line in self.log:
            fields = dict(p.split('=') for p in line.split()[1:])
            values = [int(fields[k + '_MS']) for k in
                      ('READY','SUBMIT','DELTA','PHRASE','SYNTH','FIRST_PCM','TOTAL')]
            self.assertEqual(values, sorted(values))
            self.assertGreaterEqual(min(values), 0)
            self.assertNotIn('海水', line)
            self.assertNotIn('sky', line)

    async def test_sequential_measurements(self):
        self.mode = 'no_delta'
        async with self.server('selftest'):
            await lab.check(self.port, self.token, self.log.append, self.engine.times)
        self.assertFalse(self.warm)
        self.assertEqual(len(self.log), 2)
        for line in self.log:
            self.assertIn(' DELTA_MS=NA ', line)
            self.assertNotIn('READY_MS=NA', line)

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
