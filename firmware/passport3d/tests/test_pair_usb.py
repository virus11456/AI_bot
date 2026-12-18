"""Host-only tests. Neither a USB device nor network access is needed."""
import contextlib
import getpass
import io
import os
from pathlib import Path
import secrets
import stat
import sys
import termios
import threading
import select
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pair_usb as p

DOMAIN = "voice.example.invalid"
URL = "wss://" + DOMAIN + "/xiaozhi/v1/"
PORT = "/dev/cu.usbmodemFAKE"
TOKEN = secrets.token_hex(32)
NONCE = secrets.token_hex(8).encode()
READY = b"SP1 READY " + NONCE + b"\n"
OK = b"SP1 OK " + NONCE + b"\n"
HELLO = b"SP1 HELLO\n"


class Input(unittest.TestCase):
    def test_canonical(self):
        for domain in (DOMAIN, "0-1.a", ".".join(["a" * 63] * 3 + ["b" * 61])):
            url = f"wss://{domain}/xiaozhi/v1/"
            self.assertEqual(p.endpoint(domain), url)
            self.assertEqual(p.endpoint(url), url)

    def test_bad_url(self):
        for value in ("", ".a", "a.", "localhost", "foo..bar", "a-.b", "a.-b",
                      "a.b-", "A.b", "a.1b", "網域.tw", "a_b.c", "a.b\n", "a.b\0",
                      "192.0.2.1", "[::1]", "a.b:443", "http://a.b", "wss://a.b",
                      "a" * 64 + ".b", ".".join(["a" * 63] * 3 + ["b" * 62]),
                      URL + "#x", URL + "?x", URL[:-1], URL.replace("voice", "user@voice"),
                      URL.replace("wss", "ws"), URL.replace("voice", "%76oice")):
            with self.subTest(value=value), self.assertRaises(p.PairError):
                p.endpoint(value)

    def test_bad_tokens(self):
        p.validate_token("01234567" * 8)
        for value in ("", TOKEN[:-1], TOKEN + "a", TOKEN[:-1] + "\n", TOKEN[:-1] + "F",
                      TOKEN[:-1] + "z", "0123456" * 9 + "0"):
            with self.assertRaises(p.PairError):
                p.validate_token(value)

    @patch.object(sys, "platform", "darwin")
    def test_bad_ports(self):
        p.check_port(PORT)
        for value in ("/dev/tty.usbmodemFAKE", "/dev/cu.usb*", PORT + "/../../x",
                      "/dev/cu.Bluetooth", "tcp://host", PORT + "\n", ""):
            with self.assertRaises(p.PairError):
                p.check_port(value)

    @patch.object(sys, "platform", "darwin")
    def test_symlink_rejected(self):
        fake = MagicMock(st_mode=stat.S_IFLNK)
        with patch("os.lstat", return_value=fake), patch("os.open") as op:
            with self.assertRaises(p.PairError), p.serial_port(PORT):
                self.fail()
            op.assert_not_called()

    @patch.object(sys, "platform", "darwin")
    def test_raw_serial_and_cleanup(self):
        fake = MagicMock(st_mode=stat.S_IFCHR)
        attrs = [1] * 6 + [[None] * 32]
        with patch("os.lstat", return_value=fake), patch("os.fstat", return_value=fake), \
                patch("os.open", return_value=42), patch("os.isatty", return_value=True), \
                patch("os.close") as close, patch("fcntl.ioctl") as ioctl, \
                patch("termios.tcgetattr", return_value=attrs), patch("termios.tcflush"), \
                patch("termios.tcsetattr") as setter:
            with self.assertRaises(p.PairError), p.serial_port(PORT):
                raise p.PairError("test")
            close.assert_called_once_with(42)
            ioctl.assert_called_once_with(42, termios.TIOCEXCL)
            self.assertEqual(setter.call_args.args[2][:6],
                             [0, 0, termios.CLOCAL | termios.CREAD | termios.CS8, 0,
                              termios.B115200, termios.B115200])

    def test_no_echo_fallback(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch("getpass.getpass") as gp:
            with self.assertRaises(p.PairError):
                p.secret()
            gp.assert_not_called()
        with patch.object(sys.stdin, "isatty", return_value=True), \
                patch("getpass.getpass", side_effect=getpass.GetPassWarning):
            with self.assertRaises(p.PairError):
                p.secret()

    def test_dry_run(self):
        with patch.object(p, "secret") as sec, patch.object(p, "serial_port") as port, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(p.main([DOMAIN]), 0)
            sec.assert_not_called()
            port.assert_not_called()

    @patch.object(sys, "platform", "darwin")
    def test_confirmation_required(self):
        with patch.object(p, "secret", return_value=TOKEN), patch.object(p, "serial_port") as port, \
                patch("builtins.input", return_value="no"), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(p.main([DOMAIN, "--apply", PORT]), 1)
            port.assert_not_called()

    def test_argparse_redacts_unknown_arguments(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output), self.assertRaises(SystemExit):
            p.main([DOMAIN, "--token", TOKEN])
        self.assertNotIn(TOKEN, output.getvalue())


@unittest.skipUnless(sys.platform == "darwin", "macOS serial setup")
class MacPty(unittest.TestCase):
    def test_real_tty_mode_and_exchange(self):
        # Only redirect the fake port lookup. The kernel handles the rest.
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty = os.ttyname(slave)
        real_open = os.open
        observed = []

        def fake_device():
            buf = bytearray()
            for reply in (READY, OK):
                while not buf.endswith(b"\n"):
                    if not select.select([master], [], [], 2)[0]:
                        return
                    buf.extend(os.read(master, 1024))
                    if len(buf) > 512:
                        return
                observed.append(bytes(buf))
                buf.clear()
                os.write(master, reply)

        with patch("os.lstat", return_value=os.fstat(slave)), \
                patch("os.open", side_effect=lambda path, flags: real_open(tty, flags)), \
                p.serial_port(PORT) as fd:
            attrs = termios.tcgetattr(fd)
            self.assertEqual(attrs[:2] + attrs[3:6], [0, 0, 0, termios.B115200, termios.B115200])
            self.assertEqual(attrs[2] & termios.CSIZE, termios.CS8)
            self.assertFalse(attrs[2] & (termios.PARENB | termios.CSTOPB))
            worker = threading.Thread(target=fake_device, daemon=True)
            worker.start()
            p.exchange(fd, URL, TOKEN)
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(observed, [HELLO, b"SP1 SET " + NONCE + b" " + URL.encode() +
                                        b" " + TOKEN.encode() + b"\n"])
        with self.assertRaises(OSError):
            os.fstat(fd)


class Wire(unittest.TestCase):
    def setUp(self):
        self.wire = bytearray()
        self.chunks = []
        def write(fd, data):
            self.wire.extend(data[:5])
            return min(5, len(data))

        def read(fd, size):
            return self.chunks.pop(0) if self.chunks else b""

        for target, handler in (("os.write", write), ("os.read", read),
                                ("select.select", lambda r, w, x, delay: (r, w, [])),
                                ("termios.tcflush", lambda fd, mode: None)):
            handle = patch(target, handler)
            handle.start()
            self.addCleanup(handle.stop)

    def test_split_and_noise(self):
        self.chunks = [b"boot\r\n\x00\n" + READY[:4], READY[4:], OK[:1], OK[1:]]
        p.exchange(42, URL, TOKEN)
        self.assertEqual(self.wire, HELLO + b"SP1 SET " + NONCE + b" " + URL.encode() +
                         b" " + TOKEN.encode() + b"\n")

    def test_no_write_without_valid_ready(self):
        for bad in (b"", b"SP1 ERR\n", b"SP1 READY 0\n", READY[:-1] + b"0\n",
                    b"SP1 READY " + b"A" * 16 + b"\n", b"x" * 513 + b"\n" + READY):
            self.wire.clear()
            self.chunks = [bad]
            with self.assertRaises(p.PairError):
                p.exchange(42, URL, TOKEN)
            self.assertEqual(self.wire, HELLO)

    def test_missing_or_wrong_ack_never_retries(self):
        for bad in (b"", b"SP1 ERR\n", b"SP1 OK " + secrets.token_hex(8).encode() + b"\n",
                    OK[:-1] + b" \n", OK[:-1]):
            self.wire.clear()
            self.chunks = [READY, bad]
            with self.assertRaises(p.PairError):
                p.exchange(42, URL, TOKEN)
            self.assertEqual(self.wire.count(b"SP1 SET "), 1)

    def test_stale_ack(self):
        self.chunks = [READY + OK]
        with self.assertRaises(p.PairError):
            p.exchange(42, URL, TOKEN)

    def test_timeout(self):
        with patch("select.select", return_value=([], [], [])), self.assertRaises(p.PairError):
            p.exchange(42, URL, TOKEN)
        self.assertFalse(self.wire)

    def test_invalid_direct_call(self):
        for url, token in ((DOMAIN, TOKEN), (URL, TOKEN + "\n")):
            with self.assertRaises(p.PairError):
                p.exchange(42, url, token)
        self.assertFalse(self.wire)

    @patch.object(sys, "platform", "darwin")
    def test_no_sensitive_output(self):
        self.chunks = [READY, b"SP1 ERR " + TOKEN.encode() + b"\n"]
        capture = io.StringIO()
        with patch.object(p, "secret", return_value=TOKEN), patch("builtins.input", return_value="PAIR"), \
                patch.object(p, "serial_port", return_value=contextlib.nullcontext(42)), \
                contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            self.assertEqual(p.main([DOMAIN, "--apply", PORT]), 1)
        self.assertNotIn(TOKEN, capture.getvalue())
        self.assertNotIn("SP1", capture.getvalue())


if __name__ == "__main__":
    unittest.main()
