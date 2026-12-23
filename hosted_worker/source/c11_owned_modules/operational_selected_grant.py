"""Narrow native reader for independently signed same-account selection.

The installed standing release public role, not the mounted file, anchors
signature verification. No fallback if Docker hides the exact PID 1 cgroup.
The root host must separately fence all authorized writers and bind OCI ID
to its actual selected stopped container; this reader is not an issuer.
"""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import time

from binding import Hold, canonical, load
from operational_writer_reservation import CONTROL, FLAGS, HOLD, PROFILE, RESERVATION, _mount, _owned_file
from standing_release_receipt import _supported_pin, _verify_signature

DOMAIN = b'C11/OPERATIONAL-SAME-ACCOUNT-SELECTED/V1\x00'
SCHEMA = 'C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1'
ENROLLMENT_DOMAIN = b'C11/OPERATIONAL-SAME-ACCOUNT-ROLE/V1\x00'
POLICY_ENROLLMENT_DOMAIN = b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-ROLE/V1\x00'
BOOT_DOMAIN = b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-BOOT/V1\x00'
BOOT_FIELDS = frozenset(('epoch','role','install_sha','reservation_sha','scope_digest','old_image',
                         'image','prior_cid','cid','backup_sha','bootproof_sha','nonce','runtime','catalog',
                         'control','state','writer','ledger','journal','held_count','network_id'))
DENIED = 'C11_OPERATIONAL_SELECTED_AUTHORITY_REFUSED'
FILENAME = 'operational-selected.{}.json'
HEX = re.compile(r'[a-f0-9]{64}', re.ASCII)
ID_FIELDS = ('control', 'state', 'reservation', 'writer', 'ledger', 'journal')
HASH_FIELDS = ('install_sha', 'reservation_sha', 'runtime', 'catalog', 'old_image', 'image',
               'prior_cid', 'cid', 'scope_digest', 'nonce', 'backup_sha', 'trades_sha', 'journal_sha', 'bootproof_sha', 'network_id')
FIELDS = {'schema','epoch','role','wallet_usdt','dry_run','held_count','issued_ms','expires_ms','publication','generation_floor',
          *ID_FIELDS,*HASH_FIELDS}


def require(ok):
    if not ok:
        raise Hold(DENIED)


def _hex(value, pattern=HEX):
    return type(value) is str and pattern.fullmatch(value) is not None


def _id(value):
    return (type(value) is list and len(value)==2 and
            all(type(x) is int and 0<=x<2**64 for x in value) and value[1]>0)


def _bound_cgroup(text, cid):
    # Host cgroup visibility is a hard prerequisite. The namespace-relative
    # '0::/' result cannot identify a selected instance.
    rows=text.splitlines()
    if len(rows)!=1 or not rows[0].startswith('0::/'):
        return False
    path=rows[0][3:]
    if '..' in path.split('/') or '.' in path.split('/') or '//' in path:
        return False
    return path.rsplit('/',1)[-1] in (cid,'docker-'+cid+'.scope')


def verify(raw, signature, *, release_key, expected, cgroup, now):
    require(type(raw) is bytes and 0<len(raw)<=4096 and _supported_pin(release_key))
    row=load(raw,4096)
    require(type(row) is dict and set(row)==FIELDS and canonical(row)==raw and row['schema']==SCHEMA
            and row['role'] in ('candidate','rollback') and row['dry_run'] is True
            and type(row['wallet_usdt']) is int and row['wallet_usdt']==1000
            and type(row['held_count']) is int and 0<=row['held_count']<=128
            and type(row['generation_floor']) is int and 0<row['generation_floor']<2**64
            and type(row['publication']) is list and len(row['publication'])==4
            and all(type(v) is int and 0<v<2**64 for v in row['publication'])
            and _hex(row['epoch'],re.compile(r'[a-f0-9]{32}'))
            and all(_id(row[k]) for k in ID_FIELDS)
            and len({tuple(row[k]) for k in ID_FIELDS})==len(ID_FIELDS)
            and all(_hex(row[k]) for k in HASH_FIELDS)
            and row['prior_cid']!=row['cid']
            and type(now) is int and type(row['issued_ms']) is int and type(row['expires_ms']) is int
            and 0<row['issued_ms']<=now<row['expires_ms']<=row['issued_ms']+120_000
            and _bound_cgroup(cgroup,row['cid'])
            and type(expected) is dict and set(expected)=={'install_sha','reservation_sha','runtime','catalog','role','scope_digest'}
            and all(row[k]==expected[k] for k in expected)
            and _verify_signature(release_key,signature,DOMAIN+raw) is True)
    return row


