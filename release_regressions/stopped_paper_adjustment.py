"""Atomic paper maintenance transaction; does not grant or obtain a writer lease."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory

from rehearse_paper_correction import FIELDS, HISTORICAL_ATR, KEY, moment, rehearsal

LEDGER = 'trades.c11.paper.sqlite'
JOURNAL = 'intents.sqlite'


def utc_iso(ms):
    return moment(ms).isoformat(' ', timespec='microseconds')


def identity(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('C11_STOPPED_PAPER_FILE_IDENTITY')
    return info.st_dev, info.st_ino


def copy_sqlite(path, dst):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(dst)) as target:
            src.backup(target, pages=128, sleep=0.01)


def fingerprint(path):
    """Logical hash remains unchanged by a SQLite online backup or WAL mode."""
    digest = sha256()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as reader:
        if reader.execute('PRAGMA quick_check(1)').fetchone() != ('ok',):
            raise ValueError('C11_STOPPED_PAPER_BACKUP_INTEGRITY')
        for item in reader.iterdump():
            digest.update(item.encode('utf-8')+b'\n')
    return digest.hexdigest()


def apply_stopped(root, raw_plan, plan_sha, exclusive_lease, *, reference=None):
    """Use an already authorized host exclusion lease throughout the transaction.

    The caller must prove the paper writer stopped, same bound volume and durable
    independent backup; the lease is never provided by the contents of the plan.
    This function never pauses a service, acquires a Docker mount, or sends orders.
    """
    if not isinstance(raw_plan, bytes) or not 0<len(raw_plan)<=8192 or sha256(raw_plan).hexdigest()!=plan_sha:
        raise ValueError('C11_STOPPED_PAPER_PLAN_HASH')
    plan = json.loads(raw_plan)
    if isinstance(plan, list):
        if (len(plan) != 2 or any(type(p) is not dict or p.get('cause') != HISTORICAL_ATR for p in plan)
                or any(type(p.get('trade_id')) is not int or type(p.get('pair')) is not str for p in plan)
                or len({p['trade_id'] for p in plan}) != len(plan)
                or len({p['pair'] for p in plan}) != len(plan)):
            raise ValueError('C11_STOPPED_PAPER_BATCH_INVALID')
        plans = plan
    elif type(plan) is dict:
        plans = [plan]
    else:
        raise ValueError('C11_STOPPED_PAPER_BATCH_INVALID')
    root = Path(root)
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError('C11_STOPPED_PAPER_FILE_IDENTITY')
    lp, jp = root/LEDGER, root/JOURNAL
    expect = identity(lp), identity(jp)

    def guard(held):
        if held() is not True or (identity(lp), identity(jp)) != expect:
            raise ValueError('C11_STOPPED_PAPER_EXCLUSIVE')

    with exclusive_lease() as held:
        guard(held)
        with closing(sqlite3.connect(jp.as_uri()+'?mode=rw', uri=True, timeout=0.0)) as journal:
            with closing(sqlite3.connect(lp.as_uri()+'?mode=rw', uri=True, timeout=0.0)) as ledger:
                ledger.execute('PRAGMA synchronous=FULL')
                journal.execute('BEGIN IMMEDIATE')
                ledger.execute('BEGIN IMMEDIATE')
                with TemporaryDirectory(dir=Path("/tmp").resolve()) as folder:
                    tmp = Path(folder)
                    copy_sqlite(jp, tmp/JOURNAL)
                    copy_sqlite(lp, tmp/LEDGER)
                    before = tuple(fingerprint(tmp/name) for name in (LEDGER, JOURNAL))
                    results = [rehearsal(tmp, row) for row in plans]
                    guard(held)
                    if all(result == 'already-exact' for result in results):
                        return 'already-exact'
                    if reference is not None and before != reference:
                        raise ValueError('C11_STOPPED_PAPER_BACKUP_DIVERGED')
                    if any(result != 'adjusted-clone' for result in results):
                        raise ValueError('C11_STOPPED_PAPER_BAD_CLONE_RESULT')
                    with closing(sqlite3.connect(tmp/LEDGER)) as evaluated:
                        ledger.row_factory = evaluated.row_factory = sqlite3.Row
                        for plan in plans:
                            key = plan['trade_id'], plan['pair']
                            select = 'SELECT * FROM trades WHERE id=? AND pair=?'
                            old = ledger.execute(select, key).fetchone()
                            new = evaluated.execute(select, key).fetchone()
                            metadata = evaluated.execute(
                                'SELECT * FROM trade_custom_data WHERE ft_trade_id=? AND cd_key=?',
                                (key[0], KEY)).fetchone()
                            doc = json.loads(metadata['cd_value'])
                            if (any(k not in FIELDS and old[k] != new[k] for k in old.keys())
                                    or doc['before'] != {k:old[k] for k in FIELDS}):
                                raise ValueError('C11_STOPPED_PAPER_PREIMAGE_CHANGED')
                            ledger.execute(
                                'INSERT INTO trade_custom_data(ft_trade_id,cd_key,cd_type,cd_value,created_at) VALUES(?,?,?,?,?)',
                                tuple(metadata[k] for k in ('ft_trade_id','cd_key','cd_type','cd_value','created_at')))
                            if ledger.execute('UPDATE trades SET '+','.join(f'{c}=?' for c in FIELDS)
                                              +' WHERE id=? AND pair=? AND is_open=1',
                                              tuple(new[k] for k in FIELDS)+key).rowcount != 1:
                                raise ValueError('C11_STOPPED_PAPER_PREIMAGE_CHANGED')
                    if ledger.execute('PRAGMA quick_check').fetchall()[0][0] != 'ok':
                        raise ValueError('C11_STOPPED_PAPER_INTEGRITY')
                    guard(held)
                    ledger.commit()
                    return 'applied-to-stopped-paper'
