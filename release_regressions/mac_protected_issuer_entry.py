"""Connect the enrolled signer to a protected, independently verified release record.

No network client, workspace script, Docker command, request path or credential is
executed here. The installed evidence verifier, a separate component, is the
only authorized producer of the protected release record.
"""
from hashlib import sha256
import json
import os
import re
import sys
import time

from independent_release_review import digest, prepare_review
from launcher_policy_relay import (
    _assert_darwin_no_extended_acl, _make_native_signature_checker,
    _read_protected_bytes, _read_protected_policy, frame,
)
from mac_policy_boot import _BASE, _VERIFIER, read_boot_enrollment, verify_enrolled_capabilities
from mac_release_issuance import installed_native_transaction, issue_requested_release


def read_review_record(root, commit, *, owner_uid, check_acl, clock_ms):
    if type(commit) is not str or not re.fullmatch('[a-f0-9]{40}', commit):
        raise ValueError('C11_HOST_ISSUER_BAD_RELEASE_ID')
    try:
        raw = _read_protected_bytes(root, _BASE+('release-evidence.json',),
                                   owner_uid, check_acl, limit=16_384)
    except FileNotFoundError:
        raise PermissionError('C11_HOST_ISSUER_VERIFIED_EVIDENCE_MISSING') from None
    row = json.loads(raw)
    if (type(row) is not dict or frame(row) != raw
            or set(row) != {'schema','commit','expires_ms','ci_digest','evidence'}
            or row['schema'] != 'C11_PROTECTED_RELEASE_EVIDENCE_V1'
            or row['commit'] != commit
            or type(row['evidence']) is not dict
            or type(row['evidence'].get('ci')) is not dict
            or row['evidence']['ci'].get('merged') != commit
            or row['ci_digest'] != digest(row['evidence']['ci'])):
        raise PermissionError('C11_HOST_ISSUER_VERIFIED_EVIDENCE_MISMATCH')
    current = clock_ms()
    checked = row['evidence'].get('finish_checks_ms')
    expiry = row['expires_ms']
    if not (type(current) is int and type(checked) is int and type(expiry) is int
            and 0 <= checked <= current < expiry <= checked+900_000):
        raise PermissionError('C11_HOST_ISSUER_VERIFIED_EVIDENCE_EXPIRED')
    return row


def prepare_protected_review(commit, *, read_independent_evidence, read_policy,
                             verify_github_artifact, clock_ms):
    """Build only a proposed record after running the actual independent proof.

    The caller must be the reviewed producer, not an untrusted socket peer.
    This function has no access to the signing key and never installs a file.
    """
    from copy import deepcopy

    denied = 'C11_HOST_ISSUER_INDEPENDENT_EVIDENCE_REFUSED'
    if type(commit) is not str or not re.fullmatch('[a-f0-9]{40}', commit):
        raise PermissionError(denied)
    evidence = deepcopy(read_independent_evidence(commit))
    policy = deepcopy(read_policy())
    if (type(evidence) is not dict or set(evidence) != {
        'ci','backup','current','rollback','parent','native_image','candidate_runtime',
        'catalog_digest','owner_policy_since_ms','finish_checks_ms',
    } or type(evidence['ci']) is not dict or evidence['ci'].get('merged') != commit):
        raise PermissionError(denied)
    prepare_review(**{k:deepcopy(v) for k,v in evidence.items()
                      if k not in ('finish_checks_ms','owner_policy_since_ms')},
                   policy=policy,verify_artifact=verify_github_artifact)
    now = clock_ms()
    approved = evidence['owner_policy_since_ms']
    checked = evidence['finish_checks_ms']
    if not (type(now) is int and type(approved) is int and type(checked) is int
            and 0 <= approved <= checked <= now < checked+900_000
            and read_independent_evidence(commit) == evidence and read_policy() == policy):
        raise PermissionError(denied)
    return frame(dict(schema='C11_PROTECTED_RELEASE_EVIDENCE_V1',commit=commit,
                      ci_digest=digest(evidence['ci']),evidence=evidence,
                      expires_ms=checked+900_000))


def signed_stage_has_expired(raw, *, release_key, verify_ticket, now_ms):
    """An authentic expired ticket can be replaced but can never be used again."""
    try:
        doc = json.loads(raw)
        if (type(raw) is not bytes or len(raw)>18_000 or type(doc) is not dict
                or frame(doc) != raw or set(doc) != {'schema','ticket','signature','expected'}
                or doc['schema'] != 'C11_MAC_STAGED_RELEASE_V1'
                or type(doc['ticket']) is not str or type(doc['signature']) is not str
                or not re.fullmatch(r'(?:[0-9a-f]{2}){1,8192}',doc['ticket'])
                or not re.fullmatch(r'(?:[0-9a-f]{2}){8,72}',doc['signature'])):
            return False
        ticket = bytes.fromhex(doc['ticket'])
        expiry = json.loads(ticket)['expires_ms']
        if type(expiry) is not int or type(now_ms) is not int or not 0 < expiry <= now_ms:
            return False
        # Authenticate all the existing bindings with the enrolled key at its
        # last valid instant. This check never authorizes current execution.
        return verify_ticket(ticket,bytes.fromhex(doc['signature']),release_key,
                             doc['expected'],expiry-1) is True
    except (TypeError,ValueError,KeyError,UnicodeError,OSError,RecursionError):
        return False


