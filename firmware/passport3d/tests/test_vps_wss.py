"""Exercise the read-only route and the actual staged pre-connect code without a device."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import factory_profile
import prepare
import vps_profile as vps
import wake_profile

NVS = r"""
#include <cassert>
#include <cstring>
#include <string>
using nvs_handle_t = unsigned;
constexpr int NVS_READONLY = 1, ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = -2;
static std::string endpoint, credential;
static int opens = 0, closes = 0;
static bool available = true;
int nvs_open(const char* name, int mode, unsigned* handle) {
    assert(!strcmp(name, "sprout_vps") && mode == NVS_READONLY);
    if (!available) return -1;
    *handle = 7;
    ++opens;
    return 0;
}
int nvs_get_blob(unsigned handle, const char* key, void*, size_t*) {
    assert(handle == 7 && !strcmp(key, "route_v1"));
    return ESP_ERR_NVS_NOT_FOUND;
}
int nvs_get_str(unsigned handle, const char* key, char* out, size_t* n) {
    assert(handle == 7 && (!strcmp(key, "token") || !strcmp(key, "url")));
    const auto& s = !strcmp(key, "token") ? credential : endpoint;
    if (s.empty() || *n <= s.size()) return -1;
    *n = s.size() + 1;
    memcpy(out, s.c_str(), *n);
    return 0;
}
void nvs_close(unsigned handle) { assert(handle == 7); ++closes; }
"""

STUBS = r"""
#include "passport_vps.h"
#include <map>
#define ESP_LOGE(...)
namespace Lang { namespace Strings { constexpr int SERVER_NOT_CONNECTED = 1; } }
struct Board {
    static Board& GetInstance() { static Board board; return board; }
    Board* GetNetwork() { return this; }
    std::map<std::string, std::string> headers;
    int sockets = 0;
    Board* CreateWebSocket(int id) { assert(id == 1); ++sockets; return this; }
    void SetHeader(const char* key, const char* value) { headers[key] = value; }
};
struct WebsocketProtocol {
    Board* websocket_ = nullptr;
    int version_ = 3;
    bool error_occurred_ = false;
    void SetError(int) { error_occurred_ = true; }
    bool OpenAudioChannel();
};
"""

CHECK = r"""
int main() {
    const std::string url = "wss://voice-1.example.invalid/xiaozhi/v1/";
    const std::string token = std::string(56, 'a') + "01234567";
    endpoint = url;
    credential = token;
    Board& b = Board::GetInstance();
    auto reject = [&]() {
        WebsocketProtocol p;
        assert(!p.OpenAudioChannel() && p.error_occurred_ && !b.sockets && b.headers.empty());
        assert(opens == closes);
    };
    available = false;
    reject();
    available = true;
    for (auto s : {"", "ws://a.test/xiaozhi/v1/", "wss://a.test/xiaozhi/v1",
                   "wss://a.test/xiaozhi/v1/?x", "wss://a.test/xiaozhi/v1/#frag",
                   "wss://x@a.test/xiaozhi/v1/", "wss://a.test:443/xiaozhi/v1/",
                   "wss://a..test/xiaozhi/v1/", "wss://-a.test/xiaozhi/v1/",
                   "wss://a-.test/xiaozhi/v1/", "wss://a%20.test/xiaozhi/v1/",
                   "wss://a.test\r\n/xiaozhi/v1/", "wss://127.0.0.1/xiaozhi/v1/"}) {
        endpoint = s;
        reject();
    }
    endpoint = url + '\0' + "extra";
    reject();
    endpoint = "wss://" + std::string(64, 'a') + ".test/xiaozhi/v1/";
    reject();
    endpoint = url;
    for (const auto& s : {std::string(), token.substr(1), token + "a", std::string(64, 'a'),
                          token.substr(0, 63) + "X", token.substr(0, 63) + "\n"}) {
        credential = s;
        reject();
    }
    credential = token;
    WebsocketProtocol p;
    assert(p.OpenAudioChannel() && p.version_ == 1 && !p.error_occurred_ && b.sockets == 1);
    assert(b.headers.size() == 2 && b.headers.at("Authorization") == "Bearer " + token);
    assert(b.headers.at("Protocol-Version") == "1" && opens == closes);
}
"""


class RouteTest(unittest.TestCase):
    def test_requires_factory(self):
        with self.assertRaisesRegex(ValueError, "requires --factory-profile"):
            prepare.stage(None, None, vps_wss=True)

    def compile_check(self, folder, body):
        (folder / "nvs.h").write_text(NVS)
        (folder / "check.cc").write_text(STUBS + body + CHECK)
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I.", "check.cc",
                        "-o", "check"], cwd=folder, check=True)
        subprocess.run([str(folder / "check")], cwd=folder, check=True)

    def test_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(ROOT / "passport_vps.h", root / "passport_vps.h")
            replacements = {first: value for first, _, value in vps.WS_EDITS}
            body = ("bool WebsocketProtocol::OpenAudioChannel() {\n" + replacements[80] +
                    "websocket_ = Board::GetInstance().CreateWebSocket(1);\n" +
                    replacements[97] + "return url == endpoint; }\n")
            self.compile_check(root, body)

    @unittest.skipUnless(os.getenv("PASSPORT_UPSTREAM"), "requires pinned upstream")
    def test_pinned(self):
        source = Path(os.environ["PASSPORT_UPSTREAM"])
        for wake in (False, True):
            with self.subTest(wake=wake), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "partitions").mkdir()
                for name in set(factory_profile.PATCHES) | set(wake_profile.PATCHES) | {vps.WS, "LICENSE"}:
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / name, root / name)
                shutil.copytree(source / prepare.BOARD, root / prepare.BOARD, dirs_exist_ok=True)
                prepare.overlay(root)
                factory_profile.apply_profile(root)
                if wake:
                    wake_profile.apply_wake(root)
                app, ws = root / vps.APP, root / vps.WS
                original, raw = app.read_bytes(), ws.read_bytes()
                ota = (root / "main/ota.cc").read_bytes()
                ws.write_bytes(raw + b" ")
                with self.assertRaisesRegex(ValueError, "Unexpected VPS"):
                    vps.apply_vps(root)
                self.assertEqual(app.read_bytes(), original)
                ws.write_bytes(raw)
                vps.apply_vps(root)
                boot = (root / vps.BOOT).read_text()
                self.assertLess(boot.index("nvs_flash_init()"), boot.index("PairAtBoot()"))
                self.assertLess(boot.index("PairAtBoot()"), boot.index("app.Initialize()"))
                self.assertIn("if (passport::PairAtBoot()) return;", boot)
                self.assertTrue((ws.parent / "passport_pair.h").is_file())
                self.assertIn("esp_driver_usb_serial_jtag", (root / vps.CMAKE).read_text())
                self.assertEqual((root / "main/ota.cc").read_bytes(), ota)
                self.assertIn("ota_->CheckVersion()", app.read_text())
                self.assertIn("ota_->Activate()", app.read_text())
                self.assertNotIn("make_unique<MqttProtocol>", app.read_text())
                self.assertEqual(app.read_text().count("make_unique<WebsocketProtocol>"), 1)
                code = ws.read_text()
                for forbidden in ('Settings settings', 'Device-Id', 'Client-Id', 'url.c_str(), version_',
                                  'Session ID:', 'SERVER_NOT_CONNECTED, url', 'text.c_str()'):
                    self.assertNotIn(forbidden, code)
                self.assertIn("websocket_->Connect(url.c_str())", code)
                start = code.index("bool WebsocketProtocol::OpenAudioChannel()")
                end = code.index("websocket_->OnData", start)
                self.compile_check(ws.parent, code[start:end] + "return url == endpoint; }\n")


if __name__ == "__main__":
    unittest.main()
