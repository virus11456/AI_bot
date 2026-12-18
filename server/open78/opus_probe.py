"""One dedicated, non-replenishing tw/en Opus diagnostic; no device listener."""
import asyncio
import audioop
import logging
import os
from pathlib import Path
import secrets
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import passport_prime as p
from passport_prime import b, lab


def source(lang):
    with p.codec(16000, encode=True) as encode:
        return list(p.packets(lab.sample(lang), 16000, encode))


class Probe(p.Gateway):
    def __init__(self, root, recognize, voice, ledger):
        langs = iter(('tw', 'en'))

        def fixed(raw):
            lang = next(langs, None)
            b.require(lang)
            with p.codec(16000) as decode:
                b.require(raw == b''.join(decode(packet) for packet in source(lang)))
            return recognize(raw)

        super().__init__(root, 'preflight', fixed, voice)
        self.ledger = ledger
        self.done = {}
        self.used = False
        # Only this loopback process knows the one-time random WebSocket token.
        self.expected = iter(('tw', 'en'))
        lab.LIMITS['ops'] = 2
        self.live = lab.Lab(root, 'ops', recognize, voice, overlap=True, resident=True)
        self.live.directory = self.ledger

    async def conversation(self, ws, sid, runner, setup):
        b.require(not self.used)
        self.used = True
        self.runner = lab.new_resident()
        try:
            await super().conversation(ws, sid, None, None)
        finally:
            await asyncio.to_thread(self.runner.close)

    async def reply(self, output, question, history, cancel, language, runner):
        # Gateway preflight checks lab.matches before dispatch. Never hand a
        # future, unverified transcript, extra utterance or arbitrary PCM to GPT.
        b.require(language == next(self.expected) and lab.matches(language, question))
        b.require(b.MODEL == 'gpt-6.1-terra')
        index = ('tw', 'en').index(language)
        (self.ledger / f'ops{index}').touch(mode=0o600, exist_ok=False)
        answer = await self.live.reply(output, question, history, cancel, language, self.runner)
        self.done[language] = ''.join(x.strip() for x in b.phrases([answer]) if b.spoken_text(x))
        return answer


async def check(port, token, probe, report):
    from websockets.asyncio.client import connect

    class Local(connect):
        def process_redirect(self, exc):
            return exc

    headers = {'Authorization': 'Bearer ' + token, 'Protocol-Version': '1'}
    async with Local(f'ws://127.0.0.1:{port}{p.PATH}', proxy=None, compression=None,
                     additional_headers=headers) as ws:
        await b.send(ws, 'hello', version=1, transport='websocket', audio_params=b.AUDIO)
        hello = b.parse(await ws.recv())
        b.require(hello['type'] == 'hello' and hello['audio_params'] == {**b.AUDIO, 'sample_rate': 24000})
        sid = hello['session_id']
        for lang in ('tw', 'en'):
            await b.send(ws, 'listen', session_id=sid, state='start', mode='manual')
            for packet in source(lang):
                await ws.send(packet)
            start = monotonic()

            def ms():
                return round((monotonic() - start) * 1000)

            await b.send(ws, 'listen', session_id=sid, state='stop')
            async with asyncio.timeout(75):
                event = b.parse(await ws.recv())
                b.require(event['type'] == 'stt' and lab.matches(lang, event['text']))
                asr = ms()
                b.require(b.parse(await ws.recv())['state'] == 'start')
                b.require(b.parse(await ws.recv())['type'] == 'llm')
                pcm = bytearray()
                captions = []
                with p.codec(24000) as decode:
                    while True:
                        frame = await ws.recv()
                        if isinstance(frame, bytes):
                            b.require(captions)
                            if not pcm:
                                first = ms()
                            pcm.extend(decode(frame))
                            continue
                        event = b.parse(frame)
                        if event['state'] == 'stop':
                            break
                        b.require(event['state'] == 'sentence_start')
                        captions.append(event['text'])
                b.require(captions and ''.join(captions) == probe.done[lang]
                          and audioop.rms(pcm, 2) >= 16)
                report(f'{lang} ASR_MS={asr} FIRST_OPUS_MS={first} TOTAL_MS={ms()} SAMPLES={len(pcm)//2}')


async def run(root, recognize, voice, report):
    ledger = root / '.sprout-ops-67c13ca'
    ledger.mkdir(mode=0o700, exist_ok=True)
    lab.private(ledger)
    # Never resume an interrupted or concurrent run in the original STATE.
    (ledger / 'started').touch(mode=0o600, exist_ok=False)
    probe = Probe(root, recognize, voice, ledger)
    token = secrets.token_hex(32)
    async with p.listener(probe, token, 0) as server:
        await check(server.sockets[0].getsockname()[1], token, probe, report)
    b.require(set(probe.done) == {'tw', 'en'})
    report('DONE ops')


async def main(report):
    b.require(os.geteuid() and sys.version_info[:2] == (3, 12) and len(sys.argv) == 1
              and os.environ.pop('PASSPORT_OPS_CONFIRM', '') == '2')
    root, home = Path.cwd(), Path.home().resolve()
    lab.private(root)
    b.require(home.is_dir() and home != root)
    os.environ.update(TORCH_FORCE_WEIGHTS_ONLY_LOAD='1', HF_HUB_OFFLINE='1',
                      MODELSCOPE_OFFLINE='1', SPROUT_BRIEF='1', TMPDIR=str(root))
    os.environ['HOME'] = str(root)
    try:
        from prime_voice import Voice
        recognize, voice = lab.load_asr(root), Voice(root)
    finally:
        os.environ['HOME'] = str(home)
    await run(root, recognize, voice, report)


if __name__ == '__main__':
    out = os.dup(1)
    with open(os.devnull, 'w') as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
    logging.disable(logging.CRITICAL)
    os.umask(0o077)

    def report(line):
        os.write(out, (line + '\n').encode())

    try:
        asyncio.run(main(report))
    except BaseException as exc:
        report('STOPPED ' + type(exc).__name__)
        sys.exit(1)
