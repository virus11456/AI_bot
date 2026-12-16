"""Local queues only. No actual CLI, bearer, socket, recording or TTS service."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge as b


def decode(raw):
    return raw if isinstance(raw, bytes) else json.loads(raw)


class Wire:
    def __init__(self):
        self.q = asyncio.Queue()
        self.sent = []

    def put(self, item):
        self.q.put_nowait(json.dumps(item) if isinstance(item, dict) else item)

    async def recv(self):
        data = await self.q.get()
        if data is None:
            raise EOFError
        return data

    async def send(self, raw):
        self.sent.append(decode(raw))


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.device = Wire()
        self.calls = []
        self.peers = []
        self.closed = []
        self.mode = 'ok'
        self.blocked = threading.Event()
        self.killed = threading.Event()
        self.enterContext(patch.object(b.app_server, 'chunks', self.chunks))
        self.device.put(dict(type='hello', version=1, transport='websocket', audio_params=b.AUDIO))
        self.job = asyncio.create_task(b.session(self.device, self.connect))
        await self.until(lambda: self.device.sent)
        self.sid = self.device.sent.pop()['session_id']

    async def asyncTearDown(self):
        if not self.job.done():
            self.device.put(None)
        with self.assertRaises(EOFError):
            await self.job
        self.assertEqual(self.closed, self.peers)

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                if self.job.done():
                    await self.job
                await asyncio.sleep(.001)

    def chunks(self, text, history, *, model, prefix, cancel, on_emotion=None):
        self.calls.append((text, history, model, prefix))
        if self.mode == 'fail':
            raise RuntimeError('sensitive fixture')
        on_emotion('happy')
        yield '第一'
        yield '句。'
        if self.mode == 'block':
            with cancel.interrupt_with(self.killed.set):
                self.blocked.set()
                self.killed.wait(2)
            cancel.check()
        yield 'Next!'

    @asynccontextmanager
    async def connect(self, url):
        peer = Wire()
        self.peers.append((url, peer))
        mode = self.mode

        async def send(raw):
            await Wire.send(peer, raw)
            m = decode(raw)
            if url == b.ASR:
                if isinstance(m, bytes) and mode == 'auto' or isinstance(m, dict) and m['state'] == 'stop':
                    reply = dict(type='text', text='Hi')
                    if mode == 'private':
                        reply.update(url='https://private.invalid/')
                    peer.put(reply)
            elif m['type'] == 'start':
                peer.put(dict(type='tts', state='start'))
            elif m['type'] == 'text':
                peer.put(dict(type='tts', state='sentence_start', text=m['text']))
                if not (mode == 'silent' and m['text'] == 'Next!'):
                    peer.put(b'frame')
                peer.put(dict(type='tts', state='sentence_end', text=m['text']))
            elif m['type'] == 'finish':
                peer.put(dict(type='tts', state='stop'))
        peer.send = send
        try:
            yield peer
        finally:
            self.closed.append((url, peer))

    def event(self, kind, **kw):
        self.device.put(dict(type=kind, session_id=self.sid, **kw))

    def begin(self, mode='ok'):
        self.mode = mode
        self.device.sent.clear()
        self.event('listen', state='start', mode='auto' if mode == 'auto' else 'manual')
        self.device.put(b'input')
        if mode != 'auto':
            self.event('listen', state='stop')

    async def stopped(self):
        await self.until(lambda: self.device.sent and isinstance(self.device.sent[-1], dict)
                         and self.device.sent[-1].get('state') == 'stop')
        return [x['text'] for x in self.device.sent if isinstance(x, dict) and 'text' in x]

    async def test_turns(self):
        for _ in range(6):
            self.begin()
            self.assertEqual(await self.stopped(), ['Hi','第一句。','Next!'])
            self.assertEqual(self.device.sent.count(b'frame'), 2)
            (a, asr), (t, tts) = self.peers[-2:]
            self.assertEqual([a,t], ['ws://127.0.0.1:8082','ws://127.0.0.1:8083'])
            self.assertEqual(asr.sent, [dict(type='listen',state='start',mode='manual'),
                                        b'input',dict(type='listen',state='stop')])
            self.assertEqual(tts.sent, [
                dict(type='config', voice='zh_female_wanwanxiaohe_moon_bigtts', sampleRate=24000, frameDuration=60),
                dict(type='start'),dict(type='text',text='第一句。'),dict(type='text',text='Next!'),dict(type='finish')])
        self.assertEqual(len(self.calls), 6)
        for i,(q,h,m,p) in enumerate(self.calls):
            self.assertEqual((q,h,m), ('Hi',[['Hi','第一句。Next!']]*min(4,i),'gpt-6.1-terra'))
            self.assertIn('Do not impose a predetermined political conclusion.',p)

    async def test_detect_auto(self):
        self.device.put(b'preroll')
        self.event('listen', state='detect', text='wake')
        self.event('mcp', payload={})
        self.device.put(b'more preroll')
        self.assertEqual(await self.stopped(), [])
        self.assertFalse(self.peers)
        self.begin('auto')
        self.assertEqual(await self.stopped(), ['Hi','第一句。','Next!'])
        self.assertEqual(self.peers[0][1].sent,[dict(type='listen',state='start',mode='auto'),b'input'])
        self.assertEqual(len(self.calls),1)

    async def test_failure(self):
        for mode in ['fail','silent','private']:
            self.begin(mode)
            self.assertEqual((await self.stopped())[-1], b.ERROR)
            self.assertNotIn('sensitive fixture',str(self.device.sent))
        self.begin()
        self.assertEqual(await self.stopped(), ['Hi','第一句。','Next!'])
        self.assertEqual(len(self.calls),3)
        self.assertTrue(all(not history for _,history,_,_ in self.calls))

    async def test_interrupt(self):
        self.begin('block')
        await self.until(lambda: self.blocked.is_set() and b'frame' in self.device.sent)
        self.event('abort')
        self.assertEqual(await self.stopped(), ['Hi','第一句。'])
        self.assertTrue(self.killed.is_set())
        self.begin()
        self.assertEqual(await self.stopped(), ['Hi','第一句。','Next!'])
        self.assertEqual(self.calls[-1][1],[])

    async def test_disconnect(self):
        self.begin('block')
        await self.until(self.blocked.is_set)
        self.device.put(None)
        await asyncio.wait({self.job}, timeout=2)
        self.assertTrue(self.killed.is_set())

    async def test_auth(self):
        req = SimpleNamespace(path='/xiaozhi/v1/',headers={'Protocol-Version':'1', 'Authorization':'Bearer fixture'})
        self.assertTrue(b.authorized(req,'fixture'))
        self.assertFalse(b.authorized(req,'wrong'))
        req.headers['Origin']='https://untrusted.invalid'
        self.assertFalse(b.authorized(req,'fixture'))
        del req.headers['Origin']
        req.path='/'
        self.assertFalse(b.authorized(req,'fixture'))


if __name__ == '__main__':
    unittest.main()
