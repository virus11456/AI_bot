"""Build the wake display with LVGL doubles and compare every visible pixel."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import flash_frames
import prepare


# Reuse the original board doubles, tick() and expect(). Only the wake build
# has different allocation requirements, so it gets its own test entry point.
WAKE_MAIN = r"""
#include <set>
int main() {
    using sprout3d::Mode;
    static_assert(sizeof(sprout3d::kFrames) == 21 * 18432);
    static_assert(sizeof(sprout3d::kFrameIndex) == 64);
    static_assert(sizeof(passport::SproutDisplay) < 1024);
    available = 0;
    fail_heap = true;
    std::set<const uint8_t*> shown;
    {
        passport::SproutDisplay d;
        d.SetupUI();
        tick(kDeviceStateStarting);
        assert(!frames && !source && avatar.hidden);
        for (auto mode : {Mode::Idle, Mode::Listening, Mode::Thinking, Mode::Speaking}) {
            d.SetStatus("new turn");
            if (mode == Mode::Thinking) d.SetChatMessage("user", "test");
            DeviceState state = mode == Mode::Idle ? kDeviceStateIdle :
                                mode == Mode::Speaking ? kDeviceStateSpeaking : kDeviceStateListening;
            for (unsigned f = 0; f < 16; ++f) {
                for (unsigned offset : {0u, 124u, 2000u, UINT32_MAX}) {
                    now = (offset == UINT32_MAX ? offset : f * 125 + offset) - 125;
                    tick(state);
                    expect(mode);
                    assert(source->header.magic == LV_IMAGE_HEADER_MAGIC);
                    assert(source->header.cf == LV_COLOR_FORMAT_RGB565);
                    assert(source->header.w == 96 && source->header.h == 96);
                    assert(source->header.stride == 192);
                    bool in_flash = false;
                    for (const auto& frame : sprout3d::kFrames)
                        if (source->data == frame) in_flash = true;
                    assert(in_flash);
                    shown.insert(source->data);
                }
            }
        }
        assert(shown.size() == 21);
        d.SetEmotion("warning");
        tick(kDeviceStateIdle);
        assert(avatar.hidden && !d.label.hidden);
        d.SetEmotion("neutral");
        tick(kDeviceStateIdle);
        expect(Mode::Idle);
        d.box.hidden = true;
        tick(kDeviceStateIdle);
        assert(avatar.hidden && !d.label.hidden);
        d.box.hidden = false;
        tick(kDeviceStateSpeaking);
        expect(Mode::Speaking);
        tick(kDeviceStateActivating);
        assert(avatar.hidden && !d.label.hidden);
        assert(!timer->paused);
    }
    assert(!timer && !locks && !allocations && !attempts && !source && !avatar.user);
}
"""


class FlashFramesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.board = self.root / prepare.BOARD
        self.generated = self.board / "sprout_flash_frames.h"
        shutil.copytree(prepare.ROOT / "board", self.board)
        shutil.copyfile(prepare.ROOT / "LICENSE", self.root / "LICENSE")
        prepare.overlay(self.root)

    def test_render_and_storage(self):
        self.assertFalse(self.generated.exists())
        flash_frames.generate(self.root)
        (self.root / "display").mkdir()
        (self.root / "display/lcd_display.h").touch()
        (self.root / "application.h").touch()
        cpp = self.root / "flash_test.cpp"
        doubles, _ = (HERE / "display_test.cpp").read_text().split("int main() {")
        cpp.write_text(doubles + WAKE_MAIN)
        binary = self.root / "flash_test"
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                        "-DESP_PLATFORM", "-I", self.root, "-I", self.board,
                        cpp, "-o", binary], check=True)
        subprocess.run([binary], check=True, timeout=10)
        data = flash_frames.pixels()
        self.assertEqual(len(data), 387072)
        self.assertEqual(binary.read_bytes().count(data), 1)

    def test_reject_changed_input(self):
        for name in ("sprites.h", "sprout_display.h"):
            path = self.board / name
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unexpected staged"):
                flash_frames.generate(self.root)
            self.assertFalse(self.generated.exists())
            path.write_bytes(original)

    def test_no_symlink_or_overwrite(self):
        display = self.board / "sprout_display.h"
        other = self.root / display.name
        display.rename(other)
        display.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "Unexpected staged"):
            flash_frames.generate(self.root)
        display.unlink()
        other.rename(display)
        self.generated.symlink_to(other)
        with self.assertRaises(FileExistsError):
            flash_frames.generate(self.root)
        self.assertFalse(other.exists())
        self.assertEqual(display.read_bytes(), (prepare.ROOT / display.name).read_bytes())


if __name__ == "__main__":
    unittest.main()
