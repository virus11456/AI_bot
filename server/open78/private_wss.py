"""Optional, single-peer private IPv4 TLS entry for Passport. Never auto-starts."""
import asyncio
import ipaddress
import logging
import os
from pathlib import Path
import ssl
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "firmware" / "passport3d"))
import pair_usb
import passport_prime as p
from websockets.asyncio.server import serve

NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
HEADERS = frozenset(("host", "connection", "upgrade", "sec-websocket-key", "sec-websocket-version",
                     "protocol-version", "authorization", "user-agent"))


def validate(host, address, peer):
    p.b.require(pair_usb.endpoint(host) == "wss://" + host + p.PATH)
    p.b.require(address != peer)
    for value in (address, peer):
        ip = ipaddress.IPv4Address(value)
        p.b.require(str(ip) == value and any(ip in net for net in NETWORKS))


def tls_server(host, chain, key):
    def check_sni(sock, name, context):
        if name != host:
            return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
        return None

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.sni_callback = check_sni
    ctx.load_cert_chain(chain, key, password=lambda: b"")
    return ctx


def verify_chain(server, host, client):
    """Use a real client handshake to validate SAN, time, key and chain before bind."""
    client.hostname_checks_common_name = False
    a, b = ssl.MemoryBIO(), ssl.MemoryBIO()
    device = client.wrap_bio(a, b, server_hostname=host)
    gateway = server.wrap_bio(b, a, server_side=True)
    for _ in range(16):
        complete = True
        for side in (device, gateway):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                complete = False
        if complete:
            return
    raise ValueError("TLS handshake incomplete")


def allowed(request, host, token, remote, peer):
    h = request.headers
    return (remote == peer and request.path == p.PATH
            and all(k.lower() in HEADERS and len(h.get_all(k)) == 1 for k in h)
            and h.get("Host") in (host, host + ":443")
            and p.b.authorized(request, token))


def listener(engine, token, host, address, peer, context):
    validate(host, address, peer)
    p.b.require(p.lab.valid_token(token) and engine.mode in ("serve", "preflight"))
    p.b.require(isinstance(context, ssl.SSLContext) and context.minimum_version >= ssl.TLSVersion.TLSv1_2)
    logger = logging.getLogger("passport.private")
    logger.disabled = True

    def auth(conn, request):
        remote = conn.remote_address
        if not remote or not allowed(request, host, token, remote[0], peer):
            return conn.respond(401, "Unauthorized")

    return serve(engine.handle, address, 443, ssl=context, process_request=auth, origins=[None],
                 max_size=8192, max_queue=4, compression=None, logger=logger,
                 server_header=None, open_timeout=3, close_timeout=1)


async def main():
    p.b.require(sys.version_info[:2] == (3, 12) and os.geteuid() != 0)
    p.b.require(sys.argv[1:] == ["--serve-private"] and os.getenv("PASSPORT_TRIAL_ENABLE") == "1")
    root = Path.cwd()
    p.lab.private(root)
    token = os.environ.pop("SPROUT_OPEN78_TOKEN", "")
    p.b.require(p.lab.valid_token(token))
    host, address, peer, chain, key = [os.environ.pop("SPROUT_WSS_" + k)
                                       for k in ("HOST", "BIND", "PEER", "CHAIN", "KEY")]
    validate(host, address, peer)
    st = Path(key).lstat()
    p.b.require(st.st_uid == os.geteuid() and st.st_mode in (0o100400, 0o100600))
    ctx = tls_server(host, chain, key)
    # Don't inherit an alternate trust store or a TLS key logging destination.
    for name in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR"):
        os.environ.pop(name, None)
    verify_chain(ctx, host, ssl.create_default_context())
    os.environ.update(TORCH_FORCE_WEIGHTS_ONLY_LOAD="1", HF_HUB_OFFLINE="1",
                      MODELSCOPE_OFFLINE="1", SPROUT_BRIEF="1", TMPDIR=str(root))
    home, os.environ["HOME"] = os.environ["HOME"], str(root)
    try:
        from prime_voice import Voice
        recognize, voice = p.lab.load_asr(root), Voice(root)
    finally:
        os.environ["HOME"] = home
    engine = p.Gateway(root, "serve", recognize, voice, overlap=True, resident=True)
    async with listener(engine, token, host, address, peer, ctx):
        await asyncio.sleep(1200)


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    with open(os.devnull, "w") as null:
        for fd in (1, 2):
            os.dup2(null.fileno(), fd)
    try:
        asyncio.run(main())
    except BaseException:
        sys.exit(1)
