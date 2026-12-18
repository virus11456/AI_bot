"""Mac pseudoterminal joins the production Python sender to the C++ firmware simulator."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import pair_usb


@unittest.skipUnless(sys.platform == "darwin", "macOS serial setup")
class IntegratedPairing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.sim = Path(cls.tmp.name) / "sim"
        subprocess.run([sys.executable, "-IBS", HERE / "test_vps_pair.py",
                        "--simulator", cls.sim], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sender_and_firmware(self):
        for name in ("voice.example.invalid", ".".join(["a"*63]*3 + ["b"*61])):
            with self.subTest(host_length=len(name)):
                master, slave = os.openpty()
                try:
                    tty = os.ttyname(slave)
                    real_open = os.open
                    with patch("os.lstat", return_value=os.fstat(slave)), \
                            patch("os.open", side_effect=lambda _, flags: real_open(tty, flags)), \
                            pair_usb.serial_port("/dev/cu.usbmodemFAKE") as fd:
                        # Keep the simulated device alive until the host reads its acknowledgement.
                        proc = subprocess.Popen([self.sim, "--stdio"], stdin=master, stdout=master)
                        try:
                            pair_usb.exchange(fd, pair_usb.endpoint(name), secrets.token_hex(32))
                            self.assertEqual(proc.wait(timeout=3), 0)
                        finally:
                            if proc.poll() is None:
                                proc.kill()
                                proc.wait()
                finally:
                    os.close(master)
                    os.close(slave)


if __name__ == "__main__":
    unittest.main()
