"""Consume verified baked scope exactly once under the already-owned writer lock."""
import json,os,stat
from hashlib import sha256
from pathlib import Path
from threading import get_ident
from authorization_boundary import validate_baked
from outer_seed_lock import ExistingOuterWriter, private_identity, ROOT, LEDGER, LOCK
from binding import Hold

class OneShot:
 def __init__(self,scope,auth_bytes,auth_sha,manifest,catalog,wall_ms):
    self.scope=scope
    self.doc,self.pin=auth_bytes,auth_sha
    self.manifest,self.catalog=manifest,catalog
    self.clock=wall_ms
    self.owner=get_ident()

 def _check_current(self):
    if get_ident()!=self.owner or not validate_baked(self.doc,self.pin,self.manifest,self.catalog,self.clock()):
       raise Hold('C11_AUTHORIZATION_NOT_CURRENT_OR_UNVERIFIED')

 def _check_binding(self):
    pass  # Existing baked authorization pins its own scope in validate_baked.

 def consume(self,state):
    self._check_current()
    now=self.clock()
    outer=self.scope.outer
    if (type(outer) is not ExistingOuterWriter or outer.state is not state or outer.revoked or
           outer.fd!=state.fd or self.manifest!=outer.manifest or self.catalog!=outer.pin):
       raise Hold('C11_EXISTING_OUTER_WRITER_REQUIRED')
    state.check_locked()
    ledger=private_identity(LEDGER) # must have existing reviewed ledger, never initialize a new one
    lock=private_identity(LOCK)
    if lock!=outer.lock_id or not os.path.samestat(os.fstat(outer.fd),LOCK.lstat()):
       raise Hold('C11_OUTER_WRITER_ID')
    self._check_binding()
    doc=json.loads(self.doc)
    # Role metadata only; no secret, wallet, or actual order. Unique for approval, not process.
    marker='c11-compatible-six.review-'+doc['nonce']+'.consumed'
    record=(json.dumps({'schema':'c11-compatible-six-consumed-v1','approval_sha':self.pin,
          'manifest_sha':self.manifest,'catalog_sha':self.catalog,'at_ms':now},sort_keys=True,separators=(',',':'))+'\n').encode()
    directory=os.open(ROOT,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY|os.O_CLOEXEC)
    try:
       state.check_locked()
       self._check_current()
       self._check_binding()
       if private_identity(LEDGER)!=ledger or private_identity(LOCK)!=lock:
          raise Hold('C11_CANONICAL_IDENTITY_CHANGED_BEFORE_CONSUME')
       try:fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=directory)
       except FileExistsError as e:raise Hold('C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN') from e
       # From creation onward fail closed; no unlink/refund on partial writes,
       # fsync uncertainty, crash or a downstream constructor refusal.
       try:
          m=os.fstat(fd)
          if not(stat.S_ISREG(m.st_mode) and m.st_uid==os.getuid() and m.st_nlink==1 and stat.S_IMODE(m.st_mode)==0o600):
             raise Hold('C11_APPROVAL_MARKER_UNSAFE')
          with os.fdopen(os.dup(fd),'wb',closefd=True) as f:
             f.write(record);f.flush();os.fsync(f.fileno())
          os.fsync(directory)
          state.check_locked()
          if private_identity(LEDGER)!=ledger:raise Hold('C11_CANONICAL_IDENTITY_CHANGED_AFTER_CONSUME')
       finally:os.close(fd)
       return sha256(record).hexdigest()
    finally:os.close(directory)


def native_ledger_binding():
    """Opaque binding to both canonical file identities, not account contents."""
    identities = [private_identity(p) for p in (LEDGER, LOCK)]
    return sha256(json.dumps(identities, separators=(',', ':')).encode('ascii')).hexdigest()


