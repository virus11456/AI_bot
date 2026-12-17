"""No account, model or network. The sole PATH entry contains our fake CLI."""
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
import os
import shlex
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sprout_gpt import app_server as app, brain, resident, stream

FAKE = r"""
import json, os, sys, time
from pathlib import Path
root = Path(os.environ['HOME'])
def log(key):
    with (root/'log').open('a') as out:
        print(key, file=out)
log('spawn')
(root/'pid').write_text(str(os.getpid()))
assert not {'OPENAI_API_KEY','CODEX_HOME','SPROUT_OPENAI_API_KEY'} & os.environ.keys()
assert Path.cwd() != root and not list(Path.cwd().iterdir())
assert sys.argv[1:5] == ['app-server', '--stdio', '-c', 'web_search="disabled"']
assert sys.argv[5::2] == ['--disable'] * 7
assert set(sys.argv[6::2]) == set('shell_tool unified_exec apps plugins computer_use image_generation multi_agent'.split())
def emit(**data):
    print(json.dumps(data),flush=True)
def event(method, **params):
    emit(method=method, params=dict(threadId=thread,turnId='t',**params))
seq=count=0
prepared=False
for line in sys.stdin:
    msg=json.loads(line)
    op, p=msg['method'],msg['params']
    case=(root/'case').read_text()
    log(op)
    if op=='initialized':
        assert seq>0 and 'id' not in msg
        continue
    assert msg['id']>seq
    seq=msg['id']
    def reply(**data):
        emit(id=seq if case!='stale' else seq-1,result=data)
    if op=='initialize':
        if case=='block': time.sleep(20)
        reply()
    elif op=='account/read':
        assert p=={'refreshToken':False}
        reply(account=dict(type='apiKey' if case=='api' else 'chatgpt'))
    elif op=='thread/start':
        assert not prepared and p['model']=='gpt-6.1-terra' and p['modelProvider']=='openai'
        assert p['approvalPolicy']=='never' and p['sandbox']=='read-only' and p['ephemeral'] is True
        count+=1
        prepared=True
        thread=str(os.getpid())+'-'+str(1 if case=='duplicate' else count)
        reply(model='bad' if case=='model' else p['model'],
              modelProvider='other' if case=='provider' else p['modelProvider'],
              approvalPolicy='always' if case=='approval' else 'never',
              sandbox=dict(type='workspaceWrite' if case=='write' else 'readOnly'),
              thread=dict(id=thread, ephemeral=case!='storage'))
    elif op=='turn/start':
        assert prepared and p['threadId']==thread and p['model']=='gpt-6.1-terra' and p['effort']=='low'
        prepared=False
        assert json.loads(p['input'][0]['text'].split('spoken question as JSON: ')[1])==dict(question='Hi',history=[])
        reply(turn=dict(id='t'))
        if case=='reroute': event('model/rerouted')
        if case=='tool':event('item/started',item=dict(type='commandExecution',id='e'))
        if case=='eof':sys.exit(1)
        if case=='hang':time.sleep(20)
        item=dict(type='agentMessage',id='a',phase='final_answer')
        event('item/started',item=item)
        event('item/agentMessage/delta',itemId='a',delta='happy|Hello!')
        event('item/completed',item=dict(item,text='happy|Hello!'))
        event('turn/completed',turn=dict(id='t',status='completed'))
    else: raise AssertionError
"""


class TestResident(unittest.TestCase):
    def setUp(self):
        self.root = root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/'fake.py').write_text(FAKE)
        cli = root/'codex'
        cli.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-IBS', str(root/'fake.py')])
                       + ' "$@"\n')
        cli.chmod(0o700)
        self.enterContext(patch.dict(os.environ, dict(HOME=str(root), PATH=str(root),
                OPENAI_API_KEY='fake', CODEX_HOME='fake', SPROUT_OPENAI_API_KEY='fake'), clear=True))
        self.cli = resident.Resident()
        self.addCleanup(self.cli.close)
        self.case('ok')

    def case(self, case):
        (self.root/'case').write_text(case)

    def count(self, name):
        return (self.root/'log').read_text().splitlines().count(name)

    def turn(self, text='Hi', cancel=None, mark=None):
        return list(self.cli.chunks(text, [], cancel=cancel or stream.Cancellation(),
                    model='gpt-6.1-terra', prefix='test ', mark=mark))

    def reaped(self):
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.root/'pid').read_text()), 0)

    def test_reuse_fresh_threads(self):
        self.cli.prepare()
        self.assertEqual(self.count('turn/start'), 0)
        for _ in range(2):
            marks = []
            self.assertEqual(self.turn(mark=marks.append), ['Hello!'])
            self.assertEqual(marks, ['ready','submit','delta'])
        self.assertEqual(self.count('spawn'), 1)
        self.assertEqual(self.count('initialize'), 1)
        self.assertEqual(self.count('account/read'), 3)
        self.assertEqual(self.count('thread/start'), 2)
        self.assertEqual(self.count('turn/start'), 2)
        self.cli.close()
        self.reaped()
        with self.assertRaises(RuntimeError):
            self.turn()

    def test_recheck_account(self):
        self.cli.prepare()
        self.case('api')
        with self.assertRaises(RuntimeError):
            self.turn()
        self.assertEqual(self.count('turn/start'), 0)
        self.reaped()

    def test_no_repeated_thread(self):
        self.turn()
        self.case('duplicate')
        with self.assertRaises(RuntimeError):
            self.turn()
        self.assertEqual(self.count('turn/start'), 1)
        self.reaped()

    def test_reject(self):
        for case in ('api','stale','provider','approval','storage','write','model'):
            self.case(case)
            with self.subTest(case=case), self.assertRaises(RuntimeError):
                self.turn()
            self.reaped()
            self.assertEqual(self.count('turn/start'), 0)

    def test_recovery_without_retry(self):
        for i, case in enumerate(('tool','eof','reroute'),1):
            self.case(case)
            with self.subTest(case=case), self.assertRaises(RuntimeError):
                self.turn()
            self.reaped()
            self.assertEqual(self.count('turn/start'), i)
        self.case('ok')
        self.assertEqual(self.turn(), ['Hello!'])
        self.assertEqual(self.count('spawn'), 4)

    def test_future_cancel(self):
        self.cli.prepare()
        ready = Event()
        cancel = stream.Cancellation()
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(self.turn, Future(), cancel, lambda key: ready.set() if key=='ready' else None)
            self.assertTrue(ready.wait(3))
            with self.assertRaises(RuntimeError):
                self.turn()
            cancel.cancel()
            with self.assertRaises(stream.Cancelled):
                job.result(3)
        self.reaped()
        self.assertEqual(self.count('turn/start'), 0)
        valid = Future()
        valid.set_result('Hi')
        self.assertEqual(self.turn(valid), ['Hello!'])

    def test_close_during_prepare(self):
        self.case('block')
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(self.cli.prepare)
            end = time.monotonic() + 3
            while not (self.root/'log').exists() and time.monotonic()<end:
                time.sleep(.01)
            self.cli.close()
            with self.assertRaises((RuntimeError,ValueError)):
                job.result(3)
        self.reaped()

    def test_timeout(self):
        self.cli.prepare()
        self.case('hang')
        with patch.object(app, 'TIMEOUT', .2), self.assertRaises(brain.GPTTimeoutError):
            self.turn()
        self.reaped()
        self.assertEqual(self.count('turn/start'), 1)


if __name__ == '__main__':
    unittest.main()
