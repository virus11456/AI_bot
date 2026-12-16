"""Small, bounded Responses SSE reader and per-utterance cancellation."""
from contextlib import contextmanager
import json
from threading import Lock

from . import brain


class Cancelled(Exception):
    pass


class Cancellation:
    def __init__(self):
        self._lock = Lock()
        self._interrupt = None
        self.cancelled = False

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def cancel(self):
        with self._lock:
            self.cancelled = True
            if self._interrupt:
                self._interrupt()

    @contextmanager
    def interrupt_with(self, callback):
        with self._lock:
            already_cancelled = self.cancelled
            if not already_cancelled:
                self._interrupt = callback
        try:
            if already_cancelled:
                callback()
            yield
        finally:
            with self._lock:
                self._interrupt = None


def events(reply, limit):
    data = []
    while limit > 0:
        line = reply.readline(limit + 1)
        limit -= len(line)
        if limit < 0 or not line:
            break
        line = line.rstrip(b'\r\n')
        if line.startswith(b'data:'):
            data.append(line[5:].lstrip(b' '))
        elif not line and data:
            event = json.loads(b'\n'.join(data))
            if not isinstance(event, dict):
                raise RuntimeError('Invalid GPT event')
            yield event
            data.clear()
    raise RuntimeError('Truncated or oversized GPT stream')


def answer_chunks(events_iter, response_text, *, on_emotion=None):
    # A split emotion prefix must never reach speech. Without a recognized
    # prefix wait for the final message and use the normal reply parser.
    raw = sent = ''
    message_id = None
    for event in events_iter:
        kind = event.get('type')
        if kind == 'response.output_item.added':
            item = event.get('item')
            if not isinstance(item, dict):
                raise RuntimeError('Invalid GPT output')
            if item.get('type') == 'reasoning':
                continue
            if (message_id is not None or item.get('type') != 'message'
                    or item.get('role') != 'assistant' or not item.get('id')):
                raise RuntimeError('Unexpected GPT output')
            message_id = item['id']
        elif kind == 'response.output_text.delta':
            delta = event.get('delta')
            if (not message_id or event.get('item_id') != message_id
                    or not isinstance(delta, str) or len(raw) + len(delta) > 4096):
                raise RuntimeError('Invalid GPT delta')
            raw += delta
            label, mark, body = raw.partition('|')
            if not mark or label.strip() not in brain.EMOTIONS:
                continue
            text = ' '.join(body.split())[:360]
            if len(text) > len(sent):
                if not sent and on_emotion is not None:
                    on_emotion(label.strip())
                yield text[len(sent):]
                sent = text
        elif kind == 'response.completed':
            final = response_text(event.get('response'))
            if raw and raw != final:
                raise RuntimeError('GPT stream differs from final message')
            emotion, answer = brain.parse_reply(final)
            if not answer.startswith(sent):
                raise RuntimeError('Inconsistent GPT answer')
            if len(answer) > len(sent):
                if not sent and on_emotion is not None:
                    on_emotion(emotion)
                yield answer[len(sent):]
            return
        elif kind in ('error', 'response.failed', 'response.incomplete', 'response.refusal.delta'):
            raise RuntimeError('Incomplete GPT stream')
    raise RuntimeError('Missing GPT completion')