class StandingOneShot(OneShot):
    """Adapter for an already-independently enrolled standing-policy channel.

    Not selected by the public release CLI. Never construct it from env, release package
    trust pins, a generic policy file, or a nonauthenticated operator request.
    """

    def __init__(self, scope, gate, manifest, catalog, wall_ms, scope_digest):
        from standing_release_gate import StandingReleaseGate
        if type(gate) is not StandingReleaseGate:
            raise Hold('C11_STANDING_GATE_REQUIRED')
        self._gate = gate
        self._scope_digest = scope_digest
        self.scope = scope
        self.manifest, self.catalog = manifest, catalog
        self.clock, self.owner = wall_ms, get_ident()
        self.doc = gate.ticket_bytes
        self.pin = sha256(self.doc).hexdigest()

    def _check_current(self):
        if get_ident() != self.owner:
            raise Hold('C11_STANDING_RELEASE_NOT_CURRENT')
        self._gate.assert_current()

    def _check_binding(self):
        d = json.loads(self.doc)
        if (d['candidate_runtime'], d['catalog_digest'], d['scope_digest'], d['ledger_digest']) != (
                self.manifest, self.catalog, self._scope_digest, native_ledger_binding()):
            raise Hold('C11_STANDING_CANONICAL_BINDING_MISMATCH')


class DockerPaperOneShot(OneShot):
    """Consume a fixed, narrowly scoped handoff in the existing paper writer.

    Only the checked image entry can select this type. The external authorized
    Docker operator has already verified actual OCI identity and protected-main
    provenance; this type independently binds the installed runtime, scope and
    canonical ledger. It neither grants Docker access nor enables live orders.
    """
    _FIELDS={'schema','dry_run','candidate_runtime','catalog_digest',
             'scope_digest','ledger_digest','nonce','expires_ms'}

    def __init__(self,scope,record,manifest,catalog,wall_ms,scope_digest):
        from binding import canonical,load
        import re
        doc=load(record,2048)
        digests=self._FIELDS-{'schema','dry_run','expires_ms'}
        if (record!=canonical(doc) or set(doc)!=self._FIELDS
                or doc['schema']!='C11_DOCKER_PAPER_HANDOFF_V1' or doc['dry_run'] is not True
                or type(doc['expires_ms']) is not int
                or not all(type(doc[k]) is str and re.fullmatch('[a-f0-9]{64}',doc[k]) for k in digests)):
            raise Hold('C11_DOCKER_PAPER_HANDOFF_RECORD_REFUSED')
        self.scope=scope
        self.manifest,self.catalog=manifest,catalog
        self.clock,self.owner=wall_ms,get_ident()
        self.doc,self.pin=record,sha256(record).hexdigest()
        self._scope_digest=scope_digest

    def _check_current(self):
        d=json.loads(self.doc)
        now=self.clock()
        if (get_ident()!=self.owner or type(now) is not int or not 0<d['expires_ms']-now<=120_000
                or (d['candidate_runtime'],d['catalog_digest'],d['scope_digest'])
                    !=(self.manifest,self.catalog,self._scope_digest)):
            raise Hold('C11_DOCKER_PAPER_HANDOFF_NOT_CURRENT')

    def _check_binding(self):
        if json.loads(self.doc)['ledger_digest']!=native_ledger_binding():
            raise Hold('C11_DOCKER_PAPER_HANDOFF_LEDGER_MISMATCH')


