"""Loopback protocol checks without models, a GPT login or hardware."""
from pathlib import Path
import socket
import ssl
import struct
import tempfile
import threading
import unittest
from unittest.mock import Mock

from device_client import read_reply, request
from gateway import Gateway
from setup_keys import init


class DeviceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "keys"
        init(self.root, "test.invalid")
        self.engine = Mock()
        self.server = Gateway(self.engine, self.root / "server.pem", self.root / "server.key",
                              bytes.fromhex((self.root / "device.hex").read_text()))

    def send(self, on_first=None, player=None):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(5)

            def serve_once():
                conn, _ = listener.accept()
                self.server.slots.acquire()
                self.server.client(conn)

            worker = threading.Thread(target=serve_once)
            worker.start()
            try:
                return request(self.root, listener.getsockname(), bytes(12000), on_first=on_first, player=player)
            finally:
                worker.join(timeout=8)
                self.assertFalse(worker.is_alive())

    def test_round_trip(self):
        self.engine.respond.return_value = ("happy", [b"\x01" * 2688] * 2, b"\x01\x00" * 8000)
        emotion, pages, audio, _ = self.send()
        self.engine.respond.assert_called_once_with(bytes(12000))
        self.assertEqual(emotion, 1)
        self.assertEqual([p.size for p in pages], [(224, 96)] * 2)
        self.assertEqual(audio, b"\x01\x00" * 8000)

    def test_early_audio_before_completion(self):
        received = threading.Event()

        def respond(pcm, *, on_first):
            on_first(b"abcd")
            if not received.wait(3):
                raise TimeoutError("First segment was not delivered early")
            return "neutral", [b"\x01" * 2688], b"abcdefgh"

        self.engine.respond.side_effect = respond
        def first(audio, elapsed):
            self.assertEqual(audio, b"abcd")
            self.assertGreaterEqual(elapsed, 0)
            received.set()

        player = Mock()
        _, _, audio, _ = self.send(first, player)
        updates = player.submit.call_args_list
        self.assertEqual([(c.args[0], c.kwargs['final']) for c in updates],
                         [(b'abcd', False), (b'abcdefgh', True)])
        self.assertEqual(updates[0].args[1], updates[1].args[1])
        self.assertEqual(audio, b"abcdefgh")

    def test_mid_reply_failure_and_recovery(self):
        def fail(pcm, *, on_first):
            on_first(b"abcd")
            raise RuntimeError("second segment failed")

        self.engine.respond.side_effect = fail
        callback = Mock()
        player = Mock()
        with self.assertRaisesRegex(ValueError, "could not process"):
            self.send(callback, player)
        player.submit.assert_called_once()
        self.assertFalse(player.submit.call_args.kwargs['final'])
        callback.assert_called_once()
        self.engine.respond.side_effect = None
        self.engine.respond.return_value = ("neutral", [b"\x01" * 2688], b"abcd")
        self.assertEqual(self.send(callback)[2], b"abcd")
        callback.assert_called_once()

    def test_bad_segment(self):
        for size in (0, 3, 1120000):
            sock = Mock()
            sock.recv.side_effect = [b"P", struct.pack("!I", size)]
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "segment"):
                read_reply(sock, Mock())
        sock = Mock()
        sock.recv.side_effect = [b"P", struct.pack("!I", 2), b"ab", b"A", struct.pack("!BBI", 0, 1, 1120000)]
        with self.assertRaisesRegex(ValueError, "dimensions"):
            read_reply(sock, Mock())

    def test_unrequested_segment(self):
        sock = Mock()
        sock.recv.side_effect = [b"P"]
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            read_reply(sock)

    def test_minute_limit(self):
        self.engine.respond.return_value = ("neutral", [b"\x01" * 2688], bytes(100))
        for _ in range(6):
            self.send()
        with self.assertRaisesRegex(ValueError, "rate limited"):
            self.send()
        self.assertEqual(self.engine.respond.call_count, 6)

    def test_wrong_hostname(self):
        (self.root / "host").write_text("other.invalid")
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.send()
        self.engine.respond.assert_not_called()

    def test_wrong_key(self):
        (self.root / "device.hex").write_text("00" * 32)
        with self.assertRaises(EOFError):
            self.send()
        self.engine.respond.assert_not_called()

    def test_busy(self):
        with self.server.lock, self.assertRaisesRegex(ValueError, "busy"):
            self.send()
        self.engine.respond.assert_not_called()

    def test_bad_reply(self):
        for header in [(21, 1, 2), (0, 0, 2), (0, 7, 2), (0, 1, 0), (0, 1, 3), (0, 1, 1120002)]:
            sock = Mock()
            sock.recv.side_effect = [b"A", struct.pack("!BBI", *header)]
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, "dimensions"):
                read_reply(sock)

    def test_truncated_audio(self):
        sock = Mock()
        sock.recv.side_effect = [b"A", struct.pack("!BBI", 0, 1, 4), b"\x01" * 2688, b"ab", b""]
        with self.assertRaises(EOFError):
            read_reply(sock)


if __name__ == "__main__":
    unittest.main()
