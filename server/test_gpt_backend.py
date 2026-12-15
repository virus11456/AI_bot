"""Offline tests for GPT selection, request boundaries and the live-check command."""
from contextlib import redirect_stdout
import io
import json
import os
import unittest
from unittest.mock import Mock, patch

import check_gpt
from sprout_gpt import brain
from sprout_gpt.backend import MAX_RESPONSE, XiaoZhiGPT


def response(text):
    return {'status': 'completed', 'output': [
        {'type': 'reasoning', 'summary': []},
        {'type': 'message', 'role': 'assistant', 'status': 'completed',
         'content': [{'type': 'output_text', 'text': text}]},
    ]}


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            'SPROUT_XIAOZHI_BACKEND': 'openai', 'SPROUT_OPENAI_MODEL': 'gpt-test',
            'SPROUT_OPENAI_API_KEY': 'fixture-only',
        }, clear=True))
        self.connect = self.enterContext(patch('http.client.HTTPSConnection'))
        self.cli = self.enterContext(patch.object(brain, 'ask', side_effect=AssertionError))
        self.conn = self.connect.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = json.dumps(response('happy|海水含有鹽分。')).encode()

    def test_default_never_uses_api_even_when_cli_fails_and_key_is_present(self):
        del os.environ['SPROUT_XIAOZHI_BACKEND']
        self.cli.side_effect = brain.GPTLoginError()
        with self.assertRaises(brain.GPTLoginError):
            XiaoZhiGPT().ask('Hello')
        self.cli.assert_called_once()
        self.connect.assert_not_called()

    def test_invalid_configuration_cannot_start(self):
        for key, value in [('SPROUT_XIAOZHI_BACKEND', 'auto'), ('SPROUT_OPENAI_MODEL', ''),
                           ('SPROUT_OPENAI_MODEL', 'https://example.invalid'),
                           ('SPROUT_OPENAI_API_KEY', ''), ('SPROUT_OPENAI_API_KEY', 'abc\nxyz')]:
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                XiaoZhiGPT()
        self.connect.assert_not_called()

    def test_fixed_endpoint_and_minimal_context(self):
        prior = [['Why?', 'Because.']]
        self.assertEqual(XiaoZhiGPT().ask('海水呢？', prior), ('happy', '海水含有鹽分。'))
        self.connect.assert_called_once_with('api.openai.com', timeout=37)
        self.conn.request.assert_called_once()
        request = self.conn.request.call_args
        self.assertEqual(request.args, ('POST', '/v1/responses'))
        self.assertEqual(request.kwargs['headers']['Authorization'], 'Bearer fixture-only')
        body = json.loads(request.kwargs['body'])
        self.assertEqual(json.loads(body['input']), {'question': '海水呢？', 'history': prior})
        self.assertNotIn('海水呢？', body['instructions'])
        self.assertNotIn('fixture-only', str(body))
        self.assertEqual(body['model'], 'gpt-test')
        self.assertIs(body['store'], False)
        self.assertEqual(body['tools'], [])
        self.assertEqual(body['max_output_tokens'], 512)
        self.conn.close.assert_called_once()
        self.cli.assert_not_called()

    def test_http_failure_never_redirects_retries_or_exposes_error_body(self):
        for status in (301, 307, 401, 403, 429, 503):
            self.connect.reset_mock()
            self.reply.status = status
            error = brain.GPTLoginError if status == 401 else RuntimeError
            with self.subTest(status=status), self.assertRaises(error):
                XiaoZhiGPT().ask('Hello')
            self.conn.request.assert_called_once()
            self.reply.read.assert_not_called()
            self.conn.close.assert_called_once()
        self.cli.assert_not_called()

    def test_no_partial_answers_or_tools(self):
        for raw in [b'bad json', b' ' * (MAX_RESPONSE + 1), b'null',
                    json.dumps(response('')).encode(),
                    json.dumps(response('partial') | {'status': 'incomplete'}).encode(),
                    json.dumps({'status': 'completed', 'output': [{'type': 'function_call'}]}).encode(),
                    json.dumps(response('hello') | {'error': 'private error'}).encode()]:
            self.reply.read.return_value = raw
            with self.assertRaises(RuntimeError) as exc:
                XiaoZhiGPT().ask('Hello')
            self.assertNotIn('private', str(exc.exception))
        self.cli.assert_not_called()

    def test_timeout_stops_and_closes(self):
        self.conn.getresponse.side_effect = TimeoutError('private')
        with self.assertRaises(brain.GPTTimeoutError):
            XiaoZhiGPT().ask('Hello')
        self.conn.close.assert_called_once()
        self.cli.assert_not_called()

    def test_check_command_requires_explicit_matching_backend(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(check_gpt.main([]), 0)
            self.assertEqual(check_gpt.main(['--live', 'codex']), 1)
        self.connect.assert_not_called()
        self.cli.assert_not_called()
        self.assertNotIn('fixture-only', output.getvalue())

    def test_check_stops_on_bad_answer_and_redacts_reply(self):
        output = io.StringIO()
        self.reply.read.return_value = json.dumps(response('neutral|private reply')).encode()
        with redirect_stdout(output):
            self.assertEqual(check_gpt.main(['--live', 'openai', '--bilingual']), 1)
        self.conn.request.assert_called_once()
        self.assertNotIn('private', output.getvalue())

    def test_four_turns_and_language_isolation(self):
        self.reply.read.side_effect = [json.dumps(response('happy|' + text)).encode()
                                       for text in ('5 顆。', '8顆', '7 apples.', '3 apples')]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(check_gpt.main(['--live', 'openai', '--bilingual']), 0)
        inputs = [json.loads(json.loads(c.kwargs['body'])['input'])
                  for c in self.conn.request.call_args_list]
        self.assertEqual(len(inputs), 4)
        self.assertEqual(inputs[0]['history'], [])
        self.assertEqual(inputs[1]['history'], [[inputs[0]['question'], '5 顆。']])
        self.assertEqual(inputs[2]['history'], [])
        self.assertEqual(inputs[3]['history'], [[inputs[2]['question'], '7 apples.']])

    def test_cli_status_is_local_and_diagnostics_are_private(self):
        del os.environ['SPROUT_XIAOZHI_BACKEND']
        output = io.StringIO()
        with patch('check_gpt.subprocess.run') as run, redirect_stdout(output):
            run.side_effect = [
                Mock(returncode=0),
                Mock(returncode=0, stdout=b'--ephemeral --ignore-user-config --ignore-rules --disable '
                                          b'--sandbox --skip-git-repo-check --output-last-message'),
                Mock(returncode=1, stderr=b'private details'),
            ]
            self.assertEqual(check_gpt.main(['--live', 'codex']), 1)
            self.assertEqual(run.call_args.args[0], ['codex', 'login', 'status'])
        self.assertNotIn('private', output.getvalue())
        self.assertIn('GPTLoginError', output.getvalue())
        self.cli.assert_not_called()
        self.connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
