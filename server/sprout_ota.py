"""Connection-only OTA adapter for isolated tests with community XiaoZhi 90242ce.

No listener or deployment code. The upstream OTA handler must stay private.
"""
import json
from urllib.parse import urlsplit

from aiohttp import web
from core.api.ota_handler import OTAHandler


class ConnectionOnlyOTA(OTAHandler):
    """Return a fresh allowlisted response, even if upstream offers an update."""

    def __init__(self, config):
        super().__init__(config)
        server = config["server"]
        url = server.get("websocket")
        if (self.auth_enable is not True or self.allowed_devices or not server["auth_key"]
                or server.get("mqtt_gateway") or config.get("read_config_from_api")):
            raise ValueError("Expected standalone WebSocket with token authentication for all devices")
        if not isinstance(url, str) or not url.isascii() or any(c.isspace() for c in url):
            raise ValueError("Expected a fixed WSS endpoint")
        parts = urlsplit(url)
        if (parts.scheme != "wss" or not parts.hostname or parts.username is not None
                or parts.query or parts.fragment or parts.path != "/xiaozhi/v1/"
                or parts.port == 0 or "\\" in url or parts.geturl() != url):
            raise ValueError("Expected a fixed WSS endpoint")
        self._url = url

    async def handle_post(self, request):
        reply = await super().handle_post(request)
        try:
            data = json.loads(reply.text)
            ws = data["websocket"]
            token = ws["token"]
            version = ws.get("version", 1)
            timestamp = data["server_time"]["timestamp"]
            offset = data["server_time"]["timezone_offset"]
            if (reply.status != 200 or "mqtt" in data or ws["url"] != self._url
                    or type(version) is not int or version != 1
                    or type(timestamp) is not int or timestamp <= 0
                    or type(offset) is not int or not -720 <= offset <= 840
                    or not isinstance(token, str) or not token
                    or not self.auth.verify_token(token, request.headers["client-id"],
                                                  request.headers["device-id"])):
                raise ValueError("Invalid connection data")
        except (KeyError, ValueError, TypeError):
            return web.Response(status=502)
        # Omit the entire firmware object, including version, URL and force.
        # Explicit v1 avoids relying on the device's saved WebSocket version.
        return web.json_response({
            "server_time": {"timestamp": timestamp, "timezone_offset": offset},
            "websocket": {"url": self._url, "token": token, "version": 1},
        }, headers={"Cache-Control": "no-store"})

    async def handle_download(self, request):
        return web.Response(status=404)
