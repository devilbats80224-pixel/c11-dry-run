"""Review-only A1 role-bound Vault Transit adapter; never enrolls, launches or writes a ledger."""
import base64
import binascii
import hashlib
import http.client
import json
import re
import ssl
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DENY = "C11_A1_TRANSIT_SIGNER_REFUSED"
PURPOSE = "paper_only_fresh_epoch"

def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",", ":")).encode("ascii")

def unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError(DENY)
    return d

def make_https_transport(*, host, port, trusted_ca_file, load_token):
    """Static reviewed endpoint, standard PKI/hostname check, no redirects or proxy."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}",host) or not 1 <= port <= 65535:
        raise ValueError(DENY)
    if not isinstance(trusted_ca_file, str) or not trusted_ca_file.startswith("/"):
        raise ValueError(DENY)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=trusted_ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    def post(path, body):
        token = load_token()
        if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,4096}",token):
            raise PermissionError(DENY)
        conn = http.client.HTTPSConnection(host,port,context=context,timeout=2)
        try:
            conn.request("POST",path,body,{"Content-Type":"application/json","X-Vault-Token":token})
            response = conn.getresponse()
            if response.status != 200:
                raise PermissionError(DENY)
            return response.read(8193)
        except (OSError, http.client.HTTPException):
            raise PermissionError(DENY) from None
        finally:
            conn.close()
    return post

class RoleAdapter:
    """One process instance + one transport per externally approved signing principal."""
    def __init__(self, *, role, key_name, version, public_pin, post):
        expected_name={"independent_release":"c11-a1-paper-release", "current_policy":"c11-a1-paper-policy"}
        if (role not in expected_name or key_name != expected_name[role] or
                type(version) is not int or not 0 < version <= 2**31-1 or
                not re.fullmatch(r"[0-9a-f]{64}",public_pin) or not callable(post)):
            raise ValueError(DENY)
        self.role,self.key_name,self.version,self.public_pin,self.post=role,key_name,version,public_pin,post

    def _sign(self, body):
        try:
            if type(body) is not bytes or not 0 < len(body) <= 65536:
                raise ValueError(DENY)
            request = canonical(dict(input=base64.b64encode(body).decode("ascii"),
                                     key_version=self.version,prehashed=False))
            raw = self.post("/v1/transit/sign/" + self.key_name, request)
            if type(raw) is not bytes or len(raw)>8192:
                raise ValueError(DENY)
            value=json.loads(raw,object_pairs_hook=unique)["data"]["signature"]
            prefix=f"vault:v{self.version}:"
            if not isinstance(value,str) or not value.startswith(prefix):
                raise ValueError(DENY)
            encoded=value[len(prefix):]
            signed=base64.b64decode(encoded,validate=True)
            if len(signed)!=64 or base64.b64encode(signed).decode("ascii")!=encoded:
                raise ValueError(DENY)
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.public_pin)).verify(signed,body)
            return signed
        except (ValueError,TypeError,KeyError,InvalidSignature,OSError,binascii.Error,RecursionError):
            raise PermissionError(DENY) from None

    def sign_release_ticket(self, ticket, *, role, public_key_pin):
        # Actual A1 issuer independently checks exact reviewed scope/1000 U and TTL.
        try:
            parsed=json.loads(ticket,object_pairs_hook=unique)
            if (self.role!=role or role!="independent_release" or public_key_pin!=self.public_pin or
                    parsed["schema"]!="C11_PAPER_FRESH_EPOCH_RELEASE_V1" or parsed["operation"]!=PURPOSE or
                    parsed["issuer"]!=hashlib.sha256(bytes.fromhex(self.public_pin)).hexdigest() or
                    canonical(parsed)!=ticket):
                raise ValueError(DENY)
        except (ValueError,TypeError,KeyError,RecursionError):
            raise PermissionError(DENY) from None
        return self._sign(ticket)

    def sign_current_wire(self, body, *, load_exact_protected_wire):
        # The trusted owner derives expected bytes from independently reviewed live policy;
        # this is never a body-supplied allowlist or general-purpose signing endpoint.
        if self.role!="current_policy" or not callable(load_exact_protected_wire):
            raise PermissionError(DENY)
        expected=load_exact_protected_wire()
        if type(expected) is not bytes or not expected or body!=expected:
            raise PermissionError(DENY)
        return self._sign(body)
