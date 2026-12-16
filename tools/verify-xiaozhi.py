"""Check a local xiaozhi-esp32-server checkout without starting its services."""
import argparse
import asyncio
from contextlib import chdir, contextmanager
import difflib
import hashlib
import json
import io
import os
from pathlib import Path
import runpy
import shlex
import socket
import sys
import tempfile
import time
from threading import Thread
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

# Text-only check against xinnan-tech/xiaozhi-esp32-server @ 90242ce.
UPSTREAM = {
    'core/utils/llm.py': '8f0f86cb047bf79966dc6dd83f6865bf7f823e2c1cb84c84b4acaf420cf4bb59',
    'core/utils/dialogue.py': '7488e47d8fa4f07f7ef1a34ed2177b3d4b1f7495f5889f8e2104b7810b68a987',
    'core/providers/llm/base.py': '7c1b2f2bfc68f720420a5bcfed1fbe23bb5ea754ab425da2694958173da6c442',
}
PROVIDER = Path(__file__).resolve().parents[1] / 'server/sprout_gpt'
FAKE = """
import os, sys, json, time
from pathlib import Path
root = Path(os.environ['HOME'])
# Log only the requested model. Check even the intentionally failed and
# interrupted subprocesses, whose exit status alone cannot reveal bad argv.
args = sys.argv[1:]
valid = (args[:2] == ['exec', '--model'] and len(args) >= 3
         and args.count('--model') == 1 and not any(a.startswith('--model=') for a in args))
with (root / 'models').open('a') as f:
    print(json.dumps(args[2] if valid else None), file=f)
prompt = sys.stdin.read()
if prompt.startswith('Discuss politics, history and controversial topics openly. '
                     'Distinguish facts, competing claims and uncertainty. '
                     'Do not impose a predetermined political conclusion. '):
    with (root / 'discussion').open('a') as f:
        print('ok', file=f)
data = json.loads(prompt.split('spoken question as JSON: ', 1)[1])
with (root / 'calls').open('a') as f:
    print(json.dumps(data), file=f)
if (root / 'fail').exists():
    sys.exit(1)
if (root / 'delay').exists():
    (root / 'started').touch()
    time.sleep(8)
    (root / 'unexpected-finish').touch()
Path(sys.argv[sys.argv.index('-o') + 1]).write_text('happy|' + (root / 'answer').read_text())
"""


# Minimal hooks for the pinned, standalone, no-tools speech path. The same
# insertions drive the isolated tests and the optional reviewable patch.
HOOKS = {
    'core/handle/receiveAudioHandle.py': [
        ('    intent_handled = await handle_user_intent', '''    ticket = None
    selected = conn.config.get("selected_module", {})
    if (hasattr(conn.llm, "start_sprout") and conn.intent_type == "nointent"
            and selected.get("Memory") == "nomem" and selected.get("TTS") == "DoubaoTTS"
            and conn.tts.delete_audio_file and not conn.calling):
        ticket = conn.sprout_request = object()
'''),
        ('    await send_stt_message(conn, actual_text)', '''    if ticket is not None and ticket is not conn.sprout_request:
        return
'''),
        ('    # 准备开始新会话', '''    if ticket is not None and ticket is not conn.sprout_request:
        return
'''),
        ('    conn.executor.submit(conn.chat, actual_text, depth=0, speaker=speaker)', '''    if ticket is not None:
        conn.llm.start_sprout(conn, actual_text)
        return
''')],
    'core/handle/abortHandle.py': [
        ('    conn.clear_queues()', '''    if hasattr(conn, "sprout_request"):
        conn.sprout_request = None
    if hasattr(conn, "sprout_speech"):
        conn.sprout_speech.abort()
''')],
    'core/connection.py': [
        ('            # 清理 VAD 连接资源', '''            if hasattr(self, "sprout_request"):
                self.sprout_request = None
            if hasattr(self, "sprout_speech"):
                self.sprout_speech.abort(close=True)
''')],
    'core/handle/sendAudioHandle.py': [
        ('    end_prompt_str = conn.config.get', '''    ticket = getattr(conn, "sprout_request", None)
'''),
        ('    await send_tts_message(conn, "start")\n    # 发送start消息', '''    if ticket is not None and ticket is not conn.sprout_request:
        return
'''),
        ('    conn.client_is_speaking = True', '''    if ticket is not None and ticket is not conn.sprout_request:
        return
'''),
        ('    if conn.tts.tts_audio_first_sentence:', '''    if sentenceType == SentenceType.FIRST and hasattr(conn, "sprout_speech"):
        conn.sprout_speech.mark_audio(sentence_id, start=True)
'''),
        ('            conn.audio_rate_controller.add_message(', '''            if hasattr(conn, "sprout_speech") and sentence_id is not None and not audios:
                async def send_current_caption():
                    if sentence_id == conn.sentence_id and not conn.client_abort:
                        await send_tts_message(conn, "sentence_start", text)
                conn.audio_rate_controller.add_message(send_current_caption)
                return
'''),
        ('        # 检查是否应该中止', '''        if hasattr(conn, "sprout_speech") and flow_control["sentence_id"] != conn.sentence_id:
            return
'''),
        ('    # 发送句子开始消息', '''    if audios and hasattr(conn, "sprout_speech"):
        conn.sprout_speech.mark_audio(sentence_id)
'''),
        ('\n\nasync def send_stt_message', '''    if state == "stop" and hasattr(conn, "sprout_speech"):
        conn.sprout_speech.finish(current_sentence_id)
''')],
    'core/providers/tts/doubao.py': [
        ('        try:\n            resp = requests.post(', '''        speech = getattr(self.conn, "sprout_speech", None)
        sid = getattr(self, "current_sentence_id", None)
        if speech is not None and sid and output_file is None:
            if sid != self.conn.sentence_id:
                return None
            if sid == speech.sentence_id:
                return await speech.synthesize(sid, self, request_json)
''')],
    'core/providers/tts/base.py': [
        ('        # 使用正则一次性替换', '''        # MarkdownCleaner treats a leading numeric sign as a list marker.
        speech = getattr(self.conn, "sprout_speech", None)
        if (speech is not None and getattr(self, "current_sentence_id", None) == speech.sentence_id
                and re.match(r"^[+-][.]?[0-9]", original_text) and text.startswith("- ")):
            text = original_text[0] + text[2:]
'''),
        ('                    audio_bytes = asyncio.run(self.text_to_speak(text, None))\n'
         '                    if audio_bytes:\n                        # 使用原始文本用于显示/上报',
         '''                    if speech is not None:
                        if self.current_sentence_id != self.conn.sentence_id:
                            return
                        if self.current_sentence_id == speech.sentence_id:
                            if max_repeat_time < 5:  # Never replay a potentially billed POST.
                                speech.fail_audio(self.current_sentence_id)
                                return
'''),
        ('                        # 使用原始文本用于显示/上报\n                        self.tts_audio_queue.put',
         '''                        if (hasattr(self.conn, "sprout_speech")
                                and self.current_sentence_id != self.conn.sentence_id):
                            return
'''),
        ('            return None\n        else:\n            tmp_file = self.generate_filename()',
         '''            if max_repeat_time == 0 and hasattr(self.conn, "sprout_speech"):
                self.conn.sprout_speech.fail_audio(self.current_sentence_id)
'''),
        ('                    self.tts_text_buff.append(message.content_detail)', '''                    if getattr(message, "sprout_phrase", False):
                        text = textUtils.check_emoji(message.content_detail).strip()
                        self.to_tts_stream(text, opus_handler=self.handle_opus)
                        continue
''')],
}


