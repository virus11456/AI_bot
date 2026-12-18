"""Single-device Passport v1 gateway. Local only, no OTA or cloud speech."""
import argparse
import asyncio
import audioop
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager, suppress
import ctypes as c
import ctypes.util
import logging
import os
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prime_lab as lab
import bridge as b

PORT = 18088
PATH = '/xiaozhi/v1/'
FRAME = 60
RATE = 24000
CAPTURE_TIMEOUT = 20


@contextmanager
def codec(rate, *, encode=False):
    """One independent libopus state per direction per utterance."""
    path = os.getenv('OPEN78_LIBOPUS') or c.util.find_library('opus')
    b.require(path and rate in (16000, RATE) and sys.byteorder == 'little')
    lib = c.CDLL(path)
    ptr, num = c.c_void_p, c.c_int
    samples = rate * FRAME // 1000
    out = c.create_string_buffer(4096 if encode else samples * 2)
    if encode:
        create, destroy = lib.opus_encoder_create, lib.opus_encoder_destroy
        create.argtypes = [num, num, num, ptr]
        create.restype = ptr
        lib.opus_encode.argtypes = [ptr, ptr, num, ptr, num]
        state = create(rate, 1, 2048, None)

        def convert(data):
            b.require(type(data) is bytes and len(data) == samples * 2)
            n = lib.opus_encode(state, data, samples, out, len(out))
            b.require(0 < n <= len(out))
            return out.raw[:n]
    else:
        create, destroy = lib.opus_decoder_create, lib.opus_decoder_destroy
        create.argtypes = [num, num, ptr]
        create.restype = ptr
        lib.opus_decode.argtypes = [ptr, ptr, num, ptr, num, num]
        lib.opus_packet_get_nb_channels.argtypes = [ptr]
        state = create(rate, 1, None)

        def convert(data):
            b.require(type(data) is bytes and 0 < len(data) <= 4096)
            b.require(lib.opus_packet_get_nb_channels(data) == 1)
            b.require(lib.opus_decode(state, data, len(data), out, samples, 0) == samples)
            return out.raw
    b.require(state)
    destroy.argtypes = [ptr]
    destroy.restype = None
    try:
        yield convert
    finally:
        destroy(state)


