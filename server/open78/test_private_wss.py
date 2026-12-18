"""Offline TLS 1.2 / 1.3, HTTP Upgrade, Passport and Opus over Unix socket pairs."""
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

HERE = Path(__file__).resolve().parent
if len(sys.argv) > 1 and sys.argv[1].endswith(".whl"):
    sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
sys.path.insert(0, str(HERE))
import private_wss as w
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus
from websockets.datastructures import Headers
from websockets.http11 import Request

p = w.p
HOST = "voice.example.invalid"
URL = w.pair_usb.endpoint(HOST)
ADDR, PEER = "192.168.45.9", "192.168.45.8"


def certificate(root):
    conf, chain, key = [root / x for x in ("config", "chain.pem", "key.pem")]
    conf.write_text(f"""[req]
distinguished_name=dn
prompt=no
x509_extensions=ext
[dn]
CN={HOST}
[ext]
subjectAltName=DNS:{HOST}
basicConstraints=critical,CA:FALSE
extendedKeyUsage=serverAuth
""")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-config", conf, "-keyout", key, "-out", chain],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = w.tls_server(HOST, chain, key)
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.load_verify_locations(chain)
    return server, client, w.tls_server("other.invalid", chain, key)


class Cases(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.server, cls.client, cls.other = certificate(Path(tmp))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token = secrets.token_hex(32)
        w.pair_usb.validate_token(self.token)
        self.auth = ("Authorization", "Bearer " + self.token)
        self.version = ("Protocol-Version", "1")
        self.valid = [self.auth, self.version]
        self.enterContext(patch.object(p.lab, "claim", side_effect=AssertionError("quota")))
        self.enterContext(patch.object(p.b.app_server, "chunks", side_effect=AssertionError("GPT")))
        self.enterContext(patch.object(socket.socket, "bind", side_effect=AssertionError("bind")))
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("network")))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")))

    def tearDown(self):
        self.assertFalse((self.root / ".prime-usage").exists())
        p.lab.claim.assert_not_called()
        p.b.app_server.chunks.assert_not_called()

    def test_private_only(self):
        w.validate(HOST, ADDR, PEER)
        with self.assertRaises(ValueError):
            w.validate(HOST, ADDR, ADDR)
        for ip in ("0.0.0.0", "::", "127.0.0.1", "192.0.2.2", "8.8.8.8", "172.32.0.1"):
            for a, b in ((ip, PEER), (ADDR, ip)):
                with self.assertRaises((RuntimeError, ValueError)):
                    w.validate(HOST, a, b)

    def test_chain(self):
        self.assertGreaterEqual(self.server.minimum_version, ssl.TLSVersion.TLSv1_2)
        w.verify_chain(self.server, HOST, self.client)
        with self.assertRaises(ssl.SSLCertVerificationError):
            w.verify_chain(self.server, HOST, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
        with self.assertRaises(ssl.SSLError):
            w.verify_chain(self.server, "other.invalid", self.client)

        with self.assertRaises(ssl.SSLCertVerificationError):
            w.verify_chain(self.other, "other.invalid", self.client)

    def test_host(self):
        for host, expected in ((HOST, True), (HOST + ":443", True),
                               ("other.invalid", False), (HOST + ":444", False)):
            req = Request(p.PATH, Headers(self.valid + [("Host", host)]))
            self.assertIs(w.allowed(req, HOST, self.token, PEER, PEER), expected)

    def test_sni(self):
        callback = self.server.sni_callback
        self.assertIsNone(callback(None, HOST, self.server))
        for name in (None, "other.invalid"):
            self.assertEqual(callback(None, name, self.server), ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME)

    async def test_default_off(self):
        opt_in = ["private_wss.py", "--serve-private"]
        enabled = {"PASSPORT_TRIAL_ENABLE": "1"}
        for uid, args, env in ((0, opt_in, enabled), (501, opt_in[:1], enabled),
                               (501, opt_in, {}), (501, opt_in, {"PASSPORT_TRIAL_ENABLE": "0"})):
            with self.subTest(uid=uid, args=args, env=env), patch.object(sys, "argv", args), \
                    patch.dict(os.environ, env, clear=True), patch.object(os, "geteuid", return_value=uid), \
                    patch.object(p.lab, "private", side_effect=AssertionError("passed activation guards")), \
                    self.assertRaises(ValueError):
                await w.main()

    @asynccontextmanager
    async def device(self, headers, url=URL, peer=PEER):
        loop = asyncio.get_running_loop()
        questions = iter(["為什麼海水是鹹的？", "Why is the sky blue?"])
        tw = p.lab.sample("tw")
        midpoint = len(tw)//4*2
        voice = {"海水有鹽分，": tw[:midpoint], "所以是鹹的。": tw[midpoint:],
                 p.lab.REPLAY["en"]: p.lab.sample("en")}
        engine = p.Gateway(self.root, "preflight", lambda raw: next(questions), voice.__getitem__)
        a, b = socket.socketpair()
        transport = None
        async def fake_server(factory, host, port, **kwargs):
            nonlocal transport
            self.assertEqual((host, port), (ADDR, 443))
            def local_factory():
                conn = factory()
                # Unix socket pairs don't have an IPv4 source address.
                class Device(type(conn)):
                    @property
                    def remote_address(self):
                        return (peer, 12345)
                conn.__class__ = Device
                return conn
            transport = asyncio.create_task(loop.connect_accepted_socket(
                local_factory, a, ssl=kwargs["ssl"], ssl_handshake_timeout=3))
            srv = Mock(sockets=[])
            srv.is_serving.return_value = True
            return srv
        try:
            with patch.object(loop, "create_server", fake_server):
                wsserver = await w.listener(engine, self.token, HOST, ADDR, PEER, self.server)
            async with connect(url, sock=b, proxy=None, ssl=self.client, compression=None,
                               additional_headers=headers, open_timeout=4, close_timeout=1) as ws:
                self.assertEqual(ws.response.status_code, 101)
                self.assertIn(ws.transport.get_extra_info("ssl_object").version(), ("TLSv1.2", "TLSv1.3"))
                yield ws
        finally:
            if transport:
                t, _ = await transport
                t.close()
                async with asyncio.timeout(3):
                    while wsserver.handlers:
                        await asyncio.sleep(.01)
            a.close()
            b.close()

    async def test_denials(self):
        for headers, url, peer in [
            (self.valid, URL + "?query", PEER), (self.valid, URL[:-1], PEER),
            (self.valid, URL, "192.168.45.7"), ([], URL, PEER),
            ([self.auth, ("Protocol-Version", "2")], URL, PEER),
            ([("Authorization", "Bearer " + secrets.token_hex(32)), self.version], URL, PEER),
            *[(self.valid + [extra], URL, PEER) for extra in
              (self.auth, self.version, ("Origin", "https://example.invalid"), ("Host", "other.invalid"),
               ("Device-Id", "test"), ("X-Forwarded-For", PEER), ("Cookie", "test"))]
        ]:
            with self.assertRaises(InvalidStatus) as err:
                async with self.device(headers, url, peer):
                    self.fail("accepted")
            self.assertEqual(err.exception.response.status_code, 401)
            self.assertNotIn(self.token.encode(), err.exception.response.body)

    async def test_bilingual_audio(self):
        async with self.device(self.valid) as ws:
            await p.b.send(ws, "hello", version=1, transport="websocket", audio_params=p.b.AUDIO)
            hello = p.b.parse(await ws.recv())
            self.assertEqual(hello["audio_params"], {**p.b.AUDIO, "sample_rate": 24000})
            sid = hello["session_id"]
            for lang in ("tw", "en"):
                await p.b.send(ws, "listen", session_id=sid, state="start", mode="manual")
                with p.codec(16000, encode=True) as encode:
                    for frame in p.packets(p.lab.sample(lang), 16000, encode):
                        await ws.send(frame)
                await p.b.send(ws, "listen", session_id=sid, state="stop")
                async with asyncio.timeout(10):
                    stt = p.b.parse(await ws.recv())
                    self.assertEqual(stt["type"], "stt")
                    self.assertTrue(p.lab.matches(lang, stt["text"]))
                    self.assertEqual(p.b.parse(await ws.recv())["state"], "start")
                    self.assertEqual(p.b.parse(await ws.recv())["type"], "llm")
                    captions = []
                    pcm = bytearray()
                    with p.codec(24000) as decode:
                        while True:
                            frame = await ws.recv()
                            if isinstance(frame, bytes):
                                self.assertTrue(captions)
                                pcm.extend(decode(frame))
                                continue
                            event = p.b.parse(frame)
                            self.assertEqual(event["type"], "tts")
                            if event["state"] == "stop":
                                break
                            self.assertEqual(event["state"], "sentence_start")
                            captions.append(event["text"])
                    self.assertEqual("".join(captions), p.lab.REPLAY[lang])
                    self.assertGreaterEqual(p.audioop.rms(pcm, 2), 16)
                    self.assertEqual(len(pcm)//2, ((len(p.lab.sample(lang))//2 + 1119)//960)*1440)
                    print(lang, "decoded_samples", len(pcm)//2)


if __name__ == "__main__":
    unittest.main()
