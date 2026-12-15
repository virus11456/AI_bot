"""Per-connection speech turns for the pinned XiaoZhi standalone integration."""
from collections import deque
import threading
import time
import uuid

from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO

from .stream import Cancellation, Cancelled


class SpeechSession:
    """The connection thread owns start, abort, finish and close."""

    def __init__(self, conn, provider):
        self.conn = conn
        self.provider = provider
        self.lock = threading.Lock()
        self.history = deque(maxlen=4)
        self.last = 0
        self.active = None
        self.pending = None
        self.sentence_id = None

    def _current(self, token):
        return self.active is token and self.sentence_id == self.conn.sentence_id

    def _put(self, stage, text=None):
        kind = ContentType.TEXT if text is not None else ContentType.ACTION
        self.conn.tts.tts_text_queue.put(
            TTSMessageDTO(self.sentence_id, stage, kind, content_detail=text))

    def abort(self, *, close=False):
        with self.lock:
            if close:
                self.history.clear()
            if self.active is None:
                return
            token = self.active
            self.active = self.pending = None
            self.conn.tts.clear_tts_text(self.sentence_id)
            # Invalidate late TTS frames even after client_abort returns to False.
            if self.conn.sentence_id == self.sentence_id:
                self.conn.sentence_id = uuid.uuid4().hex
        token.cancel()

    def start(self, text):
        from .sprout_gpt import _question

        self.abort()
        token = Cancellation()
        with self.lock:
            self.active = token
            self.audio_sent = False
            self.audio_failed = False
            self.sentence_id = self.conn.sentence_id = uuid.uuid4().hex
            self._put(SentenceType.FIRST)
            if time.monotonic() - self.last >= 180:
                self.history.clear()
            try:
                question = _question(text)
            except ValueError:
                self._error()
                return
            reset = question.casefold().rstrip('。.!！')
            if reset in ('清除對話記憶', '清除对话记忆', 'clear chat history'):
                self.history.clear()
                self._put(SentenceType.MIDDLE, 'History cleared.' if reset.isascii() else '已清除對話記憶。')
                self._put(SentenceType.LAST)
                return
            history = list(self.history)
        try:
            self.conn.executor.submit(self._generate, token, question, history)
        except RuntimeError:
            with self.lock:
                if self._current(token):
                    self._error()

    def _error(self):
        self.pending = None
        self._put(SentenceType.MIDDLE, self.conn.config.get('system_error_response') or '請稍後再試。')
        self._put(SentenceType.LAST)

    def _generate(self, token, question, history):
        parts = []
        try:
            token.check()
            for chunk in self.provider.speech_chunks(token, question, history):
                with self.lock:
                    if not self._current(token):
                        return
                    self._put(SentenceType.MIDDLE, chunk)
                    parts.append(chunk)
            answer = ''.join(parts)
            with self.lock:
                if not self._current(token):
                    return
                if not answer:
                    self._error()
                    return
                self.conn.tts.store_tts_text(self.sentence_id, answer)
                self.pending = [question, answer]
                self._put(SentenceType.LAST)
        except Cancelled:
            return
        except Exception as exc:
            with self.lock:
                if self._current(token):
                    self.conn.logger.warning('Sprout GPT failed: ' + type(exc).__name__)
                    if parts:
                        # Drop any buffered, unfinished phrase before the error message.
                        self._put(SentenceType.FIRST)
                    self._error()

    def fail_audio(self, sentence_id):
        with self.lock:
            if self.active and self.sentence_id == sentence_id:
                self.audio_failed = True

    def mark_audio(self, sentence_id):
        with self.lock:
            if self.active and self.sentence_id == sentence_id:
                self.audio_sent = True

    def finish(self, sentence_id):
        with self.lock:
            if self.active is None or not self.conn.sentence_id == self.sentence_id == sentence_id:
                return
            if self.pending and self.audio_sent and not self.audio_failed:
                self.history.append(self.pending)
                self.last = time.monotonic()
            self.active = self.pending = None
            self.conn.tts.clear_tts_text(sentence_id)
