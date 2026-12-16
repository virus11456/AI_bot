"""Offline only. Fake HTTPS, ASR and GPT, real local WebSockets and libopus."""
import asyncio
import base64
from contextlib import asynccontextmanager, suppress
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import ssl
import sys
import unittest
from unittest.mock import patch

if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1].endswith('.whl'):
    sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import byteplus_tts as bp
import bridge as b
from websockets.asyncio import server
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

CONFIG = dict(type='config', voice='zh_female_wanwanxiaohe_moon_bigtts',
              sampleRate=24000, frameDuration=60)
SAMPLE = b'\xe8\x03\x18\xfc' * 720
END = b'{"code":20000000,"data":null}\n'


def audio(buf):
    return json.dumps(dict(code=0, data=base64.b64encode(buf).decode())).encode() + b'\n'


class FakeHTTPS:
    def __init__(self, host, *, context, timeout):
        assert host == 'voice.ap-southeast-1.bytepluses.com' and timeout <= 10
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        self.sock = None

    def connect(self):
        pass

    def request(self, method, path, body, headers):
        assert method == 'POST' and path == '/api/v3/tts/unidirectional'
        assert headers == {'X-Api-Key': 'fixture', 'X-Api-App-Key': 'aGjiRDfUWi',
                           'Content-Type': 'application/json', 'X-Api-Resource-Id': 'seed-tts-1.0'}
        data = json.loads(body)
        text = data['req_params']['text']
        assert data['req_params'] == dict(text=text, speaker=CONFIG['voice'],
                                          audio_params=dict(format='pcm', sample_rate=24000))
        self.calls.append(text)

    def getresponse(self):
        result = BytesIO(self.body)
        result.status = self.status
        return result

    def close(self):
        pass


def address(s):
    return 'ws://127.0.0.1:' + str(s.sockets[0].getsockname()[1])


