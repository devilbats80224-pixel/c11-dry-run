"""Read the immutable LISTA-only prospective review before opening paper state."""
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import json

from authorization_boundary import LISTA_REVIEW
from binding import load
from cold_archive_release import read_bounded

ROOT = Path('/opt/c11-owned-revision')
START = 1795446900000
END = 1795447800000
TRADE_PIN = '63583624b762adddfad47ec14e26fc0b9c368433ae0888613a990c99bc9056a0'
ARCHIVE_PIN = '496076166219db353ac267438509e280fbf491c1878e2b8ca178b33ff803a15c'
KEYS = {'schema', 'symbol', 'start_ms', 'end_ms', 'trade_archive_sha',
        'quarter_archive_sha', 'observed_close', 'trade_close', 'archive_close',
        'last_trade_ms', 'trade_count', 'reviewed_at_ms', 'runtime_sha', 'owner_event'}


def verify_receipt(raw, digest, scope, now):
    if type(digest) is not str or not compare_digest(sha256(raw).hexdigest(), digest):
        raise ValueError('LISTA_HISTORY_REVIEW_FILE_HASH_MISMATCH')
    d = load(raw, 8192)
    if (type(d) is not dict or set(d) != KEYS or
        (d['schema'], d['symbol'], d['start_ms'], d['end_ms']) !=
        ('C11_LISTA_OFFICIAL_TRADE_HISTORY_REVIEW_V1', 'LISTAUSDT', START, END) or
        (d['trade_archive_sha'], d['quarter_archive_sha']) != (TRADE_PIN, ARCHIVE_PIN) or
        (d['observed_close'], d['trade_close'], d['archive_close']) !=
        ('0.08686', '0.08689', '0.0868900') or
        (d['last_trade_ms'], d['trade_count']) != (1795447799960, 8728) or
        type(d['reviewed_at_ms']) is not int or not END <= d['reviewed_at_ms'] <= now or
        d['runtime_sha'] != scope['candidate_release_manifest'] or
        d['owner_event'] != scope['verified_owner_event']):
        raise ValueError('LISTA_HISTORY_REVIEW_EVIDENCE_MISMATCH')
    return d


def reviewed_history_quarantine(data, now):
    scope = json.loads(data)
    if scope['schema'] == LISTA_REVIEW:
        raw = read_bounded(ROOT / 'lista-review.json', 8192, immutable=True)
        verify_receipt(raw, scope['lista_review_sha'], scope, now)
    return tuple(scope['quarantined'])
