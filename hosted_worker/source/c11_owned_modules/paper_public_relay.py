"""Bounded Unix peer transport for public market data. No host installation."""
from dataclasses import dataclass
import hashlib
import http.client
import json
import re
import socket
import ssl
import struct
import time
from urllib.parse import parse_qsl, urlsplit

from cold_archive_identity import official_archive_url
from weight_catalog import UNKNOWN, classify_official


_ORIGINS = {"futures": "fapi.binance.com", "archive": "data.binance.vision"}
_LIMITS = {"futures": 4 << 20, "archive": 2 << 20}
_MAX_FRAME = 4096
_EXCHANGE_INFO = ("futures", "/fapi/v1/exchangeInfo")


def _body_limit(origin, target):
    return 8 << 20 if (origin, target) == _EXCHANGE_INFO else _LIMITS[origin]
_HEADERS = frozenset(("content-type", "date", "retry-after",
                     "x-mbx-used-weight", "x-mbx-used-weight-1m"))
_NONCE = re.compile(r"[0-9a-f]{32}")


class Refused(ValueError):
    """Fixed, non-sensitive refusal."""


@dataclass(frozen=True)
class Request:
    origin: str
    target: str
    nonce: str


@dataclass(frozen=True)
class Reply:
    status: int
    headers: tuple
    body: bytes


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Refused("duplicate field")
    return result


def _load(raw):
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_pairs)
        if type(value) is dict and _dump(value) == raw:
            return value
    except (ValueError, RecursionError):
        pass
    raise Refused("noncanonical frame")


def encode_request(origin, target, nonce):
    return _dump({"origin": origin, "method": "GET", "target": target, "nonce": nonce})


def _latest_oi(target):
    p = urlsplit(target)
    if p.path != "/futures/data/openInterestHist":
        return False
    try:
        q = parse_qsl(p.query, strict_parsing=True, keep_blank_values=True, max_num_fields=3)
    except ValueError:
        return False
    pairs = dict(q)
    return (len(q) == 3 and set(pairs) == {"symbol", "period", "limit"}
            and pairs["period"] == "5m" and pairs["limit"] == "1"
            and re.fullmatch(r"[A-Z0-9]{2,40}", pairs["symbol"]) is not None
            and pairs["symbol"].endswith("USDT"))


def decode_request(raw):
    if not 0 < len(raw) <= _MAX_FRAME:
        raise Refused("request size")
    doc = _load(raw)
    if set(doc) != {"origin", "method", "target", "nonce"} or any(type(v) is not str for v in doc.values()):
        raise Refused("request shape")
    origin, target, nonce = (doc[k] for k in ("origin", "target", "nonce"))
    if (origin not in _ORIGINS or doc["method"] != "GET" or not _NONCE.fullmatch(nonce)
            or not target.startswith("/") or target.startswith("//") or not target.isascii()
            or re.search(r"[\x00-\x20\x7f#\\]", target) or target.endswith("?")):
        raise Refused("request boundary")
    url = "https://" + _ORIGINS[origin] + target
    # This exact public bootstrap route has no query. Some host Python
    # builds reject strict parsing of an empty query; do not normalize
    # a bare delimiter or accept any query parameters.
    allowed = (official_archive_url(url) if origin == "archive"
               else ((origin, target) == _EXCHANGE_INFO
                     or classify_official(url) != UNKNOWN or _latest_oi(target)))
    if not allowed:
        raise Refused("route or query not allowed")
    return Request(origin, target, nonce)


def https_pull(request):
    request = decode_request(encode_request(request.origin, request.target, request.nonce))
    with_connection = http.client.HTTPSConnection(_ORIGINS[request.origin],
                                                  timeout=8, context=ssl.create_default_context())
    try:
        with_connection.request("GET", request.target, headers={"Accept-Encoding": "identity"})
        response = with_connection.getresponse()
        if 300 <= response.status < 400:
            raise Refused("redirect refused")
        response_headers = tuple(response.getheaders())
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise Refused("encoded body refused")
        return Reply(response.status, response_headers, response.read(_body_limit(request.origin, request.target) + 1))
    finally:
        with_connection.close()


def transfer(request, upstream=https_pull):
    request = decode_request(encode_request(request.origin, request.target, request.nonce))
    wire = upstream(request)
    if (type(wire.status) is not int or not 200 <= wire.status <= 599 or 300 <= wire.status < 400
            or type(wire.body) is not bytes or len(wire.body) > _body_limit(request.origin, request.target)):
        raise Refused("upstream envelope")
    output = {}
    for name, value in wire.headers:
        name = name.lower()
        if name in _HEADERS:
            if name in output or not value.isascii() or len(value) > 256 or re.search(r"[\x00-\x1f\x7f]", value):
                raise Refused("upstream metadata")
            output[name] = value
    return Reply(wire.status, tuple(sorted(output.items())), wire.body)


def _read(sock, n):
    result = bytearray()
    while len(result) < n:
        part = sock.recv(min(65536, n - len(result)))
        if not part:
            raise Refused("truncated frame")
        result.extend(part)
    return bytes(result)


def _frame(sock):
    n = int.from_bytes(_read(sock, 4), "big")
    if not 0 < n <= _MAX_FRAME:
        raise Refused("refused or oversized frame")
    return _load(_read(sock, n))