class FreshDockerPaperOneShot:
    """Fresh detached activation through the original native writer only."""
    def __init__(self,scope,expected,ticket,signature,release_key,policy_key,backup,clock,wire):
        from copy import deepcopy
        from standing_launch_wire import PolicyWire
        if type(wire) is not PolicyWire or release_key==policy_key:
            raise Hold('C11_FRESH_NATIVE_PROOF_REFUSED')
        self.scope=scope
        self.expected=deepcopy(expected)
        self.manifest,self.catalog=expected['candidate_runtime'],expected['catalog_digest']
        self.ticket,self.signature,self.release_key,self.policy_key=ticket,signature,release_key,policy_key
        self.backup,self.clock,self.wire,self.owner=backup,clock,wire,get_ident()
        self._committed_instant=None

    def _check_current(self):
        from fresh_epoch_receipt import inspect_signed_fresh_ticket
        instant=self.clock() if self._committed_instant is None else self._committed_instant
        verified=inspect_signed_fresh_ticket(self.ticket,self.signature,self.release_key,self.expected,instant)
        if get_ident()!=self.owner or verified is None:
            raise Hold('C11_FRESH_NATIVE_PROOF_REFUSED')
        return verified

    def _check_binding(self):
        from startup_status import ARCHIVE
        for path,role in ((LEDGER,'ledger_identity'),(LOCK,'lock_identity'),(ROOT/ARCHIVE,'archive_identity')):
            if list(private_identity(path))!=self.expected['scope'][role]:
                raise Hold('C11_FRESH_NATIVE_PROOF_REFUSED')

    def check_lineage(self,state):
        from fresh_epoch_readonly import verify_fresh_epoch
        outer=self.scope.outer
        if (type(outer) is not ExistingOuterWriter or outer.state is not state or outer.revoked
                or outer.fd!=state.fd or self.manifest!=outer.manifest or self.catalog!=outer.pin):
            raise Hold('C11_EXISTING_OUTER_WRITER_REQUIRED')
        state.check_locked()
        self._check_current()
        self._check_binding()
        verify_fresh_epoch(ROOT,state.fd,self.expected['scope'],self.backup)

    def consume(self,state):
        from binding import canonical,load
        from fresh_epoch_receipt import verify_fresh_policy_witness,verify_fresh_consumption
        from secrets import token_hex
        if self._committed_instant is not None:
            raise Hold('C11_FRESH_NATIVE_PROOF_REFUSED')
        self.check_lineage(state)
        nonce=self.expected['owner_nonce']
        if os.path.lexists(ROOT/('c11-fresh-epoch-'+nonce+'.consumed')):
            raise Hold('C11_FRESH_NATIVE_ALREADY_CONSUMED')
        start=self.clock()
        verified=self._check_current()
        challenge=token_hex(32)
        digest=sha256(self.ticket).hexdigest()
        status,sig=self.wire(challenge,digest)
        if not verify_fresh_policy_witness(self.ticket,verified,challenge,status,sig,self.policy_key,self.clock()):
            raise Hold('C11_FRESH_DETACHED_POLICY_REFUSED')
        self.check_lineage(state)
        fresh=self.expected['scope']
        nonce=self.expected['owner_nonce']
        status,sig=self.wire.consume_fresh(challenge,digest,nonce,fresh['new_volume_identity'],
                                         sha256(canonical(fresh)).hexdigest())
        if not verify_fresh_consumption(self.ticket,self.expected,status,sig,self.policy_key,
                    started_ms=start,now_ms=self.clock(),challenge=challenge):
            raise Hold('C11_FRESH_NATIVE_PROOF_REFUSED')
        self.check_lineage(state)
        stamp=load(status,4096)['at_ms']
        receipt=canonical(dict(schema='C11_FRESH_DURABLE_CONSUMPTION_V1',status=status.hex(),signature=sig.hex()))
        directory=os.open(ROOT,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY|os.O_CLOEXEC)
        try:
            state.check_locked()
            fd=os.open('c11-fresh-epoch-'+nonce+'.consumed',
                       os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=directory)
            with os.fdopen(fd,'wb') as out:
                out.write(receipt)
                out.flush()
                os.fsync(out.fileno())
            os.fsync(directory)
            state.check_locked()
            self._check_binding()
        finally:
            os.close(directory)
        self._committed_instant=stamp
        return sha256(receipt).hexdigest()


class SupervisorPaperOneShot:
    """Accept only the already enrolled host supervisor's protected epoch."""
    def __init__(self,scope,permit):
        from supervisor_epoch import Permit,HANDOFF_COOKIE
        if type(permit) is not Permit or permit._provenance is not HANDOFF_COOKIE:
            raise Hold('C11_SUPERVISOR_PAPER_REFUSED')
        self.scope=scope
        self.permit=permit
        self.manifest,self.catalog=permit.manifest,permit.catalog
        self.owner=get_ident()
        self._committed=False

    def _check_current(self):
        from supervisor_epoch import read_current,DENIED
        if get_ident()!=self.owner or read_current(require_current=not self._committed)!=self.permit:
            raise Hold(DENIED)

    def _check_binding(self):
        from supervisor_epoch import check_objects
        check_objects(self.permit)

    def check_lineage(self,state):
        from fresh_epoch_readonly import verify_fresh_epoch_files
        outer=self.scope.outer
        if (type(outer) is not ExistingOuterWriter or outer.state is not state or outer.revoked
                or outer.fd!=state.fd or self.manifest!=outer.manifest or self.catalog!=outer.pin):
            raise Hold('C11_EXISTING_OUTER_WRITER_REQUIRED')
        state.check_locked()
        self._check_current()
        self._check_binding()
        verify_fresh_epoch_files(ROOT,state.fd,self.permit.scope(),
                                 refused_public_binding=self.permit.publication_binding if self.permit.successor else None,
                                 constructor_continuation=self.permit.constructor_continuation)

    def consume(self,state):
        from supervisor_epoch import marker_name,marker_record,process_start_ticks,DENIED
        from binding import canonical
        from time import time_ns
        name=marker_name(self.permit)
        if self._committed or os.path.lexists(ROOT/name):
            raise Hold('C11_FRESH_NATIVE_ALREADY_CONSUMED')
        self.check_lineage(state)
        stamp=time_ns()//1_000_000
        if not self.permit.issued_ms<=stamp<self.permit.expires_ms:
            raise Hold(DENIED)
        raw=canonical(marker_record(self.permit,stamp,process_start_ticks()))
        parent=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:
            state.check_locked()
            fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                       0o600,dir_fd=parent)
            with os.fdopen(fd,'wb') as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            os.fsync(parent)
            state.check_locked()
            self._check_binding()
        finally:
            os.close(parent)
        self._committed=True
        return sha256(raw).hexdigest()


