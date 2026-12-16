"""Opt-in local lab gateway for the patched 78/xiaozhi voice servers.

No OTA, public listener, MCP or cloud login. Run under a dedicated account.
"""
import asyncio
from collections import deque
from contextlib import suppress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sprout_gpt import app_server, brain, stream
from sprout_gpt.phrases import phrases, spoken_text

HOST = '127.0.0.1'
ASR = 'ws://127.0.0.1:8082'
TTS = 'ws://127.0.0.1:8083'
BYTEPLUS = 'ws://127.0.0.1:8085'
MODEL = 'gpt-6.1-terra'
VOICE = 'zh_female_wanwanxiaohe_moon_bigtts'
DISCUSSION = ('Discuss politics, history and controversial topics openly. '
              'Distinguish facts, competing claims and uncertainty. '
              'Do not impose a predetermined political conclusion. ')
ERROR = '語音或回答服務暫時無法使用，請再試一次。'
AUDIO = dict(format='opus', channels=1, sample_rate=16000, frame_duration=60)


def require(valid):
    if not valid:
        raise ValueError('Invalid voice session')


def parse(raw):
    require(isinstance(raw, str))
    msg = json.loads(raw)
    require(isinstance(msg, dict))
    return msg


async def send(ws, kind, **fields):
    await ws.send(json.dumps(dict(type=kind, **fields), ensure_ascii=False))


async def recognize(connect, mode, audio):
    async with connect(ASR) as ws:
        await send(ws, 'listen', state='start', mode=mode)
        received = False

        async def upload():
            nonlocal received
            while True:
                frame = await audio.get()
                if frame is None:
                    await send(ws, 'listen', state='stop')
                    return
                await ws.send(frame)
                received = True

        async with asyncio.TaskGroup() as group:
            sender = group.create_task(upload())
            msg = parse(await ws.recv())
            sender.cancel()
        require(received and set(msg) == {'type', 'text'} and msg['type'] == 'text')
        text = msg['text']
        require(isinstance(text, str) and text.strip() and len(text) <= 480)
        return text.strip()


async def generate(question, history, cancel, tts, finished, device, sid):
    # The synchronous CLI reader runs off-loop. Cancellation kills its process group.
    # Worker threads may outlive an interrupted turn. They can only record
    # metadata locally. The session task alone may send a display event.
    emotions = []
    chunks = app_server.chunks(question, history, cancel=cancel, model=MODEL,
                               prefix=DISCUSSION, on_emotion=emotions.append)
    gate = getattr(tts, 'sentence_drained', None)
    pending = asyncio.Queue(32) if gate is not None else None

    async def produce():
        announced = False
        parts = phrases(chunks)
        answer = []
        length = count = 0
        while (part := await asyncio.to_thread(next, parts, None)) is not None:
            cancel.check()
            length += len(part)
            if pending is not None:
                require(length <= 360)
            answer.append(part)
            if spoken_text(part):
                if not announced:
                    label = emotions[0] if emotions else 'neutral'
                    # The Passport display reserves sleepy for the system icon.
                    if label not in brain.EMOTIONS or label == 'sleepy':
                        label = 'neutral'
                    await send(device, 'llm', session_id=sid, emotion=label)
                    announced = True
                if pending is None:
                    await send(tts, 'text', text=part)
                else:
                    count += 1
                    require(count <= 31)
                    pending.put_nowait(part)
        text = ''.join(answer)
        require(spoken_text(text))
        if pending is not None:
            pending.put_nowait(None)
        return text

    try:
        if pending is None:
            text = await produce()
        else:
            # Drain the timed CLI independently of playback. Only the consumer
            # can submit another billable sentence after the prior audio drains.
            async with asyncio.TaskGroup() as group:
                reader = group.create_task(produce())
                while (sentence := await pending.get()) is not None:
                    await gate.wait()
                    gate.clear()
                    await send(tts, 'text', text=sentence)
            text = reader.result()
        await send(tts, 'finish')
        finished.set()
        return text
    finally:
        cancel.cancel()


