"""Local fixture only. No production server, account, microphone or device."""
import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock

HOST = '127.0.0.1'
GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
SID = 'test-session'
# RFC 6716 code 3: three equal 20 ms silence frames per 60 ms packet.
SILENCE = b'\xfb\x03' + b'\xff\xfe' * 3
PIN = '0e60679c6e281d4969b0c6a4952e7071962c16f06fe55c7764dbf7753bc272c2'


def require(ok, stage):
    if not ok:
        raise AssertionError(stage)


def hello(rate):
    return dict(type='hello', version=1, transport='websocket',
                audio_params=dict(format='opus', channels=1, sample_rate=rate, frame_duration=60))


def event(kind, **fields):
    return dict(type=kind, session_id=SID, **fields)


def handshake_digest(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


class Wire:
    """RFC 6455 subset for bounded, unfragmented test messages."""
    def __init__(self, sock, client):
        self.sock, self.client = sock, client

    def exact(self, n):
        data = bytearray()
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                raise EOFError('truncated frame')
            data.extend(part)
        return bytes(data)

    def headers(self):
        buf = bytearray()
        while not buf.endswith(b'\r\n\r\n'):
            require(len(buf) < 4096, 'HTTP headers')
            buf.extend(self.exact(1))
        first, *rest = buf.decode('ascii').strip().split('\r\n')
        return first, dict(x.split(': ', 1) for x in rest)

    def send(self, msg):
        if isinstance(msg, dict):
            self.frame(1, json.dumps(msg).encode())
        else:
            self.frame(2, msg)

    def frame(self, op, data):
        n = len(data)
        require(n <= 2048, 'fixture size')
        mask = secrets.token_bytes(4) if self.client else b''
        size = bytes([n]) if n < 126 else b'\x7e' + n.to_bytes(2, 'big')
        head = bytes([128 | op, size[0] | (128 if mask else 0)]) + size[1:]
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(head + mask + data)

    def recv(self):
        op, size = self.exact(2)
        require(op in (129, 130, 136) and bool(size & 128) != self.client, 'frame header')
        n = size & 127
        require(n < 127, '64-bit length outside fixture')
        if n == 126:
            n = int.from_bytes(self.exact(2), 'big')
            require(126 <= n <= 2048, 'extended length')
        mask = b'' if self.client else self.exact(4)
        data = self.exact(n)
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if op == 136:
            require(data == b'\x03\xe8', 'close code')
            return None
        return json.loads(data) if op == 129 else data


def fixture_server(ws, token, abort, mutation):
    line, h = ws.headers()
    require(line == 'GET /xiaozhi/v1/ HTTP/1.1' and h['Upgrade'] == 'websocket'
            and h['Connection'] == 'Upgrade' and h['Sec-WebSocket-Version'] == '13'
            and h['Protocol-Version'] == '1' and h['Device-Id'] == '02:00:00:00:00:01'
            and h['Client-Id'] == 'test-client', 'upgrade headers')
    if not secrets.compare_digest(h.get('Authorization', ''), 'Bearer ' + token):
        ws.sock.sendall(b'HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n')
        return
    accept = handshake_digest(h['Sec-WebSocket-Key'])
    ws.sock.sendall(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                     'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + '\r\n\r\n').encode())
    require(ws.recv() == dict(hello(16000), features={'mcp': True}), 'client hello')
    ws.send(dict(hello(24000), session_id=SID))
    pending = []

    async def emit(raw):
        ws.send(json.loads(raw))

    conn = SimpleNamespace(session_id=SID, websocket=SimpleNamespace(send=emit),
                           logger=Mock(), clear_queues=pending.clear, clearSpeakStatus=Mock(),
                           client_abort=False, close_after_chat=True)
    for turn, question, answer in [(1, 'first', 'one'), (2, 'second', 'two')]:
        require(ws.recv() == event('listen', state='start', mode='manual'), 'listen')
        require(ws.recv() == SILENCE, '16 kHz uplink')
        require(ws.recv() == event('listen', state='stop'), 'listen stop')
        if turn == 2:
            conn.client_abort = False
            # A stale queued subtitle must never cross the next turn boundary.
            for old in pending:
                ws.send(old)
        ws.send(event('stt', text=question))
        ws.send(event('tts', state='start'))
        ws.send(event('tts', state='sentence_start', text=answer))
        ws.send(SILENCE)
        if turn == 1:
            pending.extend([event('tts', state='sentence_start', text='stale'), SILENCE])
            require(ws.recv() == event('abort'), 'abort')
            asyncio.run(abort(conn))
            require(conn.client_abort and not conn.close_after_chat, 'abort flags')
            conn.clearSpeakStatus.assert_called_once()
            if mutation:
                pending.append(SILENCE)
        else:
            ws.send(event('tts', state='stop'))
    require(ws.recv() is None, 'client close')
    ws.frame(8, b'\x03\xe8')


def client(ws, token, port, authorized):
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    ws.sock.sendall((f'GET /xiaozhi/v1/ HTTP/1.1\r\nHost: {HOST}:{port}\r\n'
                     'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n'
                     f'Sec-WebSocket-Key: {key}\r\nAuthorization: Bearer {token}\r\n'
                     'Protocol-Version: 1\r\nDevice-Id: 02:00:00:00:00:01\r\n'
                     'Client-Id: test-client\r\n\r\n').encode())
    status, h = ws.headers()
    if not authorized:
        require(status.startswith('HTTP/1.1 401 '), 'unauthorized')
        return
    require(status.startswith('HTTP/1.1 101 ') and h['Upgrade'] == 'websocket'
            and h['Connection'] == 'Upgrade' and h['Sec-WebSocket-Accept'] == handshake_digest(key),
            'upgrade response')
    ws.send(dict(hello(16000), features={'mcp': True}))
    require(ws.recv() == dict(hello(24000), session_id=SID), 'server hello')
    for i, text in enumerate(('first', 'second')):
        ws.send(event('listen', state='start', mode='manual'))
        ws.send(SILENCE)
        ws.send(event('listen', state='stop'))
        require(ws.recv() == event('stt', text=text), 'stale frame' if i else 'stt')
        require(ws.recv() == event('tts', state='start'), 'tts start')
        require(ws.recv() == event('tts', state='sentence_start', text=('one', 'two')[i]), 'subtitle')
        require(ws.recv() == SILENCE, '24 kHz downlink')
        if i == 0:
            ws.send(event('abort'))
        require(ws.recv() == event('tts', state='stop'), 'tts stop')
    ws.frame(8, b'\x03\xe8')
    require(ws.recv() is None, 'server close')


def check(server, device, abort, pair, authorized=True, mutation=False):
    token = secrets.token_hex(24)
    port = 0
    if pair:
        a, b = socket.socketpair()
    else:
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            listener.listen(1)
            listener.settimeout(5)
            port = listener.getsockname()[1]
            b = socket.create_connection((HOST, port), timeout=5)
            a, _ = listener.accept()
            require(a.getpeername() == b.getsockname(), 'unexpected peer')
    a.settimeout(5)
    b.settimeout(5)

    def run():
        with server.wrap_socket(a, server_side=True) as tls:
            fixture_server(Wire(tls, False), token, abort, mutation)

    with a, b, ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(run)
        with device.wrap_socket(b, server_hostname=HOST) as tls:
            client(Wire(tls, True), token if authorized else 'invalid', port, authorized)
        job.result()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--socketpair', action='store_true')
    args = parser.parse_args()
    raw = (args.source / 'core/handle/abortHandle.py').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, 'unrecognized abort handler')
    scope = {'__name__': 'pinned_abort'}
    exec(compile(raw, 'pinned_abort', 'exec'), scope)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        crt, key = str(root / 'cert.pem'), str(root / 'key.pem')
        config = root / 'openssl.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\n'
                          '[dn]\n[ext]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:TRUE\n')
        subprocess.run(['openssl', 'req', '-x509', '-nodes', '-newkey', 'rsa:2048',
                        '-config', str(config), '-subj', '/CN=localhost', '-days', '1',
                        '-keyout', key, '-out', crt], check=True, stderr=subprocess.DEVNULL)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(crt, key)
        device = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        device.load_verify_locations(cafile=crt)
        args0 = server, device, scope['handleAbortMessage'], args.socketpair
        check(*args0, authorized=False)
        check(*args0)
        try:
            check(*args0, mutation=True)
        except AssertionError as exc:
            require(str(exc) == 'stale frame', 'unexpected failure')
        else:
            raise AssertionError('stale audio undetected')
        print('PASS: simulated WSS', 'socketpair' if args.socketpair else 'loopback TCP',
              'auth, v1, silent Opus, abort, recovery, stale-frame mutation')


if __name__ == '__main__':
    main()
