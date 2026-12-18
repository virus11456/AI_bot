"""Compile C3 pairing logic against fake hardware, no serial device required."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def build(dest):
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("nvs.h", "bootloader_random.h", "esp_random.h", "esp_timer.h",
                     "esp_adc/adc_oneshot.h", "driver/usb_serial_jtag.h",
                     "freertos/FreeRTOS.h", "freertos/task.h"):
            stub = Path(tmp) / name
            stub.parent.mkdir(exist_ok=True)
            stub.touch()
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-I", tmp, "-I", HERE.parent, HERE / "pair_fake.cc",
                        "-o", dest], check=True)


class PairTest(unittest.TestCase):
    def test_no_string_write_debug_leak(self):
        src = (HERE.parent / "passport_pair.h").read_text()
        self.assertNotRegex(src, r"\bnvs_set_str\s*\(")
        self.assertIn('nvs_set_blob(handle, "route_v1"', src)

    def test_usb_pairing_and_nvs(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "pair_fake"
            build(executable)
            subprocess.run([executable], check=True, timeout=10)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--simulator":
        build(sys.argv[2])
    else:
        unittest.main()