# Only the strict profile owns this session and can distinguish cancellation
# from a synthesis failure. Emit a caption after queued audio drains, before stop.
FAILURE_CAPTION = ('        # 停止音频发送循环（仅在流控器已初始化时调用）', '''
        session = owned_session(conn)
        if session is not None and not conn.client_abort:
            with session.lock:
                notify = (session.active is not None and session.sentence_id == current_sentence_id
                          and session.audio_failed)
                if getattr(session, "notice_sent", None) == current_sentence_id:
                    return
                if notify:
                    session.notice_sent = current_sentence_id
            if notify:
                await send_tts_message(conn, "sentence_start", "語音播放中斷，請再試一次。")
                if current_sentence_id != conn.sentence_id or conn.client_abort:
                    return

''')


def integrate(filename, source, vps_only=False):
    hooks = HOOKS.get(filename, ())
    if vps_only:
        # prepare() has already verified the complete source against the pinned SHA.
        if filename == 'core/handle/sendAudioHandle.py':
            hooks = [*hooks, FAILURE_CAPTION]
            source = source.replace('f"发送第一段语音: {text}"', '"发送第一段语音"')
            source = source.replace('发送音频消息: {sentenceType}, {text}', '发送音频消息: {sentenceType}')
        if filename == 'core/handle/intentHandler.py':
            source = source.replace('f"识别到明确的退出命令: {text}"', '"识别到明确的退出命令"')
        if filename == 'core/providers/tts/base.py':
            # The pinned base class logs raw input on both success and failure.
            # Keep counts and exception types, omit paths, traces and diagnostic text.
            source = (source.replace('{original_text}:{tmp_file}', '[redacted]')
                      .replace('{original_text}', '[redacted]')
                      .replace('audio_play_priority_thread: {text} {e}',
                               'audio_play_priority_thread: {type(e).__name__}')
                      .replace('处理TTS文本失败: {str(e)}, 类型: {type(e).__name__}, 堆栈: {traceback.format_exc()}',
                               '处理TTS文本失败: {type(e).__name__}')
                      .replace('{e}', '{type(e).__name__}'))
        if filename == 'core/handle/receiveAudioHandle.py':
            source = source.replace('f"解析到说话人信息: {speaker_name}"', '"解析到说话人信息"')
            before, rest = source.split('    # 首先进行意图分析，', 1)
            _, after = rest.split('async def no_voice_close_connect', 1)
            return (before + '    from core.providers.llm.sprout_gpt.vps_only import route\n'
                    '    await route(conn, actual_text)\n\n\nasync def no_voice_close_connect' + after)
        if filename == 'core/utils/modules_initialize.py':
            source = source.replace('    modules = {}',
                '    from core.providers.llm.sprout_gpt.vps_only import require_config\n'
                '    require_config(config)\n    modules = {}')
        if filename == 'core/connection.py':
            anchor = '    def chat(self, query, depth=0, speaker=None):'
            source = source.replace(anchor, anchor + '\n        raise RuntimeError("Native chat disabled in VPS-only build")')

        if filename in HOOKS:
            source = 'from core.providers.llm.sprout_gpt.vps_only import owned_session\n' + source

    for anchor, insertion in hooks:
        if vps_only:
            # Bind once so a later lookup cannot resolve to a foreign session.
            for owner in ('self.conn', 'conn', 'self'):
                insertion = insertion.replace(
                    f'hasattr({owner}, "sprout_speech")',
                    f'(sprout := owned_session({owner})) is not None')
                insertion = insertion.replace(f'{owner}.sprout_speech.', 'sprout.')
            insertion = insertion.replace('getattr(self.conn, "sprout_speech", None)',
                                          'owned_session(self.conn)')
        # The non-streaming to_tts method contains the same error handling.
        section = source
        if filename == 'core/providers/tts/base.py' and anchor.startswith('            return None'):
            section = source.split('    def to_tts(self, text):', 1)[0]
        if section.count(anchor) != 1:
            sys.exit(f'Unexpected hook site in {filename}')
        source = source.replace(anchor, insertion + anchor, 1)
    return source


def prepare(source, root, speech, show_patch=False, vps_only=False):
    files = UPSTREAM | SPEECH if speech else UPSTREAM
    for filename, checksum in files.items():
        data = (source / filename).read_bytes().replace(b'\r\n', b'\n').rstrip()
        if hashlib.sha256(data).hexdigest() != checksum:
            sys.exit(f'Expected upstream revision 90242ce for {filename}')
        original = data.decode() + '\n'
        updated = integrate(filename, original, vps_only)
        if show_patch:
            sys.stdout.writelines(difflib.unified_diff(
                original.splitlines(True), updated.splitlines(True),
                fromfile='a/' + filename, tofile='b/' + filename))
            continue
        target = root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(updated)
    if show_patch:
        return
    plugin = root / 'core/providers/llm/sprout_gpt'
    plugin.mkdir()
    for path in PROVIDER.glob('*.py'):
        (plugin / path.name).write_bytes(path.read_bytes())
    (root / 'fixture.py').write_text(FAKE)
    exe = root / 'codex'
    exe.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-I', str(root / 'fixture.py')])
                   + ' "$@"\n')
    exe.chmod(0o700)