class TestSpeech(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FakeHTTPS.calls = []
        FakeHTTPS.status = 200
        FakeHTTPS.body = audio(SAMPLE[:921]) + audio(SAMPLE[921:] + SAMPLE[:2]) + END
        self.enterContext(patch.object(bp.http.client, 'HTTPSConnection', FakeHTTPS))
        self.token = secrets.token_hex(32)
        self.device = secrets.token_hex(32)
        self.env = dict(OPEN78_BYTEPLUS_ENABLE='1', OPEN78_TTS_TOKEN=self.token,
                        BYTEPLUS_TTS_API_KEY='fixture')

    def test_opt_in(self):
        for invalid in [dict(OPEN78_BYTEPLUS_ENABLE='0'), dict(OPEN78_TTS_TOKEN=''),
                        dict(BYTEPLUS_TTS_API_KEY='x\r\n'), dict(OPEN78_ENABLE_TTS='1'),
                        dict(VOLCENGINE_TTS_API_KEY='unused'),dict(OPEN78_CONFIRM_ONE_TTS='1')]:
            with patch.dict(os.environ, self.env | invalid, clear=True), self.assertRaises(ValueError):
                bp.credentials(False)
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(bp.credentials(False), ('fixture', self.token))
        with patch.dict(os.environ, self.env, clear=True), self.assertRaises(ValueError):
            bp.credentials(True)
        with patch.dict(os.environ, self.env, clear=True), self.assertRaises(ValueError):
            b.tts_bearer(self.token)
        with patch.dict(os.environ, {'OPEN78_BYTEPLUS_ENABLE':'1'}, clear=True), self.assertRaises(ValueError):
            b.tts_bearer(self.device)

    async def test_invalid(self):
        for status, body in [(302, audio(SAMPLE)+END), (200, b'{"code":1}\n'),
                             (200, audio(SAMPLE)), (200, audio(bytes(2880))+END),
                             (200, audio(SAMPLE[:-1])+END), (200, b'{"code":0,"data":"%"}\n')]:
            FakeHTTPS.status, FakeHTTPS.body = status, body
            FakeHTTPS.calls.clear()
            with self.assertRaises(ValueError):
                async for _ in bp.packets('Hi', 'fixture', bytes):
                    pass
            self.assertEqual(FakeHTTPS.calls, ['Hi'])

    async def test_bearer_and_voice(self):
        async with bp.listener('fixture', self.token, 0) as srv:
            for bad in [None, self.device]:
                headers = {} if bad is None else {'Authorization':'Bearer '+bad}
                with self.assertRaises(InvalidStatus) as exc:
                    async with connect(address(srv), proxy=None, subprotocols=[bp.PROTO],
                                       additional_headers=headers):
                        self.fail()
                self.assertEqual(exc.exception.response.status_code, 401)
            async with connect(address(srv), proxy=None, subprotocols=[bp.PROTO],
                               additional_headers={'Authorization':'Bearer '+self.token}) as ws:
                await ws.send(json.dumps(dict(CONFIG, voice='other')))
                await asyncio.wait_for(ws.wait_closed(), 2)
                self.assertEqual(ws.close_code, 1011)
        self.assertFalse(FakeHTTPS.calls)

    async def test_sentence_limit(self):
        from test_bridge import Wire
        for n in [31, 32]:
            FakeHTTPS.calls.clear()
            ws = Wire()
            ws.put(CONFIG)
            ws.put(dict(type='start'))
            for _ in range(n):
                ws.put(dict(type='text', text='Hi!'))
            ws.put(dict(type='finish'))
            if n == 31:
                await bp.turn(ws, 'fixture')
                self.assertEqual(ws.sent[-1], dict(type='tts', state='stop'))
            else:
                with self.assertRaises(ValueError):
                    await bp.turn(ws, 'fixture')
            self.assertEqual(len(FakeHTTPS.calls), 31)

    async def test_reader_drains_while_audio_waits(self):
        from test_bridge import Wire
        device, speech = Wire(), Wire()
        speech.sentence_drained = asyncio.Event()
        speech.sentence_drained.set()
        done, finished = asyncio.Event(), asyncio.Event()
        loop = asyncio.get_running_loop()

        def chunks(*args, **kwargs):
            yield 'Hi!Next!'
            loop.call_soon_threadsafe(done.set)

        cancel = b.stream.Cancellation()
        with patch.object(b.app_server, 'chunks', chunks):
            task = asyncio.create_task(b.generate('q', [], cancel, speech, finished, device, 's'))
            try:
                await asyncio.wait_for(done.wait(), 2)
                self.assertEqual(speech.sent, [dict(type='text', text='Hi!')])
                self.assertFalse(finished.is_set())
                speech.sentence_drained.set()
                self.assertEqual(await asyncio.wait_for(task, 2), 'Hi!Next!')
                self.assertTrue(finished.is_set())
                self.assertEqual(speech.sent[-2:], [dict(type='text', text='Next!'), dict(type='finish')])
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_bridge(self):
        self.assertEqual(b.BYTEPLUS, 'ws://127.0.0.1:8085')
        serve = server.serve
        ready = asyncio.get_running_loop().create_future()
        history = []

        def generate(question, previous, *, on_emotion, **kw):
            history.append(previous)
            on_emotion('happy')
            yield '您好！Hello!'

        async def asr(ws):
            assert 'Authorization' not in ws.request.headers
            await ws.recv()
            assert await ws.recv() == b'mic'
            await ws.recv()
            await b.send(ws,'text',text='Hi')

        @asynccontextmanager
        async def device(fn, h, port, **kw):
            assert (h,port) == ('127.0.0.1',8084)
            async with serve(fn,h,0,**kw) as ws:
                ready.set_result(address(ws)+'/xiaozhi/v1/')
                yield ws

        env = dict(SPROUT_OPEN78_ENABLE='1', SPROUT_OPEN78_TOKEN=self.device,
                   OPEN78_BYTEPLUS_ENABLE='1', OPEN78_TTS_TOKEN=self.token)
        if 'OPEN78_LIBOPUS' in os.environ:
            env['OPEN78_LIBOPUS'] = os.environ['OPEN78_LIBOPUS']
        async with asyncio.timeout(10), serve(asr, '127.0.0.1', 0) as a, bp.listener('fixture', self.token, 0) as t:
            with patch.object(b,'ASR',address(a)), patch.object(b,'BYTEPLUS',address(t)), \
                    patch.object(server,'serve',device), patch.object(b.app_server,'chunks',generate), \
                    patch.dict(os.environ,env,clear=True):
                task = asyncio.create_task(b.main())
                try:
                    headers = {'Authorization':'Bearer '+self.device, 'Protocol-Version':'1'}
                    async with connect(await ready, proxy=None, additional_headers=headers) as ws:
                        await b.send(ws,'hello', version=1, transport='websocket', audio_params=b.AUDIO)
                        sid = json.loads(await ws.recv())['session_id']
                        for abort in (True, False):
                            if abort:
                                good = FakeHTTPS.body
                                FakeHTTPS.body = audio(SAMPLE*32) + END
                            else:
                                FakeHTTPS.body = good
                            await b.send(ws,'listen',state='start',mode='manual',session_id=sid)
                            await ws.send(b'mic')
                            await b.send(ws,'listen',state='stop',session_id=sid)
                            seen = []
                            while True:
                                raw = await ws.recv()
                                if isinstance(raw, bytes):
                                    self.assertTrue(0 < len(raw) <= 4096)
                                    seen.append('opus')
                                    if abort:
                                        await b.send(ws,'abort',session_id=sid)
                                    continue
                                msg = json.loads(raw)
                                self.assertEqual(msg['session_id'],sid)
                                seen.append(msg.get('text',msg.get('state',msg['type'])))
                                if seen[-1] == 'stop':
                                    break
                            want = ['Hi','start','llm','您好！','opus']
                            if not abort:
                                want.extend(['opus','Hello!','opus','opus'])
                            self.assertEqual(seen, want+['stop'])
                    self.assertEqual(history,[[],[]])
                    self.assertEqual(FakeHTTPS.calls,['您好！','您好！','Hello!'])
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task


if __name__ == '__main__':
    if not __debug__ or not os.geteuid():
        sys.exit('Run non-root without -O')
    unittest.main()
