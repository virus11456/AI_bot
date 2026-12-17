"""Single-user trial UI for a trusted machine. Python 3.12 + websockets 15.0.1.

Provide PRIME_LAB_TOKEN and a separate, random, single-use 12-digit PRIME_LAB_PIN
privately. Run alongside prime_lab and forward port 18087 over SSH. Restart this
UI with a fresh PIN if disconnected. Optional argument: verified local wheel.
"""
import asyncio
import getpass
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys

if __name__ == '__main__' and len(sys.argv) == 2:
    wheel = Path(sys.argv[1]).resolve(strict=True)
    if wheel.name != 'websockets-15.0.1-py3-none-any.whl':
        sys.exit('Expected a trusted websockets 15.0.1 wheel')
    sys.path.insert(0, str(wheel))

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

HERE = Path(__file__).resolve().parent
IP = '127.0.0.1'
HOST = IP + ':18087'
ORIGIN = 'http://' + HOST
UPSTREAM = 'ws://127.0.0.1:18086/voice'
QUIET = logging.getLogger('sprout.trial')
QUIET.disabled = True


def page():
    header = (HERE.parents[1] / 'device/Sprout/sprites.h').read_text()
    frames = [[int(v, 16) for v in re.findall(r'0x([0-9a-f]+)u', row)]
              for row in header.splitlines() if row.startswith('{0x')]
    if len(frames) != 368 or any(len(f) != 32 for f in frames):
        raise ValueError('Check Sprout sprite data')
    html = HERE.joinpath('prime_client.html').read_text(encoding='utf-8')
    return html.replace('__SPRITES__', json.dumps(frames, separators=(',', ':')))


def routes(html):
    def request(conn, req):
        origins = req.headers.get_all('Origin')
        if req.headers.get_all('Host') != [HOST] or origins not in ([], [ORIGIN]):
            return conn.respond(403, 'Forbidden')
        if req.path == '/voice' and origins == [ORIGIN]:
            return None
        if req.path != '/' or 'Upgrade' in req.headers:
            return conn.respond(404, 'Not found')
        nonce = secrets.token_hex(16)
        response = conn.respond(200, html.replace('__NONCE__', nonce))
        h = response.headers
        del h['Content-Type']
        h['Content-Type'] = 'text/html; charset=utf-8'
        h['Cache-Control'] = 'no-store'
        h['Referrer-Policy'] = 'no-referrer'
        h['X-Content-Type-Options'] = 'nosniff'
        h['Permissions-Policy'] = 'microphone=(self), camera=()'
        h['Content-Security-Policy'] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
            f"connect-src ws://{HOST}; style-src 'nonce-{nonce}'; "
            f"script-src 'nonce-{nonce}' blob:; worker-src blob:")
        return response
    return request


class Direct(connect):
    def process_redirect(self, exc):
        return exc


async def relay(browser, backend):
    async def copy(src, dst):
        async for data in src:
            if src is browser and data != 'abort' and not (
                    isinstance(data, bytes) and 9600 <= len(data) <= 384000 and not len(data) % 2):
                raise ValueError('Bad microphone frame')
            await dst.send(data)

    await browser.send('{"type":"ready"}')
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(copy(browser, backend)), group.create_task(copy(backend, browser))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in tasks:
            task.cancel()


def listener(token, pin):
    if not re.fullmatch('[0-9a-f]{64}', token) or len(set(token)) < 8:
        raise ValueError('Requires a dedicated random PRIME_LAB_TOKEN')
    if not re.fullmatch('[0-9]{12}', pin) or len(set(pin)) < 2 or pin in token:
        raise ValueError('Requires a fresh random PRIME_LAB_PIN')
    busy = asyncio.Lock()
    attempts = 5

    async def handle(browser):
        nonlocal attempts
        try:
            raw = await asyncio.wait_for(browser.recv(), 60)
        except Exception:
            return
        if busy.locked() or not attempts:
            await browser.close(4001)
            return
        if not (isinstance(raw, str) and raw.isascii() and secrets.compare_digest(raw, pin)):
            attempts -= 1
            await browser.close(4003 if attempts else 4001)
            return
        async with busy:
            try:
                async with Direct(UPSTREAM, additional_headers={'Authorization': 'Bearer ' + token},
                                  proxy=None, compression=None, logger=QUIET, open_timeout=8,
                                  close_timeout=1, max_size=960000, max_queue=4) as backend:
                    attempts = 0
                    await relay(browser, backend)
            except Exception:
                await browser.close(1011)

    return serve(handle, IP, 18087, process_request=routes(page()), origins=[ORIGIN],
                 compression=None, logger=QUIET, max_size=384000, max_queue=2,
                 close_timeout=1, server_header=None)


async def main():
    if os.geteuid() == 0 or len(sys.argv) > 2:
        sys.exit('Requires a non-root user')
    pin = os.environ.pop('PRIME_LAB_PIN', '')
    if not pin and sys.stdin.isatty():
        pin = getpass.getpass('試講 PIN（12 位隨機數字）')
    async with listener(os.environ.pop('PRIME_LAB_TOKEN', ''), pin) as server:
        print(ORIGIN + '/', flush=True)
        await server.serve_forever()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
