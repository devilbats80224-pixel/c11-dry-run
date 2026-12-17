"""Read-only owner handoff for the dedicated A1 paper-only Vault, not an installer."""
import argparse
import hashlib
import http.client
import json
import re
import socket
import ssl
import sys

DENIED = "C11_A1_OWNER_HANDOFF_REFUSED"
HOST = "a1-c11-paper-signer.local"
PORT = 18272
PATH = "/v1/sys/health"
PURPOSE = "paper_only_fresh_epoch"

def require(state):
    if not state:
        raise PermissionError(DENIED)

def unique(items):
    out = dict(items)
    require(len(items) == len(out))
    return out

def owner_status(status, raw):
    """Confirm the single expected pre-init boundary without echoing Vault internals."""
    try:
        require(status == 501 and type(raw) is bytes and 0 < len(raw) <= 8192)
        data = json.loads(raw, object_pairs_hook=unique)
        require(type(data) is dict and data.get("initialized") is False
                and data.get("sealed") is True and data.get("standby") is True
                and data.get("replication_dr_mode") in (None, "disabled", "unknown")
                and data.get("replication_performance_mode") in (None, "disabled", "unknown"))
        return {"state":"A1_OWNER_HANDOFF_UNINITIALIZED_NO_AUTHORIZATION",
                "purpose":PURPOSE,"wallet_usdt":1000,"host":HOST,"port":PORT}
    except (ValueError, TypeError, RecursionError):
        raise PermissionError(DENIED) from None

class PinnedLoopback(http.client.HTTPSConnection):
    """No DNS, redirects, proxy or environment endpoints. The CA and leaf are both checked."""
    def __init__(self, ctx, pin):
        super().__init__(HOST, PORT, context=ctx, timeout=3)
        self.pin = pin

    def connect(self):
        raw = socket.create_connection(("127.0.0.1", PORT), self.timeout)
        try:
            s = self._context.wrap_socket(raw, server_hostname=HOST)
            try:
                require(hashlib.sha256(s.getpeercert(binary_form=True)).hexdigest() == self.pin)
            except BaseException:
                s.close()
                raise
        except BaseException:
            raw.close()
            raise
        self.sock = s

def check(ca_file, leaf):
    if (not ca_file.startswith("/") or not re.fullmatch(r"[0-9a-f]{64}", leaf) or leaf=="0"*64):
        raise PermissionError(DENIED)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    conn = PinnedLoopback(context,leaf)
    try:
        conn.request("GET",PATH)
        resp = conn.getresponse()
        return owner_status(resp.status,resp.read(8193))
    finally:
        conn.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--owner-approved-ca",required=True)
    p.add_argument("--independently-approved-leaf-sha256",required=True)
    a=p.parse_args()
    try:
        result=check(a.owner_approved_ca,a.independently_approved_leaf_sha256)
    except (OSError,ValueError,http.client.HTTPException):
        print(DENIED,file=sys.stderr)
        return 1
    print(json.dumps(result,sort_keys=True))
    return 0

if __name__=="__main__":
    sys.exit(main())
