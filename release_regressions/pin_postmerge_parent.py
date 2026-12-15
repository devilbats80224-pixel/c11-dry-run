"""Bind a post-merge paper release to the independently verified predecessor."""
import argparse
import ast
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def _load_stage_pins(stage_text):
    pins = {}
    for stmt in ast.parse(stage_text).body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
            raise ValueError("C11_INVALID_STAGE_PINS")
        key = stmt.targets[0].id
        if key in pins:
            raise ValueError("C11_DUPLICATE_STAGE_PIN")
        pins[key] = ast.literal_eval(stmt.value)
    return pins


def bind_scope(stage_text, scope, observed_parent):
    if not IMAGE.fullmatch(observed_parent):
        raise ValueError("C11_INVALID_OBSERVED_DB_OWNER_IMAGE")
    pins = _load_stage_pins(stage_text)
    auth = pins.get("AUTH_SHA")
    if not isinstance(auth, str) or not DIGEST.fullmatch(auth) or not compare_digest(sha256(scope).hexdigest(), auth):
        raise ValueError("C11_POSTMERGE_APPROVAL_PIN_MISMATCH")
    data = json.loads(scope)
    if (not isinstance(data, dict) or data.get("parent_image") != observed_parent
            or data.get("candidate_release_manifest") != pins.get("RUNTIME_SHA")
            or data.get("seed_catalog_sha") != pins.get("CATALOG_SHA")
            or data.get("no_real_orders") is not True or data.get("no_oi_change") is not True):
        raise ValueError("C11_POSTMERGE_REVIEWED_PARENT_OR_SCOPE_MISMATCH")
    if pins.get("RELEASE_PARENT_IMAGE") not in (None, observed_parent):
        raise ValueError("C11_STAGE_PARENT_ALREADY_PINNED")
    pins["RELEASE_PARENT_IMAGE"] = observed_parent
    return "".join(f"{key}={value!r}\n" for key, value in pins.items())


def bind_standing_stage(stage_text, trust_bytes, *, enrolled_digest):
    """Plan an immutable final overlay from separately enrolled public trust.

    No signature is produced, no runtime is built, and no file is modified.
    This must not be fed the release candidate's own chosen trust digest.
    """
    error = "C11_STANDING_STAGE_UNVERIFIED"
    if (type(enrolled_digest) is not str or not DIGEST.fullmatch(enrolled_digest)
            or type(trust_bytes) is not bytes or not 1 <= len(trust_bytes) <= 1024
            or not compare_digest(sha256(trust_bytes).hexdigest(), enrolled_digest)):
        raise ValueError(error)
    try:
        trust = json.loads(trust_bytes)
        pins = _load_stage_pins(stage_text)
    except (ValueError, SyntaxError, TypeError, UnicodeError) as exc:
        raise ValueError(error) from exc
    if (type(trust) is not dict or set(trust) != {
            'schema','ledger_digest','scope_digest','release_public_key','policy_public_key'}
            or trust['schema'] != 'C11_STANDING_ENTRY_TRUST_V1'
            or json.dumps(trust,sort_keys=True,separators=(',',':')).encode('ascii') != trust_bytes
            or any(type(trust[k]) is not str or not DIGEST.fullmatch(trust[k])
                   for k in ('ledger_digest','scope_digest'))
            or any(type(trust[k]) is not str or not re.fullmatch(r'(?:[0-9a-f]{64}|04[0-9a-f]{128})',trust[k])
                   for k in ('release_public_key','policy_public_key'))
            or trust['release_public_key']==trust['policy_public_key']
            or 'AUTH_SHA' not in pins or pins['AUTH_SHA'] is not None
            or 'STANDING_ENTRY_REQUIRED' in pins or 'STANDING_TRUST_SHA' in pins
            or any(type(pins.get(k)) is not str or not DIGEST.fullmatch(pins[k])
                   for k in ('RUNTIME_SHA','CATALOG_SHA'))):
        raise ValueError(error)
    pins['STANDING_ENTRY_REQUIRED'] = True
    pins['STANDING_TRUST_SHA'] = enrolled_digest
    return "".join(f"{key}={value!r}\n" for key,value in pins.items())


