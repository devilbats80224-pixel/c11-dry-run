"""Nonserializable local handoff after a verified native one-shot, no new signer."""
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
import json,os,re
from pathlib import Path
from threading import get_ident

_HEX=re.compile(r'[0-9a-f]{64}')
_RUNTIME=Path('/opt/c11_owned_modules/release_stage_runtime.json')
_AUTH=ContextVar('C11_PRIVATE_HISTORY_STARTUP',default=None)
_TOKEN=object()
_PINNED_STANDARD_IMPORT_ROOTS_SHA='2f6cee054742b03ebb87ee8fd691ad39d6b385cf21dffeb72ef3e8bfaa98cc65'
_ENTRY=Path('/opt/c11_owned_modules/release_stage.py')
# Actual OCI image identity is pinned by the approved external launcher. This
# module checks exact verified in-process stage bytes, not a self-reported OCI ID.

class Hold(ValueError):pass

@dataclass(frozen=True)
class Site:
    entrypoint:str; manifest:str; ledger:tuple; store:tuple; writer:tuple
    def __post_init__(self):
        if any(type(x) is not str or _HEX.fullmatch(x) is None for x in (self.entrypoint,self.manifest)):
            raise Hold('HISTORY_INVALID_SITE')
        if any(type(x) is not tuple or len(x)!=2 or any(type(v) is not int or v<=0 for v in x)
                for x in (self.ledger,self.store,self.writer)):
            raise Hold('HISTORY_INVALID_INODE')

class Receipt:
    __slots__=('_site','_state','_proof','_owner','_used','_revoked','_docker_paper')
    def __init__(self,token,site,state,consumed_hash,*,docker_paper=False):
        if token is not _TOKEN or type(site) is not Site or type(consumed_hash) is not str or not _HEX.fullmatch(consumed_hash):
            raise Hold('HISTORY_ONE_SHOT_UNCONSUMED')
        self._site=site;self._state=state;self._proof=consumed_hash
        self._owner=(os.getpid(),get_ident());self._used=False;self._revoked=False
        self._docker_paper=docker_paper is True
    def __reduce_ex__(self,*_):
        raise TypeError('HISTORY_LOCAL_CAPABILITY_NOT_SERIALIZABLE')
    def _verify(self,site,state):
        if self._revoked or self._used or self._owner!=(os.getpid(),get_ident()):
            raise Hold('HISTORY_LOCAL_RECEIPT_REPLAY_OR_REVOKED')
        if state is not self._state or site!=self._site:
            raise Hold('HISTORY_IMAGE_OR_CANONICAL_STORE_MISMATCH')
        state.check_locked()
    def revoke(self):
        self._revoked=True

def _env_guard(env):
    if any(name.startswith(('C11_HISTORY','FREQTRADE__','PYTHONHOME')) for name in env):
        raise Hold('HISTORY_ENV_INJECTION_REFUSED')
    roots=env.get('PYTHONPATH')
    if roots is not None and (type(roots) is not str or sha256(roots.encode()).hexdigest()!=_PINNED_STANDARD_IMPORT_ROOTS_SHA):
        raise Hold('HISTORY_ENV_INJECTION_REFUSED')

def _publish(receipt,site,state,env):
    _env_guard(env)
    if type(receipt) is not Receipt:raise Hold('HISTORY_ONE_SHOT_UNCONSUMED')
    if _AUTH.get() is not None:raise Hold('HISTORY_STARTUP_CONTEXT_ALREADY_BOUND')
    receipt._verify(site,state)
    return _AUTH.set(receipt)

def _factory_check(site,state):
    _env_guard(os.environ)
    r=_AUTH.get()
    if type(r) is not Receipt:raise Hold('HISTORY_ONE_SHOT_UNCONSUMED')
    r._verify(site,state)
    return r

def _factory_claim(site,state):
    r=_factory_check(site,state);r._used=True
    return r

def unpublish(ctx,receipt):
    receipt.revoke();_AUTH.reset(ctx)

def _native_proof_kind(one_shot):
    from one_shot import DockerPaperOneShot,FreshDockerPaperOneShot,OneShot,StandingOneShot,SupervisorPaperOneShot
    proof_type=type(one_shot)
    if proof_type not in (OneShot,StandingOneShot,DockerPaperOneShot,FreshDockerPaperOneShot,SupervisorPaperOneShot):
        raise Hold('HISTORY_ORIGINAL_ONE_SHOT_REQUIRED')
    return proof_type in (StandingOneShot,DockerPaperOneShot,FreshDockerPaperOneShot,SupervisorPaperOneShot)

