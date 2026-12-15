"""Check a local xiaozhi-esp32-server checkout without starting its services."""
import argparse
import asyncio
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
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
import os, sys, json
from pathlib import Path
root = Path(os.environ['HOME'])
data = json.loads(sys.stdin.read().split('spoken question as JSON: ', 1)[1])
with (root / 'calls').open('a') as f:
    print(json.dumps(data), file=f)
if (root / 'fail').exists():
    sys.exit(1)
Path(sys.argv[sys.argv.index('-o') + 1]).write_text('happy|' + (root / 'answer').read_text())
"""


def prepare(source, root, speech):
    files = UPSTREAM | SPEECH if speech else UPSTREAM
    for filename, checksum in files.items():
        data = (source / filename).read_bytes().replace(b'\r\n', b'\n').rstrip()
        if hashlib.sha256(data).hexdigest() != checksum:
            sys.exit(f'Expected upstream revision 90242ce for {filename}')
        target = root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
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


# Pin the speech path separately so the text-only check stays lightweight.
SPEECH = {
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
        core.handle.textHandle core.handle.abortHandle core.providers.tts.default
        core.providers.asr.dto.dto core.providers.tools.unified_tool_handler
        core.utils.memory core.utils.vad core.utils.asr core.utils.pcm_encoder_utils
        core.utils.opus_encoder_utils core.utils.output_counter core.utils.prompt_manager
        core.utils.audioRateController
    """
    modules = {name: Mock() for name in unused.split()}
    modules['core.handle.helloHandle'] = SimpleNamespace(
        checkWakeupWords=AsyncMock(return_value=False))
    modules['requests'] = SimpleNamespace(post=Mock())
    return modules


def check_api_speech(root):
    # Exercise the same six speech turns with the API enabled. No real credentials.
    def accept(method, path, *, body, headers):
        assert (method, path) == ('POST', '/v1/responses')
        assert headers['Authorization'] == 'Bearer fixture-only'
        data = json.loads(body)
        assert data['model'] == 'gpt-test' and data['store'] is False and data['tools'] == []
        with (root / 'calls').open('a') as f:
            print(data['input'], file=f)

    def reply():
        if (root / 'fail').exists():
            return SimpleNamespace(status=401)
        output = {'type': 'message', 'role': 'assistant', 'status': 'completed',
                  'content': [{'type': 'output_text', 'text': 'happy|' + (root / 'answer').read_text()}]}
        data = json.dumps({'status': 'completed', 'output': [output]}).encode()
        return SimpleNamespace(status=200, read=lambda limit: data[:limit])

    (root / 'calls').unlink()
    settings = {'SPROUT_XIAOZHI_BACKEND': 'openai', 'SPROUT_OPENAI_MODEL': 'gpt-test',
                'SPROUT_OPENAI_API_KEY': 'fixture-only'}
    with patch.dict(os.environ, settings), patch('http.client.HTTPSConnection') as connect:
        connect.return_value.request.side_effect = accept
        connect.return_value.getresponse.side_effect = reply
        check_speech(root)
        assert connect.call_count == 6


def check_speech(root):
    import requests
    from core.connection import ConnectionHandler
    from core.handle.receiveAudioHandle import startToChat
    from core.handle import sendAudioHandle
    from core.providers.tts import base
    from core.providers.tts.dto.dto import SentenceType
    from core.utils.dialogue import Dialogue, Message
    from core.utils.modules_initialize import initialize_modules

    # Intercept HTTP before any speech leaves the test.
    requests.post.return_value.json.return_value = {'data': 'YXVkaW8='}  # b'audio'

    def fake_encoder(audio, *, callback, **kwargs):
        assert audio == b'audio'
        callback(b'frame')

    base.audio_bytes_to_data_stream = fake_encoder
    sendAudioHandle.sendAudio = AsyncMock()
    config = {
        'selected_module': {'LLM': 'SproutGPT', 'Intent': 'nointent', 'TTS': 'DoubaoTTS'},
        'LLM': {'SproutGPT': {'type': 'sprout_gpt'}},
        'Intent': {'nointent': {'type': 'nointent'}},
        'TTS': {'DoubaoTTS': {'type': 'doubao', 'api_url': 'https://tts.invalid/',
                              'access_token': 'fixture', 'voice': VOICE, 'cluster': 'volcano_tts'}},
        'system_error_response': FAILURE,
    }
    # Bypass device setup. Drive the real handlers and queues one turn at a time.
    conn = ConnectionHandler.__new__(ConnectionHandler)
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
        ('失敗測試', None, ['目前無法取得回答', '請稍後再試']),
        ('還在嗎？', '我在。', ['我在']),
    ]
    for index, (question, answer, phrases) in enumerate(turns, 1):
        requests.post.reset_mock()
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
        assert json.loads(calls[-1]) == {'question': question, 'history': history[-2:]}
        assert conn.tts.get_tts_text(conn.sentence_id) == answer
        # A failed turn leaves an unmatched user message, ending adjacent history.
        if answer is None:
            history.clear()
        else:
            history.append([question, answer])

        conn.tts.tts_text_priority_thread()
        payloads = [json.loads(c.args[1]) for c in requests.post.call_args_list]
        assert [p['request']['text'] for p in payloads] == phrases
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

    asyncio.run(startToChat(conn, '再見'))
    conn.close.assert_awaited_once()
    assert len((root / 'calls').read_text().splitlines()) == len(turns)
    assert conn.tts.tts_text_queue.empty()
    print(f'PASS {conn.llm.backend.name} simulation: six XiaoZhi turns, Doubao requests, captions, recovery and exit')


def main():
    if not __debug__:
        sys.exit('Run without Python optimization so checks are enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Path to main/xiaozhi-server at 90242ce')
    parser.add_argument('--speech', action='store_true', help='Exercise chat and TTS with simulated CLI and HTTP')
    args = parser.parse_args()
    modules = {
        'config.logger': Mock(),
        'core.utils.voiceprint_provider': SimpleNamespace(
            VoiceprintProvider=Mock(), UNKNOWN_SPEAKER_NAME='Unknown'),
    }
    if args.speech:
        modules.update(speech_doubles())
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(args.source, root, args.speech)
        with chdir(root), patch.object(sys, 'path', [tmp, *sys.path]), \
                patch.dict(sys.modules, modules), \
                patch.dict(os.environ, {'HOME': tmp, 'PATH': tmp, 'TMPDIR': tmp}, clear=True):
            if args.speech:
                check_speech(root)
                check_api_speech(root)
            else:
                check(root)


if __name__ == '__main__':
    main()
