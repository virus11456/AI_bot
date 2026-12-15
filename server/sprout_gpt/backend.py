"""One explicitly selected GPT transport for the community XiaoZhi plug-in."""
from contextlib import nullcontext, suppress
import http.client
import json
import os
import re
import socket

from . import brain
from .stream import answer_chunks, events

MAX_RESPONSE = 256 * 1024


def _response_text(response):
    """Accept only a complete assistant message, ignoring reasoning items."""
    if (not isinstance(response, dict) or response.get('status') != 'completed'
            or response.get('error') is not None or not isinstance(response.get('output'), list)):
        raise RuntimeError('Incomplete GPT response')
    messages = []
    for item in response['output']:
        if not isinstance(item, dict):
            raise RuntimeError('Invalid GPT output')
        if item.get('type') == 'reasoning':
            continue
        if (item.get('type') != 'message' or item.get('role') != 'assistant'
                or item.get('status') != 'completed' or not isinstance(item.get('content'), list)):
            raise RuntimeError('Unexpected GPT output')
        messages.append(item['content'])
    if len(messages) != 1 or not messages[0]:
        raise RuntimeError('Expected one GPT answer')
    parts = []
    for part in messages[0]:
        if (not isinstance(part, dict) or part.get('type') != 'output_text'
                or not isinstance(part.get('text'), str)):
            raise RuntimeError('Expected a text answer')
        parts.append(part['text'])
    return ''.join(parts)


def _api_reply(model, key, text, history, cancel=None):
    payload = {
        'model': model,
        'instructions': brain.instructions(),
        'input': brain.question_json(text, history),
        'store': False, 'tools': [], 'max_output_tokens': 512,
    }
    if cancel:
        cancel.check()
        payload['stream'] = True
        payload['instructions'] += 'Use short spoken clauses with natural punctuation.'
    body = json.dumps(payload).encode()
    # No configurable origin, redirects or application-level retries.
    conn = http.client.HTTPSConnection('api.openai.com', timeout=37)
    try:
        if cancel:
            # If interrupted during DNS or TLS setup, do not submit the prompt.
            conn.connect()
            sock = conn.sock

        def interrupt():
            if sock:
                with suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

        with cancel.interrupt_with(interrupt) if cancel else nullcontext():
            if cancel:
                cancel.check()
            conn.request('POST', '/v1/responses', body=body, headers={
                'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
            })
            reply = conn.getresponse()
            if reply.status == 401:
                raise brain.GPTLoginError('GPT authentication failed')
            if reply.status != 200:
                raise RuntimeError(f'GPT API HTTP {reply.status}')
            if cancel:
                for chunk in answer_chunks(events(reply, MAX_RESPONSE), _response_text):
                    cancel.check()
                    yield chunk
            else:
                raw = reply.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise RuntimeError('GPT response too large')
                yield brain.parse_reply(_response_text(json.loads(raw)))
    except TimeoutError:
        raise brain.GPTTimeoutError('GPT timed out') from None
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise RuntimeError('GPT API unavailable') from None
    finally:
        conn.close()


class XiaoZhiGPT:
    """Select at startup. A CLI failure never enables a billed API call."""

    def __init__(self):
        brain.brief_mode()
        self.name = os.getenv('SPROUT_XIAOZHI_BACKEND', 'codex')
        if self.name == 'codex':
            self.model = brain.validate_codex_model(os.getenv('SPROUT_CODEX_MODEL', brain.MODEL))
        elif self.name == 'openai':
            self.model = os.getenv('SPROUT_OPENAI_MODEL', '')
            if not re.fullmatch(r'gpt-[a-zA-Z0-9._-]{1,80}', self.model):
                raise ValueError('Set SPROUT_OPENAI_MODEL to a GPT model ID')
            self._key = os.getenv('SPROUT_OPENAI_API_KEY', '')
            if not re.fullmatch(r'[!-~]+', self._key):
                raise ValueError('Set SPROUT_OPENAI_API_KEY on the test host')
        else:
            raise ValueError('SPROUT_XIAOZHI_BACKEND must be codex or openai')

    def ask(self, text, history=()):
        if self.name == 'codex':
            return brain.ask(text, history, model=self.model)
        answer, = _api_reply(self.model, self._key, text, history)
        return answer

    def stream(self, text, history, cancel):
        if self.name == 'codex':
            _, answer = brain.ask(text, history, cancel=cancel, model=self.model)
            yield answer
        else:
            yield from _api_reply(self.model, self._key, text, history, cancel)
