"""Check staged IDF build outputs offline. No device access or installation."""
import argparse
from functools import reduce
import hashlib
import json
import operator
from pathlib import Path
import struct

# Independent of the staging CSV. All labels, types, offsets, sizes and flags are fixed.
OFFSET, CAPACITY = 0x10000, 0x2CE000
LAYOUT = (
    ("nvs",         1, 0x02, 0x009000, 0x006000),
    ("phy_init",    1, 0x01, 0x00F000, 0x001000),
    ("factory",     0, 0x00, OFFSET,   CAPACITY),
    ("petart",      1, 0x40, 0x2DE000, 0x0DD000),
    ("companion",   1, 0x41, 0x3BB000, 0x192000),
    ("imgava",      1, 0x82, 0x54D000, 0x020000),
    ("assets",      1, 0x82, 0x56D000, 0x0E6000),
    ("theme_cache", 1, 0x42, 0x653000, 0x017000),
    ("cardid",      1, 0x02, 0x66A000, 0x004000),
    ("imgframe",    1, 0x82, 0x66E000, 0x026000),
    ("imgstore",    1, 0x82, 0x694000, 0x008000),
    ("imguser",     1, 0x82, 0x69C000, 0x008000),
    ("audio",       1, 0x82, 0x6A4000, 0x014000),
    ("netcfg",      1, 0x02, 0x6BC000, 0x004000),
    ("recovery",    0, 0x20, 0x6C0000, 0x140000),
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_table(data):
    rows = b""
    for label, kind, sub, start, size in LAYOUT:
        row = struct.pack("<HBBII16sI", 0x50AA, kind, sub, start, size, label.encode(), 0)
        require(data[len(rows):len(rows)+32] == row, f"Partition mismatch: {label}")
        rows += row
    trailer = b"\xeb\xeb" + b"\xff"*14 + hashlib.md5(rows).digest()
    require(data == (rows + trailer).ljust(0xC00, b"\xff"), "Invalid table MD5 or padding")


def check_app(data):
    require(24 <= len(data) <= CAPACITY, "App outside factory size limits")
    require(data[0] == 0xE9 and 1 <= data[1] <= 16 and data[23] == 1
            and data[12:14] == b"\x05\x00", "Expected ESP32-C3 image with digest")
    pos, check = 24, 0xEF
    for index in range(data[1]):
        require(pos + 8 <= len(data), "Missing segment header")
        size = struct.unpack_from("<I", data, pos + 4)[0]
        pos += 8
        require(size % 4 == 0 and pos + size <= len(data), "Invalid segment size")
        if index == 0:
            require(size >= 256 and data[pos:pos+4] == b"\x32\x54\xcd\xab",
                    "Missing ESP-IDF app descriptor")
        check = reduce(operator.xor, data[pos:pos+size], check)
        pos += size
    end = (pos + 16) & ~15
    require(end + 32 == len(data), "Incomplete image or trailing data")
    require(data[end-1] == check, "Invalid image checksum")
    require(hashlib.sha256(data[:end]).digest() == data[end:], "Invalid appended SHA-256")


def verify_wake(root, data, config):
    from flash_frames import pixels
    from wake_model import MODEL, PACK_SHA256, pack
    for key in ("USE_ESP_WAKE_WORD", "USE_AFE_WAKE_WORD", "USE_CUSTOM_WAKE_WORD",
                "SEND_WAKE_WORD_DATA", "WAKE_WORD_DETECTION_IN_LISTENING"):
        require(f"CONFIG_{key}=y" not in config, f"Unexpected {key}")
    packed, license_text = pack(root / "managed_components/espressif__esp-sr")
    require(data.count(packed) == 1 and data.count(struct.pack("<32s", b"wn9_index")) == 1,
            "Expected exactly one intact embedded WakeNet pack")
    frames = pixels()
    require(len(frames) == 21 * 96 * 96 * 2 and data.count(frames) == 1,
            "Expected exactly one set of original flash frames")
    return (f"Sprout | 21 distinct RGB565 frames | {len(frames)} bytes verified\n"
            f"ESP-SR 2.4.7 | {MODEL} | {len(packed)} bytes | SHA-256 {PACK_SHA256}\n"
            f"僅供 ESP32-C3 開發測試。待機喚醒「你好小智」尚未實測，無反應請按 OK。\n"
            f"{license_text}")


def verify(root, *, wake_word=False):
    require(wake_word == (root / "main/wake_model.py").is_file(), "Wake profile flag mismatch")
    build = root / "build"
    config = (root / "sdkconfig").read_text().splitlines()
    for key in ("FLASH_NONE_ASSETS", "ESPTOOLPY_FLASHSIZE_8MB", "LANGUAGE_ZH_TW"):
        prefix = "CONFIG_" + key + "="
        require([s for s in config if s.startswith(prefix)] == [prefix + "y"], f"Expected {key}")
    check_table((build / "partition_table/partition-table.bin").read_bytes())
    args = json.loads((build / "flasher_args.json").read_text())
    offsets = [int(k, 0) for k, v in args["flash_files"].items() if v == "xiaozhi.bin"]
    require(offsets == [OFFSET], "Unexpected app offset")
    data = (build / "xiaozhi.bin").read_bytes()
    check_app(data)
    report = (f"ESP32-C3 | zh-TW | 8 MiB config | 15 partitions + MD5 verified\n"
              f"Factory offset {OFFSET:#x} | {len(data)} of {CAPACITY} bytes | {CAPACITY-len(data)} free\n"
              f"App checksum and appended digest verified | file SHA-256 {hashlib.sha256(data).hexdigest()}")

    if wake_word:
        report += "\n" + verify_wake(root, data, config)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wake-word", action="store_true")
    print(verify(Path.cwd(), wake_word=parser.parse_args().wake_word))
