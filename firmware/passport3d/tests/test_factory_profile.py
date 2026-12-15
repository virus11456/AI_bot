"""Offline profile tests. PASSPORT_UPSTREAM also verifies real pinned sources."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import factory_profile as profile
import prepare


class FactoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "partitions").mkdir()
        self.table = self.root / "partitions/passport15.csv"
        self.config = self.root / profile.CONFIG
        self.config.parent.mkdir(parents=True)
        shutil.copyfile(prepare.ROOT / "board/config.json", self.config)

    def test_layout(self):
        self.assertEqual(hashlib.sha256(profile.TABLE.read_bytes()).hexdigest(), profile.TABLE_SHA256)
        rows = list(csv.reader(profile.TABLE.read_text().splitlines()[1:]))
        self.assertEqual(len(rows), 15)
        layout = {}
        end = 0x9000
        for name, kind, subtype, address, size, flags in rows:
            self.assertEqual(flags, "")
            self.assertNotIn(name, layout)
            entry = tuple(int(item, 16) for item in (kind, subtype, address, size))
            if name == "netcfg":
                self.assertEqual((end, entry[2]), (0x6b8000, 0x6bc000))
            else:
                self.assertEqual(entry[2], end)
            self.assertGreater(entry[3], 0)
            end = entry[2] + entry[3]
            layout[name] = entry
        self.assertEqual(end, 0x800000)
        self.assertEqual(layout["factory"], (0, 0, 0x10000, 0x2ce000))
        self.assertEqual(layout["assets"], (1, 0x82, 0x56d000, 0xe6000))
        self.assertEqual(layout["recovery"], (0, 0x20, 0x6c0000, 0x140000))

    def test_source_mismatch_leaves_config_and_output_untouched(self):
        original = self.config.read_bytes()
        (self.root / "main/main.cc").write_text("unexpected")
        with self.assertRaisesRegex(ValueError, "Unexpected factory profile source: main/main.cc"):
            profile.apply_profile(self.root)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(self.table.exists())

    def test_build_settings_and_synthetic_sources(self):
        # Sentinels inside and around each sensitive operation. The fixture has
        # no real configuration, device identifiers or network dependencies.
        samples = {
            "main/main.cc": {18: "erase", 26: "run"},
            "main/ota.cc": {48: "url", 149: "mqtt", 238: "force", 388: "set_boot"},
            "main/application.cc": {372: "download", 375: "activate", 495: "update", 1244: "install"},
            "main/assets.cc": {38: "map", 73: "basic", 161: "read", 605: "erase", 619: "write"},
            "main/mcp_server.cc": {142: "firmware", 162: "screen", 292: "assets"},
        }
        fixture = dict(profile.PATCHES)
        for name, markers in samples.items():
            data = "".join(markers.get(i, "") + "\n" for i in range(1, 1381)).encode()
            (self.root / name).write_bytes(data)
            digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            fixture[name] = (digest, profile.PATCHES[name][1])
        with patch.object(profile, "PATCHES", fixture):
            self.table.symlink_to(self.root / "guard")
            with self.assertRaises(FileExistsError):
                profile.apply_profile(self.root)
            self.assertFalse((self.root / "guard").exists())
            self.table.unlink()
            profile.apply_profile(self.root)
        self.assertEqual(self.table.read_bytes(), profile.TABLE.read_bytes())
        build = json.loads(self.config.read_text())["builds"][0]
        self.assertEqual(build["sdkconfig_append"], [
            "CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y",
            'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions/passport15.csv"',
            "CONFIG_FLASH_DEFAULT_ASSETS=n", "CONFIG_FLASH_NONE_ASSETS=y",
            "CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y", "CONFIG_LV_USE_QRCODE=n",
            "CONFIG_USE_ESP_WAKE_WORD=n",
        ])
        retained = []
        for name, markers in samples.items():
            lines = (self.root / name).read_text().splitlines()
            retained.extend(line for line in lines if line in markers.values())
        self.assertEqual(retained, ["run", "url", "mqtt", "activate", "basic", "screen"])

    @unittest.skipUnless(os.environ.get("PASSPORT_UPSTREAM"), "requires pinned public upstream")
    def test_pinned_sources(self):
        source = Path(os.environ["PASSPORT_UPSTREAM"])
        for name in profile.PATCHES:
            shutil.copyfile(source / name, self.root / name)
        profile.apply_profile(self.root)
        main = self.root / "main"
        startup = (main / "main.cc").read_text()
        self.assertIn("ESP_ERROR_CHECK(nvs_flash_init());", startup)
        app = (main / "application.cc").read_text()
        ota = (main / "ota.cc").read_text()
        mcp = (main / "mcp_server.cc").read_text()
        assets = (main / "assets.cc").read_text()
        for forbidden in ("nvs_flash_erase", "esp_ota_begin", "esp_ota_write", "esp_ota_set_boot",
                          "esp_ota_mark", "HasNewVersion(", "Ota::Upgrade(upgrade_url", "download_url",
                          "self.upgrade_firmware", "esp_partition_", "InitializePartition(",
                          'cJSON_GetObjectItem(root, "firmware")', "CheckAssetsVersion();"):
            self.assertNotIn(forbidden, startup + app + ota + mcp + assets)
        for code, method in ((app, "Application::UpgradeFirmware"), (ota, "Ota::Upgrade"),
                             (assets, "Assets::Download"), (assets, "Assets::Apply"),
                             (assets, "Assets::GetAssetData")):
            self.assertRegex(code, r"bool " + method + r"\([^{]*\)\s*\{\s*return false;\s*\}")
        original = (source / "main/ota.cc").read_text()
        self.assertIn(original[original.index("std::string Ota::GetCheckVersionUrl()"):
                               original.index("std::unique_ptr<Http> Ota::SetupHttp()")], ota)
        # Keep the complete activation, MQTT, WebSocket and clock handling.
        start = original.index("    cJSON *root = cJSON_Parse(data.c_str());")
        marker = "    has_new_version_ = false;\n"
        end = original.index(marker, start) + len(marker)
        self.assertIn(original[start:end], ota, "Activation response handling changed")
        original_app = (source / "main/application.cc").read_text()
        start = original_app.index("void Application::InitializeProtocol() {")
        end = original_app.index("void Application::ShowActivationCode(", start)
        self.assertIn(original_app[start:end], app, "Protocol initialization changed")
        self.assertIn("ota_->CheckVersion()", app)
        self.assertIn("ota_->Activate()", app)
        self.assertIn("InitializeProtocol();", app)
        self.assertIn("display->AddTextGlyphs(", app)
        self.assertIn("self.screen.get_info", mcp)
        self.assertIn("Assets::Assets() { UseBuiltInTextFontCapability(); }", assets)
        self.assertIn('.charset = "basic"', assets)
        self.assertIn(".glyph_push = true", assets)
        self.assertIn("font_noto_sans_basic_20_4", (source / "main/CMakeLists.txt").read_text())


if __name__ == "__main__":
    unittest.main()
