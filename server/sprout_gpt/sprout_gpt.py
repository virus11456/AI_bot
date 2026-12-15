"""Text-only LLM plug-in for the community xiaozhi-esp32-server Python backend."""
from contextlib import contextmanager
import json
import threading

from core.providers.llm.base import LLMProviderBase

from .backend import XiaoZhiGPT
from .stream import Cancellation


def _question(content):
    if not isinstance(content, str):
        raise ValueError("Expected a text question")
    text = content.strip()
    if text.startswith("{"):
        try:
            envelope = json.loads(text)
        except json.JSONDecodeError:
            envelope = None
        if isinstance(envelope, dict) and "content" in envelope:
            # XiaoZhi may add voiceprint and emotion metadata to the ASR result.
            value = envelope["content"]
            text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > 480:
        raise ValueError("Invalid question length")
    return text


def dialogue_text(dialogue):
    """Use only complete, adjacent user/assistant pairs in this request."""
    if not dialogue or dialogue[-1].get("role") != "user":
        raise ValueError("Expected a final user turn")
    question = _question(dialogue[-1].get("content"))
    history = []
    for end in (len(dialogue) - 2, len(dialogue) - 4):
        if end < 1:
            break
        user, reply = dialogue[end - 1], dialogue[end]
        answer = reply.get("content")
        if (user.get("role") != "user" or reply.get("role") != "assistant"
                or reply.get("tool_calls") or not isinstance(answer, str) or not answer.strip()):
            break
        try:
            previous = _question(user.get("content"))
        except ValueError:
            break
        history.insert(0, [previous, answer.strip()[:360]])
    return question, history


class LLMProvider(LLMProviderBase):
    """No shared conversation state. XiaoZhi owns ASR, session history and TTS."""

    def __init__(self, config):
        self.backend = XiaoZhiGPT()
        self._busy = threading.Lock()
        self._owner = None

    @contextmanager
    def _slot(self, token):
        # A cancelled request can still be unwinding (e.g. during DNS lookup).
        # It must neither block its replacement nor release the new owner's slot.
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("Sprout GPT busy")
        try:
            token.check()
            if self._owner is not None and not self._owner.cancelled:
                raise RuntimeError("Sprout GPT busy")
            self._owner = token
        finally:
            self._busy.release()
        try:
            yield
        finally:
            with self._busy:
                if self._owner is token:
                    self._owner = None

    def response(self, session_id, dialogue, **kwargs):
        question, history = dialogue_text(dialogue)
        with self._slot(Cancellation()):
            _, answer = self.backend.ask(question, history)
        yield answer

    def start_sprout(self, conn, text):
        from .speech import SpeechSession
        if not hasattr(conn, "sprout_speech"):
            conn.sprout_speech = SpeechSession(conn, self)
        conn.sprout_speech.start(text)

    def speech_chunks(self, token, question, history):
        with self._slot(token):
            yield from self.backend.stream(question, history, token)

    def response_with_functions(self, session_id, dialogue, functions=None, **kwargs):
        raise NotImplementedError("Configure Intent: nointent for this text-only provider")
