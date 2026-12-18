"""Offline Passport protocol tests using real Opus and fake inference."""
import asyncio
from contextlib import asynccontextmanager
import os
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
import passport_prime as p
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosedError, ConnectionClosedOK

b, lab = p.b, p.lab


class Cases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token = secrets.token_hex(32)
        self.headers = {'Authorization': 'Bearer ' + self.token, 'Protocol-Version': '1'}
        self.calls = []
        self.fail_model = False
        self.enterContext(patch.object(b.app_server, 'chunks', self.chunks))
        self.voice = lab.sample('tw')
        with p.codec(16000, encode=True) as encode:
            self.frames = list(p.packets(self.voice, 16000, encode))

    def chunks(self, question, history, *, model, prefix, cancel, on_emotion):
        self.calls.append((question, history, model))
        if self.fail_model:
            raise RuntimeError('must not leak')
        on_emotion('happy')
        yield '測試。'

    @asynccontextmanager
    async def service(self, *, preflight=False, resident=False):
        questions = iter(['為什麼海水是鹹的？', 'Why is the sky blue?'] if preflight else ['問題'] * 5)
        self.engine = p.Gateway(self.root, 'preflight' if preflight else 'serve',
                                lambda raw: next(questions), lambda text: self.voice,
                                overlap=resident, resident=resident)
        async with p.listener(self.engine, self.token, 0) as server, asyncio.timeout(15):
            self.port = server.sockets[0].getsockname()[1]
            self.url = f'ws://127.0.0.1:{self.port}{p.PATH}'
            yield

    @asynccontextmanager
    async def device(self, *, resident=False):
        async with self.service(resident=resident):
            async with connect(self.url, proxy=None, additional_headers=self.headers) as ws:
                await b.send(ws, 'hello', version=1, transport='websocket', audio_params=b.AUDIO)
                hello = b.parse(await ws.recv())
                self.assertEqual(hello['audio_params'], {**b.AUDIO, 'sample_rate': 24000})
                self.sid = hello['session_id']
                yield ws

    async def speak(self, ws, mode='manual'):
        await b.send(ws, 'listen', session_id=self.sid, state='start', mode=mode)
        for frame in self.frames:
            await ws.send(frame)
        if mode == 'manual':
            await b.send(ws, 'listen', session_id=self.sid, state='stop')
        else:
            with p.codec(16000, encode=True) as encode:
                for _ in range(18):
                    await ws.send(encode(bytes(1920)))

    async def answer(self, ws):
        self.assertEqual(b.parse(await ws.recv())['type'], 'stt')
        self.assertEqual(b.parse(await ws.recv())['state'], 'start')
        self.assertEqual(b.parse(await ws.recv())['emotion'], 'happy')
        self.assertEqual(b.parse(await ws.recv())['text'], '測試。')
        n = 0
        with p.codec(24000) as decode:
            while isinstance(frame := await ws.recv(), bytes):
                self.assertEqual(len(decode(frame)), 2880)
                n += 1
        self.assertEqual(n, (len(self.voice)//2 + 159 + 959)//960)
        self.assertEqual(b.parse(frame)['state'], 'stop')

    async def test_preflight(self):
        results = []
        async with self.service(preflight=True):
            await p.check(self.port, self.token, results.append)
        self.assertEqual(len(results), 2)
        self.assertFalse(self.calls)
        self.assertFalse((self.root / '.prime-usage').exists())

    async def test_auth(self):
        async with self.service():
            for extra, h, origin in [
                ('', {}, None), ('', {**self.headers, 'Protocol-Version':'2'}, None),
                ('', self.headers, 'https://example.invalid'), ('?extra', self.headers, None),
                ('', list(self.headers.items()) * 2, None)]:
                with self.assertRaises(InvalidStatus) as status:
                    await connect(self.url+extra, proxy=None, additional_headers=h, origin=origin)
                self.assertEqual(status.exception.response.status_code, 401)

    async def test_hello_and_wake_before_slow_preparation(self):
        preparing = threading.Event()
        released = threading.Event()

        class Slow:
            def prepare(self):
                preparing.set()
                if not released.wait(4):
                    raise TimeoutError

            def close(self):
                released.set()

        with patch.object(lab, 'new_resident', Slow):
            async with asyncio.timeout(2), self.device(resident=True) as ws:
                self.assertTrue(await asyncio.to_thread(preparing.wait, 1))
                await b.send(ws, 'listen', session_id=self.sid, state='detect')
                self.assertEqual(b.parse(await ws.recv())['state'], 'start')
                self.assertEqual(b.parse(await ws.recv())['state'], 'stop')
                self.assertFalse(released.is_set())
        self.assertTrue(released.is_set())

    async def test_auto_manual_history(self):
        async with self.device() as ws:
            for mode in ('auto', 'manual'):
                await self.speak(ws, mode)
                await self.answer(ws)
        self.assertEqual(self.calls, [('問題', [], 'gpt-6.1-terra'),
                                      ('問題', [['問題', '測試。']], 'gpt-6.1-terra')])

    async def test_resident_overlap(self):
        events = []
        case = self

        class Runner:
            def prepare(self):
                events.append('prepare')

            def chunks(self, future, history, **options):
                events.append('chunks')
                yield from case.chunks(future.result(timeout=2), history, **options)

            def close(self):
                events.append('close')

        with patch.object(lab, 'new_resident', Runner):
            async with self.device(resident=True) as ws:
                await self.speak(ws)
                await self.answer(ws)
        self.assertEqual(events, ['prepare', 'chunks', 'close'])
        self.assertEqual(self.calls, [('問題', [], 'gpt-6.1-terra')])

    async def test_abort_then_recover(self):
        async with self.device() as ws:
            await self.speak(ws)
            for _ in range(4):
                await ws.recv()
            self.assertIsInstance(await ws.recv(), bytes)
            await b.send(ws, 'abort', session_id=self.sid)
            self.assertEqual(b.parse(await asyncio.wait_for(ws.recv(), 1))['state'], 'stop')
            await self.speak(ws)
            await self.answer(ws)
        self.assertEqual(self.calls[-1][1], [])

    async def test_failure_then_limit(self):
        self.fail_model = True
        async with self.device() as ws:
            for i in range(5):
                await self.speak(ws)
                if i < 4:
                    self.assertEqual(b.parse(await ws.recv())['type'], 'stt')
                self.assertEqual(b.parse(await ws.recv())['state'], 'start')
                self.assertEqual(b.parse(await ws.recv())['text'], b.ERROR if i < 4 else lab.LIMIT)
                self.assertEqual(b.parse(await ws.recv())['state'], 'stop')
        self.assertEqual(len(self.calls), 4)

    async def test_invalid_audio(self):
        async with self.device() as ws:
            self.frames = [bytes.fromhex('f8fffe')] * 10  # 20 ms Opus
            await self.speak(ws)
            self.assertEqual(b.parse(await ws.recv())['state'], 'start')
            self.assertEqual(b.parse(await ws.recv())['text'], b.ERROR)
            self.assertEqual(b.parse(await ws.recv())['state'], 'stop')
        self.assertFalse(self.calls)

    async def test_auto_silence_no_tts_loop(self):
        async with self.device() as ws:
            await b.send(ws, 'listen', session_id=self.sid, state='start', mode='auto')
            with p.codec(16000, encode=True) as encode:
                for _ in range(200):
                    await ws.send(encode(bytes(1920)))
            with self.assertRaises(ConnectionClosedOK):
                await ws.recv()
        self.assertFalse(self.calls)
        self.assertFalse((self.root / '.prime-usage').exists())

    async def test_auto_timeout_no_tts_loop(self):
        with patch.object(p, 'CAPTURE_TIMEOUT', 0.1):
            async with self.device() as ws:
                await b.send(ws, 'listen', session_id=self.sid, state='start', mode='auto')
                with self.assertRaises(ConnectionClosedOK):
                    await ws.recv()
        self.assertFalse(self.calls)

    async def test_auto_model_failure_closes(self):
        self.fail_model = True
        async with self.device() as ws:
            await self.speak(ws, 'auto')
            self.assertEqual(b.parse(await ws.recv())['type'], 'stt')
            self.assertEqual(b.parse(await ws.recv())['state'], 'start')
            self.assertEqual(b.parse(await ws.recv())['text'], b.ERROR)
            with self.assertRaises(ConnectionClosedOK):
                await ws.recv()
        self.assertEqual(len(self.calls), 1)

    async def test_wake_and_bad_session(self):
        async with self.device() as ws:
            await ws.send(self.frames[0])
            await b.send(ws, 'listen', session_id=self.sid, state='detect', text='wake')
            self.assertEqual(b.parse(await ws.recv())['state'], 'start')
            self.assertEqual(b.parse(await ws.recv())['state'], 'stop')
            await b.send(ws, 'listen', session_id='wrong', state='start', mode='manual')
            with self.assertRaises(ConnectionClosedError):
                await ws.recv()
        self.assertFalse(self.calls)

    async def test_no_opt_in(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(lab, 'private'), patch.object(lab, 'load_asr') as load:
            with self.assertRaises(ValueError):
                await p.main('serve', print)
            load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
