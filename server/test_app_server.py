"""Offline stdio integration with an isolated fake executable."""
import io
from concurrent.futures import Future, ThreadPoolExecutor, CancelledError
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sprout_gpt import app_server as app, brain, stream

FAKE = r"""
import json, os, sys, time
from pathlib import Path

home = Path(os.environ['HOME'])
(home/'pid').write_text(str(os.getpid()))
assert not {'OPENAI_API_KEY', 'CODEX_HOME', 'SPROUT_OPENAI_API_KEY'} & os.environ.keys()
assert Path.cwd() != home and not list(Path.cwd().iterdir())
assert sys.argv[1:5] == ['app-server', '--stdio', '-c', 'web_search="disabled"']
assert sys.argv[5::2] == ['--disable'] * 7
assert set(sys.argv[6::2]) == set('shell_tool unified_exec apps plugins computer_use image_generation multi_agent'.split())
case = (home/'case').read_text()
def read(method):
    msg = json.loads(input())
    assert msg['method'] == method
    return msg['params']
def emit(**data):
    print(json.dumps(data), flush=True)
def event(method, **params):
    emit(method=method, params=dict(threadId='h',turnId='t',**params))
def item(method, phase, **kw):
    event(method,item=dict(type='agentMessage',id='a',phase=phase,**kw))

read('initialize')
emit(id=1,result={})
read('initialized')
assert read('account/read') == {'refreshToken':False}
emit(id=2,result=dict(account=dict(type='apiKey' if case=='api' else 'chatgpt')))
settings = read('thread/start')
assert settings['model']=='gpt-6.1-terra' and settings['modelProvider']=='openai'
assert settings['approvalPolicy']=='never' and settings['sandbox']=='read-only' and settings['ephemeral'] is True
config = dict(model=settings['model'], modelProvider='openai', approvalPolicy='never',
              sandbox=dict(type='readOnly'), thread=dict(id='h',ephemeral=True))
if case == 'provider': config['modelProvider']='other'
if case == 'model': config['model']='other'
if case == 'storage': config['thread']['ephemeral']=False
if case == 'write': config['sandbox']['type']='workspaceWrite'
if case == 'approval': config['approvalPolicy']='on-request'
if case == 'delay': time.sleep(.12)
emit(id=3,result=config)
turn=read('turn/start')
(home/'called').touch()
assert turn['model']=='gpt-6.1-terra' and turn['threadId']=='h'
prompt=turn['input'][0]['text']
assert prompt.startswith('RULE ') and json.loads(prompt.split('spoken question as JSON: ')[1]) == {'question':'Hi', 'history':[['a','b']]}
if case=='early':item('item/started','final_answer')
if case=='request':emit(id=10,method='item/tool/call',params={})
emit(id=4,result=dict(turn=dict(id='t')))
if case=='route':event('model/rerouted')
if case=='tool':event('item/started',item=dict(type='commandExecution',id='other'))
item('item/started',None if case in ('late','missing') else 'final_answer')
event('item/agentMessage/delta',itemId='a',delta='happy|One!')
if case=='pause':
    (home/'waiting').touch()
    time.sleep(10)
if case=='eof':sys.exit(0)
event('item/agentMessage/delta',itemId='a',delta=' Two.')
item('item/completed',None if case=='missing' else 'final_answer',
     text='happy|One! Two.' if case!='changed' else 'happy|Other')
event('turn/completed',turn=dict(id='t',status='failed' if case=='failed' else 'completed'))
"""


class AppServerTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = root = Path(t.name)
        (root / 'fake.py').write_text(FAKE)
        cli = root / 'codex'
        cli.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-IBS', str(root / 'fake.py')])
                       + ' "$@"\n')
        cli.chmod(0o700)
        env = dict(HOME=t.name, PATH=t.name, CODEX_HOME='unused', OPENAI_API_KEY='unused',
                   SPROUT_OPENAI_API_KEY='unused')
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.cancel = stream.Cancellation()

    def run_case(self, case, text='Hi', mark=None):
        (self.home / 'case').write_text(case)
        return app.chunks(text, [['a','b']], model='gpt-6.1-terra', prefix='RULE ',
                          cancel=self.cancel, mark=mark)

    def check_reaped(self):
        pid = int((self.home/'pid').read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_deltas_and_deferred_release(self):
        self.assertEqual(list(self.run_case('ok')), ['One!', ' Two.'])
        self.assertEqual(list(self.run_case('late')), ['One! Two.'])
        self.check_reaped()

    def test_delayed_input_equivalence(self):
        # Same 120 ms simulated setup and same simulated 240 ms ASR.
        # Check event ordering rather than imposing a latency threshold on CI.
        # Exclude the first execution cost of the newly generated fake binary.
        self.assertEqual(list(self.run_case('ok')), ['One!', ' Two.'])
        self.check_reaped()
        for overlap in (False, True):
            (self.home/'called').unlink(missing_ok=True)
            marks = []
            def mark(name):
                marks.append(name)
            transcription = Future()
            with ThreadPoolExecutor(1) as pool, patch.object(app, 'TIMEOUT', 4):
                start = time.monotonic()
                if overlap:
                    result = pool.submit(list, self.run_case('delay', transcription, mark))
                time.sleep(.24)
                if overlap:
                    # Synchronize even on slow hosts before releasing the input.
                    limit = time.monotonic() + 2
                    while not marks and time.monotonic() < limit:
                        time.sleep(.005)
                    self.assertEqual(marks, ['ready'])
                    self.assertFalse(result.done())
                    self.assertFalse((self.home/'called').exists())
                    transcription.set_result('Hi')
                else:
                    result = pool.submit(list, self.run_case('delay', 'Hi', mark))
                self.assertEqual(result.result(timeout=3), ['One!', ' Two.'])
                self.assertEqual(marks, ['ready', 'submit', 'delta'])
                self.assertTrue((self.home/'called').exists())
                self.check_reaped()
                print('FAKE_CLI', 'overlap' if overlap else 'serial',
                      round((time.monotonic() - start) * 1000), 'ms')

    def test_invalid_pending_input_never_submitted(self):
        for reason, expected in [('cancel', CancelledError), ('error', ValueError),
                                 ('empty', ValueError), ('bad-provider', RuntimeError)]:
            with self.subTest(reason=reason), patch.object(app, 'TIMEOUT', 2):
                transcript = Future()
                marks = []
                if reason == 'cancel':
                    transcript.cancel()
                elif reason == 'error':
                    transcript.set_exception(ValueError('no speech'))
                else:
                    transcript.set_result('Hi' if reason == 'bad-provider' else '  ')
                case = 'provider' if reason == 'bad-provider' else 'ok'
                with self.assertRaises(expected):
                    list(self.run_case(case, transcript, marks.append))
                self.assertEqual(marks, [] if case == 'provider' else ['ready'])
                self.assertFalse((self.home/'called').exists())
                self.check_reaped()

    def test_cancel_or_expire_while_waiting_for_asr(self):
        for abort in (False, True):
            with self.subTest(abort=abort), patch.object(app, 'TIMEOUT', 3 if abort else 1):
                transcript, ready, marks = Future(), Event(), []
                def mark(name):
                    marks.append(name)
                    if name == 'ready':
                        ready.set()
                with ThreadPoolExecutor(1) as pool:
                    result = pool.submit(list, self.run_case('ok', transcript, mark))
                    try:
                        self.assertTrue(ready.wait(2))
                        if abort:
                            self.cancel.cancel()
                        with self.assertRaises(stream.Cancelled if abort else brain.GPTTimeoutError):
                            result.result(timeout=2)
                        self.assertEqual(marks, ['ready'])
                        self.assertFalse((self.home/'called').exists())
                        self.check_reaped()
                    finally:
                        transcript.cancel()

    def test_reject_before_question(self):
        for case in ('api', 'provider', 'model', 'storage', 'write', 'approval'):
            with self.subTest(case=case):
                with self.assertRaises(RuntimeError):
                    list(self.run_case(case))
                self.check_reaped()
                self.assertFalse((self.home/'called').exists())

    def test_unsafe_events_never_release_text(self):
        for case in ('early', 'request', 'route', 'tool', 'missing'):
            with self.subTest(case=case), self.assertRaises(RuntimeError):
                next(self.run_case(case))

    def test_custom_settings_and_root_rejected(self):
        with patch.object(os, 'geteuid', return_value=0), self.assertRaises(RuntimeError):
            list(self.run_case('ok'))
        (self.home/'.codex').mkdir()
        (self.home/'.codex/config.toml').touch()
        with self.assertRaises(RuntimeError):
            list(self.run_case('ok'))
        self.assertFalse((self.home/'pid').exists())

    def test_failure_after_start_and_recovery(self):
        for case in ('eof', 'changed', 'failed'):
            with self.subTest(case=case):
                result = self.run_case(case)
                self.assertEqual(next(result), 'One!')
                with self.assertRaises(RuntimeError):
                    list(result)
                self.check_reaped()
        self.assertEqual(list(self.run_case('ok')), ['One!', ' Two.'])

    def test_timeout_and_cancel(self):
        with patch.object(app, 'TIMEOUT', 1):
            result = self.run_case('pause')
            self.assertEqual(next(result), 'One!')
            with self.assertRaises(brain.GPTTimeoutError):
                list(result)
        self.check_reaped()
        result = self.run_case('pause')
        self.assertEqual(next(result), 'One!')
        start = time.monotonic()
        self.cancel.cancel()
        with self.assertRaises(stream.Cancelled):
            list(result)
        self.assertLess(time.monotonic()-start, 2)
        self.check_reaped()

    def test_event_filter(self):
        item = dict(type='agentMessage', id='a', phase='final_answer')
        def event(method, **data):
            return dict(method=method, params={'threadId':'h','turnId':'t',**data})
        base = [event('item/started',item=item),
                event('item/agentMessage/delta',itemId='a',delta='happy|Ok.'),
                event('item/completed',item=dict(item,text='happy|Ok.')),
                event('turn/completed',turn=dict(id='t',status='completed'))]
        def collect(events):
            return list(stream.answer_chunks(app._events(events,'h','t'), lambda x:x))
        extra = [event('item/agentMessage/delta',itemId='a',delta='bad',turnId='old'),
                 event('item/agentMessage/delta',itemId='a',delta='bad',threadId='old'),
                 event('item/started',item=dict(item,id='b',phase='commentary')),
                 event('item/agentMessage/delta',itemId='b',delta='happy|Skip.')]
        self.assertEqual(collect(base[:1]+extra+base[1:]),['Ok.'])
        for bad in (base[:1]+base, base[:3]+base[1:], base[:3]+base[2:], base[:-1],
                    [event('item/started',item=dict(item,phase='commentary'))]+base[1:]):
            with self.assertRaises(RuntimeError):
                collect(bad)

    def test_bounded_input(self):
        for data in (b'{}', b'"' + b'x'*1048576 + b'"\n'):
            with self.assertRaises(RuntimeError):
                list(app._messages(io.BytesIO(data), self.cancel.check))


if __name__ == '__main__':
    unittest.main()
