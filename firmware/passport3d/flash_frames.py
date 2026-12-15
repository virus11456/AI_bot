"""Stage the original avatar in read-only ESP32-C3 flash for the wake build."""
import re
import struct

import prepare


def _frames():
    # prepare pins the complete header by SHA-256 before parsing any literals.
    rows = [int(s, 16) for s in re.findall(rb"0x([0-9a-f]+)u", prepare.original_sprites())]
    if len(rows) != 23 * 16 * 32:
        raise ValueError("Unexpected sprite dimensions")
    unique = {}
    indices = []
    for expression in (0, 21, 11, 22):  # sprout3d::Mode order
        sequence = []
        for frame in range(16):
            start = (expression * 16 + frame) * 32
            bitmap = tuple(rows[start:start + 32])
            sequence.append(unique.setdefault(bitmap, len(unique)))
        indices.append(sequence)
    if len(unique) != 21:
        raise ValueError("Unexpected number of unique frames")
    return unique, indices


def pixels():
    """Contiguous RGB565 bytes for independent app verification."""
    unique, _ = _frames()
    colors = [struct.pack("<H", color) * 3 for color in (0x0841, 0xfd05)]
    return b"".join(b"".join(colors[(row >> x) & 1] for x in range(32)) * 3
                    for frame in unique for row in frame)


def generate(out):
    board = out / prepare.BOARD
    sprites = board / "sprites.h"
    display = board / "sprout_display.h"
    if board.resolve() != out.resolve() / prepare.BOARD:
        raise ValueError("Expected a staged board directory without symlinks")
    for path, expected in ((sprites, prepare.original_sprites()),
                           (display, (prepare.ROOT / display.name).read_bytes())):
        if path.is_symlink() or not path.is_file() or path.read_bytes() != expected:
            raise ValueError(f"Unexpected staged {path.name}")

    _, indices = _frames()
    raw = pixels()
    with (board / "sprout_flash_frames.h").open("x", encoding="ascii") as header:
        header.write("#pragma once\n#include <stdint.h>\nnamespace sprout3d {\n")
        header.write("static constexpr uint8_t kFrameIndex[4][16] = {\n")
        for sequence in indices:
            header.write("    {" + ",".join(map(str, sequence)) + "},\n")
        header.write("};\nalignas(16) static constexpr uint8_t kFrames[][96 * 96 * 2] = {\n")
        size = 96 * 96 * 2
        for start in range(0, len(raw), size):
            header.write("  {\n")
            for i in range(start, start + size, 32):
                header.write("    " + ",".join(map(str, raw[i:i + 32])) + ",\n")
            header.write("  },\n")
        header.write("};\n}  // namespace sprout3d\n")
    display.write_bytes(b"#define PASSPORT_FLASH_FRAMES 1\n" + display.read_bytes())
