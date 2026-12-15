"""Loopback-only gateway for separate-process device tests without GPT."""
import os
from pathlib import Path
import shlex
import socket
import tempfile

import voice
from gateway import Gateway
from setup_keys import init


def replay(question, history):
    if '海水' in question:
        return 'neutral', '河流把岩石溶出的鹽分帶進海裡，海水蒸發後，鹽分就留了下來。'
    if 'sky' in question.lower():
        return 'neutral', 'The sky looks blue because air molecules scatter blue sunlight more strongly than red sunlight.'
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
