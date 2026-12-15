import re
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare


class BoardTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / prepare.BOARD
        shutil.copytree(prepare.ROOT / "board", self.target)
        shutil.copyfile(prepare.ROOT / "LICENSE", self.root / "LICENSE")

    def test_vendor_and_overlay(self):
        prepare.verify()
        original = (self.target / "ai_passport_board.cc").read_text()
        prepare.overlay(self.root)
        code = (self.target / "ai_passport_board.cc").read_text()
        self.assertEqual(code.count("new passport::SproutDisplay("), 1)
        self.assertEqual(code.count("DECLARE_BOARD("), 1)
        self.assertIn('#include "sprout_display.h"', code)
        restored = code.replace('#include "sprout_display.h"\n', '').replace(
            'new passport::SproutDisplay(', 'new SpiLcdDisplay(')
        self.assertEqual(restored, original)
        for f in ("sprout3d.h", "sprout_display.h"):
            self.assertEqual((self.target / f).read_bytes(), (prepare.ROOT / f).read_bytes())
        self.assertEqual((self.target / "sprites.h").read_bytes(), prepare.SPRITES.read_bytes())
        for f in ("config.h", "config.json", "cw2017_battery_monitor.cc", "cw2017_battery_monitor.h"):
            self.assertEqual((self.target / f).read_bytes(), (prepare.ROOT / "board" / f).read_bytes())

    def test_staged_relative_includes(self):
        prepare.overlay(self.root)
        # Check every preprocessor branch, as the upstream board checker does.
        include = re.compile(r'^\s*#\s*include\s*["<](\.{1,2}/[^">]+)[">]')
        for source in self.target.iterdir():
            if source.suffix not in (".cc", ".cpp", ".c", ".h", ".hpp"):
                continue
            for number, line in enumerate(source.read_text().splitlines(), 1):
                match = include.match(line)
                if match:
                    path = match.group(1)
                    self.assertTrue((source.parent / path).is_file(),
                                    f"{source.name}:{number}: missing {path}")

    def test_export_isolated_fixture(self):
        def run(*args):
            return subprocess.check_output(
                ["git", "-c", "core.hooksPath=/dev/null", "-C", str(self.root), *args],
                text=True).strip()
        run("init", "-q")
        run("add", "main", "LICENSE")
        run("-c", "user.name=test", "-c", "user.email=local@example.invalid",
            "commit", "--no-gpg-sign", "-qm", "offline fixture")
        pin = run("rev-parse", "HEAD")
        (self.root / "private").write_text("fixture")
        (self.target / "config.h").write_text("local changes")
        with patch.object(prepare, "PIN", pin):
            out = self.root / "export"
            prepare.stage(self.root, out)
            self.assertFalse((out / "private").exists())
            self.assertTrue((out / prepare.BOARD / "sprout_display.h").is_file())
            self.assertEqual((out / prepare.BOARD / "sprites.h").read_bytes(),
                             prepare.SPRITES.read_bytes())
            self.assertEqual((self.target / "config.h").read_text(), "local changes")

    def test_bad_art(self):
        bad = self.root / "changed.h"
        bad.write_bytes(prepare.SPRITES.read_bytes().replace(b"0x0u", b"0x1u", 1))
        with patch.object(prepare, "SPRITES", bad):
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                prepare.overlay(self.root)
        self.assertFalse((self.target / "sprites.h").exists())

    def test_art_symlinks(self):
        link = self.root / "alias.h"
        link.symlink_to(prepare.SPRITES)
        with patch.object(prepare, "SPRITES", link):
            with self.assertRaisesRegex(ValueError, "regular file"):
                prepare.overlay(self.root)
        guard = self.root / "untouched"
        (self.target / "sprites.h").symlink_to(guard)
        with self.assertRaises(FileExistsError):
            prepare.overlay(self.root)
        self.assertFalse(guard.exists())
        self.assertFalse((self.target / "sprout_display.h").exists())

    def test_avatar_display(self):
        # Only replace dependency includes. Compile the actual board adapter
        # and actual renderer with narrow stand-ins for the LCD and timer.
        (self.root / "display").mkdir()
        for name in ("application.h", "display/lcd_display.h", "esp_heap_caps.h"):
            (self.root / name).touch()
        prepare.overlay(self.root)
        binary = self.root / "display_test"
        subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-Werror",
                        "-DESP_PLATFORM", "-I", str(self.root), "-I", str(self.target),
                        str(prepare.ROOT / "tests/display_test.cpp"), "-o", str(binary)],
                       check=True)
        subprocess.run([str(binary)], check=True)

    def test_bad_upstream(self):
        (self.target / "config.h").write_text("incorrect pins")
        with self.assertRaises(ValueError):
            prepare.overlay(self.root)
        self.assertFalse((self.target / "sprout_display.h").exists())

    def test_existing_output(self):
        with self.assertRaises(FileExistsError):
            prepare.stage(self.root, self.target)


if __name__ == "__main__":
    unittest.main()
