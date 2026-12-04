"""Plan replay reuse, without granting success or trusting an Actions cache.

Only reviewed, isolated, deterministic history scopes use this path. The
caller supplies current measured input pins and an independent origin
verifier for the actual prior artifact and workflow. Replaying a wallet,
deployment rehearsal, or network test is outside this planner's scope.
"""
from hashlib import sha256
import json
import re

REPO="devilbats80224-pixel/c11-dry-run"
WORKFLOW=".github/workflows/c11-ci.yml"
MATERIAL={'image','engine','runner','schema','fixture','roster','partition'}
RECEIPT={'fingerprint','snapshot_sha256','source_commit','repo','workflow','ref',
         'runner','conclusion','run_id','attempt'}
HASH=re.compile('[a-f0-9]{64}')
SHA=re.compile('[a-f0-9]{40}')
IMAGE=re.compile('sha256:[a-f0-9]{64}')


def valid(pattern,s):
    return type(s) is str and pattern.fullmatch(s) is not None


def fingerprint(material):
    if (type(material) is not dict or set(material)!=MATERIAL
            or not valid(IMAGE,material['image'])
            or any(not valid(HASH,material[k]) for k in MATERIAL-{'image'})):
        raise ValueError("C11_REUSE_MATERIAL_SCOPE_NOT_CLOSED")
    raw=json.dumps(material,sort_keys=True,separators=(',',':')).encode('ascii')
    return sha256(b'C11_MODEL_HISTORY_REUSE_V1\0'+raw).hexdigest()


def decision(material, prior, verify_origin):
    try:
        token=fingerprint(material)
    except ValueError:
        return 'MATERIAL_SCOPE_UNKNOWN'
    if prior is None:
        return 'NO_RECEIPT'
    if type(prior) is not tuple or len(prior)!=2:
        return 'INVALID_RECEIPT'
    record, outcomes=prior
    if (type(record) is not dict or set(record)!=RECEIPT
            or record['repo']!=REPO or record['workflow']!=WORKFLOW or record['ref']!='refs/heads/main'
            or record['runner']!='github-hosted' or record['conclusion']!='success'
            or any(type(record[k]) is not int or record[k]<=0 for k in ('run_id','attempt'))
            or not valid(SHA,record['source_commit']) or not valid(HASH,record['fingerprint'])
            or not valid(HASH,record['snapshot_sha256'])):
        return 'INVALID_RECEIPT'
    if record['fingerprint']!=token:
        return 'MATERIAL_INPUT_CHANGED'
    if type(outcomes) is not bytes or not outcomes or sha256(outcomes).hexdigest()!=record['snapshot_sha256']:
        return 'SNAPSHOT_BYTES_CHANGED'
    # A caller must authenticate that the protected runner produced *these
    # bytes* and this complete tuple. Result equality alone never supplies this.
    try:
        if verify_origin(record.copy()) is not True:
            return 'ORIGIN_NOT_VERIFIED'
    except (OSError,ValueError,TypeError,KeyError):
        return 'ORIGIN_NOT_VERIFIED'
    return 'REUSE_EXACT_PROOF'


def select(materials, prior_by_partition, *, verify_origin):
    return {name:decision(material,prior_by_partition.get(name),verify_origin)
            for name,material in materials.items()}
