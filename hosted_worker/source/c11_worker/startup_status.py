"""Protected startup phase/status only. Never stores rows, wallet or credentials."""
import hashlib,json
import os
from pathlib import Path
import sqlite3,stat,time
from bridge_protocol import Refused,need

STATUS='c11-native-owned-startup-status.json'
ARCHIVE='observer-native-owned-v1.sqlite'
PRESERVED=('observer-native.sqlite','observer-native-v4a.sqlite','c11-v4a-startup-status.json')
LEDGER='trades.c11.paper.sqlite'
PHASES={'SCOPED_RELEASE_START','ARCHIVE_LINEAGE_ALLOWED','PUBLICATION_AND_CLASSIFIER_READY',
        'DRY_CONFIG_READY','NATIVE_CONSTRUCTOR_ENTERED','NATIVE_WORKER_READY','NATIVE_RUN_ENTERED',
        'NATIVE_RUN_RETURNED','REFUSED'}
ERRORS={'C11_HISTORY_OWNER_NO_AUTHORIZED_RELEASE','C11_OBSERVER_SOURCE_IDENTITY_CHANGED','C11_NATIVE_LINEAGE_MIGRATION_REQUIRES_ZERO_OPEN_PENDING',
        'C11_NO_FRESH_CLASSIFIED_OBSERVATION','C11_BINANCE_NO_VERIFIED_CRYPTO','C11_DOCKER_PUBLISH_CLOCK',
        'C11_DOCKER_READONLY_VOLUME','C11_DOCKER_REVIEWED_MOUNT','C11_DOCKER_CLOCK_IDENTITY',
        'C11_DOCKER_PRODUCER_HELD','C11_DOCKER_EXPIRED','C11_PAPER_NATIVE_CONFIG',
        'C11_NATIVE_RESOLUTION','C11_NATIVE_ARCHIVE_LINEAGE_ATTESTATION','C11_OBSERVER_NATIVE_DB_ID',
        'C11_DOCKER_OBSERVER_STORE_UNAVAILABLE','C11_PAPER_PROCESS_SCOPE','C11_RUNTIME_VERSION'}
DIAGNOSTIC_CODES=frozenset((
    'C11_STARTUP_STATUS_FILE_ID','C11_STARTUP_STATUS_ENUM','C11_STARTUP_LEDGER_FILE_ID',
    'C11_STARTUP_ARCHIVE_FILE_ID','C11_STARTUP_PRESERVED_FILE_ID','C11_STARTUP_OBSERVER_BINDING',
    'C11_STARTUP_ARCHIVE_SIDECAR','C11_STARTUP_LEDGER_REPLACED','C11_STARTUP_PREFLIGHT_ARCHIVE_BUSY'))
ERRORS.update(DIAGNOSTIC_CODES)
SAFE_CODES=ERRORS|{'OK','OTHER_STARTUP_ERROR'}

def code(exc):
    c=str(exc)
    return c if c in ERRORS else 'OTHER_STARTUP_ERROR'

RUNTIME_FAULT_CLASSES = {
    KeyError: 'KEY_ERROR', AttributeError: 'ATTRIBUTE_ERROR', TypeError: 'TYPE_ERROR',
    ValueError: 'VALUE_ERROR', AssertionError: 'ASSERTION_ERROR', IndexError: 'INDEX_ERROR',
    RuntimeError: 'RUNTIME_ERROR', Refused: 'REFUSED', OSError: 'OS_ERROR',
    TimeoutError: 'TIMEOUT', sqlite3.OperationalError: 'SQLITE_OPERATIONAL_ERROR',
    sqlite3.IntegrityError: 'SQLITE_INTEGRITY_ERROR', sqlite3.DatabaseError: 'SQLITE_DATABASE_ERROR',
}
RUNTIME_FAULT_STAGES = {
    'shared_history_forwarder.py': 'HISTORY_FORWARDER',
    'parallel_history_pages.py': 'HISTORY_PAGE_DELIVERY',
    'native_minute_admission_loop.py': 'HISTORY_MINUTE_ADMISSION',
    'native_primary_lane.py': 'HISTORY_PRIMARY_ADMISSION',
    'cold_minute_commit.py': 'HISTORY_MINUTE_COMMIT',
    'prepared_owner_history.py': 'HISTORY_OWNER',
    'cold_prefix.py': 'HISTORY_PREFIX', 'stale_state_install.py': 'HISTORY_STATE_INSTALL',
    'causal_bars.py': 'CAUSAL_STORE', 'retained_state.py': 'RETAINED_STATE',
    'native_worker.py': 'NATIVE_WORKER', 'campaign_journal.py': 'PAPER_JOURNAL',
}