def serve_one(sock, worker_uid, worker_gid, upstream=https_pull):
    sock.settimeout(10)
    try:
        if sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM or not hasattr(socket, "SO_PEERCRED"):
            raise Refused("Linux local stream required")
        _, uid, gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if (uid, gid) != (worker_uid, worker_gid):
            raise Refused("peer not approved")
        request = decode_request(_dump(_frame(sock)))
        reply = transfer(request, upstream)
        receipt = _dump({
            "body_sha256": hashlib.sha256(reply.body).hexdigest(), "body_size": len(reply.body),
            "headers": dict(reply.headers), "nonce": request.nonce,
            "observed_origin": request.origin, "observed_target": request.target,
            "received_ms": time.time_ns() // 1_000_000, "status": reply.status,
        })
        if len(receipt) > _MAX_FRAME:
            raise Refused("response metadata size")
        sock.sendall(len(receipt).to_bytes(4, "big") + receipt)
        sock.sendall(reply.body)
    except (OSError, ValueError, http.client.HTTPException):
        try:
            sock.sendall(bytes(4))
        except OSError:
            pass


def receive_reply(sock, request):
    sock.settimeout(12)
    receipt = _frame(sock)
    size = _receipt_size(receipt, request)
    body = _read(sock, size)
    return _checked_body(receipt, body)


def _receipt_size(receipt, request):
    origin, size = receipt.get("observed_origin"), receipt.get("body_size")
    status = receipt.get("status")
    if (set(receipt) != {"body_sha256", "body_size", "headers", "nonce", "observed_origin",
                          "observed_target", "received_ms", "status"}
            or receipt["nonce"] != request.nonce or origin != request.origin or origin not in _LIMITS
            or receipt["observed_target"] != request.target
            or type(receipt["headers"]) is not dict or not receipt["headers"].keys() <= _HEADERS
            or type(receipt["received_ms"]) is not int or receipt["received_ms"] <= 0
            or type(status) is not int or not 200 <= status <= 599 or 300 <= status < 400
            or type(size) is not int or not 0 <= size <= _body_limit(origin, request.target)):
        raise Refused("response boundary")
    return size


def _checked_body(receipt, body):
    if hashlib.sha256(body).hexdigest() != receipt.get("body_sha256"):
        raise Refused("response digest")
    return receipt, body


def exchange(sock, origin, target):
    """Use an already connected local stream supplied by the trusted caller."""
    from secrets import token_hex

    if sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM:
        raise Refused("local stream required")
    raw = encode_request(origin, target, token_hex(16))
    request = decode_request(raw)
    sock.settimeout(10)
    sock.sendall(len(raw).to_bytes(4, "big") + raw)
    return receive_reply(sock, request)


async def async_exchange(sock, origin, target):
    """Nonblocking local exchange; cancelling the caller cancels local I/O."""
    import asyncio
    from secrets import token_hex

    if sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM:
        raise Refused("local stream required")
    raw = encode_request(origin, target, token_hex(16))
    request = decode_request(raw)
    sock.setblocking(False)
    loop = asyncio.get_running_loop()

    async def read(n):
        result = bytearray()
        while len(result) < n:
            part = await loop.sock_recv(sock, min(65536, n - len(result)))
            if not part:
                raise Refused("truncated frame")
            result.extend(part)
        return bytes(result)

    async with asyncio.timeout(10):
        await loop.sock_sendall(sock, len(raw).to_bytes(4, "big") + raw)
        length = int.from_bytes(await read(4), "big")
        if not 0 < length <= _MAX_FRAME:
            raise Refused("refused or oversized frame")
        receipt = _load(await read(length))
        body = await read(_receipt_size(receipt, request))
        return _checked_body(receipt, body)


def listener_main():
    """Socket-activated broker: no filesystem setup or inbound IP endpoint."""
    import os
    import stat

    if (os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1"
            or os.geteuid() == 0):
        raise Refused("exact restricted activation required")
    with socket.socket(fileno=3) as listener:
        local = listener.getsockname()
        if (listener.family != socket.AF_UNIX or listener.type != socket.SOCK_STREAM
                or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                or type(local) is not str or not local.endswith("/public-market.sock")):
            raise Refused("Unix-only socket required")
        node = os.lstat(local)
        if (not stat.S_ISSOCK(node.st_mode) or (node.st_uid, node.st_gid) != (0, 2000)
                or stat.S_IMODE(node.st_mode) != 0o660):
            raise Refused("unexpected socket permission")
        serve_listener(listener)


def serve_listener(listener):
    """Accept on the checked pre-bound Unix FD after irrevocable privilege drop."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    from threading import BoundedSemaphore

    if (os.geteuid()==0 or listener.family!=socket.AF_UNIX or listener.type!=socket.SOCK_STREAM
            or not listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)):
        raise Refused("restricted Unix listener required")
    slots = BoundedSemaphore(8)
    def one(connection):
        try:
            with connection:
                serve_one(connection, 1000, 2000)
        finally:
            slots.release()
    with ThreadPoolExecutor(max_workers=8) as pool:
        while True:
            slots.acquire()
            try:
                connection, _ = listener.accept()
                pool.submit(one, connection)
            except BaseException:
                slots.release()
                raise

if __name__ == "__main__":
    listener_main()
