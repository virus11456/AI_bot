"""Per-connection speech turns for the pinned XiaoZhi standalone integration."""
import asyncio
from collections import deque
import threading
import time
import uuid

from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO

from . import synthesis
from .phrases import phrases, spoken_text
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
        self.synthesis_job = None

    def _current(self, token):
        return self.active is token and self.sentence_id == self.conn.sentence_id

    def _put(self, stage, text=None, *, phrase=False):
        kind = ContentType.TEXT if text is not None else ContentType.ACTION
        message = TTSMessageDTO(self.sentence_id, stage, kind, content_detail=text)
        if phrase:
            message.sprout_phrase = True
            self.phrases_without_audio += 1
        self.conn.tts.tts_text_queue.put(message)

    def abort(self, *, close=False):
        with self.lock:
            if close:
                self.history.clear()
            if self.active is None:
                return
            token = self.active
            job, self.synthesis_job = self.synthesis_job, None
            self.active = self.pending = None
            self.conn.tts.clear_tts_text(self.sentence_id)
            # Invalidate late TTS frames even after client_abort returns to False.
            if self.conn.sentence_id == self.sentence_id:
                self.conn.sentence_id = uuid.uuid4().hex
        if job is not None:
            job.cancel()
        token.cancel()

    def start(self, text):
        from .sprout_gpt import _question

        self.abort()
        token = Cancellation()
        with self.lock:
            self.active = token
            self.phrases_without_audio = 0
            self.awaiting_frame = False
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
            chunks = self.provider.speech_chunks(token, question, history)
            for raw in phrases(chunks):
                parts.append(raw)
                text = spoken_text(raw)
                with self.lock:
                    if not self._current(token):
                        return
                    if text:
                        self._put(SentenceType.MIDDLE, text, phrase=True)
            answer = ''.join(parts)
            with self.lock:
                if not self._current(token):
                    return
                if not spoken_text(answer):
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
                    self._error()

    async def synthesize(self, sentence_id, tts, payload):
        # XiaoZhi calls this from a TTS worker with a short-lived event loop.
        # Keep network I/O on the connection loop, separate from GPT cancellation.
        with self.lock:
            if (not self.active or self.audio_failed or sentence_id != self.sentence_id
                    or sentence_id != self.conn.sentence_id):
                return None
            task = synthesis.fetch_audio(tts.api_url, payload, tts.header, tts.tts_timeout)
            try:
                job = asyncio.run_coroutine_threadsafe(task, self.conn.loop)
            except RuntimeError:
                task.close()
                self.audio_failed = True
                return None
            self.synthesis_job = job
        try:
            audio = await asyncio.wait_for(asyncio.wrap_future(job), timeout=tts.tts_timeout)
        except asyncio.CancelledError:
            return None
        except Exception as exc:
            self.fail_audio(sentence_id)
            self.conn.logger.warning('Sprout synthesis failed: ' + type(exc).__name__)
            return None
        finally:
            with self.lock:
                if self.synthesis_job is job:
                    self.synthesis_job = None
        with self.lock:
            if self.active and self.sentence_id == sentence_id == self.conn.sentence_id:
                return audio
        return None

    def fail_audio(self, sentence_id):
        with self.lock:
            if self.active and self.sentence_id == sentence_id:
                self.audio_failed = True

    def mark_audio(self, sentence_id, *, start=False):
        # Each phrase must produce a frame. Extra frames from another phrase
        # cannot compensate for a dropped or empty synthesis result.
        with self.lock:
            if not self.active or self.sentence_id != sentence_id:
                return
            if start:
                self.awaiting_frame = self.phrases_without_audio > 0
            elif self.awaiting_frame:
                self.awaiting_frame = False
                self.phrases_without_audio -= 1

    def finish(self, sentence_id):
        with self.lock:
            if self.active is None or not self.conn.sentence_id == self.sentence_id == sentence_id:
                return
            if self.pending and self.phrases_without_audio == 0 and not self.audio_failed:
                self.history.append(self.pending)
                self.last = time.monotonic()
            self.active = self.pending = None
            self.conn.tts.clear_tts_text(sentence_id)
