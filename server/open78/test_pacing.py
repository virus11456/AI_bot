"""Replay bursts from an already buffered synthesizer. No network or real CLI."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge as b
from test_bridge import Wire, decode


class Pacing(unittest.IsolatedAsyncioTestCase):
    async def test_queued_abort_and_recovery(self):
        await self.burst(1)

    async def test_abort_during_last_frame(self):
        await self.burst(32)

    async def burst(self, cutoff):
        device = Wire()
        calls, closed = [], []
        old = [bytes([i]) for i in range(32)]

        def chunks(question, history, **options):
            calls.append((question, history))
            yield 'Old. Later.' if question == 'first' else 'New!'

        @asynccontextmanager
        async def connect(url):
            pipe = Wire()
            async def ingest(raw):
                msg = decode(raw)
                if url == b.ASR:
                    if isinstance(msg, dict) and msg['state'] == 'stop':
                        pipe.put(dict(type='text', text='first' if not calls else 'next'))
                elif msg['type'] == 'finish':
                    # The producer is done. Every packet is ready before play() wakes.
                    pipe.put(dict(type='tts', state='start'))
                    batches = [('Old.', old[:1]), ('Later.', old[1:])] if len(calls) == 1 else [('New!', [b'new'])]
                    for text, frames in batches:
                        pipe.put(dict(type='tts', state='sentence_start', text=text))
                        for frame in frames:
                            pipe.put(frame)
                        pipe.put(dict(type='tts', state='sentence_end'))
                    pipe.put(dict(type='tts', state='stop'))
            pipe.send = ingest
            try:
                yield pipe
            finally:
                closed.append(url)

        ready, stopped = asyncio.Event(), asyncio.Event()
        async def receive(raw):
            await Wire.send(device, raw)
            msg = decode(raw)
            if msg == old[cutoff - 1]:
                device.put(dict(type='abort', session_id=sid))
            elif isinstance(msg, dict):
                if msg['type'] == 'hello':
                    ready.set()
                if msg.get('state') == 'stop':
                    stopped.set()

        device.send = receive
        device.put(dict(type='hello', version=1, transport='websocket', audio_params=b.AUDIO))
        with patch.object(b.app_server, 'chunks', chunks):
            async with asyncio.timeout(4):
                task = asyncio.create_task(b.session(device, connect))
                try:
                    await ready.wait()
                    sid = device.sent.pop()['session_id']
                    for expected in (old[:cutoff], [b'new']):
                        offset = len(device.sent)
                        stopped.clear()
                        device.put(dict(type='listen', state='start', mode='manual', session_id=sid))
                        device.put(b'mic')
                        device.put(dict(type='listen', state='stop', session_id=sid))
                        await stopped.wait()
                        events = device.sent[offset:]
                        frames = [p for p in events if isinstance(p, bytes)]
                        self.assertEqual(len(frames), len(expected))
                        self.assertEqual(frames, expected)
                        captions = ['Old.', 'Later.'] if cutoff > 1 else ['Old.']
                        self.assertEqual([p.get('text') for p in events if isinstance(p, dict)],
                                         ['first', None, None, *captions, None] if offset == 0
                                         else ['next', None, None, 'New!', None])
                        self.assertEqual(events[-1], dict(type='tts', session_id=sid, state='stop'))
                        self.assertEqual(closed, [b.ASR, b.TTS] * len(calls))
                    self.assertEqual(calls, [('first', []), ('next', [])])
                finally:
                    device.put(None)
                    with self.assertRaises(EOFError):
                        await task

    async def test_no_catch_up_burst(self):
        now = 10.0
        async def sleep(delay):
            nonlocal now
            now += delay

        wire = Wire()
        finished = asyncio.Event()
        finished.set()
        wire.put(dict(type='tts', state='start'))
        wire.put(dict(type='tts', state='sentence_start', text='Hi'))
        for i in range(4):
            if i == 1:
                wire.put(dict(type='tts', state='sentence_start', text='Then'))
            wire.put(bytes([i]))
        wire.put(dict(type='tts', state='stop'))
        stamps, captions = [], []
        async def send(raw):
            nonlocal now
            if isinstance(raw, bytes):
                stamps.append((raw, round((now - 10) * 1000)))
                if len(stamps) == 2:
                    now += .240  # simulate a blocked transport
            else:
                captions.append((decode(raw)['text'], round((now - 10) * 1000)))
        with patch.object(b, 'time', SimpleNamespace(monotonic=lambda: now)), \
                patch.object(b, 'asyncio', SimpleNamespace(sleep=sleep)):
            await b.play(wire, SimpleNamespace(send=send), 's', finished)
        self.assertEqual(stamps, [(bytes([i]), t) for i, t in enumerate([0, 60, 300, 360])])
        self.assertEqual(captions, [('Hi', 0), ('Then', 60)])


if __name__ == '__main__':
    unittest.main()