def _public_release_key():
    # Reuse only the independently enrolled, existing public release role.
    # Non-operational installs lack this pin and cannot select this entry.
    import stage_pin
    from release_stage import _read_standing_record
    trust, payload=_read_standing_record('/opt/c11_owned_modules','standing_public_trust.json',1024,
                                        must_be_root=True)
    require(_hex(getattr(stage_pin,'STANDING_TRUST_SHA',None))
            and sha256(payload).hexdigest()==stage_pin.STANDING_TRUST_SHA
            and type(trust) is dict and set(trust)=={'schema','release_public_key','policy_public_key','scope_digest','ledger_digest'}
            and trust['schema']=='C11_STANDING_ENTRY_TRUST_V1')
    require(type(trust['release_public_key']) is str and type(trust['policy_public_key']) is str)
    release, policy=(bytes.fromhex(trust[k]) for k in ('release_public_key','policy_public_key'))
    require(_supported_pin(release) and _supported_pin(policy) and release!=policy)
    return release,policy,trust



def verify_role(body, signature, *, public_key, approved_sha, grant, policy_key, policy_signature):
    """A standing public pin by itself never confers this purpose."""
    row=load(body,2048)
    bind={'epoch','role','install_sha','reservation_sha','runtime','catalog','scope_digest',
          'state','ledger','journal','writer','control','old_image'}
    require(type(row) is dict and set(row)==bind|{'schema'}
            and row['schema']=='C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'
            and _hex(approved_sha) and sha256(body).hexdigest()==approved_sha
            and canonical(row)==body and all(row[k]==grant[k] for k in bind)
            and public_key!=policy_key and _supported_pin(policy_key)
            and _verify_signature(public_key,signature,ENROLLMENT_DOMAIN+body) is True
            and _verify_signature(policy_key,policy_signature,POLICY_ENROLLMENT_DOMAIN+body) is True)
    return row


