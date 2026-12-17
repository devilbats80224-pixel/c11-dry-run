"""Fresh supervisor's explicit, Unix-only native transport composition."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from http import HTTPStatus
import os
from pathlib import Path
import socket
import stat
import struct
from urllib.parse import urlsplit

from requests import Response
from requests.structures import CaseInsensitiveDict
from multidict import CIMultiDict

from paper_public_relay import async_exchange, exchange

PATH = Path("/run/c11-paper-supervisor/public-market.sock")
SCOPED = ContextVar("c11_supervisor_public_relay", default=False)


@contextmanager
def supervisor_scope(enabled):
    token = SCOPED.set(enabled)
    try:
        yield
    finally:
        SCOPED.reset(token)


def available():
    # Only the existing independently verified, root-owned control mount can
    # carry this capability. A present but broken/invalid socket never means fallback.
    return os.path.lexists(PATH)


def socket_identity():
    item = PATH.lstat()
    if (not stat.S_ISSOCK(item.st_mode) or (item.st_uid, item.st_gid) != (0, 2000)
            or stat.S_IMODE(item.st_mode) != 0o660):
        raise OSError("C11_RELAY_SOCKET_IDENTITY")
    return item


def check_peer(sock, item):
    _, uid, gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != item.st_uid or not os.path.samestat(item, socket_identity()):
        raise OSError("C11_RELAY_PEER_IDENTITY")


def sync(origin, target):
    item = socket_identity()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(.4)
        sock.connect(str(PATH))
        check_peer(sock, item)
        return exchange(sock, origin, target)


async def asynchronous(origin, target):
    item = socket_identity()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.setblocking(False)
        async with asyncio.timeout(.9):
            await asyncio.get_running_loop().sock_connect(sock, str(PATH))
            check_peer(sock, item)
            return await async_exchange(sock, origin, target)


def _target(method, url, headers, data):
    from public_only import check_request

    if any(name.lower() in ("cookie", "proxy-authorization") for name in headers or ()):
        raise ValueError("C11_RELAY_AMBIENT_SECRET_REFUSED")
    exact = str(url)
    check_request(exact, method, headers, data)
    parts = urlsplit(exact)
    return parts.path + (("?" + parts.query) if parts.query else "")


def native_sync(prepared, **kwargs):
    from requests import ConnectionError

    if kwargs.get("cert") or kwargs.get("proxies") or kwargs.get("verify") is not True:
        raise ValueError("C11_RELAY_AMBIENT_SYNC_REFUSED")
    target = _target(prepared.method, prepared.url, prepared.headers, prepared.body)
    try:
        proof, body = sync("futures", target)
    except OSError as exc:
        raise ConnectionError("C11_PUBLIC_RELAY_UNAVAILABLE") from exc
    response = Response()
    response.url, response.request = prepared.url, prepared
    response.status_code = proof["status"]
    response.headers = CaseInsensitiveDict(proof["headers"])
    response._content, response._content_consumed = body, True
    return response


class AsyncNativeResponse:
    history = ()

    def __init__(self, url, status, headers, body):
        self.url, self.status, self._body = url, status, body
        self.headers = CIMultiDict(headers)
        try:
            self.reason = HTTPStatus(status).phrase
        except ValueError:
            self.reason = ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        self.release()
        await self.wait_for_close()

    async def read(self):
        return self._body

    async def text(self, encoding=None, errors="strict"):
        return self._body.decode(encoding or "utf-8", errors=errors)

    def release(self):
        pass

    def close(self):
        pass

    async def wait_for_close(self):
        pass


async def native_async(method, url, *, ssl=True, **kwargs):
    import aiohttp
    from native_site_callbacks import verify_tls

    if (not verify_tls(ssl) or kwargs.get("proxy") or kwargs.get("proxy_auth") or kwargs.get("auth")
            or kwargs.get("cookies") or kwargs.get("params") or kwargs.get("json") is not None):
        raise ValueError("C11_RELAY_AMBIENT_ASYNC_REFUSED")
    target = _target(method, url, kwargs.get("headers"), kwargs.get("data"))
    try:
        proof, body = await asynchronous("futures", target)
    except OSError as exc:
        raise aiohttp.ClientConnectionError("C11_PUBLIC_RELAY_UNAVAILABLE") from exc
    return AsyncNativeResponse(url, proof["status"], proof["headers"], body)


def wire_session(session, is_sync):
    if session is None:
        raise ValueError("C11_RELAY_NATIVE_SESSION_REQUIRED")
    if is_sync:
        session.trust_env = False
        session.send = native_sync
    else:
        session._request = native_async


def wire_client(client, is_sync):
    # Insert the physical transport below existing guards and metering, not in
    # place of their CCXT parser, limiter, or native strategy callbacks.
    if is_sync:
        wire_session(client.session, True)
    else:
        original_open = client.open
        seen = [None]
        def open_session(*args, **kwargs):
            result = original_open(*args, **kwargs)
            if seen[0] is not client.session:
                wire_session(client.session, False)
                seen[0] = client.session
            return result
        client.open = open_session
    return client


def child_mode():
    # Caller has already verified its parent, permit and consumed marker.
    return SCOPED.get() or available()


def wire_archive_prep(plan):
    """Keep protected archive routing/verification bytes, replace only its transport."""
    from auto_cold_archive import AutoColdAdmission, AutomaticArchive
    from paper_relay_archive import RelayArchiveHTTP

    if plan is None or not plan.public_cold_archive:
        return plan
    original = plan.cold_admission
    def admission(wall):
        owner = original(wall)
        remote = {symbol: source for symbol, source in plan.cold_prefix_sources.items()
                  if source.download_only}
        archive = AutomaticArchive(RelayArchiveHTTP(wall, relay=sync), wall, reviewed_remote=remote,
                                   discover_unseeded=plan.discover_unseeded)
        owner.public = AutoColdAdmission(wall, archive.start)
        return owner
    plan.cold_admission = admission
    return plan