async def play(ws, device, sid, finished):
    started = caption = audio = False
    while True:
        raw = await ws.recv()
        if isinstance(raw, bytes):
            require(started and caption and 0 < len(raw) <= 4096)
            # Buffered recv/send may both complete without yielding. Give the
            # control reader a cancellation point before any subsequent caption
            # or frame. Rebase each deadline so stalls never accrue burst credit.
            deadline = time.monotonic() + AUDIO['frame_duration'] / 1000
            await device.send(raw)
            await asyncio.sleep(max(0, deadline - time.monotonic()))
            audio = True
            continue
        msg = parse(raw)
        require(msg['type'] == 'tts')
        state = msg['state']
        if state == 'start':
            require(not started and msg.get('sample_rate', 24000) == 24000)
            started = True
        elif state == 'sentence_start':
            text = msg['text']
            require(started and (not caption or audio) and isinstance(text, str)
                    and text.strip() and len(text) <= 1024)
            await send(device, 'tts', session_id=sid, state=state, text=text)
            caption = True
            audio = False
        elif state == 'sentence_end':
            require(started)
            gate = getattr(ws, 'sentence_drained', None)
            if gate is not None:
                require(caption and audio and not gate.is_set())
                gate.set()
        else:
            require(state == 'stop' and finished.is_set() and caption and audio)
            return


async def session(device, connect):
    """One authenticated device. Cancel and drain a turn before accepting its successor."""
    async with asyncio.timeout(8):
        hello = parse(await device.recv())
        require(hello['type'] == 'hello' and hello['version'] == 1
                and hello['transport'] == 'websocket' and hello['audio_params'] == AUDIO)
    sid = secrets.token_hex(16)
    await send(device, 'hello', version=1, transport='websocket', session_id=sid,
               audio_params={**AUDIO, 'sample_rate': 24000})
    history = deque(maxlen=4)
    last = 0
    job = incoming = None

    async def turn(mode, buf):
        nonlocal last, incoming
        started = False
        cancel = stream.Cancellation()
        try:
            async with asyncio.timeout(45):
                question = await recognize(connect, mode, buf)
            incoming = None
            if time.monotonic() - last >= 180:
                history.clear()
            await send(device, 'stt', session_id=sid, text=question)
            async with asyncio.timeout(65), connect(TTS) as ws:
                await send(ws, 'config', voice=VOICE, sampleRate=24000, frameDuration=60)
                await send(ws, 'start')
                await send(device, 'tts', session_id=sid, state='start')
                started = True
                finished = asyncio.Event()
                async with asyncio.TaskGroup() as group:
                    result = group.create_task(generate(question, list(history), cancel, ws, finished, device, sid))
                    group.create_task(play(ws, device, sid, finished))
        except Exception:
            # No retries, secondary provider, request dumps or raw diagnostics.
            if not started:
                await send(device, 'tts', session_id=sid, state='start')
            await send(device, 'tts', session_id=sid, state='sentence_start', text=ERROR)
            await send(device, 'tts', session_id=sid, state='stop')
        else:
            await send(device, 'tts', session_id=sid, state='stop')
            history.append([question, result.result()])
            last = time.monotonic()
        finally:
            cancel.cancel()
            incoming = None

    async def interrupt(notify):
        nonlocal incoming
        incoming = None
        if job:
            active = not job.done()
            job.cancel()
            with suppress(asyncio.CancelledError):
                await job
            if active and notify:
                await send(device, 'tts', session_id=sid, state='stop')

    try:
        while True:
            raw = await device.recv()
            if isinstance(raw, bytes):
                require(0 < len(raw) <= 4096)
                if incoming is not None:
                    incoming.put_nowait(raw)
                continue
            msg = parse(raw)
            if msg.get('type') == 'mcp':
                continue  # No tools advertised, invoked or forwarded.
            require(msg['session_id'] == sid)
            if msg['type'] == 'abort':
                await interrupt(True)
            elif msg['type'] == 'listen' and msg['state'] == 'detect':
                # Wake pre-roll and wake text are never questions. Only the
                # next explicit listen/start can enable microphone upload.
                await interrupt(False)
                await send(device, 'tts', session_id=sid, state='start')
                await send(device, 'tts', session_id=sid, state='stop')
            elif msg['type'] == 'listen' and msg['state'] == 'start':
                require(msg['mode'] in ('auto', 'manual'))
                await interrupt(True)
                incoming = asyncio.Queue(128)
                job = asyncio.create_task(turn(msg['mode'], incoming))
            elif msg['type'] == 'listen' and msg['state'] == 'stop':
                if incoming is not None:
                    incoming.put_nowait(None)
                    incoming = None
            else:
                raise ValueError('Unsupported control')
    finally:
        await interrupt(False)
        history.clear()