def trusted_site(state,one_shot):
    _native_proof_kind(one_shot)
    from outer_seed_lock import ExistingOuterWriter,private_identity,ROOT,LEDGER,LOCK
    outer=one_shot.scope.outer
    if type(outer) is not ExistingOuterWriter or outer.state is not state or outer.revoked or outer.fd!=state.fd:
        raise Hold('HISTORY_ORIGINAL_OWNED_LOCK_REQUIRED')
    state.check_locked()
    manifest=sha256(_RUNTIME.read_bytes()).hexdigest()
    if manifest!=one_shot.manifest or manifest!=outer.manifest:
        raise Hold('HISTORY_RELEASE_MANIFEST_MISMATCH')
    entrypoint=sha256(_ENTRY.read_bytes()).hexdigest()
    files=json.loads(_RUNTIME.read_bytes())['files']
    if files.get(str(_ENTRY))!=entrypoint:
        raise Hold('HISTORY_RELEASE_ENTRYPOINT_MISMATCH')
    return Site(entrypoint,manifest,private_identity(LEDGER),private_identity(ROOT/'causal-candles.sqlite'),private_identity(LOCK))

def consume_then_publish(one_shot,state,cleanup,history_startup):
    standing=_native_proof_kind(one_shot)
    _env_guard(os.environ)
    before=trusted_site(state,one_shot)
    if before.manifest!=history_startup.expected_manifest:
        raise Hold('HISTORY_RELEASE_MANIFEST_MISMATCH')
    mark=one_shot.consume(state)
    after=trusted_site(state,one_shot)
    if before!=after:raise Hold('HISTORY_CANONICAL_IDENTITY_CHANGED')
    from one_shot import DockerPaperOneShot,FreshDockerPaperOneShot,SupervisorPaperOneShot
    receipt=Receipt(_TOKEN,after,state,mark,docker_paper=type(one_shot) in (DockerPaperOneShot,FreshDockerPaperOneShot,SupervisorPaperOneShot))
    t=_publish(receipt,after,state,os.environ)
    cleanup.callback(unpublish,t,receipt)
    # Object binds to verified state; no admission hash/permit passes to child.
    def actual_site():
        if standing:
            one_shot._check_current()
            one_shot._check_binding()
        return trusted_site(state,one_shot)
    history_startup.bind_private_source(after,state,actual_site)
    return receipt

def require_claimed_live_receipt(r):
    # A socket/child frame never contains this object, its digest or context.
    if (type(r) is not Receipt or _AUTH.get() is not r or not r._used or r._revoked or
            r._owner!=(os.getpid(),get_ident())):
        raise Hold('HISTORY_BOUND_STARTUP_RECEIPT_REQUIRED')
    r._state.check_locked()
    return r


def require_owner_history_receipt(r,baked_authority):
    require_claimed_live_receipt(r)
    if (baked_authority is None) != r._docker_paper:
        raise Hold('C11_HISTORY_OWNER_NO_AUTHORIZED_RELEASE')
    return r


def _require_fresh_docker_child_envelope(envelope):
    """Exact committed fresh receipt, never the legacy local marker."""
    from binding import canonical,load
    from fresh_epoch_receipt import inspect_signed_fresh_ticket,verify_fresh_consumption,valid_scope
    from outer_seed_lock import ROOT,LEDGER,LOCK,private_identity
    from startup_status import ARCHIVE
    from release_stage import _load_detached_fresh
    from time import monotonic_ns,time_ns

    denied='C11_HISTORY_CHILD_NO_AUTHORIZED_RELEASE'
    expected,ticket,release_signature,release_key,policy_key,backup,_quarantine=_load_detached_fresh(envelope)
    scope=expected['scope']
    nonce=expected['owner_nonce']
    if (not valid_scope(scope) or type(nonce) is not str or not _HEX.fullmatch(nonce)
            or sha256(canonical(backup)).hexdigest()!=scope['old_snapshot_receipt_sha']
            or any(list(private_identity(path))!=scope[role] for path,role in (
                 (LEDGER,'ledger_identity'),(LOCK,'lock_identity'),(ROOT/ARCHIVE,'archive_identity')))):
        raise Hold(denied)
    marker=ROOT/('c11-fresh-epoch-'+nonce+'.consumed')
    identity=private_identity(marker)
    fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno())
        data=f.read(4097)
        if ((st.st_dev,st.st_ino)!=identity or len(data)!=st.st_size or len(data)>4096
                or private_identity(marker)!=identity or os.fstat(f.fileno()).st_mtime_ns!=st.st_mtime_ns):
            raise Hold(denied)
    record=load(data,4096)
    if (set(record)!={'schema','status','signature'} or record['schema']!='C11_FRESH_DURABLE_CONSUMPTION_V1'
            or data!=canonical(record)
            or any(type(record[k]) is not str or not re.fullmatch('(?:[0-9a-f]{2})+',record[k])
                   for k in ('status','signature'))):
        raise Hold(denied)
    status,signature=bytes.fromhex(record['status']),bytes.fromhex(record['signature'])
    now=time_ns()//1_000_000
    started_ticks=int(Path('/proc/1/stat').read_text().rsplit(') ',1)[1].split()[19])
    lifetime=monotonic_ns()//1_000_000-(started_ticks*1000)//os.sysconf('SC_CLK_TCK')
    instant=load(status,4096)['at_ms']
    if (lifetime<0 or not verify_fresh_consumption(ticket,expected,status,signature,policy_key,
                                                   started_ms=max(0,now-lifetime),now_ms=now)
            or inspect_signed_fresh_ticket(ticket,release_signature,release_key,expected,instant) is None):
        raise Hold(denied)


