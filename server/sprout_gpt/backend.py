"""One explicitly selected GPT transport for the community XiaoZhi plug-in."""
import http.client
import json
import os
import re

from . import brain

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


def _api_answer(model, key, text, history):
    body = json.dumps({
        'model': model,
        'instructions': brain.instructions(),
        'input': brain.question_json(text, history),
        'store': False, 'tools': [], 'max_output_tokens': 512,
    }).encode()
    # No configurable origin, redirects or application-level retries.
    conn = http.client.HTTPSConnection('api.openai.com', timeout=37)
    try:
        conn.request('POST', '/v1/responses', body=body, headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
        })
        reply = conn.getresponse()
        if reply.status == 401:
            raise brain.GPTLoginError('GPT authentication failed')
        if reply.status != 200:
            raise RuntimeError(f'GPT API HTTP {reply.status}')
        raw = reply.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise RuntimeError('GPT response too large')
        return brain.parse_reply(_response_text(json.loads(raw)))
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
            self.model = brain.MODEL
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
            return brain.ask(text, history)
        return _api_answer(self.model, self._key, text, history)
