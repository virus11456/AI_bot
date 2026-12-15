"""Transport tests. No real account, network or speech service."""
import asyncio
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from sprout_gpt import synthesis


class SynthesisTest(unittest.TestCase):
    def fetch(self, chunks, *, status=200):
        async def stream(size):
            for chunk in chunks:
                yield chunk

        client = MagicMock()
        client.__aenter__.return_value = client
        reply = SimpleNamespace(status=status, content=SimpleNamespace(iter_chunked=stream))
        client.post.return_value.__aenter__.return_value = reply
        module = SimpleNamespace(ClientSession=lambda: client)
        headers = {'Authorization': 'fixture'}
        data = {'request': {'text': '第一句。'}}
        with patch.dict(sys.modules, {'aiohttp': module}):
            try:
                return asyncio.run(synthesis.fetch_audio('https://tts.invalid', data, headers, 1))
            finally:
                client.post.assert_called_once_with('https://tts.invalid', json=data,
                                                    headers=headers, allow_redirects=False)
                client.__aexit__.assert_awaited_once()

    def test_reads_split_response_body(self):
        self.assertEqual(self.fetch([b'{"data":"YXV', b'kaW8="}']), b'audio')

    def test_rejects_errors_and_redirects_without_echoing_response(self):
        for status in (301, 307, 401, 429, 500):
            with self.subTest(status=status), self.assertRaisesRegex(RuntimeError, '^Speech request failed$'):
                self.fetch([b'secret'], status=status)

    def test_invalid_or_missing_audio(self):
        for value in (None, {}, {'data': ''}, {'data': 'bad!'}, {'data': 1}):
            with self.subTest(value=value), self.assertRaises((ValueError, RuntimeError)):
                self.fetch([json.dumps(value).encode()])

    def test_limits_body_across_chunks(self):
        with patch.object(synthesis, 'MAX_BODY', 10), self.assertRaisesRegex(RuntimeError, 'too large'):
            self.fetch([b'123456', b'78901'])


if __name__ == '__main__':
    unittest.main()
