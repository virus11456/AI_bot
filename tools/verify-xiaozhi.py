"""Check a local xiaozhi-esp32-server checkout without starting its services."""
import argparse
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import types
from unittest.mock import patch

# Only these three modules from xinnan-tech/xiaozhi-esp32-server @ 90242ce are needed.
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


def prepare(source, root):
    for filename, checksum in UPSTREAM.items():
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


def main():
    if not __debug__:
        sys.exit('Run without Python optimization so checks are enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Path to main/xiaozhi-server at 90242ce')
    args = parser.parse_args()
    logger = types.ModuleType('config.logger')
    logger.setup_logging = lambda: None
    voiceprint = types.ModuleType('core.utils.voiceprint_provider')
    voiceprint.UNKNOWN_SPEAKER_NAME = 'Unknown'
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(args.source, root)
        with chdir(root), patch.object(sys, 'path', [tmp, *sys.path]), \
                patch.dict(sys.modules, {logger.__name__: logger, voiceprint.__name__: voiceprint}), \
                patch.dict(os.environ, {'HOME': tmp, 'PATH': tmp, 'TMPDIR': tmp}, clear=True):
            check(root)


if __name__ == '__main__':
    main()
