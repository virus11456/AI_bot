"""Offline checks for streamed text, cancellation and short-lived dialogue."""
import importlib
import io
import os
from pathlib import Path
import queue
import shlex
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from sprout_gpt import brain
from sprout_gpt.backend import _api_reply, _response_text
from sprout_gpt.stream import Cancellation, Cancelled, answer_chunks, events


def start():
    return {'type': 'response.output_item.added',
            'item': {'id': 'msg', 'type': 'message', 'role': 'assistant'}}


def delta(text):
    return {'type': 'response.output_text.delta', 'item_id': 'msg', 'delta': text}


def done(text):
    item = dict(start()['item'], status='completed', content=[{'type': 'output_text', 'text': text}])
    return {'type': 'response.completed', 'response': {'status': 'completed', 'output': [item]}}


class StreamTest(unittest.TestCase):
    def test_no_label_or_reasoning_and_no_duplicate_final(self):
        first = {'type': 'response.output_item.added', 'item': {'type': 'reasoning'}}
        chunks = answer_chunks([first, start(), delta('hap'), delta('py| Hello'),
                                delta(' '), delta('again!'), done('happy| Hello again!')], _response_text)
        self.assertEqual(list(chunks), ['Hello', ' again!'])

    def test_unlabelled_reply_waits_for_completion(self):
        self.assertEqual(list(answer_chunks([start(), delta('Hi'), done('Hi')], _response_text)), ['Hi'])

    def test_sse_framing_and_size(self):
        lines = b': heartbeat\r\nevent: example\r\ndata: {"a":\r\ndata: 1}\r\n\r\n'
        self.assertEqual(next(events(io.BytesIO(lines), 1024)), {'a': 1})
        for raw in (lines[:16], b'data: ' + b'x' * 64):
            with self.assertRaises(RuntimeError):
                next(events(io.BytesIO(raw), 20))

    def test_reject_wrong_item_failure_and_mismatch_after_first_phrase(self):
        for event in (done('happy|other'), dict(delta('next'), item_id='different'),
                      {'type': 'response.incomplete'}, {'type': 'response.failed'},
                      {'type': 'response.output_item.added', 'item': {'type': 'function_call'}}):
            chunks = answer_chunks([start(), delta('happy|第一句。'), event], _response_text)
            self.assertEqual(next(chunks), '第一句。')
            with self.assertRaises(RuntimeError):
                next(chunks)

    def test_cancel_running_cli_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            ready = Path(tmp) / 'ready'
            program = Path(tmp) / 'codex'
            code = "from pathlib import Path; import time; Path(%r).touch(); time.sleep(20)" % str(ready)
            program.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-I', '-c', code]))
            program.chmod(0o700)
            token = Cancellation()
            with patch.dict(os.environ, {'PATH': tmp, 'HOME': tmp}, clear=True), ThreadPoolExecutor(1) as pool:
                future = pool.submit(brain.ask, 'Hello', cancel=token)
                try:
                    deadline = time.monotonic() + 3
                    while not ready.exists() and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(ready.exists())
                finally:
                    token.cancel()
                with self.assertRaises(Cancelled):
                    future.result(timeout=2)

    def test_abort_during_api_connect_skips_prompt(self):
        token = Cancellation()
        with patch('http.client.HTTPSConnection') as connect:
            conn = connect.return_value
            conn.connect.side_effect = token.cancel
            with self.assertRaises(Cancelled):
                list(_api_reply('gpt-test', 'fixture', 'Hello', [], token))
            conn.request.assert_not_called()
            conn.close.assert_called_once()

    def test_cancel_before_process_creation(self):
        token = Cancellation()
        token.cancel()
        with patch('subprocess.Popen') as launch, self.assertRaises(Cancelled):
            brain.ask('Hello', cancel=token)
        launch.assert_not_called()


