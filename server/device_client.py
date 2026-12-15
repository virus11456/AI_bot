"""Send one recorded question to a running Sprout gateway over verified TLS."""
import argparse
import hmac
from pathlib import Path
import socket
import ssl
import struct
import time

import numpy as np
from PIL import Image
import soundfile as sf

from playback import add_playback_options, playback


def read_file(path):
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        if not 0.35 <= f.frames / rate <= 19:
            raise ValueError("Expected 0.35 to 19 seconds of audio")
        samples = f.read(dtype="float32", always_2d=True).mean(axis=1)
    pcm = np.interp(np.arange(0, len(samples), rate / 16000), np.arange(len(samples)), samples)
    return (np.clip(pcm, -1, 1) * 31000).astype("<i2").tobytes()


def receive(sock, size, timeout):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while len(data) < size:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Response timed out")
        sock.settimeout(left)
        block = sock.recv(size - len(data))
        if not block:
            raise EOFError("Gateway closed the connection before completing the response")
        data.extend(block)
    return bytes(data)


def read_reply(sock, on_first=None):
    status = receive(sock, 1, 57)
    first = b""
    if status == b"P" and on_first is not None:
        size = int.from_bytes(receive(sock, 4, 5), "big")
        if not 0 < size < 1120000 or size % 2:
            raise ValueError("Invalid first segment")
        first = receive(sock, size, 10)
        on_first(first)
        status = receive(sock, 1, 57)
    if status == b"E":
        raise ValueError("Gateway could not process the question")
    if status != b"A":
        raise ValueError("Unexpected response")
    emotion, count, size = struct.unpack("!BBI", receive(sock, 6, 5))
    if emotion >= 21 or not 1 <= count <= 6 or not 0 < size <= 1120000 - len(first) or size % 2:
        raise ValueError("Invalid reply dimensions")
    raw = receive(sock, count * 2688, 7)
    pages = [Image.frombytes("1", (224, 96), raw[i:i+2688]) for i in range(0, len(raw), 2688)]
    if any(not page.getbbox() for page in pages):
        raise ValueError("Blank caption page")
    return emotion, pages, first + receive(sock, size, 42)


def request(folder, address, pcm, *, on_first=None, player=None):
    hostname = (folder / "host").read_text().strip()
    key = bytes.fromhex((folder / "device.hex").read_text().strip())
    if not hostname or len(key) != 32:
        raise ValueError("Invalid device configuration")
    ctx = ssl.create_default_context(cafile=str(folder / "ca.pem"))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection(address, timeout=10) as conn, \
            ctx.wrap_socket(conn, server_hostname=hostname) as sock:
        hello = receive(sock, 36, 5.5)
        if hello[:4] != b"SP01":
            raise ValueError("Unexpected gateway protocol")
        challenge = hello[4:] if on_first is None else b"SP01-parts\0" + hello[4:]
        sock.sendall(hmac.digest(key, challenge, "sha256"))
        ready = receive(sock, 1, 5.5)
        if ready == b"B":
            raise ValueError("Gateway busy or rate limited")
        if ready != b"R":
            raise ValueError("Gateway did not accept the device")
        for i in range(0, len(pcm), 1280):
            chunk = pcm[i:i+1280]
            sock.sendall(struct.pack("!H", len(chunk)) + chunk)
        sock.sendall(b"\0\0")
        start = time.monotonic()

        def received(audio):
            if player is not None:
                player.submit(audio, start, final=False)
            on_first(audio, time.monotonic() - start)

        reply = read_reply(sock, received if on_first is not None else None)
        elapsed = time.monotonic() - start
        if player is not None:
            player.submit(reply[2], start, final=True)
        return *reply, elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Directory with host, ca.pem and device.hex")
    parser.add_argument("audio", type=Path)
    parser.add_argument("output", type=Path, help="New directory for WAV and caption PNG files")
    parser.add_argument("--connect", default="127.0.0.1", help="TCP address only, TLS always checks host")
    parser.add_argument("--port", type=int, default=9443)
    parser.add_argument("--parts", action="store_true", help="Request early audio at a natural pause")
    add_playback_options(parser)
    args = parser.parse_args()

    def report_first(audio, elapsed):
        print(f"first={elapsed:.2f}s first_audio={len(audio)/32000:.2f}s", flush=True)

    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    try:
        pcm = read_file(args.audio)
        args.output.mkdir(mode=0o700)
        try:
            with playback(args.playback) as player:
                emotion, pages, audio, elapsed = request(
                    args.folder, (args.connect, args.port), pcm,
                    on_first=report_first if args.parts else None, player=player)
        except Exception:
            args.output.rmdir()
            raise
        sf.write(args.output / "reply.wav", np.frombuffer(audio, dtype="<i2"), 16000)
        for i, page in enumerate(pages):
            page.save(args.output / f"captions-{i}.png")
        print(f"emotion={emotion} pages={len(pages)} audio={len(audio)/32000:.2f}s latency={elapsed:.2f}s")
    except (OSError, EOFError, ValueError, sf.LibsndfileError) as exc:
        parser.exit(1, f"Device test failed: {exc}\n")


if __name__ == "__main__":
    main()