NATIVE_RUNTIME_SITES = {
    'process': 'LOOP', 'observe_native_positions': 'POSITION_OBSERVATION',
    'handle_trade': 'POSITION_MANAGEMENT', 'execute_trade_exit': 'EXIT',
    'enter_positions': 'ENTRY', 'entry_inputs': 'ENTRY_FACTS',
    '_refresh_active_whitelist': 'WHITELIST_REFRESH',
    # Fixed labels, never raw function names, exception messages or line data.
    'primary_inputs': 'PRIMARY_FACTS', 'create_trade': 'TRADE_CREATION',
    '_offer_owned_after_protection': 'POST_PROTECTION_OFFER',
    '_owned_exit_projection': 'EXIT_PROJECTION',
    '_owned_exit_projection_unchanged': 'EXIT_PROJECTION_CURRENT',
    '_flush_sizing_after_protection': 'POST_PROTECTION_SIZING',
    '_check_depth_of_market': 'DEPTH_CHECK',
    'enter_nw5': 'NW5_ENTRY', 'nw5_inputs': 'NW5_FACTS',
    'supplement_inputs': 'SUPPLEMENT_FACTS', 'observed_ranked': 'RANK_OBSERVATION',
    'capture_primary_clock': 'PRIMARY_CLOCK',
    'get_valid_enter_price_and_stake': 'ENTRY_PRICE_STAKE',
    'config_for': 'CONFIG_CONSTRUCTION', 'create_worker': 'WORKER_CONSTRUCTION',
    '_init': 'WORKER_INITIALIZATION', 'exit': 'WORKER_EXIT',

}
NATIVE_QUALIFIED_RUNTIME_SITES = {
    'PaperBot.__init__': 'BOT_CONSTRUCTION',
    'PaperWorker.__init__': 'WORKER_CONSTRUCTION',
    'PaperBot._owned_exit_projection.<locals>.check': 'EXIT_PROJECTION_CHECK',
}


def runtime_fault(exc):
    """Two allowlisted classifications, no exception text or trace paths."""
    kind = next((RUNTIME_FAULT_CLASSES[parent] for parent in type(exc).__mro__
                 if parent in RUNTIME_FAULT_CLASSES), 'UNCLASSIFIED_ERROR')
    stage = 'NO_OWNED_FRAME'
    trace = exc.__traceback__
    while trace is not None:
        name = Path(trace.tb_frame.f_code.co_filename).name
        label = RUNTIME_FAULT_STAGES.get(name)
        if label is not None:
            stage = label
            if name == 'native_worker.py':
                code_object = trace.tb_frame.f_code
                method = (NATIVE_QUALIFIED_RUNTIME_SITES.get(getattr(code_object, 'co_qualname', None))
                          or NATIVE_RUNTIME_SITES.get(code_object.co_name))
                if method is not None:
                    stage += '_' + method
        trace = trace.tb_next
    return f'{kind}_{stage}'

def file_info(p,reason):
    try:s=p.lstat()
    except OSError as e:raise Refused(reason) from e
    need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.getuid()
         and s.st_gid==os.getgid() and stat.S_IMODE(s.st_mode)==0o600,reason)
    return s