def standing_overlay_files(observed_base_config, approved_base_config, stage_bytes,
                           trust_bytes, *, enrolled_digest, verified_local_alias):
    """Build-context bytes only, for a final image derived from a verified local base.

    The previous package/tree/OCI manifest verification remains mandatory.
    The two config IDs are the current Docker image ID and the independently
    verified digest of its config, not a tag and not the OCI manifest digest.
    The Docker builder needs a local alias: callers must reserve an unused alias
    and verify its config ID both before and after the build. The same reviewed
    OCI evidence and final effective-launch checks remain mandatory.
    """
    if (type(observed_base_config) is not str or not IMAGE.fullmatch(observed_base_config)
            or observed_base_config != approved_base_config
            or type(verified_local_alias) is not str
            or not re.fullmatch(r'c11-reviewed-overlay:'+observed_base_config[7:19]+r'-[0-9a-f]{16}',
                                verified_local_alias)
            or type(stage_bytes) is not bytes or not 1 <= len(stage_bytes) <= 8192):
        raise ValueError('C11_STANDING_STAGE_IMAGE_UNVERIFIED')
    stage = bind_standing_stage(stage_bytes.decode('ascii'), trust_bytes,
                                enrolled_digest=enrolled_digest)
    dockerfile = (
        f'FROM {verified_local_alias}\n'
        'COPY --chown=0:0 --chmod=0444 stage_pin.py /opt/c11_owned_modules/stage_pin.py\n'
        'COPY --chown=0:0 --chmod=0444 standing_public_trust.json /opt/c11_owned_modules/standing_public_trust.json\n'
    )
    return {'Dockerfile': dockerfile.encode(), 'stage_pin.py': stage.encode(),
            'standing_public_trust.json': trust_bytes}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage_pin", type=Path)
    p.add_argument("scope", type=Path)
    p.add_argument("verified_parent")
    a = p.parse_args()
    content = bind_scope(a.stage_pin.read_text(), a.scope.read_bytes(), a.verified_parent)
    with NamedTemporaryFile(dir=a.stage_pin.parent, prefix=".parent-pin-", delete=False) as out:
        temporary = Path(out.name)
        out.write(content.encode())
    try:
        os.replace(temporary, a.stage_pin)
    finally:
        temporary.unlink(missing_ok=True)
    print("C11_POSTMERGE_REVIEWED_PARENT_PINNED")


if __name__ == "__main__":
    main()


def fresh_overlay_files(observed_base_config, approved_base_config, stage_bytes, trust_bytes, *,
                        enrolled_digest, verified_local_alias, expected):
    """Return only an independently pinned fresh public-trust OCI overlay."""
    error='C11_FRESH_STAGE_IMAGE_UNVERIFIED'
    try:
        pins=_load_stage_pins(stage_bytes.decode('ascii'))
        trust=json.loads(trust_bytes)
        names=trust['history_quarantine']
        valid=(type(observed_base_config) is str and IMAGE.fullmatch(observed_base_config)
               and observed_base_config==approved_base_config
               and re.fullmatch(r'c11-reviewed-overlay:'+observed_base_config[7:19]+r'-[a-f0-9]{16}',verified_local_alias)
               and type(stage_bytes) is bytes and 0<len(stage_bytes)<=8192
               and type(trust_bytes) is bytes and 0<len(trust_bytes)<=1024
               and sha256(trust_bytes).hexdigest()==enrolled_digest
               and json.dumps(trust,sort_keys=True,separators=(',',':')).encode('ascii')==trust_bytes
               and set(trust)=={'schema','release_public_key','policy_public_key','history_quarantine'}
               and trust['schema']=='C11_FRESH_DETACHED_TRUST_V1'
               and all(type(trust[k]) is str and re.fullmatch(r'(?:[a-f0-9]{64}|04[a-f0-9]{128})',trust[k])
                       for k in ('release_public_key','policy_public_key'))
               and trust['release_public_key']!=trust['policy_public_key']
               and type(names) is list and all(type(v) is str and bool(v) for v in names)
               and len(set(names))==len(names)
               and 'AUTH_SHA' in pins and pins['AUTH_SHA'] is None
               and not ({'DOCKER_PAPER_HANDOFF_SHA','STANDING_ENTRY_REQUIRED','STANDING_TRUST_SHA',
                         'FRESH_TRUST_SHA'}&set(pins))
               and all(type(pins.get(k)) is str and DIGEST.fullmatch(pins[k])
                       for k in ('RUNTIME_SHA','CATALOG_SHA'))
               and (pins['RUNTIME_SHA'],pins['CATALOG_SHA'])==
                   (expected['candidate_runtime'],expected['catalog_digest']))
    except (ValueError,TypeError,AttributeError,KeyError,SyntaxError,UnicodeError) as exc:
        raise ValueError(error) from exc
    if not valid:
        raise ValueError(error)
    pins['FRESH_TRUST_SHA']=enrolled_digest
    stage=''.join(f'{k}={v!r}\n' for k,v in pins.items())
    dockerfile=(f'FROM {verified_local_alias}\n'
                'COPY --chown=0:0 --chmod=0444 stage_pin.py /opt/c11_owned_modules/stage_pin.py\n'
                'COPY --chown=0:0 --chmod=0444 fresh_public_trust.json /opt/c11_owned_modules/fresh_public_trust.json\n')
    return {'Dockerfile':dockerfile.encode('ascii'),'stage_pin.py':stage.encode('ascii'),
            'fresh_public_trust.json':trust_bytes}
