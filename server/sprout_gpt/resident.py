"""One opt-in stdio server per authenticated connection, never shared history."""
from concurrent.futures import Future
from contextlib import contextmanager, suppress
import json
import os
import signal
import subprocess
import tempfile
from threading import Event, Lock, Timer
from time import monotonic

from . import app_server as app, brain, stream

MODEL = 'gpt-6.1-terra'


class Resident:
    def __init__(self):
        self._mutex = Lock()
        self._closed = False
        self._wake = self._proc = self._tmp = self._prepared = None
        self._seq = 0
        self._threads = set()

    def _kill(self):
        # Caller holds the mutex. No poll/reap outside this critical section.
        if self._proc is not None:
            try:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                with suppress(ProcessLookupError):
                    os.kill(self._proc.pid, signal.SIGKILL)

    def _drop(self):
        self._kill()
        proc, tmp = self._proc, self._tmp
        self._proc = self._tmp = self._prepared = None
        try:
            if proc is not None:
                proc.wait(timeout=3)
                proc.stdout.close()
                with suppress(BrokenPipeError):
                    proc.stdin.close()
        finally:
            if tmp is not None:
                tmp.cleanup()

    def close(self):
        with self._mutex:
            self._closed = True
            if self._wake is not None:
                self._wake.set()
            self._drop()

    @contextmanager
    def _operation(self, cancel):
        wake = Event()
        deadline = monotonic() + app.TIMEOUT

        def check():
            cancel.check()
            if monotonic() >= deadline or expired.is_set():
                raise brain.GPTTimeoutError('GPT timed out')
            app._require(not self._closed)

        def stop():
            with self._mutex:
                if self._wake is wake:
                    wake.set()
                    self._kill()

        expired = Event()

        def timeout():
            expired.set()
            stop()

        timer = Timer(app.TIMEOUT, timeout)
        with self._mutex:
            app._require(not self._closed and self._wake is None)
            self._wake = wake
        ok = False
        try:
            with cancel.interrupt_with(stop):
                timer.start()
                try:
                    check()
                    with self._mutex:
                        check()
                        fresh = self._proc is None
                        if fresh:
                            self._tmp = tempfile.TemporaryDirectory()
                        cwd = self._tmp.name
                        env = app._environment(cwd)
                        if fresh:
                            args = ['codex', 'app-server', '--stdio', '-c', 'web_search="disabled"']
                            for feature in app._DISABLED:
                                args.extend(['--disable', feature])
                            self._proc = subprocess.Popen(
                                args, cwd=cwd, env=env, start_new_session=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
                        proc = self._proc
                    messages = app._messages(proc.stdout, check)

                    def rpc(method, **params):
                        check()
                        payload = dict(method=method, params=params)
                        if method != 'initialized':
                            self._seq += 1
                            payload['id'] = self._seq
                        proc.stdin.write((json.dumps(payload) + '\n').encode())
                        proc.stdin.flush()
                        if 'id' not in payload:
                            return
                        for data in messages:
                            if 'id' in data:
                                app._require(type(data['id']) is int and data['id'] == self._seq)
                                return data['result']
                            app._require(not data['method'].startswith(('item/', 'turn/completed')))
                        raise RuntimeError('Incomplete Codex response')

                    if fresh:
                        rpc('initialize', clientInfo=dict(name='sprout', version='1'))
                        rpc('initialized')
                    account = rpc('account/read', refreshToken=False)
                    app._require(account['account']['type'] == 'chatgpt')
                    thread = self._prepared
                    if thread is None:
                        config = rpc('thread/start', model=MODEL, modelProvider='openai',
                                     sandbox='read-only', approvalPolicy='never', ephemeral=True,
                                     cwd=cwd, baseInstructions='Text only. No tools or actions.')
                        app._require(config['model'] == MODEL and config['modelProvider'] == 'openai'
                                     and config['thread']['ephemeral'] is True
                                     and config['approvalPolicy'] == 'never'
                                     and config['sandbox']['type'] == 'readOnly')
                        thread = app._id(config['thread']['id'])
                        app._require(thread not in self._threads)
                        self._threads.add(thread)
                    self._prepared = None
                    yield thread, rpc, messages, wake, deadline, check
                finally:
                    timer.cancel()
                    timer.join()
            check()
            ok = True
        finally:
            with self._mutex:
                self._wake = None
                if not ok:
                    self._drop()

    def prepare(self):
        with self._operation(stream.Cancellation()) as session:
            self._prepared = session[0]

    def chunks(self, text, history, *, cancel, model, prefix, on_emotion=None, mark=None):
        app._require(model == MODEL)
        with self._operation(cancel) as (thread, rpc, messages, wake, deadline, check):
            if mark is not None:
                mark('ready')
            if isinstance(text, Future):
                text.add_done_callback(lambda _: wake.set())
                wake.wait(max(0, deadline - monotonic()))
                check()
                app._require(text.done())
                text = text.result()
            prompt = prefix + brain.prompt(text, history)
            check()
            if mark is not None:
                mark('submit')
            response = rpc('turn/start', threadId=thread, input=[dict(type='text', text=prompt)],
                           model=MODEL, effort='low')
            turn = app._id(response['turn']['id'])
            first = True
            for chunk in stream.answer_chunks(app._events(messages, thread, turn),
                                              lambda s: s, on_emotion=on_emotion):
                check()
                if first and mark is not None:
                    mark('delta')
                    first = False
                yield chunk
