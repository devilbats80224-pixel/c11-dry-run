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
from startup_status import ARCHIVE, LEDGER, PRESERVED, file_info, quiet_readonly_uri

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
_PRIOR_ACCOUNT_DATABASES = ('intents.sqlite', 'paper-evidence.sqlite', 'hard-stop.sqlite',
                            'docker-observer.sqlite', 'startup.c11.sqlite', *PRESERVED)
CAUSAL = 'causal-candles.sqlite'
_CAUSAL_SCHEMA = frozenset(('segment', 'retained_bootstrap_contract', 'rpd_checkpoint',
    'rpd_quarter_anchor', 'rpd_closed_sample_v2', 'feature_status', 'candle'))
_CONSTRUCTOR_CAUSAL_SCHEMA = _CAUSAL_SCHEMA | {
    'atr_er_checkpoint','atr_er_quarter_anchor','atr_er_selected_sample','atr_er_sample'}
_CONSTRUCTOR_EMPTY = {
    'intents.sqlite': {'intents','c11_paper_buy_receipt','c11_paper_buy_precommit',
                       'c11_slot_claim','c11_supplement','c11_nw5_proposal','c11_nw5_entry','c11_route_exit'},
    'hard-stop.sqlite': {'hard'},
}
# SQLite stores native index definitions without IF NOT EXISTS. These exact
# definitions are required only for the constructor-initialized shape.
_CONSTRUCTOR_INDEX = {
    'intents.sqlite': ('c11_active_slot','c11_slot_claim',
                       '23406768dd37f8627110f419a622585e73567ac4e4e5bb69cb214ddc7f8de5a2'),
    'docker-observer.sqlite': ('usd_oi_asof_idx','usd_oi_observation',
                       'e8e0deb4c170890795798f6147ec53437940d1483572cdab22f9e6d674e4f89d'),
}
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
    return verify_fresh_epoch_files(root,owned_lock_fd,scope)