def _verify_installed_role(release, policy, row):
    import stage_pin
    from release_stage import _read_standing_record
    entry,_=_read_standing_record('/opt/c11_owned_modules','operational_selected_scope.json',4600,must_be_root=True)
    require(type(entry) is dict and set(entry)=={'role','signature','policy_signature'}
            and all(type(x) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',x) for x in entry.values()))
    role,signature,policy_signature=(bytes.fromhex(entry[k]) for k in ('role','signature','policy_signature'))
    return verify_role(role,signature,public_key=release,policy_key=policy,policy_signature=policy_signature,
                       approved_sha=getattr(stage_pin,'OPERATIONAL_SCOPE_SHA',None),grant=row)


def verify_boot(raw, signature, *, policy, row, grant_sha):
    # Late-bound exact OCI and restored archive, independently owner-approved.
    boot=load(raw,4096)
    require(type(boot) is dict and set(boot)==BOOT_FIELDS|{'schema','grant_sha'}
            and boot['schema']=='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1'
            and canonical(boot)==raw and boot['grant_sha']==grant_sha
            and all(boot[k]==row[k] for k in BOOT_FIELDS)
            and _verify_signature(policy,signature,BOOT_DOMAIN+raw) is True)
    return boot


INSTANCE_DOMAIN = b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-INSTANCE/V1\x00'
INSTANCE_SCHEMA = 'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_INSTANCE_V1'
INSTANCE_BINDINGS = BOOT_FIELDS | {'reservation', 'publication'}
INSTANCE_LOCAL = ('pid_namespace', 'net_namespace', 'cgroup_namespace', 'start_ticks')


def verify_private_instance(raw, signature, *, policy, grant, grant_sha,
                            local, expected_host, expected_daemon, challenge, now):
    """Verify a separately approved live instance witness; does not admit it."""
    require(type(raw) is bytes and 0 < len(raw) <= 8192 and _supported_pin(policy)
            and type(now) is int and _hex(grant_sha) and _hex(challenge)
            and challenge != grant['nonce'] and _hex(expected_host) and _id(expected_daemon))
    row = load(raw, 8192)
    runtime = {'host', 'host_pid', 'host_cgroup', 'daemon', 'challenge',
               'issued_ms', 'expires_ms', *INSTANCE_LOCAL}
    require(type(row) is dict and set(row) == INSTANCE_BINDINGS | runtime | {'schema', 'grant_sha'}
            and row['schema'] == INSTANCE_SCHEMA and canonical(row) == raw
            and row['grant_sha'] == grant_sha and all(row[k] == grant[k] for k in INSTANCE_BINDINGS)
            and row['host'] == expected_host and row['challenge'] == challenge
            and type(row['host_pid']) is int and 1 < row['host_pid'] < 2**31
            and _id(row['daemon']) and row['daemon'] == expected_daemon and type(row['host_cgroup']) is str
            and 0 < len(row['host_cgroup']) <= 512 and row['host_cgroup'].isascii()
            and _bound_cgroup(row['host_cgroup'], grant['cid'])
            and type(local) is dict and set(local) == set(INSTANCE_LOCAL)
            and all(_id(row[k]) and row[k] == local[k] for k in INSTANCE_LOCAL[:-1])
            and type(row['start_ticks']) is int and 0 < row['start_ticks'] < 2**64
            and row['start_ticks'] == local['start_ticks'] and type(local['start_ticks']) is int
            and type(row['issued_ms']) is int and type(row['expires_ms']) is int
            and grant['issued_ms'] <= row['issued_ms'] <= now < row['expires_ms'] <= grant['expires_ms']
            and row['expires_ms'] <= row['issued_ms'] + 30_000
            and _verify_signature(policy, signature, INSTANCE_DOMAIN + raw) is True)
    return row


def proc_instance_identity(directory):
    """Read lifetime identity from kernel procfs, not from the witness."""
    def stat_start():
        line = (directory/'stat').read_text()
        require(len(line) < 65536)
        pid, marker, tail = line.rpartition(')')
        columns = tail.split()
        require(marker == ')' and ' (' in pid and len(columns) >= 20
                and re.fullmatch(r'[1-9][0-9]*', columns[19]) is not None)
        ticks = int(columns[19])
        require(ticks < 2**64)
        return ticks

    def capture():
        ns = {}
        for field in INSTANCE_LOCAL[:-1]:
            item = (directory/'ns'/field.removesuffix('_namespace')).stat()
            ns[field] = [item.st_dev, item.st_ino]
        return dict(ns, start_ticks=stat_start())

    before = capture()
    require(capture() == before)
    return before


def read_current():
    """Read the fixed separately enrolled selected mode. Never issue a grant."""
    import stage_pin
    role=getattr(stage_pin,'OPERATIONAL_SELECTED_ROLE',None)
    require(role in ('candidate','rollback') and stage_pin.AUTH_SHA is None)
    require(os.getpid()==1 and os.getuid()==1000 and os.getgid()==2000)
    release,policy,trust=_public_release_key()
    from release_stage import _read_standing_record
    install,raw_install=_read_standing_record('/opt/c11_owned_modules','paper_supervisor_install.json',4096,
                                             must_be_root=True)
    require(sha256(raw_install).hexdigest()==stage_pin.SUPERVISOR_TRUST_SHA
            and type(install) is dict and set(install)=={'schema','installation_id','manifest','catalog','public_mount','paper_only'}
            and install['schema']=='C11_SUPERVISOR_INSTALL_V1' and install['paper_only'] is True
            and install['manifest']==stage_pin.RUNTIME_SHA and install['catalog']==stage_pin.CATALOG_SHA)

    expected=dict(install_sha=stage_pin.SUPERVISOR_TRUST_SHA,
                  reservation_sha=stage_pin.ACCOUNT_RESERVATION_SHA,
                  runtime=stage_pin.RUNTIME_SHA,catalog=stage_pin.CATALOG_SHA,role=role,
                  scope_digest=trust['scope_digest'])
    root=os.open(CONTROL,FLAGS|os.O_DIRECTORY)
    try:
        def read_file(name,cap):
            fd=os.open(name,FLAGS,dir_fd=root)
            try:
                a=_owned_file(root,fd,name,cap)
                blob=os.pread(fd,cap+1,0)
                b=_owned_file(root,fd,name,cap)
                require((a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(len(blob),b.st_mtime_ns,b.st_ctime_ns))
                return blob
            finally:
                os.close(fd)
        pointer=read_file(HOLD,65)
        require(re.fullmatch(rb'[a-f0-9]{64}\n',pointer) is not None)
        name=FILENAME.format(pointer[:-1].decode('ascii'))
        raw=read_file(name,19000)
        outer=load(raw,19000)
        require(type(outer) is dict and set(outer)=={'grant','signature','boot','boot_signature'} and canonical(outer)==raw
                and all(type(x) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',x) for x in outer.values()))
        body,sig,boot,boot_sig=(bytes.fromhex(outer[k]) for k in ('grant','signature','boot','boot_signature'))
        row=verify(body,sig,release_key=release,expected=expected,
                   cgroup=Path('/proc/1/cgroup').read_text(),now=time.time_ns()//1_000_000)
        _verify_installed_role(release,policy,row)
        grant_sha=sha256(body).hexdigest()
        verify_boot(boot,boot_sig,policy=policy,row=row,grant_sha=grant_sha)
        _mount(root,row)
        require(pointer==(grant_sha+'\n').encode() and read_file(HOLD,65)==pointer
                and read_file(name,19000)==raw and install['public_mount']==row['publication'])
        # The enrolled standing role's ledger and scope are not ambient grants.
        from one_shot import native_ledger_binding
        require(trust['ledger_digest']==native_ledger_binding())
        return row,grant_sha
    finally:
        os.close(root)


def _pledge_contention(root,row):
    lock=os.open(RESERVATION,FLAGS,dir_fd=root)
    try:
        named=_owned_file(root,lock,RESERVATION,0)
        require([named.st_dev,named.st_ino]==row['reservation'])
        try:
            fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raise Hold(DENIED)
    finally:
        os.close(lock)


def require_live_pledge(state, verified):
    row,grant_sha=verified
    require(read_current()==verified)
    account=state.lstat()
    require(stat.S_ISDIR(account.st_mode) and [account.st_dev,account.st_ino]==row['state'])
    root=os.open(CONTROL,FLAGS|os.O_DIRECTORY)
    def fixed_file(name, limit):
        fd=os.open(name,FLAGS,dir_fd=root)
        try:
            a=_owned_file(root,fd,name,limit)
            data=os.pread(fd,limit+1,0)
            b=_owned_file(root,fd,name,limit)
            require((a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(len(data),b.st_mtime_ns,b.st_ctime_ns))
            return data
        finally:
            os.close(fd)
    try:
        _mount(root,row)
        profile=canonical(dict(schema='C11_SHARED_ACCOUNT_RESERVATION_V1',
                    **{k:row[k] for k in ('control','state','reservation','writer')}))
        require(sha256(profile).hexdigest()==row['reservation_sha']
                and fixed_file(PROFILE,2048)==profile and fixed_file(HOLD,65)==(grant_sha+'\n').encode())
        _pledge_contention(root,row)
        _mount(root,row)
    finally:
        os.close(root)


@contextmanager
def selected_admission(state, verified):
    """Only the exact live root pledge may skip the ordinary reservation SH.

    Never acquire or adopt the canonical writer here. The selected native
    process obtains it under PaperState while the owner keeps account EX.
    """
    require_live_pledge(state,verified)
    yield tuple(verified[0]['writer'])
    require_live_pledge(state,verified)


def verify_locked_account(row):
    """Check both existing databases, under the already-held native writer."""
    from contextlib import ExitStack
    import sqlite3
    from operational_predecessor import native_pending
    from outer_seed_lock import ROOT,LEDGER,LOCK,private_identity
    from paper_runtime import verify_state_file

    journal=ROOT/'intents.sqlite'
    def fingerprint(path):
        ident=private_identity(path)
        st=path.lstat()
        return ident,st.st_size,st.st_mtime_ns,st.st_ctime_ns
    def open_readonly(stack,path,expected):
        require(list(private_identity(path))==expected)
        names={path:fingerprint(path)}
        fd=os.open(path,FLAGS)
        try:
            s=os.fstat(fd)
            require((s.st_dev,s.st_ino)==names[path][0])
            head=os.pread(fd,100,0)
        finally:
            os.close(fd)
        require(len(head)==100 and head[:16]==b'SQLite format 3\0'
                and head[18:20] in (b'\x01\x01',b'\x02\x02')
                and not os.path.lexists(str(path)+'-journal'))
        for suffix in ('-wal','-shm'):
            side=Path(str(path)+suffix)
            if head[18]==2:
                verify_state_file(side)
                names[side]=fingerprint(side)
                require(names[side][1]>=32)
            else:
                require(not os.path.lexists(side))
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.25)
        stack.callback(db.close)
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        require(db.execute('PRAGMA quick_check(1)').fetchone()==('ok',))
        return db,names
    require(list(private_identity(LOCK))==row['writer'])
    try:
        with ExitStack() as stack:
            trade_db,tables=open_readonly(stack,LEDGER,row['ledger'])
            intent_db,intentions=open_readonly(stack,journal,row['journal'])
            evidence=native_pending(trade_db,intent_db)
            require(evidence==dict(held_count=row['held_count'],pending_orders=0,pending_intents=0,unknown_intents=0)
                    and intent_db.execute('SELECT COUNT(*) FROM c11_slot_claim WHERE close_ms IS NULL').fetchone()==(row['held_count'],))
            def logical(db):
                h=sha256()
                for statement in db.iterdump():
                    h.update(statement.encode('utf-8')+b'\n')
                return h.hexdigest()
            require((logical(trade_db),logical(intent_db))==(row['trades_sha'],row['journal_sha']))
            trade_db.rollback();intent_db.rollback()
        require(all(fingerprint(path)==value for path,value in (tables|intentions).items()))
    except sqlite3.Error as exc:
        raise Hold(DENIED) from exc
