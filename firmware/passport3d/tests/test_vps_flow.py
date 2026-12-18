"""Compile the exported application callbacks & queue code with fake I/O only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import factory_profile
import prepare
import vps_profile
import wake_profile


def function(src, start):
    pos = src.index(start)
    return src[pos:src.index("\n}", pos) + 2] + "\n"


def between(src, a, b):
    pos = src.index(a) + len(a)
    return src[pos:src.index(b, pos)]


def harness(app, audio):
    body = (ROOT / 'tests/vps_flow.cc.in').read_text()
    helper = ''.join(function(audio, sig + ' AudioService::' + name + '(')
                     for sig, name in [('void', 'ResetDecoder'), ('bool', 'PushPacketToDecodeQueue'),
                                       ('bool', 'IsPlaybackIdle'), ('bool', 'IsPlaybackDrainedLocked'),
                                       ('bool', 'MarkPlaybackDrainedLocked')])
    events = ''.join(function(app, 'void Application::' + name + '(')
                     for name in ('HandleToggleChatEvent', 'ContinueOpenAudioChannel',
                                  'HandleStartListeningEvent', 'HandleStopListeningEvent',
                                  'ContinueWakeWordInvoke', 'AbortSpeaking', 'SetListeningMode'))
    replacements = {
        'QUEUE': helper,
        'FINISH': between(audio, 'lock.lock();\n            if (decoded && generation', 'decode_in_flight_ = false;'),
        'APP': events,
        'LOCK': '\n'.join(s for s in app.splitlines() if s.startswith('static std::mutex ')),
        'INCOMING': between(app, 'protocol_->OnIncomingAudio([this](std::unique_ptr<AudioStreamPacket> packet) {', '\n    });'),
        'CLOSE': between(app, 'protocol_->OnAudioChannelClosed([this, &board]() {', '\n    });'),
        'START': between(app, 'if (strcmp(state->valuestring, "start") == 0) {', '} else if'),
        'STOP': between(app, 'if (strcmp(state->valuestring, "stop") == 0) {', '} else if'),
    }
    # Observe scope at the real queue methods, without changing their locking.
    for method, expected in [('PushPacketToDecodeQueue', 'true'), ('ResetDecoder', 'false')]:
        at = helper.index('{', helper.index('AudioService::' + method + '(')) + 1
        helper = helper[:at] + ' assert(passport_playback_mutex.held == ' + expected + ');' + helper[at:]
    replacements['QUEUE'] = helper
    for key, value in replacements.items():
        if key in ('LOCK', 'START', 'INCOMING', 'APP'):
            value = value.replace('std::mutex', 'PlaybackProbe')
        body = body.replace('@' + key + '@', value)
    return body


@unittest.skipUnless(os.getenv("PASSPORT_UPSTREAM"), "requires pinned FoloToy sources")
class FlowTest(unittest.TestCase):
    def test_voice_flow(self):
        for wake in (False, True):
            with self.subTest(wake=wake), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'partitions').mkdir()
                source = Path(os.environ['PASSPORT_UPSTREAM'])
                for name in set(factory_profile.PATCHES) | set(wake_profile.PATCHES) | {vps_profile.WS, 'LICENSE'}:
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / name, root / name)
                shutil.copytree(source / prepare.BOARD, root / prepare.BOARD, dirs_exist_ok=True)
                prepare.overlay(root)
                factory_profile.apply_profile(root)
                if wake:
                    wake_profile.apply_wake(root)
                vps_profile.apply_vps(root)
                app = (root / vps_profile.APP).read_text()
                audio = (root / 'main/audio/audio_service.cc').read_text()
                for marker in ('SetChatMessage("user"', 'SetChatMessage("assistant"', 'SetEmotion(emotion_str.c_str())'):
                    self.assertIn(marker, app)
                (root / 'flow.cc').write_text(harness(app, audio))
                subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                                'flow.cc', '-o', 'flow'], cwd=root, check=True)
                subprocess.run([root / 'flow'], cwd=root, check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
