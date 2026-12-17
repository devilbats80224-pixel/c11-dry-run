"""Independent A1 release-role adapter. No provider implementation or OS wiring."""
import hashlib,json,re
from typing import Protocol

DENY='C11_A1_RELEASE_ISSUER_REFUSED'
ROLE='independent_release'
PURPOSE='paper_only_fresh_epoch'

class ReleaseProvider(Protocol):
    def sign_release_ticket(self, ticket: bytes, *, role: str, public_key_pin: str) -> bytes: ...

def canon(x):
    return json.dumps(x,sort_keys=True,separators=(',',':')).encode('ascii')

def _dict(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs):raise PermissionError(DENY)
    return d

def _load(data):
    try:
        x=json.loads(data,object_pairs_hook=_dict)
        if type(x) is not dict or canon(x)!=data:raise PermissionError(DENY)
        return x
    except (ValueError,TypeError,RecursionError) as e:raise PermissionError(DENY) from e

def sign_reviewed_envelope(packet, *, authority, provider: ReleaseProvider, clock_ms):
    """Authority is loaded independently by the caller, not packet-derived."""
    def need(x):
        if not x:raise PermissionError(DENY)
    need(type(packet) is bytes and 0<len(packet)<=65536)
    need(type(authority) is dict and authority.keys()=={'role','release_pin','policy_pin','expected','starts_ms','expires_ms'}
         and authority['role']==ROLE)
    release,policy=authority['release_pin'],authority['policy_pin']
    need(all(type(p) is str and re.fullmatch(r'[a-f0-9]{64}',p) for p in (release,policy)) and release!=policy)
    outer=_load(packet)
    need(outer.keys()=={'schema','release_pin','expected','ticket_hex'}
         and outer['schema']=='C11_FRESH_EPOCH_ENVELOPE_PREFLIGHT_V1'
         and outer['release_pin']==release and canon(outer['expected'])==canon(authority['expected']))
    expected=outer['expected']
    fields={'scope','candidate_runtime','catalog_digest','ci_evidence','rollback_image','owner_nonce','policy_revision','policy_digest'}
    need(type(expected) is dict and expected.keys()==fields)
    scope=expected['scope']
    need(type(scope) is dict and scope.get('mode')=='FRESH_PAPER_EPOCH_V1'
         and scope.get('dry_run') is True and type(scope.get('wallet_usdt')) is int and scope['wallet_usdt']==1000)
    h=outer['ticket_hex']
    need(type(h) is str and 0<len(h)<=32768 and len(h)%2==0 and re.fullmatch(r'[a-f0-9]+',h))
    raw=bytes.fromhex(h);ticket=_load(raw)
    issued,expiry=ticket.get('issued_ms'),ticket.get('expires_ms')
    start,stop,now=authority['starts_ms'],authority['expires_ms'],clock_ms()
    need(all(type(i) is int for i in (issued,expiry,start,stop,now))
         and 0<=start<=issued<=now<expiry==min(stop,issued+120000) and stop-start<=120000)
    allowed={k:v for k,v in expected.items() if k!='scope'} | dict(schema='C11_PAPER_FRESH_EPOCH_RELEASE_V1',
       operation=PURPOSE,issuer=hashlib.sha256(bytes.fromhex(release)).hexdigest(),
       scope_digest=hashlib.sha256(canon(scope)).hexdigest(),issued_ms=issued,expires_ms=expiry)
    need(raw==canon(allowed))
    sig=provider.sign_release_ticket(raw,role=ROLE,public_key_pin=release)
    need(type(sig) is bytes and len(sig)==64)
    return sig

def bind_release_role_signer(*, load_authority, provider: ReleaseProvider, clock_ms):
    """Build the sign_release adapter used by issue_fresh_protected_ticket.

    Only a separately protected issuer/installer may supply these dependencies.
    There is deliberately no default provider, enrollment, CLI or key export.
    This does not authorize startup.
    """
    if (not callable(load_authority) or not callable(clock_ms) or
            not callable(getattr(provider,'sign_release_ticket',None))):
        raise PermissionError(DENY)

    def sign_release(packet):
        authority=load_authority()
        if authority is None:
            raise PermissionError(DENY)
        return sign_reviewed_envelope(packet,authority=authority,provider=provider,clock_ms=clock_ms)
    return sign_release
