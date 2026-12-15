"""Test connection-only replies with community XiaoZhi 90242ce, without a listener."""
import argparse
import asyncio
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import secrets
import sys
import tempfile
import types
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web


UPSTREAM = {
    "core/api/ota_handler.py": "4dddbb0a5ae0a6952548f774a1ffac966b0ba05dcf0a8d0674114302a82f9d45",
    "core/api/base_handler.py": "73543a23979b044efc974f258e973db5bc507798efc86887e1c71a861945d5de",
    "core/auth.py": "e610ca6b4c575e8c3bf33f2222bfb2091b6efe611de801846c631b8dd42e4a9a",
}
ADAPTER = Path(__file__).resolve().parents[1] / "server/sprout_ota.py"
WSS = "wss://voice.invalid/xiaozhi/v1/"


def prepare(source, root):
    for filename, checksum in UPSTREAM.items():
        data = (source / filename).read_bytes().replace(b"\r\n", b"\n").rstrip()
        if hashlib.sha256(data).hexdigest() != checksum:
            sys.exit(f"Expected upstream revision 90242ce for {filename}")
        target = root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (root / ADAPTER.name).write_bytes(ADAPTER.read_bytes())


async def check():
    from core.api.ota_handler import OTAHandler
    from sprout_ota import ConnectionOnlyOTA

    server = {"websocket": WSS, "auth_key": secrets.token_hex(32), "auth": {"enabled": True}}
    config = {"server": server}
    for invalid in ({"websocket": WSS.replace("wss:", "ws:")}, {"websocket": WSS + "?x=1"},
                    {"mqtt_gateway": "mqtt.invalid"}, {"auth": {"enabled": False}},
                    {"auth": {"enabled": True, "allowed_devices": ["test-device"]}}):
        try:
            ConnectionOnlyOTA({"server": server | invalid})
        except ValueError:
            continue
        raise AssertionError("Unexpected configuration accepted")

    request = types.SimpleNamespace(
        method="POST", headers={"device-id": "test-device", "client-id": "test-client"},
        text=AsyncMock(return_value=json.dumps({
            "board": {"type": "ai-passport"}, "application": {"version": "2.5.0"}})))
    handler = ConnectionOnlyOTA(config)
    first = await handler.handle_post(request)
    assert first.status == 200 and "firmware" not in json.loads(first.text)

    # Empty filename fixture only. No image, hardware, download or network.
    fixture = Path("data/bin/ai-passport_99.0.0.bin")
    fixture.touch(exist_ok=False)
    original = json.loads((await OTAHandler(config).handle_post(request)).text)
    assert original["firmware"]["url"].endswith("/" + fixture.name)
    assert original["firmware"]["version"] == "99.0.0"
    # Fresh instance so a cached response cannot mask the update.
    handler = ConnectionOnlyOTA(config)
    reply = await handler.handle_post(request)
    data = json.loads(reply.text)
    assert reply.status == 200 and reply.headers["Cache-Control"] == "no-store"
    assert set(data) == {"server_time", "websocket"}
    assert set(data["server_time"]) == {"timestamp", "timezone_offset"}
    token = data["websocket"]["token"]
    assert data["websocket"] == {"url": WSS, "token": token, "version": 1}
    assert handler.auth.verify_token(token, "test-client", "test-device")
    assert (await handler.handle_download(request)).status == 404

    original["firmware"]["force"] = 1
    original["assets"] = {"url": "https://example.invalid/theme"}
    original["websocket"]["extra"] = "ignored"
    with patch.object(OTAHandler, "handle_post", return_value=web.json_response(original)):
        forced = json.loads((await handler.handle_post(request)).text)
        assert set(forced) == set(data) and set(forced["websocket"]) == set(data["websocket"])
    for invalid in ({"mqtt": {}}, {"websocket": {"url": WSS, "token": ""}},
                    {"websocket": dict(original["websocket"], token="invalid")},
                    {"websocket": dict(original["websocket"], url=WSS + "other")},
                    {"websocket": dict(original["websocket"], version=2)},
                    {"server_time": None}):
        with patch.object(OTAHandler, "handle_post", return_value=web.json_response(original | invalid)):
            assert (await handler.handle_post(request)).status == 502
    request.headers.clear()
    assert (await handler.handle_post(request)).status == 502
    print("PASS upstream OTA, update and force omission, download denial, WSS v1 and token checks")


def main():
    if not __debug__:
        sys.exit("Run without Python optimization so checks are enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to main/xiaozhi-server at 90242ce")
    args = parser.parse_args()
    logger = types.ModuleType("config.logger")
    logger.setup_logging = Mock()
    util = types.ModuleType("core.utils.util")
    util.get_local_ip = lambda: "127.0.0.1"
    util.get_vision_url = lambda config: "https://voice.invalid/mcp/vision/explain"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(args.source, root)
        with chdir(root), patch.object(sys, "path", [tmp, *sys.path]), \
                patch.dict(sys.modules, {logger.__name__: logger, util.__name__: util}):
            asyncio.run(check())


if __name__ == "__main__":
    main()