def issue_from_installed_proof(raw, *, configured_release_signer_digest):
    """Called only inside a root-owned, reviewed bridge, never the CLI client."""
    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise PermissionError('C11_HOST_ISSUER_REQUIRES_INSTALLED_SERVICE')
    from standing_release_receipt import verify_with_signature

    acl = _assert_darwin_no_extended_acl
    root = os.open('/',os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    def clock():
        return time.time_ns()//1_000_000
    try:
        def protected(parts, cap):
            return _read_protected_bytes(root,parts,0,acl,limit=cap)

        def enrollment():
            current = read_boot_enrollment(root,acl)
            verify_enrolled_capabilities(current,protected)
            return current

        def record(commit):
            return read_review_record(root,commit,owner_uid=0,check_acl=acl,clock_ms=clock)

        def verify(ci):
            if record(ci['merged'])['ci_digest'] != digest(ci):
                raise PermissionError('C11_HOST_ISSUER_VERIFIED_EVIDENCE_CHANGED')
            return 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED'

        def verify_ticket(*args):
            def verifier(*values):
                enrolled = enrollment()
                if sha256(protected(_VERIFIER,4*1024*1024)).hexdigest()!=enrolled['verifier_sha256']:
                    return False
                return _make_native_signature_checker('/'+'/'.join(_VERIFIER))(*values)
            return verify_with_signature(*args,verify_signature=verifier)

        return issue_requested_release(raw, read_protected_evidence=lambda c:record(c)['evidence'],
            transaction=lambda op:installed_native_transaction(operation=op,
                approved_release_signer_sha256=configured_release_signer_digest,
                retire_previous=lambda old:signed_stage_has_expired(old,
                    release_key=bytes.fromhex(enrollment()['release_pin']),
                    verify_ticket=verify_ticket,now_ms=clock())),
            read_policy=lambda:_read_protected_policy(root,_BASE+('standing.json',),0,acl),
            read_enrollment=enrollment, verify_artifact=verify,
            verify_ticket=verify_ticket,clock_ms=clock)
    finally:
        os.close(root)


def serve_issuance_request(client, *, enrolled_uid, peer_ids, issue):
    """Serve one exact release identity on the dedicated local peer channel.

    The caller half-closes its write side. There is no default port, shell, or
    signer fallback. Only fixed public results are sent over the connection.
    """
    import time

    if type(enrolled_uid) is not int or enrolled_uid <= 0 or peer_ids(client)[0] != enrolled_uid:
        raise PermissionError('C11_HOST_ISSUER_PEER_DENIED')
    limit = len(b'c11-paper-main-v1:')+40
    deadline = time.monotonic()+2
    raw = bytearray()
    while len(raw) <= limit:
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            raise TimeoutError('C11_HOST_ISSUER_REQUEST_DEADLINE')
        client.settimeout(remaining)
        part = client.recv(limit+1-len(raw))
        if not part:
            break
        raw.extend(part)
    if not re.fullmatch(rb'c11-paper-main-v1:[0-9a-f]{40}', raw):
        raise ValueError('C11_HOST_ISSUER_MALFORMED_REQUEST')
    result = issue(bytes(raw))
    if (type(result) is not dict or set(result) != {'state','staged_sha256'}
            or result['state'] != 'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED'
            or type(result['staged_sha256']) is not str
            or not re.fullmatch('[a-f0-9]{64}', result['staged_sha256'])):
        raise ValueError('C11_HOST_ISSUER_RESULT_INVALID')
    client.settimeout(2)
    client.sendall(frame(result))


def request_issuance_from_local_service(commit):
    """The owner-side client asks only for an exact merged release; never signs."""
    import socket
    from launcher_policy_relay import _MAC_SOCKET_PATH, _darwin_peer_ids

    if sys.platform != 'darwin' or type(commit) is not str or not re.fullmatch('[a-f0-9]{40}',commit):
        raise ValueError('C11_HOST_ISSUER_CLIENT_RELEASE_ID_INVALID')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(_MAC_SOCKET_PATH)
        return _request_issuance(client,commit,peer_ids=_darwin_peer_ids)


def _request_issuance(client, commit, *, peer_ids):
    import socket

    if peer_ids(client)[0] != 0:
        raise PermissionError('C11_HOST_ISSUER_CLIENT_WRONG_SERVICE')
    deadline = time.monotonic()+12
    client.settimeout(2)
    client.sendall(b'c11-paper-main-v1:'+commit.encode('ascii'))
    client.shutdown(socket.SHUT_WR)
    raw=bytearray()
    while len(raw)<=256:
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError('C11_HOST_ISSUER_CLIENT_TIMEOUT')
        client.settimeout(remaining)
        part=client.recv(257-len(raw))
        if not part:
            break
        raw.extend(part)
    if not raw:
        raise PermissionError('C11_HOST_ISSUER_NO_SIGNED_STAGE_RECEIPT')
    if len(raw)>256:
        raise ValueError('C11_HOST_ISSUER_CLIENT_RESULT_INVALID')
    result=json.loads(raw)
    if (type(result) is not dict or set(result) != {'state','staged_sha256'}
            or frame(result) != bytes(raw)
            or result['state'] != 'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED'
            or type(result['staged_sha256']) is not str
            or not re.fullmatch('[0-9a-f]{64}',result['staged_sha256'])):
        raise ValueError('C11_HOST_ISSUER_CLIENT_RESULT_INVALID')
    return result
