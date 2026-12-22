"""Immutable release-review candidate. No operational entry or inherited approval."""
from hashlib import sha256
from importlib.metadata import version
from inspect import signature
from pathlib import Path
import json,os,stat,sys
from stage_pin import RUNTIME_SHA,CATALOG_SHA,AUTH_SHA

def check(*, verify_cold_content=True):
    assert sys.flags.optimize==0 and (os.getuid(),os.getgid())==(1000,2000)
    assert not any(k.startswith('FREQTRADE__') for k in os.environ)
    assert not any(Path(p).exists() for p in ('/run/openmarket-credential','/oi20-provider-secret','/var/run/docker.sock'))
    def checked(p):
       m=p.lstat()
       assert stat.S_ISREG(m.st_mode) and (m.st_uid,m.st_gid)==(0,0) and stat.S_IMODE(m.st_mode)==0o444
       assert os.statvfs(p).f_flag&os.ST_RDONLY
       return p.read_bytes()
    d=checked(Path('/opt/c11_owned_modules/release_stage_runtime.json'))
    assert sha256(d).hexdigest()==RUNTIME_SHA
    m=json.loads(d)
    assert m['release_enabled'] is False
    for n,h in m['files'].items():assert sha256(checked(Path(n))).hexdigest()==h
    from cold_archive_release import installed_sources
    import time
    sources=installed_sources(m,time.time_ns()//1_000_000,verify_content=verify_cold_content)
    from cold_archive_binding import MODE_KEY, plan as cold_archive_plan
    if sources or MODE_KEY in m:
        from stage_pin import HISTORY_PREP_ENABLED
        assert HISTORY_PREP_ENABLED is True
    print('C11_COLD_ARCHIVE_REVIEWED_SOURCES',len(sources),flush=True)
    cat=Path('/opt/c11-reviewed-seeds')
    assert not (cat/'QUARANTINE.json').exists()
    assert sha256(checked(cat/'review.json')).hexdigest()==CATALOG_SHA
    from freqtrade.configuration.config_validation import validate_config_consistency
    from freqtrade.resolvers import StrategyResolver
    from native_worker import config_for,OWNED_SCHEDULER_FACTORY,OWNED_SCHEDULER_EXPECTED_SEAL
    from c11_paper_exchange import C11PaperExchange
    from installed_build_inputs import installed_site_factory
    from v4_entry import run_locked
    from outer_seed_lock import ScopedSeedFactory
    assert OWNED_SCHEDULER_FACTORY is OWNED_SCHEDULER_EXPECTED_SEAL is None
    assert 'prior_seed_factory' in signature(installed_site_factory).parameters and {'seed_scope','one_shot'}<=signature(run_locked).parameters.keys()
    assert version('freqtrade')=='2026.10' and version('ccxt')=='4.5.90'
    cfg=config_for(1000.0,['FOO/USDT:USDT'])
    st=StrategyResolver.load_strategy(cfg)
    validate_config_consistency(cfg)
    assert type(st).__name__=='C11ManagedPaper'
    assert cfg['dry_run'] is True and cfg['runmode'].value=='dry_run' and cfg['db_url']=='sqlite:////c11-paper/trades.c11.paper.sqlite'
    from authorization_boundary import validate_baked
    assert not validate_baked(None,AUTH_SHA,RUNTIME_SHA,CATALOG_SHA,0)
    if verify_cold_content and MODE_KEY in m:
        from history_factory_admission import FactoryAdmission
        from cold_archive_binding import ColdSourceAdmission
        now=lambda:time.time_ns()//1_000_000
        prep=cold_archive_plan(m,sources,now,HISTORY_PREP_ENABLED)
        admission=prep.cold_admission(now)
        try:
            assert type(admission) is ColdSourceAdmission
            assert callable(installed_site_factory(RUNTIME_SHA,lambda *_:None,history_startup=FactoryAdmission(RUNTIME_SHA),
                                      prepared_history_quarantine=(),archive_prep=prep))
        finally:
            admission.close()
            prep.close()
        print('C11_PUBLIC_COLD_ARCHIVE_OFFICIAL_SITE_FACTORY_READY_DISABLED',flush=True)
    print('REVIEW_STAGE_IMAGE_NATIVE_SCHEMA_AND_PINS_PASS',RUNTIME_SHA,CATALOG_SHA,flush=True)

    return m

def verify_activation_assets():
    # This same check is exercised in the final packaged-image regression.
    # It is before any ledger access and cannot grant runtime authority.
    from c11_v4_pin import STAGE_ONLY, REVIEWED_MOUNT, REVIEWED_SCOPE, RELEASE_SHA256
    from release_facts import require_release_facts
    from docker_observer import binding_for
    from v4_entry import verify_runtime

    assert STAGE_ONLY is False and len(REVIEWED_MOUNT) == 4
    assert REVIEWED_SCOPE['publication_binding'] == binding_for(REVIEWED_MOUNT)
    routes = require_release_facts('/opt/c11-release', RELEASE_SHA256, REVIEWED_SCOPE)
    verify_runtime()
    return routes


def activate():
    # CLI remains on the existing immutable baked-review route. It never
    # enrolls trust or selects standing authorization from caller input.
    if AUTH_SHA is None:
       print('C11_NO_NEW_BAKED_OWNER_AUTHORIZATION_NO_OPERATIONAL_ENTRY',file=sys.stderr,flush=True)
       return 2
    verified_manifest=check(verify_cold_content=False)
    import time
    from authorization_boundary import LISTA_REVIEW, denial_reason
    from lista_history_review import reviewed_history_quarantine
    from stage_pin import HISTORY_PREP_ENABLED
    manifest=Path('/opt/c11_owned_modules/fresh_owner_scope.json')
    m=manifest.lstat()
    assert stat.S_ISREG(m.st_mode) and m.st_nlink==1 and (m.st_uid,m.st_gid)==(0,0) and stat.S_IMODE(m.st_mode)==0o444 and 0<m.st_size<=16384 and os.statvfs(manifest).f_flag&os.ST_RDONLY
    data=manifest.read_bytes()
    now=lambda:time.time_ns()//1_000_000
    reason=denial_reason(data,AUTH_SHA,RUNTIME_SHA,CATALOG_SHA,now())
    if reason is not None:
       print('C11_BAKED_OWNER_SCOPE_REFUSED',reason,file=sys.stderr,flush=True)
       return 2
    try:
       if json.loads(data)['schema']==LISTA_REVIEW and HISTORY_PREP_ENABLED is not True:
           raise ValueError('LISTA_HISTORY_PREP_MUST_BE_ENABLED')
       quarantined=reviewed_history_quarantine(data,now())
    except (OSError,ValueError,TypeError,KeyError):
       print('C11_BAKED_OWNER_SCOPE_REFUSED LISTA_HISTORY_REVIEW_EVIDENCE_REFUSED',
             file=sys.stderr,flush=True)
       return 2
    from one_shot import OneShot
    return _activate_verified(verified_manifest, now, quarantined,
                              lambda seed: OneShot(seed,data,AUTH_SHA,RUNTIME_SHA,CATALOG_SHA,now))


def _prepare_standing_proof(gate, seed, runtime, catalog, now, scope_digest):
    # An enrollment is supplied only by a trusted in-process host adapter.
    # Do not read keys, trust pins or release policy from launch arguments.
    from one_shot import StandingOneShot
    proof=StandingOneShot(seed,gate,runtime,catalog,now,scope_digest)
    proof._check_current()
    return proof


def _standing_transport_gate(ticket, signature, release_public_key, expected, policy_public_key,
                             reply_fd, request_fd, now):
    """Join independently enrolled trust to the existing relay; the wire has no pins."""
    from standing_launch_wire import PolicyWire
    from standing_release_gate import StandingReleaseGate
    return StandingReleaseGate(ticket,signature,release_public_key,expected,policy_public_key,
                               PolicyWire(reply_fd,request_fd),now)


def activate_standing_transport(ticket, signature, *, release_public_key, expected,
                                policy_public_key, inherited_history_quarantine,
                                reply_fd, request_fd):
    """Internal entry for the trusted launcher; never a CLI or environment input."""
    from contextlib import redirect_stdout
    from binding import Hold
    import time
    try:
       gate=_standing_transport_gate(ticket,signature,release_public_key,expected,policy_public_key,
                                    reply_fd,request_fd,lambda:time.time_ns()//1_000_000)
       # The attach stdout is the reply protocol, including during native checks.
       with redirect_stdout(sys.stderr):
           return activate_standing(gate,inherited_history_quarantine=inherited_history_quarantine)
    except (Hold,OSError):
       print('C11_STANDING_TRANSPORT_REFUSED',file=sys.stderr,flush=True)
       return 2


def activate_standing(gate, *, inherited_history_quarantine):
    """Internal entry for an independently enrolled host adapter, not a CLI."""
    import time
    from binding import canonical, Hold
    from standing_release_gate import StandingReleaseGate
    from c11_v4_pin import REVIEWED_SCOPE
    if (AUTH_SHA is not None or type(gate) is not StandingReleaseGate or
         type(inherited_history_quarantine) is not tuple or
         any(type(item) is not str or not item for item in inherited_history_quarantine) or
         len(set(inherited_history_quarantine))!=len(inherited_history_quarantine)):
       return 2
    try:
       gate.assert_current()
       verified_manifest=check(verify_cold_content=False)
       now=lambda:time.time_ns()//1_000_000
       scope_digest=sha256(canonical({
           "runtime_scope":REVIEWED_SCOPE,
           "history_quarantine":inherited_history_quarantine,
       })).hexdigest()
       return _activate_verified(verified_manifest, now, inherited_history_quarantine,
            lambda seed: _prepare_standing_proof(gate,seed,RUNTIME_SHA,CATALOG_SHA,now,scope_digest))
    except Hold:
       print('C11_STANDING_ENTRY_REFUSED',file=sys.stderr,flush=True)
       return 2


def _emit_reviewed_run_phase(label, status):
    # This marker means the native worker is about to enter its run loop.
    # It is not a strategy verdict or first-close health result.
    if label == 'NATIVE_WORKER_RUN':
       status('NATIVE_RUN_ENTERED')
    elif label == 'READONLY_LINEAGE_REVERIFIED':
       status(label)


def _installed_optional_opg_review(pins, now_ms):
    from reviewed_opg_selector import installed_review
    # The ordinary package deliberately does not emit an exceptional OPG
    # authorization. A supplied pin still goes through the original verifier.
    return installed_review(getattr(pins,'OPG_REVISION_REVIEW_SHA',None),RUNTIME_SHA,now_ms)


def _activate_verified(verified_manifest, now, quarantined, prepare_proof, *, destination=None, held_resume=None,
                       initial_publication=None,use_local_initial=False):
    from retained_diagnostic import redacted_fd2_only
    from stage_pin import HISTORY_PREP_ENABLED
    from cold_archive_release import installed_sources
    sources=installed_sources(verified_manifest,now())
    from c11_v4_pin import REVIEWED_MOUNT, REVIEWED_SCOPE
    from v4_entry import run_locked
    from paper_runtime import PaperState,verify_state_file
    from docker_c11_intake import open_intake
    from paper_standalone_entry import startup_config
    from standalone_policy import build_policy
    from installed_build_inputs import installed_site_factory
    from history_factory_admission import FactoryAdmission
    from outer_seed_lock import ScopedSeedFactory
    import native_worker
    verify_activation_assets()
    runtime_scope, mount_identity = destination or (REVIEWED_SCOPE, REVIEWED_MOUNT)
    from outer_seed_lock import private_identity,LEDGER,GUARD_PATH,LOCK
    for p in (LEDGER,GUARD_PATH,LOCK):private_identity(p)
    seed=c11_locked_scope()
    import stage_pin
    revision=_installed_optional_opg_review(stage_pin,now())
    proof=prepare_proof(seed)
    from one_shot import FreshDockerPaperOneShot,SupervisorPaperOneShot,SelectedPaperOneShot
    State=(lambda:PaperState(require_existing=True)) if type(proof) in (FreshDockerPaperOneShot,SupervisorPaperOneShot) else PaperState
    if type(proof) is SelectedPaperOneShot:
        State=lambda:PaperState(require_existing=True,selected_grant=proof.selected)
    # Reviewed launcher pins exact OCI ID. Verified installed byte/runtime
    # checks above own this single typed process-local channel.
    history_channel=FactoryAdmission(RUNTIME_SHA)
    sink,close_sink=redacted_fd2_only()
    def status(label):
       sink((json.dumps({'schema':'c11-reviewed-startup-info-v1','state':label},separators=(',',':'))+'\n').encode())
    last_phase='REVIEWED_LOCKED_START'
    allowed_phases=frozenset(('PAPER_WRITER_CHECK','SEED_SCOPE_CHECK','STATE_FILES_CHECK','READONLY_LINEAGE_PRECHECK',
        'ONE_SHOT_CONSUME','SCOPED_RELEASE_START','POST_CONSUME_LINEAGE_CHECK','OPEN_AUTHENTIC_SOURCE',
        'NATIVE_CONFIG','NATIVE_WORKER_CONSTRUCTOR','NATIVE_WORKER_RUN'))
    def phase(label):
       nonlocal last_phase
       _emit_reviewed_run_phase(label,status)
       if label in allowed_phases:last_phase=label
    try:
       def record(_pair,_status):return None
       assert native_worker.OWNED_SCHEDULER_FACTORY is native_worker.OWNED_SCHEDULER_EXPECTED_SEAL is None
       # Use only the baked scope and separately verified historical review.
       reviewed_history=quarantined if HISTORY_PREP_ENABLED is True else None
       from cold_archive_binding import plan as cold_archive_plan
       archive_prep=cold_archive_plan(verified_manifest,sources,now,HISTORY_PREP_ENABLED)
       from supervisor_relay import SCOPED,wire_archive_prep
       if SCOPED.get():
           archive_prep=wire_archive_prep(archive_prep)
       native_worker.OWNED_SCHEDULER_FACTORY=installed_site_factory(RUNTIME_SHA,record,diagnostic_sink=sink,
           prior_seed_factory=seed.open,history_startup=history_channel,prepared_history_quarantine=reviewed_history,reviewed_revision=revision,archive_prep=archive_prep)
       native_worker.OWNED_SCHEDULER_EXPECTED_SEAL=RUNTIME_SHA
       if revision is not None and now()>=revision.manifest['use_until_ms']:
           status('OPG_HISTORY_REVIEW_EXPIRED_NO_AUTHORITY')
       status('VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE')
       def policy_factory(root):
           policy=build_policy(root)
           if held_resume is not None:
               policy.reviewed_held_resume=held_resume
           return policy
       def intake(mount,floor,binding):
           return open_intake(mount,floor,binding,initial_publication=initial_publication,
                              use_local_initial=use_local_initial)
       run_locked(runtime_scope,mount_identity,State,verify_state_file,intake,startup_config,
                  build_policy if held_resume is None else policy_factory,native_worker.PaperWorker,seed_scope=seed,one_shot=proof,diagnostic=phase,history_startup=history_channel)
       status('NATIVE_PAPER_RUN_RETURNED')
       return 0
    except Exception as exc:
       from startup_status import code, runtime_fault
       # Only fixed, allowlisted labels. Never emit exception text, file
       # names, scope contents, hashes, or the one-use marker name.
       reason=code(exc)
       status('PAPER_STARTUP_REFUSED_'+last_phase+'_'+reason)
       if last_phase=='NATIVE_WORKER_RUN' and reason=='OTHER_STARTUP_ERROR':
           status('PAPER_RUNTIME_FAULT_'+runtime_fault(exc))
       status('PAPER_STARTUP_REFUSED_OR_STOPPED')
       return 2
    finally:close_sink()

def c11_locked_scope():
    from outer_seed_lock import ScopedSeedFactory
    return ScopedSeedFactory(review_catalog=Path('/opt/c11-reviewed-seeds'),review_pin=CATALOG_SHA,
                runtime_manifest_sha=RUNTIME_SHA,expected_manifest_sha=RUNTIME_SHA,isolated_test=False)

def _read_standing_record(path, name, limit, *, must_be_root):
    from binding import canonical, load
    def read(root, filename, limit, *, must_be_root):
        fd=os.open(filename,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=root)
        with os.fdopen(fd,'rb') as stream:
            before=os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode)
                    or (must_be_root and before.st_uid!=0)
                    or before.st_mode&0o022 or before.st_nlink!=1
                    or not os.fstatvfs(fd).f_flag&os.ST_RDONLY or not 1<=before.st_size<=limit):
                raise PermissionError('C11_STANDING_BOOTSTRAP_FILE_REFUSED')
            data=stream.read(limit+1)
            after=os.fstat(fd)
            identity=lambda item: (item.st_dev,item.st_ino,item.st_size,item.st_uid,item.st_mode,
                                   item.st_nlink,item.st_mtime_ns,item.st_ctime_ns)
            if len(data)!=before.st_size or identity(before)!=identity(after):
                raise PermissionError('C11_STANDING_BOOTSTRAP_FILE_REFUSED')
        doc=load(data,limit)
        if data!=canonical(doc):
            raise ValueError('C11_STANDING_BOOTSTRAP_RECORD_REFUSED')
        return doc,data

    directory=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.fstat(directory)
        if ((must_be_root and st.st_uid!=0) or st.st_mode&0o022
                or not os.fstatvfs(directory).f_flag&os.ST_RDONLY):
            raise PermissionError('C11_STANDING_BOOTSTRAP_MOUNT_REFUSED')
        return read(directory,name,limit,must_be_root=must_be_root)
    finally:
        os.close(directory)



