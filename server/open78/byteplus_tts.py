"""Opt-in BytePlus Seed Speech 1.0 adapter. One authenticated turn per socket."""
import asyncio
import base64
from contextlib import aclosing, contextmanager, suppress
import ctypes as c
import ctypes.util
import http.client
import json
import logging
import os
import re
import secrets
import socket
import ssl
import sys
import time

VOICE = 'zh_female_wanwanxiaohe_moon_bigtts'
HOST = 'voice.ap-southeast-1.bytepluses.com'
PROTO = 'open78.byteplus.v1'
FRAME = 1440  # 60 ms of 24 kHz signed mono PCM
LIMIT = 24000 * 2 * 60


def require(ok):
    if not ok:
        raise ValueError('Invalid speech request or response')


def credentials(check):
    require(os.geteuid() and sys.byteorder == 'little'
            and os.getenv('OPEN78_BYTEPLUS_ENABLE') == '1'
            and not any(k in os.environ for k in (
                'OPEN78_ENABLE_TTS', 'VOLCENGINE_TTS_API_KEY', 'BYTEDANCE_TTS_APP_ID',
                'BYTEDANCE_TTS_APP_KEY', 'SPROUT_OPEN78_TOKEN')))
    key = os.environ.pop('BYTEPLUS_TTS_API_KEY', '')
    require(re.fullmatch(r'[!-~]{1,512}', key))
    if check:
        require(os.getenv('OPEN78_CONFIRM_ONE_TTS') == '1')
        return key, None
    token = os.environ.pop('OPEN78_TTS_TOKEN', '')
    require('OPEN78_CONFIRM_ONE_TTS' not in os.environ and token != key
            and re.fullmatch('[a-f0-9]{64}', token) and len(set(token)) >= 8)
    return key, token


def request(text, key):
    payload = dict(user=dict(uid=secrets.token_hex(16)), req_params=dict(
        text=text, speaker=VOICE, audio_params=dict(format='pcm', sample_rate=24000)))
    headers = {'Content-Type': 'application/json', 'X-Api-Key': key,
               'X-Api-App-Key': 'aGjiRDfUWi',  # public constant from the HTTP specification
               'X-Api-Resource-Id': 'seed-tts-1.0'}
    return '/api/v3/tts/unidirectional', json.dumps(payload).encode(), headers


async def provider(text, key):
    # No environment proxy, redirect or retry. Never issue a request after a
    # cancelled connection attempt. Keep the socket to interrupt blocked reads.
    path, body, headers = request(text, key)
    conn = http.client.HTTPSConnection(HOST, context=ssl.create_default_context(), timeout=6)
    conn.auto_open = False
    sock = None
    try:
        await asyncio.to_thread(conn.connect)
        sock = conn.sock
        await asyncio.to_thread(conn.request, 'POST', path, body, headers)
        resp = await asyncio.to_thread(conn.getresponse)
        require(resp.status == 200)
        total = 0
        while True:
            line = await asyncio.to_thread(resp.readline, 1 << 20)
            total += len(line)
            require(line and len(line) < 1 << 20 and total <= LIMIT * 2)
            if not line.strip():
                continue
            event = json.loads(line)
            code = event['code']
            require(type(code) is int)
            if code == 20000000:
                return
            require(code == 0 and isinstance(event['data'], str) and event['data'])
            yield base64.b64decode(event['data'], validate=True)
    finally:
        if sock:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        conn.close()


@contextmanager
def encoder():
    path = os.getenv('OPEN78_LIBOPUS') or c.util.find_library('opus')
    require(path)
    lib = c.CDLL(path)
    p, i = c.c_void_p, c.c_int
    lib.opus_encoder_create.argtypes = [i, i, i, p]
    lib.opus_encoder_create.restype = p
    lib.opus_encoder_destroy.argtypes = [p]
    lib.opus_encoder_destroy.restype = None
    lib.opus_encode.argtypes = [p, p, i, p, i]
    state = lib.opus_encoder_create(24000, 1, 2048, None)
    require(state)
    try:
        out = c.create_string_buffer(4096)

        def encode(pcm):
            require(len(pcm) == FRAME * 2)
            n = lib.opus_encode(state, pcm, FRAME, out, len(out))
            require(0 < n <= len(out))
            return out.raw[:n]

        yield encode
    finally:
        lib.opus_encoder_destroy(state)


