"""Temporary PCM conversation lab. Not an OTA or Passport endpoint."""
import argparse
import array
import asyncio
from collections import deque
from concurrent.futures import Future
from contextlib import suppress
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge as b

HOST = '127.0.0.1'
PORT = 18086
TIMEOUT = 65
LIMIT = '本次試講額度已用完。'
BUSY = '上一輪語音仍在收尾，請稍後再說一次。這次不扣名額。'
SAMPLES = {
    'tw': '112c69f3a9d1444bcd3de2ace2b788d97dc2a72f4417905c6636da026d839df8',
    'en': '87493b50a3e44a320891c71de46adb95e21d02ac70265edd4635a497baf66be8',
}
REPLAY = {'tw': '海水有鹽分，所以是鹹的。', 'en': 'Blue light scatters more in the air.'}


def sample(language):
    import aifc
    raw = (HERE.parents[1] / 'tests' / (language + '.aiff')).read_bytes()
    b.require(hashlib.sha256(raw).hexdigest() == SAMPLES[language])
    with aifc.open(io.BytesIO(raw), 'rb') as f:
        b.require((f.getframerate(), f.getsampwidth(), f.getnchannels()) == (16000, 2, 1))
        data = array.array('h', f.readframes(f.getnframes()))
        data.byteswap()
        return data.tobytes()


def matches(lang, text):
    s = ''.join(re.findall(r'[^\W_]+', text.lower()))
    return bool(re.fullmatch(r'[為为]什[麼么]海水是[鹹咸]的', s)) if lang == 'tw' else s == 'whyistheskyblue'


def private(path):
    st = path.lstat()
    b.require(st.st_uid == os.geteuid() and st.st_mode & 0o177777 == 0o40700)


LIMITS = {'selftest': 2, 'serve': 4}


def available(directory, mode):
    directory.mkdir(mode=0o700, exist_ok=True)
    private(directory)
    return any(not os.path.lexists(directory / (mode + str(n))) for n in range(LIMITS[mode]))


def claim(directory, mode):
    """One empty, exclusive slot per accepted turn, shared across restarts."""
    total = LIMITS[mode]
    directory.mkdir(mode=0o700, exist_ok=True)
    private(directory)
    for n in range(total):
        try:
            (directory / (mode + str(n))).touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            continue
        return True
    return False


def load_asr(root):
    from funasr import AutoModel
    from funasr.utils.postprocess_utils import rich_transcription_postprocess
    import numpy as np
    path = root / 'model'
    for name in ('model.pt', 'config.yaml', 'configuration.json', 'am.mvn',
                 'chn_jpn_yue_eng_ko_spectok.bpe.model'):
        b.require((path / name).is_file())
    model = AutoModel(model=str(path), device='cpu', disable_update=True,
                      disable_pbar=True, trust_remote_code=False)

    def recognize(raw):
        data = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768
        b.require(data.std() > .0005)
        result = model.generate(input=data, cache={}, language='auto', use_itn=True)
        return rich_transcription_postprocess(result[0]['text']).strip()
    return recognize


class Inference:
    """Track queued and running work even when its turn is cancelled."""
    def __init__(self):
        self.future = None

    def busy(self):
        return self.future is not None and not self.future.done()

    async def run(self, function, value):
        b.require(not self.busy())
        cancelled = threading.Event()

        def worker():
            if not cancelled.is_set():
                return function(value)

        # One event loop owns admission. Shield the actual work so cancellation
        # cannot mark a running native call as complete. Skip stale queued jobs.
        future = self.future = asyncio.get_running_loop().run_in_executor(None, worker)
        future.add_done_callback(self._release)
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    def _release(self, future):
        if not future.cancelled():
            future.exception()  # Observe failures after the waiting turn has gone.
        if self.future is future:
            self.future = None


def valid_token(token):
    return bool(re.fullmatch('[0-9a-f]{64}', token) and len(set(token)) >= 8)


