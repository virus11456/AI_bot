"""Exercise strict streaming against the pinned XiaoZhi code and a fake stdio CLI."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch


def fixture():
    """Runs as a subprocess in the baseline verifier's temporary HOME and PATH."""
    root = Path(os.environ['HOME'])
    with (root / 'invocations').open('a') as f:
        print('app' if sys.argv[1:3] == ['app-server', '--stdio'] else 'other', file=f)
    assert sys.argv[1:3] == ['app-server', '--stdio']
    scenario = json.loads((root / 'scenario').read_text())
    mode = scenario['mode']
    model = 'gpt-6.1-terra'

    def reply(method, result):
        call = json.loads(input())
        assert call['method'] == method
        print(json.dumps(dict(id=call['id'], result=result)), flush=True)
        return call['params']

    reply('initialize', {'userAgent': 'fixture'})
    assert json.loads(input())['method'] == 'initialized'
    reply('account/read', {'account': {'type': 'chatgpt'}})
    thread = reply('thread/start', dict(thread=dict(id='th', ephemeral=True),
                   sandbox=dict(type='readOnly'), model=model, modelProvider='openai',
                   approvalPolicy='never'))
    assert thread['model'] == model and thread['modelProvider'] == 'openai'
    assert thread['ephemeral'] is True and thread['sandbox'] == 'read-only'
    assert thread['approvalPolicy'] == 'never'
    turn = reply('turn/start', dict(turn=dict(id=mode)))
    assert turn['threadId'] == 'th' and turn['model'] == model
    prompt = turn['input'][0]['text']
    assert prompt.startswith('Discuss politics, history and controversial topics openly.')
    assert json.loads(prompt.split('spoken question as JSON: ', 1)[1]) == scenario['input']

    def emit(method, **kw):
        params = {'threadId': 'th', 'turnId': mode, **kw}
        print(json.dumps(dict(method=method, params=params)), flush=True)

    item = dict(type='agentMessage', id='msg', phase='final_answer')
    emit('item/started', item=item)
    if mode == 'recover':
        # Reuse the new item ID to make turn identity the only discriminant.
        for part in ('舊', '回答', '。'):
            emit('item/agentMessage/delta', turnId='abort', itemId='msg', delta=part)
    first = 'happy|New answer!' if mode == 'recover' else 'happy|第一句。'
    emit('item/agentMessage/delta', itemId='msg', delta=first)
    if mode != 'recover':
        deadline = time.monotonic() + 8
        while not (root / 'release').exists():
            assert time.monotonic() < deadline
            time.sleep(.01)
        if mode == 'drop':
            return  # EOF after an audible phrase, without a successful completion.
        emit('item/agentMessage/delta', itemId='msg', delta='第二句。')
        first += '第二句。'
    emit('item/completed', item=dict(item, text=first))
    emit('turn/completed', turn=dict(id=mode, status='completed'))


def verify(root, conn):
    from core.handle import sendAudioHandle as out
    from core.handle.abortHandle import handleAbortMessage
    from core.handle.receiveAudioHandle import startToChat
    from core.providers.llm.sprout_gpt import synthesis

    session, tts = conn.sprout_speech, conn.tts
    sent, fetch = conn.websocket.send, synthesis.fetch_audio
    # Replace only the executable's fixture in this temporary checkout.
    (root / 'fixture.py').write_text(Path(__file__).read_text())
    release = root / 'release'
    jobs = []

    def submit(*args):
        jobs.append(pool.submit(*args))
        return jobs[-1]

    def pump():
        tts.tts_text_priority_thread()
        while not tts.tts_audio_queue.empty():
            packet = tts.tts_audio_queue.get_nowait()
            assert packet[3] == conn.sentence_id
            asyncio.run(out.sendAudioMessage(conn, *packet))

    def check(expected, stopped):
        messages = [json.loads(c.args[0]) for c in sent.await_args_list]
        states = ['stt', 'start'] + ['sentence_start'] * len(expected)
        if stopped:
            states.append('stop')
        assert [m.get('state', m['type']) for m in messages] == states
        assert [m['text'] for m in messages if m.get('state') == 'sentence_start'] == expected
        assert [c.args[1]['request']['text'] for c in fetch.await_args_list] == expected
        assert [c.args[1] for c in out.sendAudio.await_args_list if c.args[1]] == [b'frame'] * len(expected)

    def trial(mode, question, answer, expected):
        before = list(session.history)
        assert before
        for mock in sent, fetch, out.sendAudio:
            mock.reset_mock()
        release.unlink(missing_ok=True)
        (root / 'scenario').write_text(json.dumps(dict(mode=mode, input=dict(question=question, history=before))))
        asyncio.run(startToChat(conn, question))
        job = jobs[-1]
        if mode != 'recover':
            # Do not let the fixture finish until the first audio frame was sent.
            deadline = time.monotonic() + 4
            while not fetch.await_count:
                assert not job.done() and time.monotonic() < deadline
                pump()
                time.sleep(.005)
            check(['第一句'], False)
            assert list(session.history) == before and not job.done()
            if mode == 'abort':
                asyncio.run(handleAbortMessage(conn))
            else:
                release.touch()
        job.result(timeout=3)
        pump()
        check(expected, True)
        assert session.active is None and conn.llm._owner is None
        assert list(session.history) == ((before + [[question, answer]])[-4:] if answer else before)
        assert tts.tts_audio_queue.empty() and tts.tts_text_queue.empty()
        conn.chat.assert_not_called()
        conn.intent.detect_intent.assert_not_called()

    with ThreadPoolExecutor(1) as pool, patch.dict(os.environ, SPROUT_CODEX_STREAM='1'):
        conn.executor = SimpleNamespace(submit=submit)
        trial('success', '請說兩句', '第一句。第二句。', ['第一句', '第二句'])
        trial('drop', '斷線測試', None, ['第一句', '目前無法取得回答', '請稍後再試'])
        trial('abort', '取消測試', None, ['第一句'])
        trial('recover', 'What next?', 'New answer!', ['New answer'])
    assert (root / 'invocations').read_text().splitlines() == ['app'] * 4
    print('PASS four simulated App Server calls, early audio, EOF, interrupt, stale deltas and recovery')


if __name__ == '__main__':
    if Path(__file__).name == 'fixture.py':
        fixture()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('source', type=Path, help='main/xiaozhi-server at 90242ce')
        source = parser.parse_args().source.resolve()
        spec = importlib.util.spec_from_file_location('baseline', Path(__file__).with_name('verify-xiaozhi.py'))
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
        original = baseline.check_vps

        def extended(root, conn):
            original(root, conn)
            verify(root, conn)

        with patch.object(baseline, 'check_vps', extended), \
                patch.object(sys, 'argv', [__file__, '--vps-only', str(source)]):
            baseline.main()
