"""Loopback-only gateway for separate-process device tests without GPT."""
import json
import os
from pathlib import Path
import shlex
import socket
import tempfile

import voice
from gateway import Gateway
from setup_keys import init


EXAMPLES = json.loads((Path(__file__).resolve().parents[1] / 'tests/replay.json').read_text(encoding='utf-8'))


def replay(question, history):
    style = 'brief' if voice.brief_mode() else 'standard'
    if '海水' in question:
        return 'neutral', EXAMPLES['tw'][style]
    if 'sky' in question.lower():
        return 'neutral', EXAMPLES['en'][style]
    raise ValueError('Unexpected transcript')


def main():
    voice.ask = replay
    engine = voice.Voice(os.environ["MODEL_DIR"], os.environ["FONT_PATH"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "keys"
        init(root, "localhost")
        key = bytes.fromhex((root / "device.hex").read_text())
        gateway = Gateway(engine, root / "server.pem", root / "server.key", key)
        with socket.create_server(("127.0.0.1", 0)) as listener:
            print(f"Offline replay only. Press Ctrl+C to stop.\n"
                  f"python server/device_client.py --port {listener.getsockname()[1]} "
                  f"{shlex.quote(str(root))} tests/tw.aiff out-tw", flush=True)
            gateway.serve(listener)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
