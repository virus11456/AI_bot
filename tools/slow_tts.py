"""Loopback-only stress test called by verify-xiaozhi.py --slow-tts."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread
import time


def check_slow_tts(root, conn):
    from core.handle.abortHandle import handleAbortMessage
    from core.handle.receiveAudioHandle import startToChat
    from core.handle.sendAudioHandle import sendAudioMessage
    from core.providers.tts.dto.dto import SentenceType

    blocked = {f'等待第{i}次': Event() for i in range(1, 4)}
    release = Event()
    submitted = []
    expired = Event()
    stalled = Event()
    partial = '中途斷線'
    timeout = '合成逾時'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            text = data['request']['text']
            submitted.append(text)
            def wait():
                if text in blocked:
                    blocked[text].set()
                if not release.wait(10):
                    expired.set()

            if text == '等待第1次':
                wait()  # Interrupt before HTTP headers.
            audio = b'late' if text in blocked else b'audio'
            body = json.dumps({'data': base64.b64encode(audio).decode()}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            try:
                self.end_headers()
                if text == '等待第2次':
                    wait()  # Interrupt before the first byte of the body.
                self.wfile.write(body[:6])
                if text == partial:
                    return  # Premature EOF.
                if text == timeout:
                    stalled.set()
                    wait()
                if text == '等待第3次':
                    wait()  # Interrupt a partial read.
                self.wfile.write(body[6:])
            except (BrokenPipeError, ConnectionResetError):
                pass  # The old HTTP client has already disconnected.

    def ask(text):
        (root / 'answer').write_text(text + '。')
        asyncio.run(startToChat(conn, text))

    def play(success=True):
        queue = conn.tts.tts_audio_queue
        frames = []
        while not queue.empty():
            item = queue.get_nowait()
            assert item[3] == conn.sentence_id
            if item[0] == SentenceType.MIDDLE:
                frames.append(item[1])
            asyncio.run(sendAudioMessage(conn, *item))
        assert frames == ([b'frame'] if success else [])
        assert not conn.client_is_speaking

    assert conn.tts.access_token == 'fixture'
    elapsed = []
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        server.daemon_threads = False
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        thread.start()
        conn.tts.api_url = f'http://127.0.0.1:{server.server_port}/tts'
        try:
            with ThreadPoolExecutor(1) as worker:
                try:
                    for text, entered in blocked.items():
                        ask(text)
                        running = worker.submit(conn.tts.tts_text_priority_thread)
                        assert entered.wait(2), 'The slow request never arrived'
                        assert not running.done()
                        before = time.monotonic()
                        asyncio.run(handleAbortMessage(conn))
                        running.result(timeout=2)
                        elapsed.append((time.monotonic() - before) * 1000)
                        assert conn.tts.tts_audio_queue.empty()
                        assert conn.sprout_speech.synthesis_job is None
                    before = time.monotonic()
                    ask('最新回答')
                    worker.submit(conn.tts.tts_text_priority_thread).result(timeout=2)
                    play()
                    fresh_ms = (time.monotonic() - before) * 1000
                    assert not release.is_set()
                    assert list(conn.sprout_speech.history) == [['最新回答', '最新回答。']]
                    conn.tts.tts_timeout = .3
                    for failed in (partial, timeout):
                        ask(failed)
                        worker.submit(conn.tts.tts_text_priority_thread).result(timeout=2)
                        play(success=False)
                        assert list(conn.sprout_speech.history) == [['最新回答', '最新回答。']]
                    assert stalled.is_set()
                    ask('恢復')
                    worker.submit(conn.tts.tts_text_priority_thread).result(timeout=2)
                    play()
                    assert submitted == [*blocked, '最新回答', partial, timeout, '恢復']
                    assert not expired.is_set()
                finally:
                    release.set()
        finally:
            release.set()
            server.shutdown()
            thread.join()
    assert conn.tts.tts_audio_queue.empty()
    assert list(conn.sprout_speech.history) == [['最新回答', '最新回答。'], ['恢復', '恢復。']]
    print('PASS premature EOF and timeout, no repeat POST, history retained and speech recovered')
    print(f'PASS 3 interrupted HTTP requests, worker freed in {max(elapsed):.1f} ms max, '
          f'fresh simulated playback finished in {fresh_ms:.1f} ms before old responses')
