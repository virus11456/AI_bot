"""Offline model selection checks. No Codex executable, account or network."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from sprout_gpt import brain
from sprout_gpt.backend import XiaoZhiGPT
from sprout_gpt.stream import Cancellation


class CodexModelTest(unittest.TestCase):
    def setUp(self):
        def start(ctx):
            mock = ctx.start()
            self.addCleanup(ctx.stop)
            return mock

        start(patch.dict(os.environ, {'HOME': '/fixture', 'PATH': '/fixture'}, clear=True))
        start(patch('sprout_gpt.backend._api_reply', side_effect=AssertionError))
        self.cli = start(patch('sprout_gpt.brain.subprocess.Popen', side_effect=self.reply))

    @staticmethod
    def reply(args, **kwargs):
        Path(args[args.index('-o') + 1]).write_text('happy|Hi!')
        proc = Mock(returncode=0)
        proc.communicate.return_value = (None, b'')
        return proc

    def requested_models(self):
        models = []
        for call in self.cli.call_args_list:
            args = call.args[0]
            self.assertEqual(args[:3], ['codex', 'exec', '--model'])
            self.assertEqual(args.count('--model'), 1)
            self.assertIn('--ignore-user-config', args)
            self.assertEqual(args[args.index('--sandbox') + 1], 'read-only')
            self.assertEqual(call.kwargs['env'], {'HOME': '/fixture', 'PATH': '/fixture'})
            models.append(args[3])
        return models

    def test_independent_instances_and_direct_default(self):
        first = XiaoZhiGPT()
        os.environ.update(SPROUT_CODEX_MODEL='gpt-6.1-terra', SPROUT_OPENAI_API_KEY='fixture',
                          CODEX_HOME='/other', OPENAI_API_KEY='fixture')
        second = XiaoZhiGPT()
        os.environ['SPROUT_CODEX_MODEL'] = 'gpt-6-luna'
        self.assertEqual(second.ask('Hello'), ('happy', 'Hi!'))
        self.assertEqual(first.ask('Hello'), ('happy', 'Hi!'))
        self.assertEqual(list(second.stream('Hello', [], Cancellation())), ['Hi!'])
        self.assertEqual(brain.ask('Hello'), ('happy', 'Hi!'))
        self.assertEqual(self.requested_models(),
                         ['gpt-6.1-terra', 'gpt-6.2-sol', 'gpt-6.1-terra', 'gpt-6.2-sol'])

    def test_invalid_id_fails_before_launch(self):
        for value in ('', ' ', '--model', 'https://invalid', 'gpt-6.1-terra\n',
                      'gpt-6.1-terra --help', 'gpt-6/../x', 'gpt-6..1', 'gpt-' + '1' * 81):
            os.environ['SPROUT_CODEX_MODEL'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '^Invalid Codex GPT model ID$'):
                XiaoZhiGPT()
        self.cli.assert_not_called()

    def test_unavailable_model_never_retries_or_uses_api(self):
        os.environ['SPROUT_CODEX_MODEL'] = 'gpt-999-fixture'
        provider = XiaoZhiGPT()
        failed = Mock(returncode=1)
        failed.communicate.return_value = (None, b'private diagnostic')
        self.cli.side_effect = None
        self.cli.return_value = failed
        with self.assertRaisesRegex(RuntimeError, '^GPT unavailable$'):
            provider.ask('Hello')
        self.assertEqual(self.requested_models(), ['gpt-999-fixture'])
        with self.assertRaisesRegex(RuntimeError, '^GPT unavailable$'):
            list(provider.stream('Hello', [], Cancellation()))
        self.assertEqual(self.requested_models(), ['gpt-999-fixture'] * 2)

    def test_explicit_api_keeps_separate_model(self):
        os.environ.update(SPROUT_XIAOZHI_BACKEND='openai', SPROUT_OPENAI_MODEL='gpt-test',
                          SPROUT_OPENAI_API_KEY='fixture', SPROUT_CODEX_MODEL='invalid')
        self.assertEqual(XiaoZhiGPT().model, 'gpt-test')
        self.cli.assert_not_called()


if __name__ == '__main__':
    unittest.main()