def require_docker_paper_child_parent(peer):
    """Verify the same launched paper owner before enabling public-only child I/O."""
    from binding import canonical,load
    from one_shot import DockerPaperOneShot,native_ledger_binding
    from outer_seed_lock import ROOT,private_identity
    from release_stage import (_read_detached_paper_envelope, _paper_envelope_scope,
                               _paper_envelope_scope_digest)
    from stage_pin import AUTH_SHA,CATALOG_SHA,RUNTIME_SHA
    from time import monotonic_ns,time_ns

    denied='C11_HISTORY_CHILD_NO_AUTHORIZED_RELEASE'
    # The Unix peer is the original parent, not an arbitrary process using
    # the same UID. The detached entry remains an independently trusted,
    # root-owned read-only host mount and is never taken from a child message.
    try:
        if AUTH_SHA is not None or peer!=(1,1000,2000) or os.getppid()!=1:
            raise Hold(denied)
        if Path('/proc/1/cmdline').read_bytes()!=b'python\0-B\0/opt/c11_owned_modules/release_stage.py\0':
            raise Hold(denied)
        runtime=_RUNTIME.read_bytes()
        if (sha256(runtime).hexdigest()!=RUNTIME_SHA
                or json.loads(runtime)['files'].get(str(_ENTRY))!=sha256(_ENTRY.read_bytes()).hexdigest()):
            raise Hold(denied)
        from supervisor_epoch import MOUNT as SUPERVISOR_ROOT,require_child_permit
        if os.path.lexists(SUPERVISOR_ROOT):
            from release_stage import PAPER_HOST_MOUNT
            if os.path.lexists(PAPER_HOST_MOUNT):raise Hold(denied)
            return require_child_permit()
        e=_read_detached_paper_envelope()
        if e.get('schema')=='C11_DOCKER_FRESH_REVIEW_V1':
            return _require_fresh_docker_child_envelope(e)
        runtime_scope,quarantine,_=_paper_envelope_scope(e,detached=True,require_fresh=False)
        record=canonical(e['paper_record'])
        candidate=load(record,2048)
        scope=_paper_envelope_scope_digest(e,runtime_scope,quarantine)
        nonce=candidate['nonce']
        if type(nonce) is not str or not _HEX.fullmatch(nonce):
            raise Hold(denied)
        marker=ROOT/('c11-compatible-six.review-'+nonce+'.consumed')
        expected_id=private_identity(marker)
        fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            st=os.fstat(f.fileno())
            data=f.read(4097)
            if ((st.st_dev,st.st_ino)!=expected_id or len(data)!=st.st_size or len(data)>4096
                    or private_identity(marker)!=expected_id or os.fstat(f.fileno()).st_mtime_ns!=st.st_mtime_ns):
                raise Hold(denied)
        m=load(data,4096)
        instant=m['at_ms']
        now=time_ns()//1_000_000
        # A prior process's consumed nonce cannot arm a new container.
        started_ticks=int(Path('/proc/1/stat').read_text().rsplit(') ',1)[1].split()[19])
        lifetime=monotonic_ns()//1_000_000-(started_ticks*1000)//os.sysconf('SC_CLK_TCK')
        if type(instant) is not int or not 0<=now-instant<=lifetime+1000:
            raise Hold(denied)
        if (set(m)!={'schema','approval_sha','manifest_sha','catalog_sha','at_ms'}
                or m['schema']!='c11-compatible-six-consumed-v1'
                or m['approval_sha']!=sha256(record).hexdigest()
                or (m['manifest_sha'],m['catalog_sha'])!=(RUNTIME_SHA,CATALOG_SHA)
                or candidate['ledger_digest']!=native_ledger_binding()):
            raise Hold(denied)
        verify=DockerPaperOneShot(None,record,RUNTIME_SHA,CATALOG_SHA,lambda:instant,scope)
        verify._check_current()
        verify._check_binding()
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError):
        raise Hold(denied) from None
