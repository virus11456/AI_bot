"""Optional voice route for a fresh factory export. No configuration writes."""
import hashlib
from pathlib import Path

APP = "main/application.cc"
WS = "main/protocols/websocket_protocol.cc"
# Exact application blobs after factory and factory + wake, respectively.
APPS = {"d0844740d596e5fc2de143125e321ae12dc66fb0",
        "a95d5b1a65f70e0ab0410f17643c0789049d36a3"}
SOCKET = "a3f586e1c9d0f5dde7aedc5b77a9694890d8a4db"

# Inclusive, one-based ranges. Wake hooks begin after the last application edit.
APP_EDITS = [
    (475, 482, "    protocol_ = std::make_unique<WebsocketProtocol>();\n"),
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
    for name, allowed, edits in [(APP, APPS, APP_EDITS), (WS, {SOCKET}, WS_EDITS)]:
        path = out / name
        if path.resolve() != out.resolve() / name or not path.is_file():
            raise ValueError(f"Expected regular file: {name}")
        raw = path.read_bytes()
        if hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() not in allowed:
            raise ValueError(f"Unexpected VPS profile source: {name}")
        lines = raw.decode().splitlines(keepends=True)
        for first, last, replacement in reversed(edits):
            lines[first - 1:last] = [replacement]
        pending[path] = "".join(lines)
    header = Path(__file__).with_name("passport_vps.h")
    with (out / WS).with_name(header.name).open("xb") as dest:
        dest.write(header.read_bytes())
    for path, text in pending.items():
        path.write_text(text, encoding="utf-8")