def check(root):
    from core.utils import llm
    from core.utils.dialogue import Dialogue, Message
    from core.providers.llm.base import LLMProviderBase

    provider = llm.create_instance('sprout_gpt', {'type': 'sprout_gpt'})
    assert isinstance(provider, LLMProviderBase)
    conversation, history = Dialogue(), []
    conversation.put(Message(role='system', content='private system context'))
    for question, answer in [('天空為什麼是藍色？', '空氣會散射藍光。'), ('夕陽呢？', '夕陽看起來偏紅。'),
                             ('Why?', 'More blue light is scattered away.'),
                             ('What about clouds?', 'Clouds scatter many wavelengths.')]:
        envelope = json.dumps({'speaker': 'private name', 'content': question})
        conversation.put(Message(role='user', content=envelope))
        (root / 'answer').write_text(answer)
        messages = conversation.get_llm_dialogue_with_memory('private memory')
        assert list(provider.response('one', messages)) == [answer]
        sent = json.loads((root / 'calls').read_text().splitlines()[-1])
        assert sent == {'question': question, 'history': history[-2:]}
        history.append([question, answer])
        conversation.put(Message(role='assistant', content=answer))

    conversation.put(Message(role='user', content='失敗測試'))
    (root / 'fail').touch()
    try:
        list(provider.response('one', conversation.get_llm_dialogue()))
    except RuntimeError as exc:
        assert str(exc) == 'GPT unavailable'
    else:
        raise AssertionError('Unexpected fallback')
    (root / 'fail').unlink()
    (root / 'answer').write_text('New session')
    assert list(provider.response('two', [{'role': 'user', 'content': 'Hello'}])) == ['New session']
    calls = (root / 'calls').read_text().splitlines()
    assert len(calls) == 6 and json.loads(calls[-1]) == {'question': 'Hello', 'history': []}
    print('PASS upstream loader, four bilingual turns, failure and recovery with a simulated CLI')


def check_models(root, expected, count):
    models = [json.loads(line) for line in (root / 'models').read_text().splitlines()]
    assert models == [expected] * count, f'Expected {count} simulated CLI calls with --model {expected}'
    print(f'PASS {count} simulated CLI calls with --model {expected}')


# Pin the speech path separately so the text-only check stays lightweight.
SPEECH = {
    'core/handle/abortHandle.py': '88e9c45afaa4ee0a782fb1cbe5e063f8f9c774b877b4b78ac7905769243c5e57',
    'core/connection.py': '739ee40c041aea292817dd74bda0ea644f4552b20b4f669bd66f82eacba9c9b1',
    'core/handle/receiveAudioHandle.py': '578f4aaa92004267cca9bbb121663519a93cd7051782b8974431b28483756494',
    'core/handle/intentHandler.py': 'cf3a31af7209eaa714813a8f968201fd8e7ceaa1fee4db0ca4e8cb42da0e3cc1',
    'core/handle/sendAudioHandle.py': 'd25f22b1c6174a8a24cef18135b6b48cf4400b7e88da5a5ba445de8f20a67fe5',
    'core/providers/tts/dto/dto.py': '7f2fcdb35b7701a9f319639508fc991b1ca51c13545d729d9f07c5d191798c47',
    'core/providers/tts/doubao.py': 'bd4ef113360a88c1b98f2900e5b965337e0148e3265ba76e3a667bb6c7222ab3',
    'core/providers/tts/base.py': '83f20032913a4b0a75fe22feba8aa2317e58a9f9ab995ac37fa9ae3137c364cc',
    'core/providers/intent/base.py': 'c066afb242dbdd1494a5b3705f308adfaeae2ee823148a0c146844e9ac463e73',
    'core/providers/intent/nointent/nointent.py': 'b56b7cb135011325d9523cad57a5fb2df228deb747c7805e8c595a09c8f9e367',
    'core/utils/tts.py': '7b6bdbc7f6d1b8131d875bd3b63f7dc2489ae4a12b0c5a6124309131fa572774',
    'core/utils/intent.py': '20d4420cdc8e838acc4a9eeb6f1b11922ebc7b4b833b02567dc913c33894b537',
    'core/utils/textUtils.py': 'dff4fcd14b268302be5e92dc68de8ecbf522502298b3275ea3f7d0da0b0f077c',
    'core/utils/modules_initialize.py': '53cb4bdd5aabcc40c72c9dac65d8c920831d60a1a88eeb3313b4fdc1807fca9d',
    'core/utils/util.py': '7ee6d833288074df22b575d92342646f80f6020433014fd1930ee207dcbf6a19',
}
VOICE = 'zh_female_wanwanxiaohe_moon_bigtts'
FAILURE = '目前無法取得回答，請稍後再試。'


def speech_doubles():
    # No model downloads, account, sockets, device, native codec or service plugins.
    unused = """
        websockets opuslib_next numpy pydub config.config_loader config.manage_api_client
        plugins_func.loadplugins plugins_func.register core.auth core.handle.reportHandle
        core.handle.textHandle core.providers.tts.default
        core.providers.asr.dto.dto core.providers.tools.unified_tool_handler
        core.utils.memory core.utils.vad core.utils.asr core.utils.pcm_encoder_utils
        core.utils.opus_encoder_utils core.utils.output_counter core.utils.prompt_manager
        core.utils.audioRateController
    """
    modules = {name: Mock() for name in unused.split()}
    modules['core.handle.helloHandle'] = SimpleNamespace(
        checkWakeupWords=AsyncMock(return_value=False))
    modules['requests'] = SimpleNamespace(post=Mock(side_effect=AssertionError('Unexpected synchronous TTS')))
    return modules