def verify_fresh_epoch_files(root, owned_lock_fd, scope, *, refused_public_binding=None, constructor_continuation=False):
    """Common fresh-file checks after the caller has authenticated its scope."""
    root=Path(root)
    need(scope.get('mode')==MODE and scope.get('dry_run') is True
         and type(scope.get('wallet_usdt')) is int and scope['wallet_usdt']==1000,SCOPE)
    need(type(constructor_continuation) is bool and
         (not constructor_continuation or refused_public_binding is not None),SCOPE)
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
        for basename in (*_PRIOR_ACCOUNT_DATABASES, CAUSAL):
            skip_main = basename == CAUSAL or (
                        refused_public_binding is not None and basename == "docker-observer.sqlite") or (
                        constructor_continuation and basename in _CONSTRUCTOR_EMPTY)
            for suffix in (_SQLITE_SUFFIXES[1:] if skip_main else _SQLITE_SUFFIXES):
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

    def check_constructor_schema(path,tables):
        rows=query(path,"SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_'",
                   (),PRIOR_STATE)
        found=set()
        indexes=[]
        for typ,name,owner,definition in rows:
            if typ=="table" and owner==name:
                found.add(name)
            elif typ=="index" and type(definition) is str:
                indexes.append((name,owner,hashlib.sha256(definition.encode()).hexdigest()))
            else:
                raise Refused(PRIOR_STATE)
        exact=_CONSTRUCTOR_INDEX.get(path.name)
        need(found==set(tables) and indexes==([exact] if exact else []),PRIOR_STATE)

    def check_causal():
        path = root / CAUSAL
        if not os.path.lexists(path):
            return None
        before = file_info(path, PRIOR_STATE)
        # Native history must attest this inode. Allow the schema needed by
        # the authentic history factory, never any rows inherited from a run.
        rows = query(path, "SELECT type, name FROM sqlite_schema WHERE substr(name,1,7) != 'sqlite_'",
                     (), PRIOR_STATE)
        schema=_CONSTRUCTOR_CAUSAL_SCHEMA if constructor_continuation else _CAUSAL_SCHEMA
        need(set(rows) == {('table', name) for name in schema}, PRIOR_STATE)
        for name in sorted(schema):
            need(query(path, f'SELECT 1 FROM "{name}" LIMIT 1', (), PRIOR_STATE) == [], PRIOR_STATE)
        after = file_info(path, PRIOR_STATE)
        need(os.path.samestat(before, after), PRIOR_STATE)
        return after.st_dev, after.st_ino

    def check_refused_observer():
        if refused_public_binding is None:
            return None
        from docker_publication import QUERY_SHA, SOURCE
        path=root/"docker-observer.sqlite"
        before=file_info(path,PRIOR_STATE)
        tables=dict(query(path,"SELECT name,type FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_' AND type='table'",
                          (),PRIOR_STATE))
        need(set(tables)=={"source_bucket","openmarket","openmarket_row","binance_quantity","gaps",
                           "native_position_sample","usd_oi_page","usd_oi_observation"},PRIOR_STATE)
        binding=json.dumps({"publication":refused_public_binding,"query_sha256":QUERY_SHA},
                           sort_keys=True,separators=(",",":"))
        need(query(path,"SELECT source,binding FROM source_bucket",(),PRIOR_STATE)==[(SOURCE,binding)],PRIOR_STATE)
        allowed={"source_bucket"}
        if constructor_continuation:
            check_constructor_schema(path,tables)
            from observer_store import digest,ms
            page=query(path,"SELECT binding,generation,source_ms,first_seen_ms,expiry_ms,digest,raw FROM openmarket",
                       (),PRIOR_STATE)
            need(len(page)==1,PRIOR_STATE)
            pub,generation,source_ms,first_seen,expiry,recorded,raw=page[0]
            try:
                frame=json.loads(raw)
                rows=frame["rows"]
                need(set(frame)=={"source","query_sha256","generation","received_at","lease_until","offset","page_size","rows"}
                     and frame["source"]==SOURCE and frame["query_sha256"]==QUERY_SHA and digest(frame)==recorded
                     and pub==refused_public_binding and type(generation) is int and generation>0
                     and frame["generation"]==generation and frame["offset"]==0 and frame["page_size"]==60
                     and source_ms==ms(frame["received_at"]) and ms(frame["lease_until"])-source_ms==60000
                     and source_ms<=first_seen<expiry<=ms(frame["lease_until"])
                     and type(rows) is list and len(rows)==60,PRIOR_STATE)
                entries=query(path,"SELECT binding,generation,rank,symbol,ratio,crypto_usdt FROM openmarket_row ORDER BY rank",
                              (),PRIOR_STATE)
                need(len(entries)==60,PRIOR_STATE)
                for rank,(row,item) in enumerate(zip(rows,entries),1):
                    need(item[:5]==(pub,generation,rank,row["symbol"],row["native_oi_change_24h_raw"])
                         and type(item[5]) is int and item[5] in (0,1),PRIOR_STATE)
            except (TypeError,ValueError,KeyError,OverflowError) as exc:
                raise Refused(PRIOR_STATE) from exc
            allowed.update(("openmarket","openmarket_row"))
        for name in sorted(set(tables)-allowed):
            need(query(path,f'SELECT 1 FROM "{name}" LIMIT 1',(),PRIOR_STATE)==[],PRIOR_STATE)
        after=file_info(path,PRIOR_STATE)
        need(os.path.samestat(before,after),PRIOR_STATE)
        return after.st_dev,after.st_ino

    def check_constructor_empty():
        if not constructor_continuation:
            return ()
        snapshot=[]
        for name,tables in sorted(_CONSTRUCTOR_EMPTY.items()):
            path=root/name
            before=file_info(path,PRIOR_STATE)
            check_constructor_schema(path,tables)
            for table in sorted(tables):
                need(query(path,f'SELECT 1 FROM "{table}" LIMIT 1',(),PRIOR_STATE)==[],PRIOR_STATE)
            after=file_info(path,PRIOR_STATE)
            need(os.path.samestat(before,after) and before.st_mtime_ns==after.st_mtime_ns,PRIOR_STATE)
            snapshot.append((after.st_dev,after.st_ino,after.st_mtime_ns))
        return tuple(snapshot)

    match_files()
    check_no_prior_account_state()
    constructor_identity=check_constructor_empty()
    causal_identity = check_causal()
    refused_observer = check_refused_observer()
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
    need(check_causal()==causal_identity and check_refused_observer()==refused_observer
         and check_constructor_empty()==constructor_identity, PRIOR_STATE)
