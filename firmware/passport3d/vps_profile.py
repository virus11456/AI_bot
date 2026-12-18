"""Optional voice route for a fresh factory export. Opt-in USB pairing before networking."""
import hashlib
from pathlib import Path

APP = "main/application.cc"
WS = "main/protocols/websocket_protocol.cc"
BOOT = "main/main.cc"
CMAKE = "main/CMakeLists.txt"
FACTORY_BOOT = "ba12a78d39cfb15ac722e700be9ed1f81f071604"
BUILDS = {"d60f52e3cea98892a48bef5744c3e277266f0c19",
          "6a8c1079fe2aed471f9fb62db2a7373e61128756"}
BOOT_EDITS = [
    (11, 10, '#include "protocols/passport_pair.h"\n'),
    (18, 17, '    if (passport::PairAtBoot()) return;\n'),
]
BUILD_EDITS = [
    (310, 309, '                        esp_adc esp_timer esp_hw_support esp_driver_usb_serial_jtag bootloader_support nvs_flash\n'),
]
# Exact application blobs after factory and factory + wake, respectively.
APPS = {"d0844740d596e5fc2de143125e321ae12dc66fb0",
        "a95d5b1a65f70e0ab0410f17643c0789049d36a3"}
SOCKET = "a3f586e1c9d0f5dde7aedc5b77a9694890d8a4db"

# Inclusive, one-based ranges. Wake hooks begin after the last application edit.
APP_EDITS = [
    (20, 19, '#include <mutex>\nstatic std::mutex passport_playback_mutex;\n'),
    (475, 482, "    protocol_ = std::make_unique<WebsocketProtocol>();\n"),
    # Serialize the network callback with OK on the main task. A late
    # packet cannot enter the decode queue between abort and the next start.
    (492, 492, """        std::lock_guard<std::mutex> guard(passport_playback_mutex);
        if (!aborted_ && GetDeviceState() == kDeviceStateSpeaking) {
"""),
    (563, 563, """                    {
                        std::lock_guard<std::mutex> guard(passport_playback_mutex);
                        aborted_ = false;
                    }
"""),
    (584, 584, ""),  # no raw reply or transcription on the serial port
    (600, 600, ""),
]
WS_EDITS = [
    (4, 5, '#include "passport_vps.h"\n'),
    (62, 62, ""),
    (80, 86, """    std::string url, token;
    if (!passport::ReadVpsRoute(url, token)) {
        SetError(Lang::Strings::SERVER_NOT_CONNECTED);
        return false;
    }
    version_ = 1;
"""),
    (97, 106, """    token.insert(0, "Bearer ");
    websocket_->SetHeader("Authorization", token.c_str());
    websocket_->SetHeader("Protocol-Version", "1");
"""),
    (154, 154, '                ESP_LOGE(TAG, "Missing message type");\n'),
    (168, 168, ""),
    (170, 172, "        SetError(Lang::Strings::SERVER_NOT_CONNECTED);\n"),
    (227, 228, """    if (!cJSON_IsString(transport) || strcmp(transport->valuestring, "websocket") != 0) {
        ESP_LOGE(TAG, "Unsupported transport");
"""),
    (235, 235, ""),
]


def apply_vps(out):
    pending = {}
    for name, allowed, edits in [
        (APP, APPS, APP_EDITS), (WS, {SOCKET}, WS_EDITS),
        (BOOT, {FACTORY_BOOT}, BOOT_EDITS), (CMAKE, BUILDS, BUILD_EDITS),
    ]:
        path = out / name
        if path.resolve() != out.resolve() / name or not path.is_file():
            raise ValueError(f"Expected regular file: {name}")
        raw = path.read_bytes()
        if hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() not in allowed:
            raise ValueError(f"Unexpected VPS profile source: {name}")
        if name == APP:
            # The wake overlay inserts nine lines before AbortSpeaking.
            line = 1112 if raw.splitlines()[1111].strip() == b"aborted_ = true;" else 1121
            if raw.splitlines()[line - 1].strip() != b"aborted_ = true;":
                raise ValueError("Unexpected abort hook")
            edits = edits + [(line, line, """    {
        std::lock_guard<std::mutex> guard(passport_playback_mutex);
        aborted_ = true;
    }
    audio_service_.ResetDecoder();
""")]
        lines = raw.decode().splitlines(keepends=True)
        for first, last, replacement in reversed(edits):
            lines[first - 1:last] = [replacement]
        pending[path] = "".join(lines)
    for name in ("passport_vps.h", "passport_pair.h"):
        with (out / WS).with_name(name).open("xb") as dest:
            dest.write(Path(__file__).with_name(name).read_bytes())
    for path, text in pending.items():
        path.write_text(text, encoding="utf-8")
