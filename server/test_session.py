"""Session and audio reuse tests without a CLI, models or network."""
import os
import json
import unittest
from unittest.mock import Mock, patch

import voice


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.engine = voice.Voice.__new__(voice.Voice)
        self.engine._init_session()
        self.engine.recognize = Mock(return_value='Question')
        self.engine.speak = Mock(return_value=b'audio')
        self.engine.captions = Mock(return_value=[b'page'])
        self.engine.traditional = Mock()
        self.engine.traditional.convert.side_effect = lambda s: s
        self.ask = self.enterContext(patch('voice.ask', return_value=('happy', 'Answer')))
        self.enterContext(patch('voice.threading.Timer'))
        self.enterContext(patch.dict(os.environ, EN_VOICE='0', ZH_VOICE='3'))

    def test_new_question_and_emotion_still_go_to_gpt(self):
        self.engine.respond(b'one')
        self.engine.recognize.return_value = 'Follow up'
        self.ask.return_value = 'thinking', 'Answer'
        emotion, _, audio = self.engine.respond(b'two')
        self.assertEqual((emotion, audio), ('thinking', b'audio'))
        self.engine.speak.assert_called_once_with('Answer', 0)
        self.assertEqual(self.ask.call_count, 2)
        self.ask.assert_called_with('Follow up', [['Question', 'Answer']])
        self.assertTrue(self.engine.timings['reused'])

    def test_voice_change(self):
        self.ask.return_value = 'happy', '你好'
        self.engine.respond(b'one')
        os.environ['ZH_VOICE'] = '4'
        self.engine.respond(b'two')
        self.assertEqual(self.engine.speak.call_count, 2)
        self.engine.speak.assert_called_with('你好', 4)

    def test_two_turn_limit(self):
        for answer in ['A', 'B', 'A', 'C', 'B']:
            self.ask.return_value = 'happy', answer
            self.engine.respond(b'question')
        self.assertEqual(self.engine.speak.call_count, 4)
        self.assertEqual(self.engine.history, [['Question', 'C'], ['Question', 'B']])

    def test_expiry(self):
        self.engine.respond(b'one')
        self.engine.last -= 180
        self.engine.forget()
        self.assertFalse(self.engine.turns)
        self.engine.respond(b'two')
        self.ask.assert_called_with('Question', [])
        self.assertEqual(self.engine.speak.call_count, 2)

    def test_failure_never_replays(self):
        self.engine.respond(b'one')
        self.ask.side_effect = RuntimeError('unavailable')
        with self.assertRaises(RuntimeError):
            self.engine.respond(b'two')
        self.assertEqual(len(self.engine.turns), 1)
        self.engine.speak.assert_called_once()

    def test_partial_audio_is_not_cached(self):
        self.ask.return_value = 'happy', '先說第一句話，再說第二句話。'
        self.engine.speak.side_effect = [b'part', RuntimeError('failed')]
        first = Mock()
        with self.assertRaises(RuntimeError):
            self.engine.respond(b'one', on_first=first)
        first.assert_called_once_with(b'part')
        self.assertFalse(self.engine.turns)

    def test_parallel_reply_uses_both_engines_and_keeps_order(self):
        self.engine.tail_tts = Mock()
        self.engine.simplified = Mock()
        self.engine.simplified.convert.side_effect = lambda text: text
        self.engine._synthesize = Mock(return_value=b'tail')
        self.engine.speak.return_value = b'head'
        self.ask.return_value = 'happy', '先說第一句話，再說第二句話。'
        self.engine.worker = self.enterContext(voice.ThreadPoolExecutor(max_workers=1))
        _, _, audio = self.engine.respond(b'one')
        self.assertEqual(audio, b'headtail')
        self.engine.speak.assert_called_once_with('先說第一句話，', 3)
        self.engine._synthesize.assert_called_once_with(self.engine.tail_tts, '再說第二句話。', 3)
        self.assertEqual(self.engine.history, [['Question', self.ask.return_value[1]]])

    def test_brief_prompt_preserves_context_and_question(self):
        prior = [['上個問題', '上個答案']]
        for mode, prefix in [('0', 'Give one short sentence'), ('1', 'Aim for 16 Chinese')]:
            os.environ['SPROUT_BRIEF'] = mode
            instruction, data = voice.prompt('Why?', prior).split('spoken question as JSON: ', 1)
            self.assertIn(prefix, instruction)
            self.assertEqual(json.loads(data), {'question': 'Why?', 'history': prior})
        os.environ['SPROUT_BRIEF'] = 'bad'
        with self.assertRaises(ValueError):
            voice.brief_mode()

    def test_thread_setting(self):
        for value in ('1', '2', '4'):
            os.environ['SPROUT_THREADS'] = value
            self.assertEqual(voice.voice_threads(), int(value))
        for value in ('0', '-1', '5', 'invalid'):
            os.environ['SPROUT_THREADS'] = value
            with self.assertRaises(ValueError):
                voice.voice_threads()


if __name__ == '__main__':
    unittest.main()
