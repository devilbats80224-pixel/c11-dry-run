"""Exact approved checkpoint must load from disk or fail closed."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

from causal_bars import QUARTER
from cold_archive_release import INDEX, ROOT, installed_sources, record
from cold_prefix import derive
from prepared_cold_checkpoint import NAME, decode

NOW = 1795773600000
SYMBOL = 'JCTUSDT'
PATH = Path('/opt/c11_owned_modules/release_stage_runtime.json')

def run():
    m = json.loads(PATH.read_bytes())
    source = installed_sources(m, NOW, verify_content=True)[SYMBOL]
    assert source.prepared_sha256, 'reviewed source lacks a prepared checkpoint pin'
    raw = (source.directory/NAME).read_bytes()
    with patch('cold_prefix.derive_records', side_effect=AssertionError('listing-origin replay')):
        a=derive(SYMBOL,source,lambda:NOW,Event())
        assert a.rpd.next_open==source.cutoff and len(a.quarters)==260
        for mutation in (
            replace(source,prepared_sha256='f'*64),
            replace(source,directory=source.directory/'missing'),
            replace(source,cutoff=source.cutoff+QUARTER),
            replace(source,review_expires_ms=NOW),
            replace(source,reviewed_at_ms=a.rpd.observed-1),
        ):
            try:
                derive(SYMBOL,mutation,lambda:NOW,Event())
            except (OSError,ValueError):
                continue
            raise AssertionError('bad prepared checkpoint accepted')
    body=json.loads(raw)
    body['archive_manifest_sha']='a'*64
    switched=json.dumps(body).encode()
    try:
        decode(switched,symbol=SYMBOL,source=replace(source,prepared_sha256=sha256(switched).hexdigest()),now=NOW)
    except ValueError:
        pass
    else:
        raise AssertionError('checkpoint detached from reviewed source')
    expiry = source.review_expires_ms
    live = installed_sources(m,expiry-1,verify_content=True)
    assert live.get(SYMBOL)==source, 'C11_COLD_CATALOG_SOURCE_RETIRED_EARLY'
    expired = installed_sources(m,expiry,verify_content=True)
    assert expired=={name:item for name,item in live.items() if item.review_expires_ms>expiry}, (
        'C11_COLD_CATALOG_EXPIRED_SOURCE_REMAINED_ACTIONABLE', len(expired))
    raw_index = (ROOT/INDEX).read_bytes()
    try:
        installed_sources({'files':{str(ROOT/INDEX):'f'*64}},expiry,verify_content=True)
    except ValueError as exc:
        assert str(exc)=='C11_COLD_CATALOG_PIN'
    else:
        raise AssertionError('expired catalogue digest mismatch accepted')
    forged = json.loads(raw_index)
    forbidden = forged['sources'][SYMBOL]
    forbidden['use_until_ms'] = forbidden['reviewed_at_ms']
    encoded = json.dumps(forged).encode()
    try:
        record(encoded,sha256(encoded).hexdigest(),expiry,allow_expired=True)
    except ValueError as exc:
        assert str(exc)=='C11_COLD_SOURCE_CLOCK'
    else:
        raise AssertionError('invalid expired clock chronology accepted')
    print('C11_COLD_CATALOG_EXPIRES_WITHOUT_STARTUP_FAILURE_OR_REAUTHORIZATION')
    print('C11_REVIEWED_PREPARED_CHECKPOINT_OLD_ARCHIVE_NOT_OPENED')

if __name__=='__main__':
    run()