def packets(pcm, rate, encode):
    size = rate * FRAME // 1000 * 2
    # Pad the final frame and drain Opus lookahead (up to 10 ms).
    pcm += bytes(rate // 50)
    for pos in range(0, len(pcm), size):
        yield encode(pcm[pos:pos+size].ljust(size, b'\0'))


class Playback:
    """Adapt Lab.reply events to the ESP32 protocol without a second socket."""
    def __init__(self, ws, sid, encode):
        self.ws, self.sid, self.encode = ws, sid, encode

    async def send(self, raw):
        if isinstance(raw, bytes):
            pcm, _ = audioop.ratecv(raw, 2, 1, 16000, RATE, None)
            for packet in packets(pcm, RATE, self.encode):
                deadline = time.monotonic() + FRAME / 1000
                await self.ws.send(packet)
                await asyncio.sleep(max(0, deadline - time.monotonic()))
            return
        event = b.parse(raw)
        if event['type'] == 'emotion':
            label = event['emotion']
            await b.send(self.ws, 'llm', session_id=self.sid,
                         emotion='neutral' if label == 'sleepy' else label)
        else:
            b.require(event['type'] == 'caption')
            await b.send(self.ws, 'tts', session_id=self.sid,
                         state='sentence_start', text=event['text'])


async def record(queue, mode):
    """Auto mode ends after speech and 600 ms quiet. Manual uses explicit stop."""
    pcm = bytearray()
    voiced = quiet = 0
    with codec(16000) as decode:
        for _ in range(200):
            frame = await queue.get()
            if frame is None:
                break
            raw = decode(frame)
            pcm.extend(raw)
            if audioop.rms(raw, 2) >= 160:
                voiced += 1
                quiet = 0
            else:
                quiet += 1
            if mode == 'auto' and voiced >= 3 and quiet >= 10:
                break
    b.require(len(pcm) >= 9600 and voiced >= 1)
    return bytes(pcm)


class Gateway(lab.Lab):
    async def handle(self, ws):
        if self.busy:
            await ws.close(1013)
            return
        self.busy = True
        runner = setup = None
        try:
            sid = await self.hello(ws)
            if self.resident and lab.available(self.directory, self.mode):
                runner = lab.new_resident()
                # Defer the wait until we have audio. Wake/abort messages
                # must continue to work while Codex opens its first thread.
                setup = asyncio.create_task(asyncio.to_thread(runner.prepare))
            await self.conversation(ws, sid, runner, setup)
        except Exception:
            await ws.close(1011)
        finally:
            try:
                if runner is not None:
                    await asyncio.to_thread(runner.close)
            finally:
                if setup is not None:
                    setup.cancel()
                    await asyncio.gather(setup, return_exceptions=True)
                self.busy = False

    async def hello(self, ws):
        sid = secrets.token_hex(16)
        async with asyncio.timeout(8):
            hello = b.parse(await ws.recv())
            b.require(hello['type'] == 'hello' and hello['version'] == 1
                      and hello['transport'] == 'websocket' and hello['audio_params'] == b.AUDIO)
            await b.send(ws, 'hello', version=1, transport='websocket', session_id=sid,
                         audio_params={**b.AUDIO, 'sample_rate': RATE})
        return sid

    async def conversation(self, ws, sid, runner, setup):
        history = deque(maxlen=4)
        last = 0
        job = incoming = None
        examples = iter(lab.SAMPLES)

        async def tts(state, **kwargs):
            await b.send(ws, 'tts', session_id=sid, state=state, **kwargs)

        async def turn(queue, mode):
            nonlocal incoming, last, setup
            started = False
            error = b.ERROR
            pending = None
            cancel = b.stream.Cancellation()
            try:
                try:
                    async with asyncio.timeout(CAPTURE_TIMEOUT):
                        raw = await record(queue, mode)
                except (TimeoutError, ValueError):
                    # A tts/stop after tts/start would restart automatic
                    # listening indefinitely on an empty room.
                    if mode == 'auto':
                        await ws.close(1000)
                        return
                    raise
                incoming = None
                if self.asr_job.busy() or self.tts_job.busy():
                    error = lab.BUSY
                    raise RuntimeError()
                language = None
                if self.mode == 'preflight':
                    language = next(examples)
                elif not lab.claim(self.directory, 'serve'):
                    error = lab.LIMIT
                    raise RuntimeError()
                if time.monotonic() - last >= 180:
                    history.clear()
                async with asyncio.timeout(lab.TIMEOUT):
                    if setup is not None:
                        # Consume a failed warm-up only once. The resident drops
                        # failed processes and starts fresh for a new utterance.
                        # Keep an in-flight warm-up when this turn is interrupted.
                        try:
                            await asyncio.shield(setup)
                        except Exception:
                            if setup.done():
                                setup = None
                            raise
                    with codec(RATE, encode=True) as encode:
                        output = Playback(ws, sid, encode)
                        async with asyncio.TaskGroup() as group:
                            if self.overlap:
                                pending = Future()
                                reply = group.create_task(self.reply(output, pending, list(history),
                                                                     cancel, language, runner))
                            question = await self.asr_job.run(self.recognize, raw)
                            b.require(isinstance(question, str) and 1 <= len(question) <= 480
                                      and b.spoken_text(question))
                            if language:
                                b.require(lab.matches(language, question))
                            await b.send(ws, 'stt', session_id=sid, text=question)
                            await tts('start')
                            started = True
                            if pending is not None:
                                pending.set_result(question)
                            else:
                                reply = group.create_task(self.reply(output, question, list(history),
                                                                     cancel, language, runner))
                answer = reply.result()
            except Exception:
                if not started:
                    await tts('start')
                await tts('sentence_start', text=error)
                if mode == 'auto':
                    await ws.close(1000)
                else:
                    await tts('stop')
            else:
                await tts('stop')
                history.append([question, answer])
                last = time.monotonic()
            finally:
                cancel.cancel()
                if pending is not None:
                    pending.cancel()
                incoming = None

        async def interrupt(notify):
            nonlocal incoming, job
            incoming = None
            if job:
                active = not job.done()
                job.cancel()
                with suppress(asyncio.CancelledError):
                    await job
                job = None
                if active and notify:
                    await tts('stop')

        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    b.require(0 < len(raw) <= 4096)
                    if incoming is not None:
                        incoming.put_nowait(raw)
                    continue
                msg = b.parse(raw)
                if msg['type'] == 'mcp':
                    continue
                b.require(msg['session_id'] == sid)
                if msg['type'] == 'abort':
                    await interrupt(True)
                    continue
                b.require(msg['type'] == 'listen')
                if msg['state'] == 'detect':
                    await interrupt(False)
                    await tts('start')
                    await tts('stop')
                elif msg['state'] == 'start':
                    b.require(msg['mode'] in ('manual', 'auto'))
                    await interrupt(True)
                    incoming = asyncio.Queue(201)
                    job = asyncio.create_task(turn(incoming, msg['mode']))
                else:
                    b.require(msg['state'] == 'stop')
                    if incoming is not None:
                        incoming.put_nowait(None)
                        incoming = None
        finally:
            await interrupt(False)
            history.clear()


def listener(engine, token, port=PORT):
    from websockets.asyncio.server import serve
    b.require(lab.valid_token(token) and engine.mode in ('serve', 'preflight'))
    logger = logging.getLogger('passport.local')
    logger.disabled = True

    def auth(conn, request):
        h = request.headers
        if (len(h.get_all('Authorization')) != 1 or len(h.get_all('Protocol-Version')) != 1
                or not b.authorized(request, token)):
            return conn.respond(401, 'Unauthorized')

    return serve(engine.handle, b.HOST, port, process_request=auth, origins=[None],
                 max_size=8192, max_queue=4, compression=None, logger=logger,
                 open_timeout=3, close_timeout=1)


async def check(port, token, report):
    from websockets.asyncio.client import connect

    class Local(connect):
        def process_redirect(self, exc):
            return exc

    headers = {'Authorization': 'Bearer ' + token, 'Protocol-Version': '1'}
    async with Local(f'ws://{b.HOST}:{port}{PATH}', proxy=None, compression=None,
                     additional_headers=headers) as ws:
        await b.send(ws, 'hello', version=1, transport='websocket', audio_params=b.AUDIO)
        hello = b.parse(await ws.recv())
        b.require(hello['type'] == 'hello' and hello['audio_params'] == {**b.AUDIO, 'sample_rate': RATE})
        sid = hello['session_id']
        for lang in lab.SAMPLES:
            await b.send(ws, 'listen', session_id=sid, state='start', mode='manual')
            with codec(16000, encode=True) as encode:
                for frame in packets(lab.sample(lang), 16000, encode):
                    await ws.send(frame)
            await b.send(ws, 'listen', session_id=sid, state='stop')
            async with asyncio.timeout(75):
                event = b.parse(await ws.recv())
                b.require(event['type'] == 'stt' and lab.matches(lang, event['text']))
                b.require(b.parse(await ws.recv())['state'] == 'start')
                b.require(b.parse(await ws.recv())['type'] == 'llm')
                pcm = bytearray()
                captions = []
                with codec(RATE) as decode:
                    while True:
                        frame = await ws.recv()
                        if isinstance(frame, bytes):
                            b.require(captions)
                            pcm.extend(decode(frame))
                            continue
                        event = b.parse(frame)
                        if event['state'] == 'stop':
                            break
                        b.require(event['state'] == 'sentence_start')
                        captions.append(event['text'])
                b.require(''.join(captions) == lab.REPLAY[lang] and audioop.rms(pcm, 2) >= 16)
                report(f'{lang} decoded_samples={len(pcm)//2}')


async def main(mode, report):
    b.require(os.geteuid() and sys.version_info[:2] == (3, 12))
    root = Path.cwd()
    lab.private(root)
    token = os.environ.pop('SPROUT_OPEN78_TOKEN', '')
    if mode == 'serve':
        b.require(os.getenv('PASSPORT_TRIAL_ENABLE') == '1' and lab.valid_token(token))
    else:
        b.require(mode == 'preflight')
        token = secrets.token_hex(32)
    os.environ.update(TORCH_FORCE_WEIGHTS_ONLY_LOAD='1', HF_HUB_OFFLINE='1',
                      MODELSCOPE_OFFLINE='1', SPROUT_BRIEF='1', TMPDIR=str(root))
    home = os.environ['HOME']
    os.environ['HOME'] = str(root)
    try:
        from prime_voice import Voice
        recognize, voice = lab.load_asr(root), Voice(root)
    finally:
        os.environ['HOME'] = home
    live = mode == 'serve'
    engine = Gateway(root, mode, recognize, voice, overlap=live, resident=live)
    async with listener(engine, token, PORT if live else 0) as server:
        report('READY ' + mode)
        if live:
            await asyncio.sleep(1200)
        else:
            await check(server.sockets[0].getsockname()[1], token, report)
        report('DONE ' + mode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('mode', choices=('preflight', 'serve'))
    args = parser.parse_args()
    out = os.dup(1)
    with open(os.devnull, 'w') as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
    logging.disable(logging.CRITICAL)
    os.umask(0o077)

    def report(line):
        os.write(out, (line + '\n').encode())

    try:
        asyncio.run(main(args.mode, report))
    except BaseException as exc:
        report('STOPPED ' + type(exc).__name__)
        sys.exit(1)