def _standing_entry_inputs():
    """Fixed, release-independent trust pin and a separate per-attempt envelope."""
    import re,time
    from stage_pin import STANDING_TRUST_SHA
    from binding import load
    from standing_release_receipt import BINDINGS, verify

    # Only independently enrolled PUBLIC trust is provisioned in the sealed image.
    # Docker Desktop file sharing doesn't preserve the host UID reliably, so a
    # host bind can carry only untrusted signed data, never a trust anchor.
    pins,payload=_read_standing_record('/opt/c11_owned_modules','standing_public_trust.json',1024,must_be_root=True)
    envelope,_=_read_standing_record('/run/c11-standing-inputs','release.json',24576,must_be_root=False)
    if (type(STANDING_TRUST_SHA) is not str or sha256(payload).hexdigest()!=STANDING_TRUST_SHA
            or set(pins)!={'schema','release_public_key','policy_public_key','scope_digest','ledger_digest'}
            or pins['schema']!='C11_STANDING_ENTRY_TRUST_V1'
            or set(envelope)!={'schema','ticket','signature','history_quarantine'}
            or envelope['schema']!='C11_STANDING_ENTRY_ENVELOPE_V1'):
        raise PermissionError('C11_STANDING_BOOTSTRAP_TRUST_REFUSED')

    def hexbytes(doc,key,maximum):
        v=doc[key]
        if type(v) is not str or not 1<=len(v)//2<=maximum or not re.fullmatch(r'(?:[0-9a-f]{2})+',v):
            raise ValueError('C11_STANDING_BOOTSTRAP_RECORD_REFUSED')
        return bytes.fromhex(v)
    ticket=hexbytes(envelope,'ticket',8192)
    attempt=load(ticket,8192)
    scope=tuple(envelope['history_quarantine']) if type(envelope['history_quarantine']) is list else None
    if (scope is None or not BINDINGS.issubset(attempt)
            or any(attempt[k]!=pins[k] for k in ('scope_digest','ledger_digest'))
            or attempt['candidate_runtime']!=RUNTIME_SHA or attempt['catalog_digest']!=CATALOG_SHA):
        raise PermissionError('C11_STANDING_BOOTSTRAP_BINDING_REFUSED')
    signature=hexbytes(envelope,'signature',72)
    release_key=hexbytes(pins,'release_public_key',65)
    policy_key=hexbytes(pins,'policy_public_key',65)
    expected={k:attempt[k] for k in BINDINGS}
    if release_key==policy_key or not verify(ticket,signature,release_key,expected,time.time_ns()//1_000_000):
        raise PermissionError('C11_STANDING_BOOTSTRAP_SIGNATURE_REFUSED')
    # The gate still independently verifies the signature and current live
    # policy twice before writing through the normal one-shot native lock.
    return dict(ticket=ticket,signature=signature,release_public_key=release_key,
                expected=expected,policy_public_key=policy_key,
                inherited_history_quarantine=scope,reply_fd=0,request_fd=1)


PAPER_HOST_MOUNT='/run/c11-paper-handoff'


def _paper_envelope_shape(envelope, *, detached):
    if type(envelope) is not dict:
        return False
    fields={'schema','paper_record','history_quarantine'}
    if envelope.get('schema') in ('C11_DOCKER_PAPER_ENVELOPE_V2','C11_DOCKER_PAPER_ENVELOPE_V3'):
        if detached is not True or type(envelope.get('destination_profile')) is not dict:
            return False
        fields.add('destination_profile')
        if envelope.get('schema')=='C11_DOCKER_PAPER_ENVELOPE_V3':
            fields.add('held_resume')
    elif envelope.get('schema')!='C11_DOCKER_PAPER_ENVELOPE_V1':
        return False
    return (set(envelope)==fields and type(envelope['paper_record']) is dict
            and type(envelope['history_quarantine']) is list)


def _validated_paper_destination(profile, base_scope, *, binding_for, read_verified):
    if (type(profile) is not dict or set(profile)!={'publication_mount','generation_floor'}
            or base_scope.get('mode')!='C11_PAPER_ONLY'
            or base_scope.get('ledger')!='/c11-paper/trades.c11.paper.sqlite'):
        raise PermissionError('C11_PAPER_DESTINATION_PROFILE_REFUSED')
    m=profile['publication_mount']
    floor=profile['generation_floor']
    if (type(m) is not list or len(m)!=4 or any(type(x) is not int or not 0<x<2**64 for x in m)
            or type(floor) is not int or not 0<floor<2**53):
        raise PermissionError('C11_PAPER_DESTINATION_PROFILE_REFUSED')
    mount=tuple(m)
    binding=binding_for(mount)
    if binding==base_scope['publication_binding']:
        raise PermissionError('C11_PAPER_DESTINATION_PROFILE_REFUSED')
    read_verified(mount,floor)
    return dict(base_scope,publication_binding=binding,generation_floor=floor),mount


def _check_paper_destination_feed(mount, floor, *, require_fresh=True):
    import secrets
    from bridge_protocol import Refused
    from docker_publication import Publication
    try:
        p=Publication(Path('/oi20-docker-publication'),501,2000,floor,
                      expected_mount=mount,require_readonly=True)
        try:
            if require_fresh:
                frame=p.response(secrets.token_hex(16))
                if frame['status'] not in ('FRESH','FRESH_PARTIAL') or not frame['rows']:
                    raise PermissionError('C11_PAPER_DESTINATION_FEED_REFUSED')
        finally:
            p.close()
    except Refused as e:
        raise PermissionError('C11_PAPER_DESTINATION_FEED_REFUSED') from e


def _paper_envelope_scope(envelope, *, detached, require_fresh):
    from c11_v4_pin import REVIEWED_SCOPE
    if not _paper_envelope_shape(envelope,detached=detached):
        raise PermissionError('C11_DOCKER_PAPER_HANDOFF_ENVELOPE_REFUSED')
    quarantine=tuple(envelope['history_quarantine'])
    if (any(type(x) is not str or not x for x in quarantine)
            or len(set(quarantine))!=len(quarantine)):
        raise PermissionError('C11_DOCKER_PAPER_HISTORY_SCOPE_REFUSED')
    if 'destination_profile' not in envelope:
        return REVIEWED_SCOPE,quarantine,None
    from docker_observer import binding_for
    destination=_validated_paper_destination(envelope['destination_profile'],REVIEWED_SCOPE,
                     binding_for=binding_for,
                     read_verified=lambda m,f:_check_paper_destination_feed(m,f,require_fresh=require_fresh))
    return destination[0],quarantine,destination


def _paper_envelope_scope_digest(envelope, runtime_scope, quarantine):
    # Main and its public-only children must verify the same signed scope.
    # Do not read this proof from child IPC; use the detached host envelope.
    from binding import canonical
    scoped=dict(runtime_scope=runtime_scope,history_quarantine=quarantine)
    if envelope['schema']=='C11_DOCKER_PAPER_ENVELOPE_V3':
        scoped['held_resume']=envelope['held_resume']
    return sha256(canonical(scoped)).hexdigest()


def _fresh_policy_wire_fds():
    # Same protected attach transport as standing policy. No environment
    # override or URL can choose an authority; the signed domain stays fresh.
    return 0,1


def _probe_detached_fresh_policy(ticket, verified, key, clock):
    from secrets import token_hex
    from binding import Hold
    from standing_launch_wire import PolicyWire
    from fresh_epoch_receipt import verify_fresh_policy_witness
    challenge=token_hex(32)
    try:
        status,sig=PolicyWire(*_fresh_policy_wire_fds())(challenge,sha256(ticket).hexdigest())
        if verify_fresh_policy_witness(ticket,verified,challenge,status,sig,key,clock()) is not True:
            raise Hold('C11_FRESH_DETACHED_POLICY_REFUSED')
    except (Hold, OSError):
        raise Hold('C11_FRESH_DETACHED_POLICY_REFUSED') from None


def _load_detached_fresh(envelope):
    import re
    import stage_pin
    from binding import Hold
    from c11_v4_pin import REVIEWED_SCOPE
    from docker_observer import binding_for

    reason='C11_FRESH_DETACHED_EVIDENCE_REFUSED'
    if set(envelope) != {'schema','expected','ticket','signature','old_backup_receipt','publication_mount'}:
        raise Hold(reason)
    pin=getattr(stage_pin,'FRESH_TRUST_SHA',None)
    if type(pin) is not str or not re.fullmatch('[a-f0-9]{64}',pin):
        raise Hold('C11_FRESH_DETACHED_TRUST_NOT_ENROLLED')
    trust,raw=_read_standing_record('/opt/c11_owned_modules','fresh_public_trust.json',1024,must_be_root=True)
    if (sha256(raw).hexdigest()!=pin or set(trust)!={'schema','release_public_key','policy_public_key','history_quarantine'}
            or trust['schema']!='C11_FRESH_DETACHED_TRUST_V1'):
        raise Hold(reason)

    def hexbytes(value,limit):
        if type(value) is not str or not 0<len(value)<=limit*2 or not re.fullmatch('(?:[0-9a-f]{2})+',value):
            raise Hold(reason)
        return bytes.fromhex(value)

    release_key=hexbytes(trust['release_public_key'],65)
    policy_key=hexbytes(trust['policy_public_key'],65)
    if release_key==policy_key:
        raise Hold(reason)
    expected=envelope['expected']
    ticket=hexbytes(envelope['ticket'],8192)
    signature=hexbytes(envelope['signature'],72)
    backup=envelope['old_backup_receipt']
    mount=envelope['publication_mount']
    if (type(expected) is not dict or (expected['candidate_runtime'],expected['catalog_digest'])!=(RUNTIME_SHA,CATALOG_SHA)
            or type(backup) is not dict or type(mount) is not list or len(mount)!=4
            or any(type(v) is not int or not 0<v<2**64 for v in mount)):
        raise Hold(reason)
    fresh=expected['scope']
    if (binding_for(tuple(mount))!=fresh['publication_binding']
            or fresh['wallet_usdt']!=REVIEWED_SCOPE['wallet_usdt']):
        raise Hold(reason)
    q=trust['history_quarantine']
    if (type(q) is not list or any(type(item) is not str or not item for item in q)
            or len(set(q))!=len(q)):
        raise Hold(reason)
    return expected,ticket,signature,release_key,policy_key,backup,tuple(q)


def _review_detached_fresh(envelope):
    """Activate only the independently provisioned, signed fresh epoch."""
    import time
    from contextlib import redirect_stdout
    from binding import canonical,Hold
    from fresh_epoch_receipt import inspect_signed_fresh_ticket
    from standing_launch_wire import PolicyWire
    from one_shot import FreshDockerPaperOneShot
    from c11_v4_pin import REVIEWED_SCOPE

    expected,ticket,signature,release_key,policy_key,backup,quarantine=_load_detached_fresh(envelope)
    clock=lambda:time.time_ns()//1_000_000
    if inspect_signed_fresh_ticket(ticket,signature,release_key,expected,clock()) is None:
        raise Hold('C11_FRESH_DETACHED_EVIDENCE_REFUSED')
    fresh=expected['scope']
    if sha256(canonical(backup)).hexdigest()!=fresh['old_snapshot_receipt_sha']:
        raise Hold('C11_FRESH_DETACHED_EVIDENCE_REFUSED')
    mount=tuple(envelope['publication_mount'])
    _check_paper_destination_feed(mount,fresh['generation_floor'])
    runtime_scope=dict(REVIEWED_SCOPE,publication_binding=fresh['publication_binding'],
                       generation_floor=fresh['generation_floor'],wallet_usdt=float(fresh['wallet_usdt']))
    # stdout is the existing protected attach protocol, not a log channel.
    with redirect_stdout(sys.stderr):
        image=check(verify_cold_content=False)
    wire=PolicyWire(*_fresh_policy_wire_fds())
    def prepare(seed):
        return FreshDockerPaperOneShot(seed,expected,ticket,signature,release_key,policy_key,
                                      canonical(backup),clock,wire)
    return _activate_verified(image,clock,quarantine,prepare,destination=(runtime_scope,mount),
                              use_local_initial=True)


def _run_docker_paper_envelope(envelope, *, detached=False):
    if type(envelope) is dict and envelope.get('schema')=='C11_DOCKER_FRESH_REVIEW_V1':
        if detached is not True:
            raise PermissionError('C11_FRESH_DETACHED_MOUNT_REQUIRED')
        return _review_detached_fresh(envelope)
    import time
    from binding import canonical
    from one_shot import DockerPaperOneShot
    runtime_scope,quarantine,destination=_paper_envelope_scope(envelope,detached=detached,require_fresh=True)
    held_resume=None
    if envelope['schema']=='C11_DOCKER_PAPER_ENVELOPE_V3':
        from paper_held_current_risk_resume import ReviewedHeldResume
        held_resume=ReviewedHeldResume(envelope['held_resume'])
    scope=_paper_envelope_scope_digest(envelope,runtime_scope,quarantine)
    record=canonical(envelope['paper_record'])
    now=lambda:time.time_ns()//1_000_000
    probe=DockerPaperOneShot(None,record,RUNTIME_SHA,CATALOG_SHA,now,scope)
    probe._check_current()
    probe._check_binding()
    image=check(verify_cold_content=False)
    prepare=lambda seed: DockerPaperOneShot(seed,record,RUNTIME_SHA,CATALOG_SHA,now,scope)
    if destination is None:
        return _activate_verified(image,now,quarantine,prepare)
    if held_resume is not None:
        return _activate_verified(image,now,quarantine,prepare,destination=destination,held_resume=held_resume)
    return _activate_verified(image,now,quarantine,prepare,destination=destination)


def activate_docker_paper(expected_pin):
    """Maintain the previous immutable image-envelope contract."""
    import re
    from binding import Hold
    try:
        if (AUTH_SHA is not None or type(expected_pin) is not str
                or not re.fullmatch('[a-f0-9]{64}',expected_pin)):
            raise PermissionError('C11_DOCKER_PAPER_HANDOFF_PIN_REQUIRED')
        envelope,raw=_read_standing_record('/opt/c11_owned_modules','docker_paper_handoff.json',
                                            8192,must_be_root=True)
        if sha256(raw).hexdigest()!=expected_pin:
            raise PermissionError('C11_DOCKER_PAPER_HANDOFF_PIN_REQUIRED')
        return _run_docker_paper_envelope(envelope)
    except (Hold,ImportError,OSError,ValueError,TypeError,KeyError):
        print('C11_DOCKER_PAPER_HANDOFF_REFUSED',file=sys.stderr,flush=True)
        return 2


def _read_detached_paper_envelope():
    """Read only a separate immutable mount supplied by the Docker operator.

    This is the Docker host's delegated input. It is not remote approval;
    the host operator must verify its own authority, image and mount before
    attaching it. Nothing fetches it or derives it from strategy inputs.
    """
    rows=[r.split(' - ',1)[0].split()
          for r in Path('/proc/self/mountinfo').read_text().splitlines()]
    wanted=[row for row in rows if len(row)>5 and row[4]==PAPER_HOST_MOUNT]
    if (len(wanted)!=1 or 'ro' not in wanted[0][5].split(',')
            or any(len(row)>5 and row[4].startswith(PAPER_HOST_MOUNT+'/') for row in rows)):
        raise PermissionError('C11_DOCKER_PAPER_HOST_MOUNT_REQUIRED')
    envelope,_=_read_standing_record(PAPER_HOST_MOUNT,'docker_paper_handoff.json',8192,
                                      must_be_root=True)
    return envelope


def activate_detached_docker_paper():
    """Use unchanged, verified OCI program bytes for isolated and paper state."""
    from binding import Hold
    try:
        if AUTH_SHA is not None:
            raise PermissionError('C11_DOCKER_PAPER_HOST_CONFLICTING_AUTHORITY')
        return _run_docker_paper_envelope(_read_detached_paper_envelope(),detached=True)
    except (Hold,ImportError,OSError,ValueError,TypeError,KeyError):
        print('C11_DOCKER_PAPER_HOST_HANDOFF_REFUSED',file=sys.stderr,flush=True)
        return 2


def activate_supervisor_paper():
    """Fixed original entry; available only with approved one-time host install."""
    from binding import Hold
    import time
    from supervisor_epoch import read_current,check_objects
    from supervisor_relay import available,supervisor_scope
    from one_shot import SupervisorPaperOneShot
    from c11_v4_pin import REVIEWED_SCOPE
    try:
        permit=read_current()
        check_objects(permit)
        _check_paper_destination_feed(permit.publication,permit.floor)
        image=check(verify_cold_content=False)
        scope=dict(REVIEWED_SCOPE,publication_binding=permit.publication_binding,
                   generation_floor=permit.floor,wallet_usdt=1000)
        with supervisor_scope(available()):
            return _activate_verified(image,lambda:time.time_ns()//1_000_000,(),
                lambda seed:SupervisorPaperOneShot(seed,permit),
                destination=(scope,permit.publication),use_local_initial=True)
    except (Hold,ImportError,OSError,ValueError,TypeError,KeyError):
        print('C11_SUPERVISOR_PAPER_REFUSED',file=sys.stderr,flush=True)
        return 2


def activate_operational_selected_paper():
    """Exact installed same-account role; original fresh grants never enter."""
    from binding import Hold
    import time
    from operational_selected_grant import read_current
    from one_shot import SelectedPaperOneShot
    from c11_v4_pin import REVIEWED_SCOPE
    from docker_observer import binding_for
    from supervisor_relay import available,supervisor_scope
    try:
        selected=read_current()
        record, _=selected
        publication=tuple(record['publication'])
        floor=record['generation_floor']
        _check_paper_destination_feed(publication,floor)
        image=check(verify_cold_content=False)
        scope=dict(REVIEWED_SCOPE,publication_binding=binding_for(publication),
                   generation_floor=floor,wallet_usdt=1000)
        clock=lambda:time.time_ns()//1_000_000
        with supervisor_scope(available()):
            return _activate_verified(image,clock,(),
                lambda seed:SelectedPaperOneShot(seed,selected,RUNTIME_SHA,CATALOG_SHA,clock),
                destination=(scope,publication),use_local_initial=True)
    except (Hold,ImportError,OSError,ValueError,TypeError,KeyError,AttributeError):
        print('C11_OPERATIONAL_SELECTED_PAPER_REFUSED',file=sys.stderr,flush=True)
        return 2


def dispatch_entry(argv, legacy, standing, *, standing_required, docker_pin=None, detached_paper=False,
                   supervisor_paper=False, selected_paper=None):
    if selected_paper is not None:
        if (selected_paper in ('candidate','rollback') and not argv and standing_required is False
                and supervisor_paper is True and docker_pin is None and detached_paper is False):
            return activate_operational_selected_paper()
        print('C11_OPERATIONAL_SELECTED_PAPER_REFUSED',file=sys.stderr,flush=True)
        return 2
    if supervisor_paper is not False:
        if (supervisor_paper is True and not argv and standing_required is False
                and docker_pin is None and detached_paper is False):
            return activate_supervisor_paper()
        print('C11_SUPERVISOR_PAPER_REFUSED',file=sys.stderr,flush=True)
        return 2

    if detached_paper is not False:
        if detached_paper is True and not argv and standing_required is False and docker_pin is None:
            return activate_detached_docker_paper()
        print('C11_DOCKER_PAPER_HOST_HANDOFF conflicting entry options',file=sys.stderr,flush=True)
        return 2
    if docker_pin is not None:
        if not argv and standing_required is False:
            return activate_docker_paper(docker_pin)
        print('C11_DOCKER_PAPER_HANDOFF conflicting entry options',file=sys.stderr,flush=True)
        return 2

    if not argv:
        if standing_required is False:
            return legacy()
        from binding import Hold
        try:
            if standing_required is not True:
                raise ValueError('C11_STANDING_ENTRY_FLAG_INVALID')
            return standing(**_standing_entry_inputs())
        except (ImportError, OSError, ValueError, TypeError, Hold):
            print('C11_STANDING_ENTRY_EVIDENCE_UNAVAILABLE',file=sys.stderr,flush=True)
            return 2
    print('C11_NO_NEW_BAKED_OWNER_AUTHORIZATION_NO_OPERATIONAL_ENTRY',file=sys.stderr,flush=True)
    return 2


if __name__=='__main__':
    if sys.argv[1:]==['--review-self-check']:check()
    else:
       import stage_pin
       from supervisor_epoch import MOUNT as SUPERVISOR_ROOT
       raise SystemExit(dispatch_entry(sys.argv[1:],activate,activate_standing_transport,
                                     standing_required=getattr(stage_pin,'STANDING_ENTRY_REQUIRED',False),
                                     docker_pin=getattr(stage_pin,'DOCKER_PAPER_HANDOFF_SHA',None),
                                     detached_paper=os.path.lexists(PAPER_HOST_MOUNT),
                                     supervisor_paper=os.path.lexists(SUPERVISOR_ROOT),
                                     selected_paper=getattr(stage_pin,'OPERATIONAL_SELECTED_ROLE',None)))