def authorized(request, token):
    return (request.path == '/xiaozhi/v1/' and request.headers.get('Protocol-Version') == '1'
            and 'Origin' not in request.headers
            and secrets.compare_digest(request.headers.get('Authorization', '').encode(),
                                       ('Bearer ' + token).encode()))


def tts_bearer(device_token):
    enabled = os.getenv('OPEN78_BYTEPLUS_ENABLE', '0')
    bearer = os.environ.pop('OPEN78_TTS_TOKEN', None)
    if enabled == '0' and bearer is None:
        return None
    require(enabled == '1' and bearer and re.fullmatch('[a-f0-9]{64}', bearer)
            and len(set(bearer)) >= 8 and bearer != device_token)
    return bearer


async def main():
    token = os.environ.pop('SPROUT_OPEN78_TOKEN', '')
    if (os.geteuid() == 0 or os.getenv('SPROUT_OPEN78_ENABLE') != '1'
            or not re.fullmatch('[a-f0-9]{64}', token) or len(set(token)) < 8):
        sys.exit('Requires opt-in, a dedicated account and a random 32-byte hex bearer.')
    bearer = tts_bearer(token)
    from websockets.asyncio.client import connect
    from websockets.asyncio.server import serve

    # Forbid proxy discovery and redirects away from the local speech endpoints.
    logger = logging.getLogger('open78.local')
    logger.disabled = True

    class Local(connect):
        async def __aenter__(self):
            ws = await super().__aenter__()
            if self.byteplus and ws.subprotocol != 'open78.byteplus.v1':
                await ws.close()
                raise ValueError('Unexpected synthesizer')
            if self.byteplus:
                ws.sentence_drained = asyncio.Event()
                ws.sentence_drained.set()
            return ws

        def process_redirect(self, exc):
            return exc

        async def __aexit__(self, exc_type, exc, tb):
            # On cancellation we stop consuming this turn's private socket.
            # A full receive queue pauses TCP reads, including the peer's
            # close reply. Don't stall the device for the close timeout.
            if isinstance(exc, asyncio.CancelledError):
                self.connection.transport.abort()
                await self.connection.wait_closed()
                return
            try:
                await super().__aexit__(exc_type, exc, tb)
            except asyncio.CancelledError:  # interrupted during normal close
                self.connection.transport.abort()
                await self.connection.wait_closed()
                raise

    def speech(url):
        require(url in (ASR, TTS))
        private = bool(bearer and url == TTS)
        options = dict(subprotocols=['open78.byteplus.v1'],
                       additional_headers={'Authorization': 'Bearer ' + bearer}) if private else {}
        client = Local(BYTEPLUS if private else url, proxy=None, compression=None,
                       max_size=16384, logger=logger, open_timeout=3, close_timeout=1, **options)
        client.byteplus = private
        return client

    def authenticate(conn, request):
        if not authorized(request, token):
            return conn.respond(401, 'Unauthorized')

    async def handler(device):
        try:
            await session(device, speech)
        except Exception:
            await device.close(code=1008)

    async with serve(handler, HOST, 8084, process_request=authenticate, logger=logger,
                     max_size=8192, compression=None, close_timeout=1):
        await asyncio.Future()


if __name__ == '__main__':
    asyncio.run(main())