def authorized(request, token):
    headers = request.headers
    return (request.path == '/voice' and not headers.get_all('Origin')
            and len(headers.get_all('Authorization')) == 1
            and secrets.compare_digest(headers['Authorization'].encode(), ('Bearer ' + token).encode()))


STEPS = ('ready', 'submit', 'delta', 'phrase', 'synth')


def use_resident(mode, overlap):
    enabled = os.getenv('PRIME_RESIDENT', '0')
    b.require(enabled == '0' or enabled == '1' and overlap and mode in ('serve', 'selftest'))
    return enabled == '1'


def new_resident():
    from sprout_gpt.resident import Resident
    return Resident()


def options(mode):
    overlap = os.getenv('PRIME_OVERLAP', '0')
    ephemeral = os.getenv('PRIME_TEST_EPHEMERAL_PORT', '0')
    b.require(overlap in ('0', '1') and ephemeral in ('0', '1'))
    b.require(ephemeral == '0' or mode == 'selftest')
    return overlap == '1' and mode != 'preflight', 0 if ephemeral == '1' else PORT


class Lab:
    def __init__(self, root, mode, recognize, voice, report=lambda _: None, *, overlap=False, resident=False):
        self.directory = root / '.prime-usage'
        self.mode = mode
        self.recognize = recognize
        self.voice = voice
        self.asr_job = Inference()
        self.tts_job = Inference()
        self.busy = False
        self.report = report
        self.overlap = overlap and mode != 'preflight'
        self.times = {}
        b.require(not resident or self.overlap and mode in LIMITS)
        self.resident = resident
        self.prepared = asyncio.Event()

    async def reply(self, ws, question, history, cancel, language, runner):
        labels = []
        # Record absolute times in this process only, never over the wire.
        stamps = self.times.get(language)

        def mark(key):
            if stamps is not None and key in STEPS:
                stamps.setdefault(key, time.monotonic())

        if self.mode == 'preflight':
            chunks = iter([REPLAY[language]])
        else:
            backend = runner if self.resident else b.app_server
            chunks = backend.chunks(question, history, cancel=cancel, model=b.MODEL,
                                    prefix=b.DISCUSSION, on_emotion=labels.append,
                                    **({'mark': mark} if stamps is not None else {}))
        queue = asyncio.Queue(32)

        async def read():
            # Drain the time-limited App Server independently of CPU synthesis.
            parts = b.phrases(chunks)
            answer = []
            length = count = 0
            while (part := await asyncio.to_thread(next, parts, None)) is not None:
                cancel.check()
                answer.append(part)
                length += len(part)
                b.require(length <= 360)
                if b.spoken_text(part):
                    count += 1
                    b.require(count <= 31 and len(part.strip()) <= 180)
                    queue.put_nowait(part.strip())
            b.require(count)
            queue.put_nowait(None)
            return ''.join(answer)

        total = 0
        async with asyncio.TaskGroup() as group:
            producer = group.create_task(read())
            while (part := await queue.get()) is not None:
                if total == 0:
                    mark('phrase')
                    label = labels[0] if labels and labels[0] in b.brain.EMOTIONS else 'neutral'
                    await b.send(ws, 'emotion', emotion=label)
                pcm = await self.tts_job.run(self.voice, part)
                mark('synth')
                b.require(type(pcm) is bytes and 3200 <= len(pcm) <= 640000 and len(pcm) % 2 == 0)
                total += len(pcm)
                b.require(total <= 1920000 and any(pcm))
                await b.send(ws, 'caption', text=part)
                await ws.send(pcm)
        return producer.result()

    async def session(self, ws, runner):
        history = deque(maxlen=4)
        last = 0
        job = None
        examples = iter(SAMPLES)

        async def turn(raw):
            nonlocal last
            error = b.ERROR
            stage = 'INPUT'
            cancel = b.stream.Cancellation()
            pending = None
            try:
                async with asyncio.timeout(TIMEOUT):
                    b.require(isinstance(raw, bytes) and 9600 <= len(raw) <= 384000 and len(raw) % 2 == 0)
                    if self.asr_job.busy() or self.tts_job.busy():
                        error = BUSY
                        raise RuntimeError()
                    language = None
                    if self.mode != 'serve':
                        language = next(examples, None)
                        b.require(language and sample(language) == raw)
                    if self.mode != 'preflight' and not claim(self.directory, self.mode):
                        error = LIMIT
                        raise RuntimeError()
                    if time.monotonic() - last >= 180:
                        history.clear()
                    stage = 'ASR'
                    async with asyncio.TaskGroup() as group:
                        if self.overlap:
                            pending = Future()
                            reply = group.create_task(self.reply(ws, pending, list(history), cancel, language, runner))
                        question = await self.asr_job.run(self.recognize, raw)
                        b.require(isinstance(question, str) and 1 <= len(question) <= 480
                                  and b.spoken_text(question))
                        if language:
                            b.require(matches(language, question))
                        await b.send(ws, 'stt', text=question)
                        stage = 'REPLY'
                        if pending is not None:
                            pending.set_result(question)
                        else:
                            reply = group.create_task(self.reply(ws, question, list(history), cancel, language, runner))
                    answer = reply.result()
            except Exception as exc:
                cancel.cancel()
                if pending is not None:
                    pending.cancel()
                if self.mode != 'serve':
                    while isinstance(exc, BaseExceptionGroup):
                        exc = exc.exceptions[0]
                    self.report('FAIL ' + stage + ' ' + type(exc).__name__)
                await b.send(ws, 'error', text=error)
                await b.send(ws, 'stop')
            else:
                await b.send(ws, 'stop')
                history.append([question, answer])
                last = time.monotonic()
            finally:
                cancel.cancel()
                if pending is not None:
                    pending.cancel()

        async def interrupt():
            if job is not None:
                job.cancel()
                with suppress(asyncio.CancelledError):
                    await job

        try:
            async for raw in ws:
                if raw == 'abort':
                    await interrupt()
                    job = None
                    await b.send(ws, 'stop', aborted=True)
                elif not isinstance(raw, bytes) or job and not job.done():
                    await ws.close(1008)
                    break
                else:
                    if job:
                        await job
                    job = asyncio.create_task(turn(raw))
        finally:
            await interrupt()
            history.clear()

    async def handle(self, ws):
        if self.busy:
            await ws.close(1013)
            return
        self.busy = True
        runner = None
        try:
            if self.resident and available(self.directory, self.mode):
                runner = new_resident()
                # A peer can leave while the CLI is still opening its empty thread.
                async with asyncio.TaskGroup() as group:
                    setup = group.create_task(asyncio.to_thread(runner.prepare))
                    closed = group.create_task(ws.wait_closed())
                    done, _ = await asyncio.wait((setup, closed), timeout=TIMEOUT,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if closed in done:
                        setup.cancel()
                        return
                    b.require(setup in done)
                    setup.result()
                    closed.cancel()
            self.prepared.set()
            await self.session(ws, runner)
        except Exception:
            await ws.close(1011)
        finally:
            try:
                if runner is not None:
                    await asyncio.to_thread(runner.close)
            finally:
                self.busy = False


def listener(lab, token, port=PORT):
    from websockets.asyncio.server import serve
    b.require(valid_token(token))
    logger = logging.getLogger('prime.local')
    logger.disabled = True

    def auth(conn, request):
        if not authorized(request, token):
            return conn.respond(401, 'Unauthorized')

    return serve(lab.handle, HOST, port, process_request=auth, origins=[None],
                 compression=None, max_size=384000, max_queue=2, logger=logger,
                 open_timeout=3, close_timeout=1)


async def check(port, token, report, times=None, prepared=None):
    from websockets.asyncio.client import connect

    class Local(connect):
        def process_redirect(self, exc):
            return exc

    async with Local(f'ws://{HOST}:{port}/voice', proxy=None, compression=None,
                     additional_headers={'Authorization': 'Bearer ' + token}) as ws:
        connected = time.monotonic()
        if prepared is not None:
            async with asyncio.TaskGroup() as group:
                ready = group.create_task(prepared.wait())
                closed = group.create_task(ws.wait_closed())
                done, _ = await asyncio.wait((ready, closed), timeout=TIMEOUT + 5,
                                             return_when=asyncio.FIRST_COMPLETED)
                b.require(ready in done and closed not in done)
                closed.cancel()
        prep = round((time.monotonic() - connected) * 1000)
        for lang in SAMPLES:
            raw = sample(lang)
            if times is not None:
                times[lang] = {}
            t0 = time.monotonic()
            ms = lambda: round((time.monotonic() - t0) * 1000)
            await ws.send(raw)
            async with asyncio.timeout(TIMEOUT + 5):
                stt = json.loads(await ws.recv())
                b.require(stt['type'] == 'stt' and matches(lang, stt['text']))
                asr = ms()
                b.require(json.loads(await ws.recv())['type'] == 'emotion')
                size = 0
                while True:
                    event = json.loads(await ws.recv())
                    if event == {'type': 'stop'}:
                        break
                    b.require(event['type'] == 'caption' and b.spoken_text(event['text']))
                    pcm = await ws.recv()
                    b.require(isinstance(pcm, bytes) and len(pcm) >= 3200 and any(pcm))
                    if not size:
                        first = ms()
                        cold = round((time.monotonic() - connected) * 1000)
                    size += len(pcm)
                b.require(size)
                extra = ''
                if times is not None:
                    stamps = times[lang]
                    for key in STEPS:
                        value = round((stamps[key] - t0) * 1000) if key in stamps else 'NA'
                        extra += f' {key.upper()}_MS={value}'
                if times is not None and lang == next(iter(SAMPLES)):
                    extra += f' PREP_MS={prep} COLD_MS={cold}'
                report(f'{lang} ASR_MS={asr}{extra} FIRST_PCM_MS={first} TOTAL_MS={ms()} SAMPLES={size//2}')


async def main(mode, report):
    b.require(os.geteuid() and os.getenv('PRIME_LAB_ENABLE') == '1')
    overlap, port = options(mode)
    resident = use_resident(mode, overlap)
    root = Path.cwd()
    private(root)
    token = os.environ.pop('PRIME_LAB_TOKEN', '')
    if mode != 'serve':
        token = secrets.token_hex(32)
    b.require(valid_token(token))
    os.environ.update(TORCH_FORCE_WEIGHTS_ONLY_LOAD='1', HF_HUB_OFFLINE='1',
                      MODELSCOPE_OFFLINE='1', SPROUT_BRIEF='1')
    # Keep third-party cache writes in the private sandbox, while Codex alone
    # needs its existing service account HOME for the approved ChatGPT session.
    home = os.environ['HOME']
    os.environ['HOME'] = str(root)
    report('ASR_LOAD')
    from prime_voice import Voice
    recognize = load_asr(root)
    report('VOICE_LOAD')
    voice = Voice(root)
    os.environ['HOME'] = home
    lab = Lab(root, mode, recognize, voice, report, overlap=overlap, resident=resident)
    async with listener(lab, token, port) as server:
        report('READY ' + mode)
        if mode == 'serve':
            await asyncio.sleep(1200)
        else:
            await check(server.sockets[0].getsockname()[1], token, report,
                        lab.times if mode == 'selftest' else None, lab.prepared)
        report('DONE ' + mode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    for mode in ('preflight', 'selftest', 'serve'):
        modes.add_argument('--' + mode, dest='mode', action='store_const', const=mode)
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