async def packets(text, key, encode):
    buf = bytearray()
    size = active = scanned = 0
    async with asyncio.timeout(20), aclosing(provider(text, key)) as chunks:
        async for chunk in chunks:
            size += len(chunk)
            require(size <= LIMIT)
            buf.extend(chunk)
            if active < 480:
                # Gate the initial audio until there is varying signal.
                while scanned + 480 <= len(buf) and active < 480:
                    samples = memoryview(buf[scanned:scanned + 480]).cast('h')
                    mean = sum(samples) / len(samples)
                    active += sum(abs(v - mean) >= 64 for v in samples)
                    scanned += 480
                if active < 480:
                    continue
            for pos in range(0, len(buf) - FRAME * 2 + 1, FRAME * 2):
                yield encode(bytes(buf[pos:pos + FRAME * 2]))
            del buf[:len(buf) // (FRAME * 2) * (FRAME * 2)]
    require(active >= 480 and size % 2 == 0)
    if buf:
        yield encode(bytes(buf).ljust(FRAME * 2, b'\0'))


async def turn(ws, key):
    async def receive():
        raw = await ws.recv()
        require(isinstance(raw, str))
        return json.loads(raw)

    async def emit(state, **extra):
        await ws.send(json.dumps(dict(type='tts', state=state, **extra)))

    require(await receive() == dict(type='config', voice=VOICE, sampleRate=24000, frameDuration=60))
    require(await receive() == dict(type='start'))
    await emit('start', sample_rate=24000)
    length = 0
    with encoder() as encode:
        for index in range(32):
            msg = await receive()
            if msg == dict(type='finish'):
                require(length)
                await emit('stop')
                return
            require(index < 31)  # Reject before submitting another billable request.
            text = msg['text']
            require(msg == dict(type='text', text=text) and isinstance(text, str) and text.strip())
            length += len(text)
            require(length <= 360)
            first = True
            async with aclosing(packets(text, key, encode)) as stream:
                async for packet in stream:
                    if first:
                        await emit('sentence_start', text=text)
                        first = False
                    await ws.send(packet)
            require(not first)
            await emit('sentence_end', text=text)


async def handle(ws, key):
    # The bridge closes this private connection to cancel an interrupted turn.
    closed = asyncio.create_task(ws.wait_closed())
    job = asyncio.create_task(turn(ws, key))
    try:
        async with asyncio.timeout(65):
            await asyncio.wait((closed, job), return_when=asyncio.FIRST_COMPLETED)
            if job.done():
                await job
    except Exception:
        await ws.close(code=1011)
    finally:
        job.cancel()
        closed.cancel()
        await asyncio.gather(job, closed, return_exceptions=True)


def listener(key, token, port=8085):
    from websockets.asyncio.server import serve

    def auth(conn, req):
        auths = req.headers.get_all('Authorization')
        if (req.path != '/' or 'Origin' in req.headers or len(auths) != 1
                or not secrets.compare_digest(auths[0].encode(), ('Bearer ' + token).encode())):
            return conn.respond(401, 'Unauthorized')

    logger = logging.getLogger('open78.byteplus')
    logger.disabled = True
    return serve(lambda ws: handle(ws, key), '127.0.0.1', port, subprotocols=[PROTO],
                 process_request=auth, compression=None, logger=logger,
                 max_size=2048, close_timeout=1)


async def main():
    require(sys.argv[1:] in (['--check'], ['--serve']))
    check = sys.argv[1] == '--check'
    key, token = credentials(check)
    if check:
        start = time.monotonic()
        frames = 0
        with encoder() as encode:
            async for frame in packets('你好，我是小芽。', key, encode):
                if not frames:
                    first = round((time.monotonic() - start) * 1000)
                frames += 1
        require(frames > 0)
        print('TTS_CHECK PASS first_ms=%d frames=%d' % (first, frames))
    else:
        async with listener(key, token):
            await asyncio.Future()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception:
        sys.exit('BytePlus TTS unavailable. Check opt-in, dependencies, access and service status.')
