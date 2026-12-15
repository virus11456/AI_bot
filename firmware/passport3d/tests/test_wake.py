"""Fake model and heap. PASSPORT_UPSTREAM adds a host build of the pinned engine."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import test_verify_factory
import flash_frames
import factory_profile
import prepare
import verify_factory
import wake_model
import wake_profile


class WakeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sr = self.root / "managed_components/espressif__esp-sr"
        self.model = self.sr / "model/wakenet_model/wn9s_nihaoxiaozhi"
        self.model.mkdir(parents=True)
        (self.sr / "idf_component.yml").write_text('version: "2.4.7"\n')
        (self.sr / "LICENSE").write_bytes(b"fake license")
        files = [(b"wn9_index", b"abcd"), (b"wn9_data", b"xyz"), (b"_MODEL_INFO_", b"fake")]
        self.blob = struct.pack("<I32sI", 1, b"wn9s_nihaoxiaozhi", 3)
        for (name, data), offset in zip(files, (160, 164, 167)):
            (self.model / name.decode()).write_bytes(data)
            self.blob += struct.pack("<32sII", name, offset, len(data))
        self.blob += b"abcdxyzfake"
        self.frames = flash_frames.pixels()
        self.assertEqual(len(self.frames), 21 * 96 * 96 * 2)
        mocked = patch.multiple(wake_model, PACK_SHA256=hashlib.sha256(self.blob).hexdigest(),
                                LICENSE_SHA256=hashlib.sha256(b"fake license").hexdigest())
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_single_model(self):
        self.assertEqual(wake_model.pack(self.sr), (self.blob, "fake license"))
        report = verify_factory.verify_wake(self.root, b"app" + self.blob + self.frames, [])
        self.assertIn("fake license", report)
        self.assertIn("171 bytes", report)
        self.assertIn(hashlib.sha256(self.blob).hexdigest(), report)
        for data in (b"", self.blob[:-1], self.blob * 2, self.blob + self.blob[:160]):
            with self.subTest(length=len(data)), self.assertRaisesRegex(ValueError, "intact"):
                verify_factory.verify_wake(self.root, data + self.frames, [])
        for frames in (b"", self.frames[:-1], self.frames * 2):
            with self.subTest(size=len(frames)), self.assertRaisesRegex(ValueError, "frames"):
                verify_factory.verify_wake(self.root, self.blob + frames, [])
        for option in ("USE_ESP_WAKE_WORD", "USE_AFE_WAKE_WORD", "USE_CUSTOM_WAKE_WORD",
                       "SEND_WAKE_WORD_DATA", "WAKE_WORD_DETECTION_IN_LISTENING"):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, option):
                verify_factory.verify_wake(self.root, self.blob + self.frames, ["CONFIG_" + option + "=y"])

    def test_factory_gate(self):
        fixture = test_verify_factory.VerifyTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        root = fixture.root
        shutil.copytree(self.sr, root / "managed_components/espressif__esp-sr")
        with self.assertRaisesRegex(ValueError, "flag mismatch"):
            verify_factory.verify(root, wake_word=True)
        (root / "main").mkdir()
        (root / "main/wake_model.py").touch()
        with self.assertRaisesRegex(ValueError, "flag mismatch"):
            verify_factory.verify(root)
        with self.assertRaisesRegex(ValueError, "intact"):
            verify_factory.verify(root, wake_word=True)
        # Keep both ESP image integrity fields valid after embedding the fixture.
        image = bytearray(test_verify_factory.app(528 + len(self.frames))[:-32])
        for i, byte in enumerate(self.blob + self.frames, 296):
            image[-1] ^= image[i] ^ byte
            image[i] = byte
        app = root / "build/xiaozhi.bin"
        app.write_bytes(test_verify_factory.digest(image))
        report = verify_factory.verify(root, wake_word=True)
        self.assertIn("15 partitions", report)
        self.assertIn("wn9s_nihaoxiaozhi", report)
        self.assertIn("fake license", report)
        image[-1] ^= 1
        app.write_bytes(test_verify_factory.digest(image))
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify_factory.verify(root, wake_word=True)

    def test_manifest_version(self):
        path = self.sr / "idf_component.yml"
        for manifest in (
            'version: "2.4.7"\n',
            "version: '2.4.7'\n",
            "version: 2.4.7\r\n",
            "version :   2.4.7  # package\ndescription: fixture\n",
            "dependencies:\n  example:\n    version: 1.0.0\nversion: 2.4.7\n",
        ):
            with self.subTest(manifest=manifest):
                path.write_text(manifest)
                self.assertEqual(wake_model.pack(self.sr), (self.blob, "fake license"))
        for manifest in (
            "", "# version: 2.4.7", "dependencies:\n  example:\n    version: 2.4.7",
            "version: 2.4.6", "version: 2.4.70", "version: 2x4x7",
            "version: 2.4.7-rc1", "version: 2.4.7+local", "version: 2.4.7#suffix",
            "version: '2.4.7\"", 'version: "2.4.7" more', "version: 2.4.7\n  extra",
            "version: 2.4.7\nversion: 2.4.7", "version: 2.4.7\nversion : 2.4.8",
            "version: 2.4.8\nversion: '2.4.7'", 'version: 2.4.7\n"version": 2.4.8',
            "version: 2.4.7\n!!str version: 2.4.8",
            "version: 2.4.7\n? version\n: 2.4.8",
            'version: 2.4.7\n"ver\\u0073ion": 2.4.8',
            "version: 2.4.7\n---\ndescription: second document",
            "description: first document\n...\n---\nversion: 2.4.7",
            "version: 2.4.7\n<<: {version: 2.4.8}",
            "'version': 2.4.7",
        ):
            path.write_text(manifest)
            with self.subTest(manifest=manifest), self.assertRaisesRegex(ValueError, r"ESP-SR 2\.4\.7"):
                wake_model.pack(self.sr)
        path.write_text("version: 2.4.7\n")
        (self.sr / "LICENSE").write_bytes(b"fake license\n")
        with self.assertRaisesRegex(ValueError, "license"):
            wake_model.pack(self.sr)

    def test_model_and_dependency_rejection(self):
        for path, reason in ((self.sr / "idf_component.yml", "2.4.7"),
                             (self.sr / "LICENSE", "license"),
                             (self.model / "wn9_data", "SHA-256")):
            data = path.read_bytes()
            path.write_bytes(b"unexpected")
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, reason):
                wake_model.pack(self.sr)
            path.write_bytes(data)
        extra = self.model / "extra"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "file list"):
            wake_model.pack(self.sr)
        extra.unlink()
        (self.model / "_MODEL_INFO_").unlink()
        with self.assertRaisesRegex(ValueError, "file list"):
            wake_model.pack(self.sr)

    def test_reject_nonfactory_and_source_drift(self):
        out = self.root / "staged"
        with self.assertRaisesRegex(ValueError, "requires --factory-profile"):
            prepare.stage(self.root, out, wake_word=True)
        self.assertFalse(out.exists())
        (out / "main").mkdir(parents=True)
        (out / "main/application.cc").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected wake profile source"):
            wake_profile.apply_wake(out)
        self.assertFalse((out / "main/wake_model.py").exists())

    @unittest.skipUnless(os.environ.get("PASSPORT_UPSTREAM"), "requires pinned public upstream")
    def test_pinned_engine(self):
        source = Path(os.environ["PASSPORT_UPSTREAM"])
        # Exercise the actual staging entry point without requiring a Git checkout.
        # Feed the public pinned sources through the same archive extraction path.
        archive = io.BytesIO()
        paths = set(factory_profile.PATCHES) | set(wake_profile.PATCHES)
        paths.remove(factory_profile.CONFIG)  # included by the full board directory
        paths.update(("LICENSE", str(prepare.BOARD), "main/audio/audio_engine.h",
                      "main/audio/wake_word.h", "main/audio/engines/lite_audio_engine.h",
                      "main/audio/wake_words/esp_wake_word.h"))
        with tarfile.open(fileobj=archive, mode="w") as bundle:
            dirs = {parent for name in paths for parent in Path(name).parents}
            dirs.discard(Path("."))
            for directory in sorted(dirs | {Path("partitions")}):
                folder = tarfile.TarInfo(str(directory))
                folder.type = tarfile.DIRTYPE
                bundle.addfile(folder)
            for name in sorted(paths):
                bundle.add(source / name, arcname=name)
        stages = []
        for wake in (False, True):
            stage = self.root / ("wake" if wake else "baseline")
            with patch.object(prepare.subprocess, "Popen") as export:
                git = export.return_value.__enter__.return_value
                git.stdout = io.BytesIO(archive.getvalue())
                git.wait.return_value = 0
                prepare.stage(source, stage, factory_profile=True, wake_word=wake)
            stages.append(stage)
        baseline, stage = stages
        self.assertFalse((baseline / "main/wake_model.py").exists())
        self.assertFalse((baseline / prepare.BOARD / "sprout_flash_frames.h").exists())
        self.assertTrue((stage / "main/wake_model.py").exists())
        main = stage / "main"
        board = stage / prepare.BOARD
        self.assertTrue((board / "sprout_flash_frames.h").is_file())
        self.assertIn("#define PASSPORT_FLASH_FRAMES 1", (board / "sprout_display.h").read_text())
        for name in factory_profile.PATCHES:
            if name != "main/application.cc":
                self.assertEqual((stage / name).read_bytes(), (baseline / name).read_bytes())
        app = (main / "application.cc").read_text()
        release = ("audio_service_.EnableWakeWordDetection(false);\n"
                   "    audio_service_.ReleaseWakeWordResources();")
        for method in ("ContinueOpenAudioChannel", "ContinueWakeWordInvoke"):
            part = app.split("void Application::" + method + "(", 1)[1].split("\n}", 1)[0]
            self.assertIn(release, part.split("protocol_->OpenAudioChannel()", 1)[0])
            self.assertIn("protocol_->OpenAudioChannel()", part)
        listening = app.split("case kDeviceStateListening:", 1)[1].split("StartListeningAudio();", 1)[0]
        self.assertIn(release.replace("\n    ", "\n            "), listening)
        handler = app.split("void Application::HandleWakeWordDetectedEvent()", 1)[1].split("\n}", 1)[0]
        self.assertRegex(handler, r"if \(state != kDeviceStateIdle\) \{\s*return;")
        self.assertRegex(handler, r"if \(state == kDeviceStateIdle\) \{\s*BeginWakeWordInvoke\(wake_word\);")
        self.assertLess(handler.index("state != kDeviceStateIdle"), handler.index("GetLastWakeWord()"))
        self.assertLess(handler.index("GetLastWakeWord()"), handler.index("BeginWakeWordInvoke("))
        self.assertIn("audio_service_.EnableWakeWordDetection(true);", app.split(
            "case kDeviceStateIdle:", 1)[1].split("case kDeviceStateConnecting:", 1)[0])
        self.assertIn("wake_model.py", (main / "CMakeLists.txt").read_text())
        audio = main / "audio"
        for name in ("audio_codec.h", "esp_log.h", "esp_wn_models.h", "esp_wn_iface.h",
                     "model_path.h", "esp_heap_caps.h"):
            (audio / name).write_text('#include "wake_fake.h"\n')
        wake_model.generate(self.sr, audio / "passport_model.h")
        exe = self.root / "test-wake"
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-Wno-sign-compare", "-I", HERE, "-I", audio,
                        audio / "engines/lite_audio_engine.cc", audio / "wake_words/esp_wake_word.cc",
                        HERE / "wake_test.cpp", "-o", exe], check=True)
        for scenario in ("ok", "missing", "wrong", "extra", "no-interface", "no-ram",
                         "low", "fragmented", "reserve", "zero", "oversize", "rate"):
            with self.subTest(scenario=scenario):
                subprocess.run([exe, scenario], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
