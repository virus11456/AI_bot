"""Run the original Passport unittest module on unnamed Unix socket pairs.

Only the event loop's TCP server creation and connection establishment are
adapted. No socket is bound. All WebSocket protocol logic remains in websockets.
"""
import asyncio
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HOST = "127.0.0.1"
# For URI and Host headers only. No operating system port is opened.
PORT = 49152


class LocalServer:
    family = socket.AF_INET

    def __init__(self, loop, factory):
        self.loop, self.factory = loop, factory
        self.sockets = (self,)
        self.active = True

    def getsockname(self):
        return HOST, PORT

    def is_serving(self):
        return self.active

    def get_loop(self):
        return self.loop

    def close(self):
        self.active = False

    async def wait_closed(self):
        pass


async def create_server(loop, factory, host, port, **kwargs):
    if (host, port) != (HOST, 0) or kwargs:
        raise RuntimeError("only isolated test listeners are supported")
    previous = getattr(loop, "_passport_pair", None)
    if previous is not None and previous.active:
        raise RuntimeError("unexpected second test listener")
    loop._passport_pair = LocalServer(loop, factory)
    return loop._passport_pair


async def create_connection(loop, factory, host=None, port=None, **kwargs):
    server = loop._passport_pair
    if (host, port) != (HOST, PORT) or kwargs or not server.active:
        raise RuntimeError("unexpected destination")
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    transport = None
    try:
        transport, _ = await loop.create_unix_connection(server.factory, sock=left)
        return await loop.create_unix_connection(factory, sock=right)
    except BaseException:
        if transport is None:
            left.close()
        else:
            transport.abort()
        right.close()
        raise


def deny_external(event, args):
    if event in {"socket.bind", "socket.connect", "socket.getaddrinfo",
                 "os.system", "os.exec", "subprocess.Popen", "os.posix_spawn"}:
        raise RuntimeError("unexpected external operation: " + event)
    if event == "socket.__new__" and args[1] != socket.AF_UNIX:
        raise RuntimeError("unexpected network socket")


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 12) or not __debug__:
        sys.exit("Use Python 3.12 with assertions enabled.")
    if len(sys.argv) > 1 and sys.argv[1].endswith(".whl"):
        sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.addaudithook(deny_external)
    from websockets.version import version
    if version != "15.0.1":
        sys.exit("Use websockets 15.0.1.")
    import test_passport_prime as original

    with patch.object(asyncio.BaseEventLoop, "create_server", create_server), \
         patch.object(asyncio.BaseEventLoop, "create_connection", create_connection):
        unittest.main(module=original)
