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

    def send(self):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(5)

            def serve_once():
                conn, _ = listener.accept()
                self.server.slots.acquire()
                self.server.client(conn)

            worker = threading.Thread(target=serve_once)
            worker.start()
            try:
                return request(self.root, listener.getsockname(), bytes(12000))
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