class SessionTest(unittest.TestCase):
    def setUp(self):
        dto = SimpleNamespace(
            ContentType=SimpleNamespace(TEXT='text', ACTION='action'),
            SentenceType=SimpleNamespace(FIRST='first', MIDDLE='middle', LAST='last'),
            TTSMessageDTO=lambda sid, stage, kind, content_detail: SimpleNamespace(
                sentence_id=sid, sentence_type=stage, content_detail=content_detail))
        base = SimpleNamespace(LLMProviderBase=object)
        self.enterContext(patch.dict(sys.modules, {'core.providers.tts.dto.dto': dto,
                                                   'core.providers.llm.base': base}))
        self.speech = importlib.import_module('sprout_gpt.speech')
        self.provider = Mock()
        self.provider.speech_chunks.side_effect = lambda token, q, h: iter([q + ' reply'])
        self.session = self.new_session()

    def new_session(self):
        conn = SimpleNamespace(tts=Mock(tts_text_queue=queue.Queue()), config={}, logger=Mock(),
                               executor=SimpleNamespace(submit=lambda fn, *args: fn(*args)))
        return self.speech.SpeechSession(conn, self.provider)

    def turn(self, text):
        self.session.start(text)
        sid = self.session.conn.sentence_id
        self.session.mark_audio(sid, start=True)
        self.session.mark_audio(sid)
        self.session.finish(sid)

    def test_four_pairs_and_session_boundary(self):
        for i in range(6):
            self.turn(str(i))
        self.assertEqual(list(self.session.history), [[str(i), f'{i} reply'] for i in range(2, 6)])
        self.new_session().start('another')
        self.assertEqual(self.provider.speech_chunks.call_args.args[2], [])

    def test_expiry_and_forget_skip_gpt(self):
        self.turn('one')
        self.session.last -= 180
        self.turn('two')
        self.assertEqual(self.provider.speech_chunks.call_args.args[2], [])
        self.session.start('Clear chat history!')
        self.assertFalse(self.session.history)
        self.assertEqual(self.provider.speech_chunks.call_count, 2)

    def test_require_audio_and_current_stop(self):
        self.session.start('no audio')
        self.session.finish(self.session.conn.sentence_id)
        self.assertFalse(self.session.history)
        self.session.start('old')
        old = self.session.conn.sentence_id
        self.session.mark_audio(old)
        self.session.abort()
        self.session.start('new')
        self.session.finish(old)
        self.assertFalse(self.session.history)
        self.assertIsNotNone(self.session.active)

    def test_queue_phrases_and_keep_original_history(self):
        answer = 'Dr. Smith paid 1,280.50. 氣溫呢？-3.5°C。+2°C。'
        reply = 'happy|' + answer
        events = [start(), *map(delta, reply), done(reply)]
        chunks = list(answer_chunks(events, _response_text))
        self.assertEqual(len(chunks), 37)
        self.provider.speech_chunks.side_effect = lambda *args: iter(chunks)
        self.session.start('多少？')
        messages = list(self.session.conn.tts.tts_text_queue.queue)
        self.assertEqual([m.content_detail for m in messages],
                         [None, 'Dr. Smith paid 1,280.50', '氣溫呢', '-3.5°C', '+2°C', None])
        sid = self.session.conn.sentence_id
        for phrase in messages[1:-1]:
            self.assertTrue(phrase.sprout_phrase)
            self.session.mark_audio(sid, start=True)
            self.session.mark_audio(sid)
        self.session.finish(sid)
        self.assertEqual(list(self.session.history), [['多少？', answer]])

    def test_multiple_frames_cannot_mask_a_silent_phrase(self):
        self.turn('ok')
        self.provider.speech_chunks.side_effect = lambda *args: iter('第一句。第二句。')
        for silent in (0, 1):
            self.session.start('silent')
            sid = self.session.conn.sentence_id
            for index in range(2):
                self.session.mark_audio(sid, start=True)
                if index != silent:
                    self.session.mark_audio(sid)
                    self.session.mark_audio(sid)
            self.session.finish(sid)
            self.assertEqual(list(self.session.history), [['ok', 'ok reply']])

    def test_partial_failure_preserves_last_good_pair(self):
        self.turn('ok')

        def fail(*args):
            yield 'partial'
            raise RuntimeError('unavailable')

        self.provider.speech_chunks.side_effect = fail
        self.turn('bad')
        self.assertEqual(list(self.session.history), [['ok', 'ok reply']])
        self.session.abort(close=True)
        self.assertFalse(self.session.history)

    def test_cancelled_queue_job_does_not_start_gpt(self):
        submit = self.session.conn.executor.submit = Mock()
        self.session.start('old')
        self.session.abort()
        fn, *args = submit.call_args.args
        fn(*args)
        self.provider.speech_chunks.assert_not_called()


if __name__ == '__main__':
    unittest.main()
