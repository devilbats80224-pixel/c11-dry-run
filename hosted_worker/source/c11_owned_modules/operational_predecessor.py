"""Pure receipt checks for planning an operational paper successor.

Not an activation or authority issuer. An installed root supervisor must
supply authenticated_sha, a verified frozen/read-only observer result, and
hold the real writer fence through compare-and-consume and process handoff.
Neither public input nor a running worker can attest those facts.
"""
import hashlib
import json
import re

PURPOSE = 'C11_SAME_PAPER_EPOCH_OPERATIONAL_PREDECESSOR_V1'
COUNTERS = frozenset(('holders', 'pending_orders', 'pending_intents', 'unknown_intents'))
FILES = ('volume', 'ledger', 'writer', 'archive')
DIGESTS = ('backup_sha', 'held_sha', 'rollback_sha', 'predecessor')
SCOPE = frozenset(('installation','epoch','old_image','new_image',*FILES,*DIGESTS))


class Refused(ValueError):
    pass


def require(test):
    if not test:
        raise Refused('C11_OPERATIONAL_PREDECESSOR_NOT_PROVEN')


def unique_mapping(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result)
        result[k] = v
    return result


def hex_id(value, width, prefix=''):
    return type(value) is str and re.fullmatch(prefix + '[a-f0-9]{%d}' % width, value) is not None


def accept(blob, *, authenticated_sha, expected, readback, writer_fence_held,
           sequence_floor, now_ms):
    """Check a root-authenticated receipt against independently verified facts.

    Success returns the sequence to be consumed by the owning supervisor,
    not permission to launch, and changes no durable state.
    """
    require(type(blob) is bytes and 0 < len(blob) <= 5000 and
            hex_id(authenticated_sha, 64) and hashlib.sha256(blob).hexdigest() == authenticated_sha and
            writer_fence_held is True and type(sequence_floor) is int and sequence_floor >= 0 and
            type(now_ms) is int and now_ms > 0)
    try:
        row = json.loads(blob.decode('utf-8'), object_pairs_hook=unique_mapping)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Refused('C11_OPERATIONAL_PREDECESSOR_NOT_PROVEN') from exc
    require(type(expected) is dict and set(expected)==SCOPE and
            type(readback) is dict and set(readback)==SCOPE|COUNTERS|{'held_count'} and
            type(row) is dict and set(row)==SCOPE|{'purpose','sequence','issued_ms','expires_ms'} and
            row['purpose']==PURPOSE and
            type(row['sequence']) is int and row['sequence']==sequence_floor+1 and
            type(row['issued_ms']) is int and type(row['expires_ms']) is int and
            0 < row['issued_ms'] <= now_ms < row['expires_ms'] <= row['issued_ms']+120_000)
    for scope in (expected, readback, row):
        require(all(hex_id(scope[k], 32) for k in ('installation','epoch')) and
                all(hex_id(scope[k], 64, 'sha256:') for k in ('old_image','new_image')) and
                scope['old_image']!=scope['new_image'] and all(hex_id(scope[k],64) for k in DIGESTS))
        require(all(type(scope[k]) is list and len(scope[k])==2 and
                    all(type(n) is int and n>0 for n in scope[k]) for k in FILES))
        require(len({tuple(scope[k]) for k in FILES})==len(FILES) and
                all(scope[k][0]==scope['volume'][0] for k in FILES))
    require(all(row[k]==expected[k]==readback[k] for k in SCOPE) and
            all(type(readback[k]) is int and readback[k]==0 for k in COUNTERS) and
            type(readback['held_count']) is int and readback['held_count']==1)
    return row['sequence']


def _claim_once(directory_fd, *, owner, epoch, sequence, receipt_sha):
    """Append an irreversible reservation; partial writes refuse future retry."""
    import os
    import stat
    info = os.fstat(directory_fd)
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==owner and
            stat.S_IMODE(info.st_mode)==0o700 and
            hex_id(epoch,32) and type(sequence) is int and sequence>0 and hex_id(receipt_sha,64))
    name = f'{epoch}.{sequence}.consumed'
    try:
        fd = os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory_fd)
    except OSError as exc:
        raise Refused('C11_OPERATIONAL_PREDECESSOR_CLAIM_REFUSED') from exc
    try:
        data=(receipt_sha+'\n').encode('ascii')
        require(os.write(fd,data)==len(data))
        os.fsync(fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)


def native_pending(trades, journal):
    """Aggregate known native tables, refusing even one unknown state.

    The caller owns read-only transactions on the canonical named files
    and holds the same exclusive writer fence for both snapshots.
    """
    import sqlite3
    try:
        held, bad_trades = trades.execute(
            'SELECT COUNT(CASE WHEN is_open=1 THEN 1 END),'
            "COUNT(CASE WHEN typeof(is_open)!='integer' OR is_open NOT IN (0,1) THEN 1 END) FROM trades"
        ).fetchone()
        opened, bad_orders = trades.execute(
            'SELECT COUNT(CASE WHEN ft_is_open=1 THEN 1 END),'
            "COUNT(CASE WHEN typeof(ft_is_open)!='integer' OR ft_is_open NOT IN (0,1) THEN 1 END) FROM orders"
        ).fetchone()
        n, unknown = journal.execute(
            "SELECT COUNT(CASE WHEN ref IS NULL OR ref='' THEN 1 END),"
            "COUNT(CASE WHEN kind IS NULL OR kind NOT IN ('entry','trim') OR"
            " (ref IS NOT NULL AND typeof(ref)!='text') THEN 1 END) FROM intents"
        ).fetchone()
        precommit, = journal.execute('SELECT COUNT(*) FROM c11_paper_buy_precommit').fetchone()
        pending_exit, = journal.execute(
            "SELECT COUNT(*) FROM c11_route_exit WHERE ref IS NULL OR ref='' OR typeof(ref)!='text'"
        ).fetchone()
    except sqlite3.Error as exc:
        raise Refused('C11_OPERATIONAL_PREDECESSOR_NATIVE_SCHEMA_REFUSED') from exc
    return dict(held_count=held, pending_orders=opened,
                pending_intents=n+precommit+pending_exit, unknown_intents=unknown+bad_trades+bad_orders)
