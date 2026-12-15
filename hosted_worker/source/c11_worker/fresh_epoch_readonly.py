"""Read-only validation seam for a future explicitly authorized fresh paper epoch.

Not an authorization boundary, bootstrap, or launcher. No production caller.
The caller must independently authenticate and freshness-check the exact scope
and backup receipt, and hold the already-established sole writer lock.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from bridge_protocol import Refused, need
from startup_status import ARCHIVE, LEDGER, file_info, quiet_readonly_uri

MODE = 'FRESH_PAPER_EPOCH_V1'
LOCK = 'c11-paper.writer.lock'
SCOPE = 'C11_FRESH_EPOCH_SCOPE'
IDENTITY = 'C11_FRESH_EPOCH_IDENTITY'
OLD_SNAPSHOT = 'C11_FRESH_EPOCH_OLD_SNAPSHOT'
LEDGER_EMPTY = 'C11_FRESH_EPOCH_LEDGER_EMPTY'
OBSERVER_BINDING = 'C11_FRESH_EPOCH_OBSERVER_BINDING'
PRIOR_STATE = 'C11_FRESH_EPOCH_PRIOR_STATE'
# A new account must have no older submission, sizing, risk or native-market
# state copiable from the old writable account. Public inputs are separate.
_PRIOR_ACCOUNT_DATABASES = ('intents.sqlite', 'paper-evidence.sqlite', 'hard-stop.sqlite', 'causal-candles.sqlite')
_SQLITE_SUFFIXES = ('', '-wal', '-shm', '-journal')



def verify_fresh_epoch(root, owned_lock_fd, authenticated_scope, verified_old_receipt):
    """Check bound files only; never consume permission, write, or start service."""
    root = Path(root)
    scope = authenticated_scope
    need(scope.get('mode') == MODE and scope.get('dry_run') is True
         and type(scope.get('wallet_usdt')) is int and scope['wallet_usdt'] == 1000, SCOPE)
    need(type(verified_old_receipt) is bytes and bool(verified_old_receipt)
         and hashlib.sha256(verified_old_receipt).hexdigest() == scope.get('old_snapshot_receipt_sha'),
         OLD_SNAPSHOT)
    ledger, archive, lock = (root / name for name in (LEDGER, ARCHIVE, LOCK))

    def match_files():
        for path, key in ((ledger, 'ledger_identity'), (archive, 'archive_identity'), (lock, 'lock_identity')):
            s = file_info(path, IDENTITY)
            role = scope.get(key)
            need(type(role) is list or type(role) is tuple, IDENTITY)
            need(tuple(role) == (s.st_dev, s.st_ino), IDENTITY)
        try:
            fd = os.fstat(owned_lock_fd)
        except OSError as exc:
            raise Refused(IDENTITY) from exc
        need(os.path.samestat(fd, file_info(lock, IDENTITY)), IDENTITY)

    def check_no_prior_account_state():
        for basename in _PRIOR_ACCOUNT_DATABASES:
            for suffix in _SQLITE_SUFFIXES:
                try:
                    # lstat also sees a broken link and never follows it.
                    (root / (basename + suffix)).lstat()
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise Refused(PRIOR_STATE) from exc
                raise Refused(PRIOR_STATE)

    def query(path, sql, args, failure):
        try:
            with closing(sqlite3.connect(quiet_readonly_uri(path), uri=True, timeout=1)) as db:
                db.execute('PRAGMA query_only=ON')
                return db.execute(sql, args).fetchall()
        except sqlite3.Error as exc:
            raise Refused(failure) from exc

    match_files()
    check_no_prior_account_state()
    need(query(ledger, 'SELECT (SELECT COUNT(*) FROM trades), (SELECT COUNT(*) FROM orders)',
               (), LEDGER_EMPTY) == [(0, 0)], LEDGER_EMPTY)
    dev, inode = scope['ledger_identity']
    digest = hashlib.sha256(json.dumps(dict(file=LEDGER, device=dev, inode=inode),
                                       sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    rows = query(archive, 'SELECT binding FROM source_bucket WHERE source = ?',
                 ('native-freqtrade-paper',), OBSERVER_BINDING)
    try:
        bound = len(rows) == 1 and json.loads(rows[0][0]) == {'ledger': digest}
    except (TypeError, ValueError):
        bound = False
    need(bound and query(archive, 'SELECT COUNT(*) FROM native_position_sample', (),
                         OBSERVER_BINDING) == [(0,)], OBSERVER_BINDING)
    match_files()
    check_no_prior_account_state()