@contextmanager
def connection_loop():
    # The production WebSocket loop runs independently from the TTS worker.
    # Fail promptly if the runtime cannot wake asyncio across threads.
    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b'x')
    loop = asyncio.new_event_loop()
    worker = Thread(target=loop.run_forever)
    worker.start()
    try:
        yield loop
    finally:
        loop.call_soon_threadsafe(loop.stop)
        worker.join()
        loop.close()


def check_cli_interrupt(root, conn):
    """Abort a running fake CLI, then deliver a new turn on the same connection."""
    from concurrent.futures import ThreadPoolExecutor
    from core.handle.abortHandle import handleAbortMessage
    from core.handle.receiveAudioHandle import startToChat
    from core.handle import sendAudioHandle
    from core.providers.llm.sprout_gpt import synthesis

    conn.report_queue = None
    conn.client_listen_mode = 'auto'
    conn.clearSpeakStatus()  # The preceding local exit used a mocked close.
    conn.websocket.send.reset_mock()
    synthesis.fetch_audio.reset_mock()
    session = conn.sprout_speech
    history = list(session.history)
    jobs = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        def submit(*args, **kwargs):
            job = pool.submit(*args, **kwargs)
            jobs.append(job)
            return job

        conn.executor = SimpleNamespace(submit=submit)
        (root / 'delay').touch()
        asyncio.run(startToChat(conn, '請稍等'))
        old_id = conn.sentence_id
        deadline = time.monotonic() + 4
        while not (root / 'started').exists() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (root / 'started').exists() and len(jobs) == 1 and not jobs[0].done()
        asyncio.run(handleAbortMessage(conn))
        jobs[0].result(timeout=2)
        assert not (root / 'unexpected-finish').exists()
        assert conn.sentence_id != old_id and session.active is None
        assert conn.tts.tts_audio_queue.empty() and conn.tts.tts_text_queue.empty()
        assert json.loads(conn.websocket.send.call_args.args[0])['state'] == 'stop'
        assert list(session.history) == history
        synthesis.fetch_audio.assert_not_called()

        (root / 'delay').unlink()
        (root / 'answer').write_text('Next answer.')
        conn.websocket.send.reset_mock()
        asyncio.run(startToChat(conn, 'Next question?'))
        assert len(jobs) == 2
        jobs[1].result(timeout=4)
        assert not conn.client_abort and conn.tts.get_tts_text(conn.sentence_id) == 'Next answer.'
        calls = (root / 'calls').read_text().splitlines()
        assert len(calls) == 9
        assert json.loads(calls[-2]) == {'question': '請稍等', 'history': history}
        assert json.loads(calls[-1]) == {'question': 'Next question?', 'history': history}

    conn.tts.tts_text_priority_thread()
    synthesis.fetch_audio.assert_called_once()
    assert synthesis.fetch_audio.call_args.args[1]['request']['text'] == 'Next answer'
    frames = []
    while not conn.tts.tts_audio_queue.empty():
        packet = conn.tts.tts_audio_queue.get_nowait()
        assert packet[3] == conn.sentence_id
        if packet[1]:
            frames.append(packet[1])
        asyncio.run(sendAudioHandle.sendAudioMessage(conn, *packet))
    messages = [json.loads(c.args[0]) for c in conn.websocket.send.call_args_list]
    assert frames == [b'frame']
    assert [m['state'] for m in messages[1:]] == ['start', 'sentence_start', 'stop']
    assert messages[2]['text'] == 'Next answer'
    assert session.active is None
    assert list(session.history) == (history + [['Next question?', 'Next answer.']])[-4:]
    print('PASS simulated CLI interrupt, recovery, captions, audio and history')


def check_api_speech(root, loop, slow_test, fetch_audio):
    # Exercise the same seven speech turns with the API enabled. No real credentials.
    def accept(method, path, *, body, headers):
        assert (method, path) == ('POST', '/v1/responses')
        assert headers['Authorization'] == 'Bearer fixture-only'
        data = json.loads(body)
        assert data['stream'] is True and data['model'] == 'gpt-test' and data['store'] is False and data['tools'] == []
        with (root / 'calls').open('a') as f:
            print(data['input'], file=f)

    def reply():
        if (root / 'fail').exists():
            return SimpleNamespace(status=401)
        output = {'type': 'message', 'role': 'assistant', 'status': 'completed',
                  'content': [{'type': 'output_text', 'text': 'happy|' + (root / 'answer').read_text()}]}
        events = [
            {'type': 'response.output_item.added',
             'item': {'type': 'message', 'role': 'assistant', 'id': 'msg'}},
            *({'type': 'response.output_text.delta', 'item_id': 'msg', 'delta': char}
              for char in output['content'][0]['text']),
            {'type': 'response.completed', 'response': {'status': 'completed', 'output': [output]}},
        ]
        raw = ''.join('data: ' + json.dumps(event) + '\r\n\r\n' for event in events)
        return SimpleNamespace(status=200, readline=io.BytesIO(raw.encode()).readline)

    (root / 'calls').unlink()
    settings = {'SPROUT_XIAOZHI_BACKEND': 'openai', 'SPROUT_OPENAI_MODEL': 'gpt-test',
                'SPROUT_OPENAI_API_KEY': 'fixture-only'}
    with patch.dict(os.environ, settings), patch('http.client.HTTPSConnection') as connect:
        connect.return_value.request.side_effect = accept
        connect.return_value.getresponse.side_effect = reply
        conn = check_speech(root, loop)
        assert connect.call_count == 7
        check_interrupt(root, conn, connect.return_value, reply)
        if slow_test:
            from core.providers.llm.sprout_gpt import synthesis
            with patch.object(synthesis, 'fetch_audio', fetch_audio):
                slow_test(root, conn)


async def check_early_abort(conn, phase):
    from core.handle.abortHandle import handleAbortMessage
    from core.handle.receiveAudioHandle import startToChat

    states = []

    async def send(payload):
        message = json.loads(payload)
        event = message.get('state', message['type'])
        states.append(event)
        if event == phase:
            await handleAbortMessage(conn)

    with patch.object(conn.websocket, 'send', send):
        await startToChat(conn, '打斷測試')
    expected = ['stt', 'stop'] if phase == 'stt' else ['stt', 'start', 'stop']
    assert states == expected and conn.client_abort and not conn.client_is_speaking, states
    assert conn.tts.tts_text_queue.empty() and conn.sprout_speech.active is None


