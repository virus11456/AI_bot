"""Loopback TLS + open78 + BytePlus protocol + libopus. No vendor, model or device.

Use Python 3.12 -IBS with the websockets 15.0.1 wheel as the only argument.
Set OPEN78_LIBOPUS to the trusted local libopus shared library.
"""
import array
import asyncio
from contextlib import asynccontextmanager, suppress
import ctypes as c
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if __name__ == '__main__':
    if not (__debug__ and os.geteuid() and sys.byteorder == 'little' and
            os.getenv('OPEN78_LIBOPUS') and len(sys.argv) == 2):
        sys.exit('Requires non-root, assertions, little endian, OPEN78_LIBOPUS and a wheel')
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
sys.path.insert(0, str(HERE))

from test_byteplus import FakeHTTPS, address, audio, END
import bridge as b
import byteplus_tts as bp
from websockets.asyncio import server
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

HOST = '127.0.0.1'
SILENCE = bytes.fromhex('fb 03 ff fe ff fe ff fe')
QUESTIONS = ['請打斷', '請記住藍色', 'Which color?']
REPLIES = ['打斷。', '記住了。', 'Blue!']


def tls_contexts():
    # Trust the generated certificate only in the test client. Delete both
    # files before opening any socket. No certificate or key goes to stdout.
    with tempfile.TemporaryDirectory() as directory:
        cfg, cert, key = [Path(directory) / name for name in ('config', 'cert', 'key')]
        cfg.write_text('[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n'
                       '[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\n'
                       'basicConstraints=critical,CA:TRUE\n')
        subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048',
                        '-nodes', '-days', '1', '-config', str(cfg), '-keyout', str(key),
                        '-out', str(cert)], check=True, timeout=10, env={'HOME': directory},
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        endpoint = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        endpoint.load_cert_chain(cert, key)
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.load_verify_locations(cafile=str(cert))
    assert not Path(directory).exists()
    return endpoint, client


