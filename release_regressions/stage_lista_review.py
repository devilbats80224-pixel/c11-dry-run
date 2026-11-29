"""Prepare bytes for a separately guarded, prospective LISTA paper candidate.

This function does not authorize startup, arm a nonce, touch a ledger, build
or start a container, or change the rollback scope.
"""
import ast
import json
import re
from hashlib import sha256


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def stage_candidate(stage_text, approved_scope, official_proof, *, checked_at):
    pins = {}
    for node in ast.parse(stage_text).body:
        if (not isinstance(node, ast.Assign) or len(node.targets) != 1
                or not isinstance(node.targets[0], ast.Name) or node.targets[0].id in pins):
            raise ValueError('C11_LISTA_STAGE_PIN_FORMAT')
        pins[node.targets[0].id] = ast.literal_eval(node.value)
    raw_scope = json.loads(approved_scope)
    if (pins.get('LISTA_HISTORY_REVIEW_SHA') is not None
            or pins.get('AUTH_SHA') != sha256(approved_scope).hexdigest()
            or raw_scope.get('schema') != 'C11_COMPATIBLE_SEVEN_PAPER_OPG_PRIOR_ROLL_FORWARD_V1'
            or raw_scope.get('quarantined') != ['AIOTUSDT','LISTAUSDT']
            or raw_scope.get('no_real_orders') is not True or raw_scope.get('no_oi_change') is not True
            or pins.get('HISTORY_PREP_ENABLED') is not True
            or pins.get('RUNTIME_SHA') != raw_scope.get('candidate_release_manifest')
            or pins.get('CATALOG_SHA') != raw_scope.get('seed_catalog_sha')
            or not re.fullmatch(r'Sentinel_[0-9a-f]{32}', raw_scope.get('verified_owner_event',''))):
        raise ValueError('C11_LISTA_STAGE_ORIGINAL_SCOPE')
    evidence = json.loads(official_proof)
    matches = [r for r in evidence['cases']
               if (r['open_ms'],r['end_ms']) == (1795446900000,1795447800000)]
    if (len(matches) != 1 or
            evidence['raw_trade_sha256'] != '63583624b762adddfad47ec14e26fc0b9c368433ae0888613a990c99bc9056a0'
            or evidence['archive_15m_sha256'] != '496076166219db353ac267438509e280fbf491c1878e2b8ca178b33ff803a15c'):
        raise ValueError('C11_LISTA_STAGE_EXACT_ARCHIVE_DIGESTS')
    row = matches[0]
    if (row['last_trade_ms'], row['rows'], row['original_observed_close'],
        row['trade_close'], row['archive_close'], row['matches']) != (
        1795447799960,8728,'0.08686','0.08689','0.0868900',True):
        raise ValueError('C11_LISTA_STAGE_ARCHIVE_PROOF')
    if (type(checked_at) is not int or type(raw_scope['reviewed_from_ms']) is not int
            or not row['end_ms'] <= checked_at <= raw_scope['reviewed_from_ms']):
        raise ValueError('C11_LISTA_STAGE_EVIDENCE_CLOCK')
    receipt = encode(dict(
        schema='C11_LISTA_OFFICIAL_TRADE_HISTORY_REVIEW_V1', symbol='LISTAUSDT',
        start_ms=row['open_ms'], end_ms=row['end_ms'], trade_archive_sha=evidence['raw_trade_sha256'],
        quarter_archive_sha=evidence['archive_15m_sha256'], observed_close=row['original_observed_close'],
        trade_close=row['trade_close'], archive_close=row['archive_close'],
        last_trade_ms=row['last_trade_ms'], trade_count=row['rows'], reviewed_at_ms=checked_at,
        runtime_sha=raw_scope['candidate_release_manifest'], owner_event=raw_scope['verified_owner_event']))
    pin = sha256(receipt).hexdigest()
    raw_scope.update(schema='C11_PAPER_LISTA_REVIEWED_HISTORY_V1',
                     quarantined=['AIOTUSDT'], lista_review_sha=pin)
    scope = encode(raw_scope)
    pins.update(AUTH_SHA=sha256(scope).hexdigest(),LISTA_HISTORY_REVIEW_SHA=pin)
    return ''.join(f'{k}={v!r}\n' for k,v in pins.items()),scope,receipt


def candidate_recipe(recipe):
    """Extend the existing reviewed thin Docker layer, never substitute its entry."""
    anchor = 'COPY --chown=0:0 fresh_owner_scope.json stage_pin.py /opt/c11_owned_modules/\n'
    if (recipe.count(anchor) != 1 or 'lista-review.json' in recipe
            or not re.search(r'(?m)^FROM sha256:[0-9a-f]{64}$', recipe)
            or not re.search(r'(?m)^USER 0:0$', recipe)):
        raise ValueError('C11_LISTA_STAGE_DOCKER_RECIPE')
    return recipe.replace(anchor, anchor +
        'COPY --chown=0:0 lista-review.json /opt/c11-owned-revision/lista-review.json\n'
        'RUN chmod 0444 /opt/c11-owned-revision/lista-review.json\n')


def main():
    from argparse import ArgumentParser
    from pathlib import Path
    p = ArgumentParser(description=__doc__)
    p.add_argument('legacy_candidate', type=Path)
    p.add_argument('official_proof', type=Path)
    p.add_argument('destination', type=Path)
    p.add_argument('--checked-at', type=int, required=True)
    a = p.parse_args()
    source = a.legacy_candidate
    recipe = candidate_recipe((source/'Dockerfile').read_text())
    pins, scope, immutable = stage_candidate((source/'stage_pin.py').read_text(),
        (source/'fresh_owner_scope.json').read_bytes(),a.official_proof.read_bytes(),
        checked_at=a.checked_at)
    a.destination.mkdir(mode=0o700, exist_ok=False)
    (a.destination/'Dockerfile').write_text(recipe)
    (a.destination/'stage_pin.py').write_text(pins)
    (a.destination/'fresh_owner_scope.json').write_bytes(scope)
    (a.destination/'lista-review.json').write_bytes(immutable)
    print('C11_LISTA_PROSPECTIVE_CANDIDATE_CONTEXT_READY_NOT_ACTIVATED')


if __name__ == '__main__':
    main()