def check_interrupt(root, conn, transport, normal_reply):
    """Hold the final API event back until XiaoZhi has synthesized one phrase."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from core.providers.llm.sprout_gpt import synthesis
    from core.handle.abortHandle import handleAbortMessage
    from core.handle.receiveAudioHandle import startToChat
    from core.handle import sendAudioHandle
    from core.providers.tts.dto.dto import SentenceType

    ready, released = Event(), Event()
    conn.report_queue = None
    conn.client_listen_mode = 'auto'
    conn.clearSpeakStatus()  # The preceding local exit used a mocked close.
    before = (root / 'calls').read_bytes()
    for phase in ('stt', 'start'):
        asyncio.run(check_early_abort(conn, phase))
    assert before == (root / 'calls').read_bytes()
    print('PASS abort during transcript and speech-start delivery, no GPT request')
    synthesis.fetch_audio.reset_mock()
    history = list(conn.sprout_speech.history)
    (root / 'answer').write_text('先說這句。舊的尾句。')
    first = normal_reply()
    read = first.readline

    def delayed(limit):
        line = read(limit)
        if line.startswith(b'data:') and json.loads(line[5:]).get('delta') == '舊':
            ready.set()
            if not released.wait(5):
                raise TimeoutError()
        return line

    first.readline = delayed
    transport.sock.shutdown.side_effect = lambda how: released.set()
    transport.getresponse.side_effect = [first]
    with ThreadPoolExecutor(max_workers=2) as workers:
        conn.executor = workers
        asyncio.run(startToChat(conn, '第一題'))
        assert ready.wait(3)
        old_id = conn.sentence_id
        conn.tts.tts_text_priority_thread()
        assert not released.is_set() and synthesis.fetch_audio.call_count == 1
        assert synthesis.fetch_audio.call_args.args[1]['request']['text'] == '先說這句'
        assert not conn.tts.tts_audio_queue.empty()
        assert conn.tts.get_tts_text(old_id) is None

        # Save callbacks already picked up by the rate controller. They can
        # outlive clear_queues() and run after client_abort is reset.
        controller = conn.audio_rate_controller = Mock()
        conn.audio_flow_control = {'sentence_id': old_id}
        sendAudioHandle._start_background_sender(conn, controller, conn.audio_flow_control)
        packet = controller.start_sending.call_args.args[0]
        asyncio.run(sendAudioHandle.sendAudioMessage(conn, SentenceType.FIRST, None, '舊字幕', old_id))
        caption = controller.add_message.call_args.args[0]
        with patch.object(sendAudioHandle, '_do_send_audio', new_callable=AsyncMock) as sender:
            asyncio.run(caption())
            assert json.loads(conn.websocket.send.call_args.args[0])['text'] == '舊字幕'
            asyncio.run(packet(b'current'))
            sender.assert_awaited_once()
        del conn.audio_rate_controller
        asyncio.run(handleAbortMessage(conn))
        assert released.is_set() and conn.sentence_id != old_id
        assert conn.tts.tts_audio_queue.empty() and conn.tts.tts_text_queue.empty()
        assert json.loads(conn.websocket.send.call_args.args[0])['state'] == 'stop'
        (root / 'answer').write_text('新的回答。')
        transport.getresponse.side_effect = normal_reply
        asyncio.run(startToChat(conn, '新問題'))
        assert not conn.client_abort
        sendAudioHandle.sendAudio.reset_mock()
        asyncio.run(sendAudioHandle.sendAudioMessage(conn, SentenceType.MIDDLE, b'old', None, old_id))
        sendAudioHandle.sendAudio.assert_not_awaited()
        sent = conn.websocket.send.await_count
        with patch.object(sendAudioHandle, '_do_send_audio', new_callable=AsyncMock) as sender:
            asyncio.run(caption())
            asyncio.run(packet(b'old'))
            sender.assert_not_awaited()
        assert conn.websocket.send.await_count == sent
    assert conn.tts.get_tts_text(conn.sentence_id) == '新的回答。'
    assert json.loads((root / 'calls').read_text().splitlines()[-1]) == {
        'question': '新問題', 'history': history}
    conn.tts.tts_text_priority_thread()
    assert [c.args[1]['request']['text'] for c in synthesis.fetch_audio.call_args_list] == [
        '先說這句', '新的回答']
    asyncio.run(handleAbortMessage(conn))
    assert list(conn.sprout_speech.history) == history
    before = (root / 'calls').read_bytes()
    asyncio.run(startToChat(conn, '清除對話記憶。'))
    assert not conn.sprout_speech.history and (root / 'calls').read_bytes() == before
    asyncio.run(handleAbortMessage(conn))
    print('PASS speech before final delta, abort, new turn, late caption and frame rejection and local forget')

    conn.executor = SimpleNamespace(submit=lambda fn, *a, **kw: fn(*a, **kw))
    (root / 'answer').write_text('It is 3.5 percent. Try water.')
    asyncio.run(startToChat(conn, 'How much?'))
    synthesis.fetch_audio.reset_mock()
    synthesis.fetch_audio.side_effect = [synthesis.fetch_audio.return_value] + [TimeoutError()]
    conn.tts.tts_text_priority_thread()
    phrases = [c.args[1]['request']['text'] for c in synthesis.fetch_audio.call_args_list]
    assert phrases == ['It is 3.5 percent'] + ['Try water']
    while not conn.tts.tts_audio_queue.empty():
        asyncio.run(sendAudioHandle.sendAudioMessage(conn, *conn.tts.tts_audio_queue.get_nowait()))
    assert conn.sprout_speech.active is None and not conn.sprout_speech.history
    print('PASS English boundaries, decimal preservation and failed synthesis excluded from memory')

    # A successful HTTP response can still produce no audio frames.
    from core.providers.tts import base
    synthesis.fetch_audio.side_effect = None
    asyncio.run(startToChat(conn, 'Any sound?'))
    with patch.object(base, 'audio_bytes_to_data_stream') as encoder:
        def encode(audio, *, callback, **kwargs):
            if encoder.call_count == 1:
                callback(b'frame1')
                callback(b'frame2')

        encoder.side_effect = encode
        conn.tts.tts_text_priority_thread()
        assert encoder.call_count == 2
    while not conn.tts.tts_audio_queue.empty():
        asyncio.run(sendAudioHandle.sendAudioMessage(conn, *conn.tts.tts_audio_queue.get_nowait()))
    assert conn.sprout_speech.active is None and not conn.sprout_speech.history
    print('PASS silent second phrase excluded from memory despite multiple first-phrase frames')


def check_speech(root, loop):
    from core.providers.llm.sprout_gpt import synthesis
    from core.connection import ConnectionHandler
    from core.handle.receiveAudioHandle import startToChat
    from core.handle import sendAudioHandle
    from core.providers.tts import base
    from core.providers.tts.dto.dto import SentenceType
    from core.utils.dialogue import Dialogue, Message
    from core.utils.modules_initialize import initialize_modules

    # Intercept HTTP before any speech leaves the test.
    synthesis.fetch_audio.return_value = b'audio'

    def fake_encoder(audio, *, callback, **kwargs):
        assert audio == b'audio'
        callback(b'frame')

    base.audio_bytes_to_data_stream = fake_encoder
    sendAudioHandle.sendAudio = AsyncMock()
    config = {
        'selected_module': {'LLM': 'SproutGPT', 'Intent': 'nointent', 'Memory': 'nomem', 'TTS': 'DoubaoTTS'},
        'LLM': {'SproutGPT': {'type': 'sprout_gpt'}},
        'Intent': {'nointent': {'type': 'nointent'}},
        'TTS': {'DoubaoTTS': {'type': 'doubao', 'api_url': 'https://tts.invalid/',
                              'access_token': 'fixture', 'voice': VOICE, 'cluster': 'volcano_tts'}},
        'Memory': {'nomem': {'type': 'nomem'}}, 'delete_audio': True,
        'system_error_response': FAILURE,
    }
    # Bypass device setup. Drive the real handlers and queues one turn at a time.
    conn = ConnectionHandler.__new__(ConnectionHandler)
    conn.loop = loop
    conn.logger = Mock()
    conn.config = config
    modules = initialize_modules(conn.logger, config, init_llm=True, init_tts=True, init_intent=True)
    conn.llm, conn.intent, conn.tts = modules['llm'], modules['intent'], modules['tts']
    conn._initialize_intent()
    conn.tts.conn = conn
    conn.tts.ensure_encoder = Mock()
    conn.stop_event = SimpleNamespace(is_set=conn.tts.tts_text_queue.empty)
    conn.memory = None
    conn.session_id = 'speech-test'
    conn.dialogue = Dialogue()
    conn.dialogue.put(Message(role='system', content='private system prompt'))
    conn.introduced_speakers, conn.system_introduced_speakers = set(), set()
    conn.features = {'emoji': False}
    conn.need_bind = conn.client_is_speaking = conn.calling = conn.close_after_chat = False
    conn.max_output_size, conn.sample_rate = 0, 24000
    conn.cmd_exit = ['再見']
    conn.close = AsyncMock()
    conn.executor = SimpleNamespace(submit=lambda fn, *a, **kw: fn(*a, **kw))
    conn.websocket = SimpleNamespace(send=AsyncMock())

    history = []
    turns = [
        ('為什麼海水是鹹的？', '河流把鹽分帶入海洋。', ['河流把鹽分帶入海洋']),
        ('雨水呢？', '水蒸發時，鹽分留在海裡。', ['水蒸發時', '鹽分留在海裡']),
        ('Why is the sky blue?', 'Air scatters blue light.', ['Air scatters blue light']),
        ('And at sunset?', 'More red light reaches you.', ['More red light reaches you']),
        ('金額和氣溫呢？', 'Dr. Smith paid 1,280.50. 氣溫呢？-3.5°C。+2°C。',
         ['Dr. Smith paid 1,280.50', '氣溫呢', '-3.5°C', '+2°C']),
        ('失敗測試', None, ['目前無法取得回答', '請稍後再試']),
        ('還在嗎？', '我在。', ['我在']),
    ]
    for index, (question, answer, phrases) in enumerate(turns, 1):
        synthesis.fetch_audio.reset_mock()
        conn.websocket.send.reset_mock()
        if answer is None:
            (root / 'fail').touch()
        else:
            (root / 'fail').unlink(missing_ok=True)
            (root / 'answer').write_text(answer)
        transcript = json.dumps({'content': question, 'speaker': 'private speaker'})
        asyncio.run(startToChat(conn, transcript))
        calls = (root / 'calls').read_text().splitlines()
        assert len(calls) == index
        assert json.loads(calls[-1]) == {'question': question, 'history': history[-4:]}
        assert conn.tts.get_tts_text(conn.sentence_id) == answer
        assert list(conn.sprout_speech.history) == history[-4:]
        if answer is not None:
            history.append([question, answer])
            assert conn.tts.tts_text_queue.qsize() == len(phrases) + 2  # FIRST, phrases, LAST

        conn.tts.tts_text_priority_thread()
        payloads = [c.args[1] for c in synthesis.fetch_audio.call_args_list]
        actual = [p['request']['text'] for p in payloads]
        assert actual == phrases, actual
        assert all(p['request']['text_type'] == 'plain' for p in payloads)
        assert all(p['audio']['voice_type'] == VOICE for p in payloads)
        queue = conn.tts.tts_audio_queue
        stages = []
        while not queue.empty():
            stage, audio, caption, sentence = queue.get_nowait()
            assert sentence == conn.sentence_id
            stages.append(stage)
            if stage == SentenceType.MIDDLE:
                assert audio == b'frame'
            asyncio.run(sendAudioHandle.sendAudioMessage(conn, stage, audio, caption, sentence))
        assert stages == [SentenceType.FIRST, SentenceType.MIDDLE] * len(phrases) + [SentenceType.LAST]
        messages = [json.loads(c.args[0]) for c in conn.websocket.send.call_args_list]
        assert messages[0]['type'] == 'stt' and messages[0]['text'] == question
        assert [m['state'] for m in messages[1:]] == ['start'] + ['sentence_start'] * len(phrases) + ['stop']
        assert [m['text'] for m in messages[2:-1]] == phrases
        assert not conn.client_is_speaking
        assert list(conn.sprout_speech.history) == history[-4:]

    asyncio.run(startToChat(conn, '再見'))
    conn.close.assert_awaited_once()
    assert len((root / 'calls').read_text().splitlines()) == len(turns)
    assert conn.tts.tts_text_queue.empty()
    print(f'PASS {conn.llm.backend.name} simulation: seven XiaoZhi turns, Doubao requests, captions, recovery and exit')
    return conn


def check_vps(root, conn):
    import subprocess
    from core.connection import ConnectionHandler
    from core.handle import receiveAudioHandle as receive, sendAudioHandle
    from core.utils.modules_initialize import initialize_modules
    from core.providers.llm.sprout_gpt import synthesis

    conn.executor = SimpleNamespace(submit=lambda fn, *a, **kw: fn(*a, **kw))
    conn.config['system_error_response'] = 'untrusted override'
    session = conn.sprout_speech
    history = list(session.history)
    try:
        ConnectionHandler.chat(conn, 'bypass')
    except RuntimeError as exc:
        assert str(exc) == 'Native chat disabled in VPS-only build'
    else:
        raise AssertionError('Native chat is still enabled')
    conn.chat = Mock(side_effect=AssertionError('Unexpected native answer'))
    conn.intent.detect_intent = AsyncMock(side_effect=AssertionError('Unexpected intent'))
    with patch.object(receive, 'check_bind_device', AsyncMock()) as bind, \
            patch.object(receive, 'check_device_output_limit', return_value=True), \
            patch.object(receive, 'max_out_size', AsyncMock()) as limit:
        conn.need_bind = True
        asyncio.run(receive.startToChat(conn, 'bind'))
        bind.assert_awaited_once()
        conn.need_bind = False
        conn.max_output_size, conn.headers = 10, {}
        asyncio.run(receive.startToChat(conn, 'limit'))
        limit.assert_awaited_once()
        conn.max_output_size = 0

    cfg = conn.config
    changes = [
        patch.dict(os.environ, {}, clear=True),
        patch.dict(os.environ, SPROUT_CODEX_MODEL='gpt-6.2-sol'),
        patch.dict(os.environ, SPROUT_XIAOZHI_BACKEND='openai'),
        patch.dict(cfg, selected_module={}),
        patch.dict(cfg, read_config_from_api=True),
        patch.dict(cfg, delete_audio=False),
        patch.dict(cfg['LLM']['SproutGPT'], type='other'),
        patch.dict(cfg['Intent']['nointent'], type='function_call'),
        patch.dict(cfg['Memory']['nomem'], type='other'),
        patch.dict(cfg['TTS']['DoubaoTTS'], private_voice='other'),
        *(patch.dict(cfg['selected_module'], {k: 'other'}) for k in ('LLM', 'TTS', 'Intent', 'Memory')),
    ]
    impostor = Mock(spec=type(conn.llm))
    impostor.backend = conn.llm.backend
    from core.providers.llm.sprout_gpt.vps_only import VPSOnlySpeech
    foreign = VPSOnlySpeech(SimpleNamespace())
    foreign.history.append(['foreign', 'keep'])
    foreign.abort = Mock(side_effect=AssertionError('Foreign abort'))
    foreign.finish = Mock(side_effect=AssertionError('Foreign finish'))
    invalid_sessions = [object(), None, foreign]
    runtime = [
        *(patch.object(conn, 'sprout_speech', value) for value in invalid_sessions),
        patch.object(session, 'provider', impostor),
        patch.object(conn, 'llm', impostor), patch.object(conn, 'llm', None),
        patch.object(conn.llm, 'backend', SimpleNamespace(name='codex', model='gpt-6.1-terra')),
        patch.object(conn.llm.backend, 'name', 'openai'),
        patch.object(conn.llm.backend, 'model', 'gpt-6.2-sol'),
        patch.object(conn, 'calling', True), patch.object(conn, 'intent_type', 'intent_llm'),
        patch.object(conn, 'intent', Mock()), patch.object(conn.tts, 'delete_audio_file', False),
        patch.object(conn.tts, 'voice', 'other'), patch.object(conn, 'sprout_speech', Mock()),
    ]
    for index, change in enumerate(changes + runtime):
        with change:
            if index < len(changes):
                try:
                    initialize_modules(conn.logger, cfg)
                except ValueError as exc:
                    assert 'VPS-only' in str(exc)
                else:
                    raise AssertionError(f'Startup accepted invalid configuration {index}')
            conn.websocket.send.reset_mock()
            asyncio.run(receive.startToChat(conn, 'Reject this question'))
            msgs = [json.loads(c.args[0]) for c in conn.websocket.send.call_args_list]
            assert [m.get('state') for m in msgs] == [None, 'start', 'sentence_start', 'stop'], index
            assert msgs[2]['text'] == FAILURE and not conn.client_is_speaking
            assert list(session.history) == history and conn.tts.tts_text_queue.empty()
    assert len((root / 'calls').read_text().splitlines()) == 9
    assert not impostor.mock_calls
    from core.handle.abortHandle import handleAbortMessage
    for value in invalid_sessions:
        with patch.object(conn, 'sprout_speech', value):
            conn.websocket.send.reset_mock()
            asyncio.run(handleAbortMessage(conn))
            assert json.loads(conn.websocket.send.call_args.args[0])['state'] == 'stop'
            ws = SimpleNamespace(close=AsyncMock())
            closing = SimpleNamespace(sprout_speech=value, timeout_task=None, stop_event=None,
                                      clear_queues=Mock(), websocket=ws, tts=None,
                                      asr=None, executor=None, logger=Mock())
            asyncio.run(ConnectionHandler.close(closing))
            ws.close.assert_awaited_once()
            closing.logger.bind.return_value.error.assert_not_called()
    foreign.abort.assert_not_called()
    foreign.finish.assert_not_called()
    assert list(foreign.history) == [['foreign', 'keep']]
    for event in ('stt', 'start'):
        async def interrupt(raw):
            message = json.loads(raw)
            if message.get('state', message['type']) == event:
                await handleAbortMessage(conn)
        with patch.object(conn.websocket, 'send', AsyncMock(side_effect=interrupt)):
            asyncio.run(receive.startToChat(conn, 'Cancel before dispatch'))
        assert not conn.client_is_speaking and session.active is None
        assert conn.tts.tts_text_queue.empty()
        assert len((root / 'calls').read_text().splitlines()) == 9
    print(f'PASS {len(changes)} startup and {len(changes + runtime)} live rejections, binding and quota')

    def turn(question, answer, phrases):
        synthesis.fetch_audio.reset_mock()
        conn.websocket.send.reset_mock()
        (root / 'answer').write_text(answer or 'Should not play')
        asyncio.run(receive.startToChat(conn, question))
        data = json.loads((root / 'calls').read_text().splitlines()[-1])
        assert data == {'question': question, 'history': history[-4:]}
        conn.tts.tts_text_priority_thread()
        assert [c.args[1]['request']['text'] for c in synthesis.fetch_audio.call_args_list] == phrases
        while not conn.tts.tts_audio_queue.empty():
            asyncio.run(sendAudioHandle.sendAudioMessage(conn, *conn.tts.tts_audio_queue.get_nowait()))
        msgs = [json.loads(c.args[0]) for c in conn.websocket.send.call_args_list]
        assert [m['text'] for m in msgs[2:-1]] == phrases and msgs[-1]['state'] == 'stop'
        if answer:
            history.append([question, answer])
        assert list(session.history) == history[-4:]

    turn('如何查證有爭議的政治史主張？', '比對不同來源。', ['比對不同來源'])
    # Compress the real subprocess deadline only for the sleeping fixture.
    communicate = subprocess.Popen.communicate
    def short_deadline(proc, data=None, timeout=None):
        if timeout is not None:
            assert timeout == 37
            timeout = 1
        return communicate(proc, data, timeout)
    (root / 'delay').touch()
    with patch.object(subprocess.Popen, 'communicate', short_deadline):
        turn('Time out', None, ['目前無法取得回答', '請稍後再試'])
    (root / 'delay').unlink()
    assert any('GPTTimeoutError' in str(c) for c in conn.logger.warning.call_args_list)
    turn('What if accounts conflict?', 'Note uncertainty.', ['Note uncertainty'])
    conn.chat.assert_not_called()
    conn.intent.detect_intent.assert_not_called()
    from core.providers.tts import base
    assert base.logger.bind.called and conn.logger.bind.called
    logs = '\n'.join(str(call) for log in (conn.logger, base.logger) for call in log.mock_calls)
    for marker in ('private speaker', '再見', '為什麼海水', '河流把鹽分', 'Dr. Smith',
                   'Next answer', '政治史主張', '比對不同來源', 'Note uncertainty'):
        assert marker not in logs, 'Speech content in logs'
    assert len((root / 'discussion').read_text().splitlines()) == 12
    print('PASS political history, timeout, recovery, no native chat or intent calls')


def main():
    if not __debug__:
        sys.exit('Run without Python optimization so checks are enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Path to main/xiaozhi-server at 90242ce')
    parser.add_argument('--speech', action='store_true', help='Exercise chat and TTS with simulated CLI and HTTP')
    parser.add_argument('--codex-model', choices=('gpt-6.1-terra', 'gpt-6.2-sol'),
                        help='Select the simulated CLI model explicitly. Omit to verify the Sol default.')
    parser.add_argument('--show-patch', action='store_true', help='Print the optional speech hooks as a git patch')
    parser.add_argument('--vps-only', action='store_true', help='Test or emit the standalone Terra-only speech integration')
    parser.add_argument('--slow-tts', action='store_true', help='Exercise delayed loopback HTTP with aiohttp')
    args = parser.parse_args()
    if args.vps_only:
        if args.codex_model or args.slow_tts:
            parser.error('--vps-only fixes the CLI model and excludes API tests')
        args.speech = True
    if args.show_patch and args.codex_model:
        parser.error('--codex-model is for offline checks only, not --show-patch')
    slow_test = None
    if args.slow_tts:
        if not args.speech or args.show_patch:
            parser.error('--slow-tts requires --speech without --show-patch')
        import aiohttp  # Load before the isolated upstream import mocks.
        slow_test = runpy.run_path(str(Path(__file__).with_name('slow_tts.py')))['check_slow_tts']
    modules = {
        'config.logger': Mock(),
        'core.utils.voiceprint_provider': SimpleNamespace(
            VoiceprintProvider=Mock(), UNKNOWN_SPEAKER_NAME='Unknown'),
    }
    if args.speech:
        modules.update(speech_doubles())
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(args.source, root, args.speech or args.show_patch, args.show_patch, args.vps_only)
        if args.show_patch:
            return
        env = {'HOME': tmp, 'PATH': tmp, 'TMPDIR': tmp}
        if args.vps_only:
            env.update(SPROUT_CODEX_MODEL='gpt-6.1-terra', SPROUT_XIAOZHI_BACKEND='codex')
        if args.codex_model:
            env['SPROUT_CODEX_MODEL'] = args.codex_model
        with chdir(root), patch.object(sys, 'path', [tmp, *sys.path]), \
                patch.dict(sys.modules, modules), \
                patch.dict(os.environ, env, clear=True), \
                patch('http.client.HTTPSConnection', side_effect=AssertionError('Unexpected HTTPS')) as https:
            if args.speech:
                from core.providers.llm.sprout_gpt import synthesis
                fetch_audio = synthesis.fetch_audio
                with connection_loop() as loop, patch.object(synthesis, 'fetch_audio'):
                    conn = check_speech(root, loop)
                    check_cli_interrupt(root, conn)
                    if args.vps_only:
                        check_vps(root, conn)
                    else:
                        check_api_speech(root, loop, slow_test, fetch_audio)
                modules['requests'].post.assert_not_called()
            else:
                check(root)
            https.assert_not_called()
            if args.vps_only:
                check_models(root, 'gpt-6.1-terra', 12)
                return
            check_models(root, args.codex_model or 'gpt-6.2-sol', 9 if args.speech else 6)


if __name__ == '__main__':
    main()
