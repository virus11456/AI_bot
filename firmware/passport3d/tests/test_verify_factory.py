"""Synthetic ESP-IDF outputs, with no upstream tree or hardware required."""
import csv
from functools import reduce
import hashlib
import operator
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import verify_factory as verifier


def table(rows):
    trailer = b"\xeb\xeb" + b"\xff"*14 + hashlib.md5(rows).digest()
    return (rows + trailer).ljust(3072, b"\xff")


def digest(payload):
    return payload + hashlib.sha256(payload).digest()


def app(length=352):
    # Deliberately leave flash-size field at 0. Capacity comes from sdkconfig.
    header = struct.pack("<BB10xH9xB", 0xE9, 2, 5, 1)
    desc = struct.pack("<I252x", 0xABCD5432)
    code = b"A" * (length - 336)
    payload = header + struct.pack("<II", 0x3C000020, len(desc)) + desc
    payload += struct.pack("<II", 0x42000000, len(code)) + code
    return digest(payload + b"\0"*7 + bytes([reduce(operator.xor, desc+code, 0xEF)]))


class VerifyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        build = self.root / "build"
        (build / "partition_table").mkdir(parents=True)
        self.rows = bytearray()
        with (ROOT / "passport15.csv").open() as source:
            for label, kind, sub, start, size, flags in csv.reader(source):
                if label.startswith("#"):
                    continue
                self.rows += struct.pack("<HBBII16sI", 0x50AA, int(kind, 16), int(sub, 16),
                                         int(start, 16), int(size, 16), label.encode(), int(flags or 0))
        self.table = build / "partition_table/partition-table.bin"
        self.table.write_bytes(table(self.rows))
        (build / "xiaozhi.bin").write_bytes(app())
        self.args = build / "flasher_args.json"
        self.args.write_text('{"flash_files":{"0x10000":"xiaozhi.bin"}}')
        self.config = self.root / "sdkconfig"
        self.config.write_text("CONFIG_FLASH_NONE_ASSETS=y\nCONFIG_ESPTOOLPY_FLASHSIZE_8MB=y\n"
                               "CONFIG_LANGUAGE_ZH_TW=y\n")

    def test_build(self):
        result = verifier.verify(self.root)
        self.assertIn(hashlib.sha256(app()).hexdigest(), result)
        self.assertIn(f"352 of {0x2ce000} bytes", result)
        self.args.write_text('{"flash_files":{"0x6c0000":"xiaozhi.bin"}}')
        with self.assertRaisesRegex(ValueError, "offset"):
            verifier.verify(self.root)

    def test_config(self):
        original = self.config.read_text()
        for option in original.splitlines():
            self.config.write_text(original.replace(option, "# " + option))
            with self.assertRaisesRegex(ValueError, option.split("=")[0][7:]):
                verifier.verify(self.root)

    def test_partitions(self):
        self.assertEqual(len(self.rows), 15*32)
        for index in range(15):
            for pos in (0, 2, 3, 4, 8, 12, 28):
                changed = self.rows.copy()
                changed[index*32+pos] ^= 1
                with self.subTest(row=index, field=pos), self.assertRaisesRegex(ValueError, "mismatch"):
                    verifier.check_table(table(changed))  # even with a recomputed MD5
        for pos in (480, 496, 512, 3071):
            changed = bytearray(table(self.rows))
            changed[pos] ^= 1
            with self.assertRaisesRegex(ValueError, "MD5 or padding"):
                verifier.check_table(changed)

    def test_image(self):
        verifier.check_app(app(0x2ce000))
        for pos, reason in [(0,"ESP32"), (1,"segment"), (12,"ESP32"), (13,"ESP32"),
                            (23,"ESP32"), (28,"segment"), (32,"descriptor"), (-1,"checksum")]:
            changed = bytearray(app()[:-32])
            changed[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaisesRegex(ValueError, reason):
                verifier.check_app(digest(changed))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verifier.check_app(app()[:-32] + bytes(32))
        for data in (app()[:-1], app() + b"x"):
            with self.subTest(size=len(data)), self.assertRaisesRegex(ValueError, "Incomplete image or trailing data"):
                verifier.check_app(data)
        for data in (app(0x2ce010), bytes(8)):
            with self.subTest(size=len(data)), self.assertRaisesRegex(ValueError, "outside factory size limits"):
                verifier.check_app(data)


if __name__ == "__main__":
    unittest.main()