class SelectedPaperOneShot(OneShot):
    """One independently signed same-account successor under the native writer."""
    def __init__(self,scope,selected,manifest,catalog,clock):
        from operational_selected_grant import read_current
        from binding import canonical
        if read_current()!=selected or selected[0]['runtime']!=manifest or selected[0]['catalog']!=catalog:
            raise Hold('C11_OPERATIONAL_SELECTED_AUTHORITY_REFUSED')
        self.selected=selected
        super().__init__(scope,canonical(selected[0]),selected[1],manifest,catalog,clock)

    def _check_current(self):
        if get_ident()!=self.owner:
            raise Hold('C11_OPERATIONAL_SELECTED_AUTHORITY_REFUSED')
        self.check_pledge()

    def check_pledge(self):
        from operational_selected_grant import require_live_pledge
        require_live_pledge(ROOT,self.selected)

    def consume(self,state):
        stamp=super().consume(state)
        # A release between marker creation and fsync cannot authorize start.
        # Preserve the native one-use marker on failure for reconciliation.
        self.check_pledge()
        self._selected_consumed_sha=stamp
        return stamp

    def acknowledge_ready(self,state):
        """Durable native readiness, not a first-close or trading receipt."""
        from binding import canonical
        from supervisor_epoch import process_start_ticks
        from time import time_ns
        row,grant_sha=self.selected
        if not getattr(self,'_selected_consumed_sha',None):
            raise Hold('C11_OPERATIONAL_SELECTED_ACK_BEFORE_CONSUME')
        state.check_locked()
        self.check_pledge()
        marker=canonical(dict(schema='C11_NATIVE_SELECTED_READY_V1',approval_sha=grant_sha,
                              consumed_sha=self._selected_consumed_sha,epoch=row['epoch'],cid=row['cid'],
                              runtime=row['runtime'],start_ticks=process_start_ticks(),
                              at_ms=time_ns()//1_000_000))
        name='c11-native-selected.'+row['nonce']+'.ready'
        publish_selected_ready(ROOT,name,marker,state.check_locked,self.check_pledge)

    def _check_binding(self):
        from operational_selected_grant import verify_locked_account
        verify_locked_account(self.selected[0])

    def check_lineage(self,state):
        outer=self.scope.outer
        if (type(outer) is not ExistingOuterWriter or outer.state is not state or outer.revoked
                or outer.fd!=state.fd or self.manifest!=outer.manifest or self.catalog!=outer.pin):
            raise Hold('C11_EXISTING_OUTER_WRITER_REQUIRED')
        state.check_locked()
        self._check_current()
        self._check_binding()
        state.check_locked()

def publish_selected_ready(root,name,marker,check_writer,check_pledge):
    """A zero-byte commit is visible only after complete ACK and native status.

    The owner fsyncs this same directory before trusting the commit. Its EX is
    required through publication; after publication the child's EX is enough.
    """
    directory=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC
    try:
        check_writer()
        check_pledge()
        fd=os.open(name,flags,0o600,dir_fd=directory)
        with os.fdopen(fd,'wb') as out:
            out.write(marker);out.flush();os.fsync(out.fileno())
        os.fsync(directory)
        check_writer()
        check_pledge()
        fd=os.open(name+'.commit',flags,0o600,dir_fd=directory)
        try:
            os.fsync(fd)
            os.fsync(directory)
        finally:
            os.close(fd)
    finally:
        os.close(directory)