def quiet_readonly_uri(p):
    # Before consumption never let SQLite create rollback or WAL sidecars.
    # Immutable is accurate only for the quiescent rollback-format database.
    # Official original writer lock is already held by the caller.
    reason='C11_STARTUP_PREFLIGHT_ARCHIVE_BUSY'
    before=file_info(p,'C11_STARTUP_ARCHIVE_FILE_ID')
    def companions():
        return any(os.path.lexists(str(p)+suffix) for suffix in ('-wal','-shm','-journal'))
    need(not companions(),reason)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        need(os.path.samestat(before,os.fstat(fd)),reason)
        header=os.read(fd,100)
    finally:os.close(fd)
    need(header.startswith(b'SQLite format 3\0') and header[18:20]==bytes((1,1))
         and not companions() and os.path.samestat(before,p.lstat()),reason)
    return p.as_uri()+'?mode=ro&immutable=1'

def first_migration(root,*,before_consume=False):
    ledger=root/LEDGER
    s=file_info(ledger,'C11_STARTUP_LEDGER_FILE_ID')
    # These are required retired evidence files. Never infer continuity from
    # them, alter the old binding, or open any historical DB for writing.
    for name in PRESERVED:
        file_info(root/name,'C11_STARTUP_PRESERVED_FILE_ID')
    current=root/ARCHIVE
    if os.path.lexists(current):
        file_info(current,'C11_STARTUP_ARCHIVE_FILE_ID')
        lineage=hashlib.sha256(json.dumps(dict(file=LEDGER,device=s.st_dev,inode=s.st_ino),
                                  sort_keys=True,separators=(',',':')).encode()).hexdigest()
        uri=quiet_readonly_uri(current) if before_consume else current.as_uri()+'?mode=ro'
        db=sqlite3.connect(uri,uri=True,timeout=1)
        try:
            db.execute('PRAGMA query_only=ON')
            result=db.execute('SELECT binding FROM source_bucket WHERE source=?',
                              ('native-freqtrade-paper',)).fetchone()
            need(result is not None and json.loads(result[0])=={'ledger':lineage},'C11_STARTUP_OBSERVER_BINDING')
        finally:db.close()
        return
    need(not before_consume,'C11_STARTUP_ARCHIVE_FILE_ID')
    need(not any(os.path.lexists(root/(ARCHIVE+suffix)) for suffix in ('-wal','-shm','-journal')),
         'C11_STARTUP_ARCHIVE_SIDECAR')
    db=sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True,timeout=1)
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        n=db.execute('SELECT COUNT(*) FROM trades WHERE is_open=1').fetchone()[0]
        m=db.execute('SELECT COUNT(*) FROM orders WHERE ft_is_open=1').fetchone()[0]
        need(n==m==0,'C11_NATIVE_LINEAGE_MIGRATION_REQUIRES_ZERO_OPEN_PENDING')
    finally:db.close()
    need(os.path.samestat(s,file_info(ledger,'C11_STARTUP_LEDGER_FILE_ID')),'C11_STARTUP_LEDGER_REPLACED')

class Status:
    def __init__(self,root):
        self.root=Path(root)
    def write(self,phase,result='OK'):
        need(phase in PHASES and result in SAFE_CODES,'C11_STARTUP_STATUS_ENUM')
        p=self.root/STATUS
        if os.path.lexists(p):file_info(p,'C11_STARTUP_STATUS_FILE_ID')
        tmp=self.root/('.c11-v4a-status-'+os.urandom(10).hex())
        flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC
        try:
            fd=os.open(tmp,flags,0o600)
            with os.fdopen(fd,'w') as out:
                json.dump(dict(phase=phase,code=result,wall_ms=time.time_ns()//1_000_000),out)
                out.flush();os.fsync(out.fileno())
            os.replace(tmp,p)
            fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if tmp.exists():tmp.unlink()