def fixture(lang):
    # Public recordings stand in for speech synthesis, not for a voice match.
    import aifc
    with aifc.open(str(HERE.parents[1] / 'tests' / f'{lang}.aiff'), 'rb') as f:
        assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (16000, 2, 1)
        pcm = array.array('h', f.readframes(f.getnframes()))
    pcm.byteswap()
    raw = array.array('h', (pcm[j*2//3] for j in range(len(pcm)*3//2))).tobytes()
    # Odd chunk sizes exercise split 16-bit samples and partial Opus frames.
    return b''.join(audio(raw[k:k+3047]) for k in range(0, len(raw), 3047)) + END


def verify_audio(packets, expected):
    assert len(packets) == expected, len(packets)
    lib = c.CDLL(os.environ['OPEN78_LIBOPUS'])
    ptr, num = c.c_void_p, c.c_int
    lib.opus_decoder_create.argtypes = [num, num, ptr]
    lib.opus_decoder_create.restype = ptr
    lib.opus_decoder_destroy.argtypes = [ptr]
    lib.opus_decoder_destroy.restype = None
    lib.opus_decode.argtypes = [ptr, ptr, num, ptr, num, num]
    decoder = lib.opus_decoder_create(24000, 1, None)
    assert decoder
    peak = 0
    try:
        pcm = (c.c_int16 * 1440)()
        for packet in packets:
            assert 0 < len(packet) <= 4096
            assert lib.opus_decode(decoder, packet, len(packet), pcm, 1440, 0) == 1440
            peak = max(peak, max(map(abs, pcm)))
    finally:
        lib.opus_decoder_destroy(decoder)
    if expected > 1:  # The interrupted first frame may be leading silence.
        assert peak > 500
    print('Decoded frames', len(packets), 'peak', peak)


async def relay(reader, writer, port):
    # Terminate TLS and forward the WebSocket handshake and payload unchanged.
    async def pump(src, dst):
        while data := await src.read(16384):
            dst.write(data)
            await dst.drain()

    upstream, downstream = await asyncio.open_connection(HOST, port)
    jobs = [asyncio.create_task(pump(reader, downstream)),
            asyncio.create_task(pump(upstream, writer))]
    try:
        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        writer.close()
        downstream.close()
        await asyncio.gather(writer.wait_closed(), downstream.wait_closed(), return_exceptions=True)


async def verify_turn(ws, sid, index, expected):
    FakeHTTPS.body = fixture('tw' if index < 2 else 'en')
    await b.send(ws, 'listen', state='start', mode='manual', session_id=sid)
    await ws.send(SILENCE)
    await b.send(ws, 'listen', state='stop', session_id=sid)
    before_audio = [dict(type='stt', text=QUESTIONS[index]),
                    dict(type='tts', state='start'),
                    dict(type='llm', emotion='happy'),
                    dict(type='tts', state='sentence_start', text=REPLIES[index])]
    seen, packets = [], []
    while True:
        raw = await ws.recv()
        if isinstance(raw, bytes):
            assert seen == before_audio
            packets.append(raw)
            if index == 0 and len(packets) == 1:
                await b.send(ws, 'abort', session_id=sid)
        else:
            msg = json.loads(raw)
            assert msg.pop('session_id') == sid
            if msg == dict(type='tts', state='stop'):
                break
            seen.append(msg)
    assert seen == before_audio
    verify_audio(packets, expected)
    assert FakeHTTPS.calls == REPLIES[:index+1]


async def exercise(port, trust, device_token, speech_token):
    def dial(host='localhost', tls=trust, path='/xiaozhi/v1/', token=device_token, version='1'):
        return connect(f'wss://{host}:{port}{path}', host=HOST, proxy=None,
                       ssl=tls, compression=None, additional_headers={
                           'Protocol-Version': version, 'Authorization': 'Bearer ' + token})

    for options in [dict(tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)), dict(host=HOST)]:
        try:
            async with dial(**options):
                raise AssertionError('Unverified TLS accepted')
        except ssl.SSLCertVerificationError:
            pass
    for options in [dict(token=speech_token), dict(path='/'), dict(version='2')]:
        try:
            async with dial(**options):
                raise AssertionError('Bad handshake accepted')
        except InvalidStatus as exc:
            assert exc.response.status_code == 401
    assert not FakeHTTPS.calls
    print('PASS untrusted certificate, wrong host, token, path and version rejected')
    async with dial() as ws:
        print(ws.transport.get_extra_info('ssl_object').version())
        await b.send(ws, 'hello', version=1, transport='websocket',
                     audio_params=b.AUDIO, features={'mcp': True})
        hello = json.loads(await ws.recv())
        sid = hello['session_id']
        assert sid and hello == dict(type='hello', session_id=sid, transport='websocket',
                                     version=1, audio_params=dict(b.AUDIO, sample_rate=24000))
        for index, expected in enumerate([1, 32, 21]):
            await verify_turn(ws, sid, index, expected)


async def run(endpoint, trust):
    serve = server.serve
    device_token, speech_token = secrets.token_hex(32), secrets.token_hex(32)
    ready = asyncio.get_running_loop().create_future()
    calls = []

    @asynccontextmanager
    async def device(fn, host, port, **kwargs):
        assert (host, port) == (HOST, 8084)
        async with serve(fn, host, 0, **kwargs) as srv:
            ready.set_result(srv.sockets[0].getsockname()[1])
            yield srv

    async def asr(ws):
        assert 'Authorization' not in ws.request.headers
        assert json.loads(await ws.recv()) == dict(type='listen', state='start', mode='manual')
        assert await ws.recv() == SILENCE
        assert json.loads(await ws.recv()) == dict(type='listen', state='stop')
        await b.send(ws, 'text', text=QUESTIONS[len(calls)])

    def fake_gpt(question, history, *, on_emotion, model, **kwargs):
        i = len(calls)
        assert question == QUESTIONS[i] and model == 'gpt-6.1-terra'
        assert history == ([] if i != 2 else [[QUESTIONS[1], REPLIES[1]]])
        calls.append(question)
        on_emotion('happy')
        yield REPLIES[i]
        if i == 0:
            yield '此句不可送出。'

    env = dict(SPROUT_OPEN78_ENABLE='1', SPROUT_OPEN78_TOKEN=device_token,
               OPEN78_BYTEPLUS_ENABLE='1', OPEN78_TTS_TOKEN=speech_token,
               OPEN78_LIBOPUS=os.environ['OPEN78_LIBOPUS'])
    FakeHTTPS.status, FakeHTTPS.calls = 200, []
    async with asyncio.timeout(25), serve(asr, HOST, 0) as ar, bp.listener('fixture', speech_token, 0) as synth:
        with patch.object(b, 'ASR', address(ar)), patch.object(b, 'BYTEPLUS', address(synth)), \
                patch.object(server, 'serve', device), patch.object(b.app_server, 'chunks', fake_gpt), \
                patch.object(bp.http.client, 'HTTPSConnection', FakeHTTPS), patch.dict(os.environ, env, clear=True):
            task = asyncio.create_task(b.main())
            try:
                target = await ready

                async def route(reader, writer):
                    await relay(reader, writer, target)

                async with await asyncio.start_server(route, HOST, 0, ssl=endpoint) as entrance:
                    port = entrance.sockets[0].getsockname()[1]
                    await exercise(port, trust, device_token, speech_token)
                assert calls == QUESTIONS
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


if __name__ == '__main__':
    asyncio.run(run(*tls_contexts()))
    print('PASS loopback WSS, simulated ASR / GPT / BytePlus and real Opus decoding')
