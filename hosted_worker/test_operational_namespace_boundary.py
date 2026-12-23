"""Isolated Docker Linux observation only; not admission or a pid-0 exception."""
from array import array
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile

# The child has a different PID namespace, NO host /proc bind and no privilege.
CHILD = r"""
import fcntl,os,socket,struct,json,sys,site,sysconfig,pwd,stat
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=['/opt/c11','/opt/c11/transport','/opt/c11_owned_modules','/opt/c11_worker']
from operational_writer_transfer import _receive, receive_verified_writer
from paper_runtime import PaperState, _exclusive_fdinfo
from operational_selected_grant import (
    DENIED, _bound_cgroup, proc_instance_identity, verify, verify_role, verify_boot, verify_private_instance,
)
from binding import Hold, canonical
from hashlib import sha256
receipt='a'*64
s=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
s.settimeout(4);s.connect('/c11-op-test/probe.sock')
peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
s.sendall(json.dumps(dict(peer=peer,pid=os.getpid(),pidns=os.readlink('/proc/self/ns/pid'))).encode())
selected_cid=s.recv(64).decode('ascii')
assert len(selected_cid)==64
actual_cgroup=Path('/proc/1/cgroup').read_text()
s.sendall(json.dumps(dict(exact_selected_cgroup_visible=_bound_cgroup(actual_cgroup,selected_cid),
                          hidden_root=(actual_cgroup.strip()=='0::/'))).encode())
if sys.argv[1]=='owner-witness':
    assert os.getuid()==1000 and os.getgid()==2000 and peer[1:]==(0,0)
    base=Path('/c11-op-test')
    anchor=base.lstat()
    listener=(base/'probe.sock').lstat()
    pins_file=(base/'witness-pins.json').lstat()
    assert os.statvfs(base).f_flag & os.ST_RDONLY
    assert stat.S_ISDIR(anchor.st_mode) and stat.S_ISSOCK(listener.st_mode) and stat.S_ISREG(pins_file.st_mode)
    assert [(v.st_uid,v.st_gid,stat.S_IMODE(v.st_mode)) for v in (anchor,listener,pins_file)]==[
        (0,2000,0o750),(0,2000,0o660),(0,2000,0o440)]
    assert actual_cgroup.strip()=='0::/'
    local=proc_instance_identity(Path('/proc/1'))
    challenge=os.urandom(32).hex()
    pins=json.loads(Path('/c11-op-test/witness-pins.json').read_text())
    s.sendall(json.dumps(dict(local=local,challenge=challenge)).encode())
    stage='packet'
    try:
        packet=json.loads(s.recv(20000))
        raw,signature,role,rs,ps,boot,bs,witness,ws=(
            bytes.fromhex(packet[k]) for k in ('grant','signature','role','rs','ps','boot','bs','witness','ws'))
        release,policy=(bytes.fromhex(pins[k]) for k in ('release','policy'))
        now=__import__('time').time_ns()//1_000_000
        # The old native entry must still refuse this actual namespace. The visible
        # cgroup input below is for signature/structural fixture verification only.
        stage='legacy-private-refusal'
        try:
            verify(raw,signature,release_key=release,expected=pins['expected'],cgroup=actual_cgroup,now=now)
        except Hold:
            pass
        else:
            raise AssertionError('C11_OPERATIONAL_OLD_DISPATCH_AUTHORIZED_PRIVATE_CGROUP')
        stage='signature-dependency'
        # Match the sealed entry's normal dependency discovery without admitting
        # the caller's cwd or any fixture bind as a Python import root.
        assert sys.flags.safe_path and not sys.flags.isolated
        installed_home=Path(pwd.getpwnam('ftuser').pw_dir).resolve(strict=True)
        assert installed_home==Path('/home/ftuser') and os.environ.get('HOME')==str(installed_home)
        version=f'python{sys.version_info.major}.{sys.version_info.minor}'
        assert Path(site.getusersitepackages())==installed_home/'.local'/'lib'/version/'site-packages'
        import cryptography
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        deps={Path(p).resolve(strict=True) for p in
              (sysconfig.get_path('purelib'),sysconfig.get_path('platlib'),site.getusersitepackages())
              if p and Path(p).is_dir()}
        origin=Path(cryptography.__file__).resolve(strict=True)
        assert origin in {p/'cryptography'/'__init__.py' for p in deps}
        assert not origin.is_relative_to(Path('/c11-op-test'))
        stage='grant'
        grant=verify(raw,signature,release_key=release,expected=pins['expected'],
                     cgroup=json.loads(witness)['host_cgroup'],now=now)
        assert grant['cid']==selected_cid
        stage='role'
        verify_role(role,rs,public_key=release,policy_key=policy,policy_signature=ps,
                    approved_sha=pins['role_sha'],grant=grant)
        grant_sha=sha256(raw).hexdigest()
        stage='boot'
        verify_boot(boot,bs,policy=policy,row=grant,grant_sha=grant_sha)
        args=dict(policy=policy,grant=grant,grant_sha=grant_sha,local=local,
                  expected_host=pins['host'],expected_daemon=pins['daemon'],challenge=challenge,now=now)
        stage='witness'
        assert verify_private_instance(witness,ws,**args)['cid']==selected_cid
        stage='negative-bindings'
        for change in ({'expected_host':'9'*64},{'expected_daemon':[9,9]},
                       {'challenge':'8'*64},{'now':json.loads(witness)['expires_ms']},
                       {'local':local|{'start_ticks':local['start_ticks']+1}},
                       {'local':local|{'pid_namespace':[4,1]}}):
            try:
                verify_private_instance(witness,ws,**(args|change))
            except Hold:
                pass
            else:
                raise AssertionError('C11_OPERATIONAL_INSTANCE_NEGATIVE_ADMITTED')
        stage='negative-signature'
        try:
            verify_private_instance(witness,ws[:-1],**args)
        except ValueError as exc:
            if type(exc) is not ValueError or str(exc)!='C11_ED25519_SIGNATURE_BAD_FORMAT':
                raise
        else:
            raise AssertionError('C11_OPERATIONAL_INSTANCE_MALFORMED_SIGNATURE_ADMITTED')
        tampered=bytes([ws[0]^1])+ws[1:]
        try:
            verify_private_instance(witness,tampered,**args)
        except Hold as exc:
            if str(exc)!=DENIED:
                raise
        else:
            raise AssertionError('C11_OPERATIONAL_INSTANCE_BAD_SIGNATURE_ADMITTED')
        stage='ready-ack'
        s.sendall(b'authenticated-private-witness-fixture-only')
    except Exception as exc:
        kind=('HOLD' if isinstance(exc,Hold) else
              'ASSERTION' if isinstance(exc,AssertionError) else
              'SOCKET_TIMEOUT' if isinstance(exc,TimeoutError) else
              'IMPORT_ERROR' if isinstance(exc,ImportError) else
              'WIRE_FORMAT' if isinstance(exc,(ValueError,KeyError,TypeError)) else
              'RUNTIME_ERROR')
        diagnostic=f'C11_PRIVATE_WITNESS_CHILD_FAILED {stage} {kind}'
        print(diagnostic,file=sys.stderr,flush=True)
        try:
            s.sendall(diagnostic.encode('ascii'))
        except OSError:
            pass
        raise SystemExit(27)
    assert s.recv(32)==b'fixture-release'
    s.close()
    raise SystemExit(0)
assert sys.argv[1]=='legacy-ofd'
try:
    received=receive_verified_writer(s,receipt)
except PermissionError:
    pass
else:
    os.close(received)
    raise AssertionError('C11_OPERATIONAL_NAMESPACE_UNAUTHENTICATED_FIXTURE_PEER')
fd=_receive(s,receipt)  # kernel observation; not receiver authorization
try:
    try:
        _exclusive_fdinfo(fd)
    except ValueError as why:
        assert str(why)=='C11_INHERITED_WRITER_NOT_EXCLUSIVE'
        with patch('paper_runtime.LOCK',Path('/c11-op-test/writer.lock')):
            try:
                PaperState._adopt_inherited_lock_for_proof(fd)
            except ValueError as refusal:
                assert str(refusal)=='C11_INHERITED_WRITER_NOT_EXCLUSIVE'
            else:
                raise AssertionError('C11_OPERATIONAL_INVISIBLE_LOCK_OWNER_ADMITTED')
        s.sendall(json.dumps(dict(policy_refused=True,ofd_visible=False,native_entered=False)).encode())
        assert s.recv(32)==b'fixture-complete'
    else:
        with patch('paper_runtime.LOCK',Path('/c11-op-test/writer.lock')),patch('paper_runtime.private_mount'):
            with PaperState._adopt_inherited_lock_for_proof(fd) as state:
                state.check_locked()
                os.close(fd);fd=-1
                s.sendall(json.dumps(dict(policy_refused=True,ofd_visible=True,native_entered=True)).encode())
                assert s.recv(32)==b'fixture-complete'
finally:
    if fd>=0:os.close(fd)
s.close()
"""


# Inspect only package visibility in the two existing sealed-image execution
# identities. No state mount, fixture secret, network, or alternate import.
DEPENDENCY_PROBE = r"""
import importlib,importlib.metadata,importlib.util,json,os,pwd,site,sys,sysconfig
from pathlib import Path
home=Path('/home/ftuser')
ver=f'python{sys.version_info.major}.{sys.version_info.minor}'
user_site=home/'.local'/'lib'/ver/'site-packages'
owner=pwd.getpwnam('ftuser')
assert owner.pw_dir==str(home)
origin='missing'
wanted=importlib.util.find_spec('cryptography')
if wanted is not None:
    if not wanted.origin:
        origin='unexpected'
    else:
        package=Path(wanted.origin).resolve()
        global_sites={Path(sysconfig.get_path(k)).resolve() for k in ('purelib','platlib')}
        normal=user_site.resolve()/'cryptography'/'__init__.py'
        origin=('user-site' if package==normal else 'global-site'
                if package in {p/'cryptography'/'__init__.py' for p in global_sites} else 'unexpected')
try:
    importlib.metadata.distribution('cryptography')
    dist=True
except importlib.metadata.PackageNotFoundError:
    dist=False
first=None
allow={'cryptography','cryptography.exceptions','cryptography.hazmat.primitives.asymmetric.ed25519',
       'cryptography.hazmat.bindings._rust','cryptography.hazmat.bindings._rust.openssl',
       '_cffi_backend','cffi'}
for mod in ('cryptography','cryptography.exceptions','cryptography.hazmat.primitives.asymmetric.ed25519'):
    try:
        importlib.import_module(mod)
    except ImportError as exc:
        first=[mod,'IMPORT_ERROR',exc.name if exc.name in allow else 'other-or-unreported']
        break
    except (RuntimeError,OSError,AttributeError):
        first=[mod,'DEPENDENCY_RUNTIME_ERROR','other-or-unreported']
        break
print(json.dumps(dict(
    phase=first, origin=origin, distribution_visible=dist,
    uid_is_packaged_owner=os.getuid()==owner.pw_uid, home_matches=os.getenv('HOME')==str(home),
    site_matches=Path(site.getusersitepackages())==user_site,
    site_enabled=site.ENABLE_USER_SITE is True, site_on_path=str(user_site) in sys.path,
    owner_home_searchable=os.access(home,os.X_OK),
    site_readable=os.access(user_site,os.R_OK|os.X_OK),
    init_readable=os.access(user_site/'cryptography'/'__init__.py',os.R_OK)),sort_keys=True))
"""


def _report_dependency_layout(image):
    fixed=('run','--rm','--pull','never','--network','none','--read-only','--cap-drop','ALL',
           '--security-opt=no-new-privileges')
    cases=(('packaged-default',(),'-B'),
           ('private-fixture',('--user','1000:2000','--env','HOME=/home/ftuser'),'-P'))
    evidence={}
    fields={'phase','origin','distribution_visible','uid_is_packaged_owner','home_matches',
            'site_matches','site_enabled','site_on_path','owner_home_searchable','site_readable','init_readable'}
    modules={'cryptography','cryptography.exceptions','cryptography.hazmat.primitives.asymmetric.ed25519',
             'cryptography.hazmat.bindings._rust','cryptography.hazmat.bindings._rust.openssl',
             '_cffi_backend','cffi','other-or-unreported'}
    for name,identity,flag in cases:
        flags=('-B',) if flag=='-B' else ('-P','-B')
        try:
            report=json.loads(docker(*fixed,*identity,'--entrypoint','python',image,*flags,'-c',DEPENDENCY_PROBE))
            assert type(report) is dict and set(report)==fields
            assert report['origin'] in ('missing','unexpected','user-site','global-site')
            assert all(type(report[k]) is bool for k in fields-{'phase','origin'})
            phase=report['phase']
            assert phase is None or (type(phase) is list and len(phase)==3 and phase[0] in modules
                       and phase[1] in ('IMPORT_ERROR','DEPENDENCY_RUNTIME_ERROR') and phase[2] in modules)
        except (AssertionError,ValueError,subprocess.SubprocessError):
            raise AssertionError(f'C11_PRIVATE_SIGNATURE_DEPENDENCY_LAYOUT {name} REPORT_REFUSED') from None
        evidence[name]=report
    print('C11_PRIVATE_SIGNATURE_DEPENDENCY_LAYOUT',json.dumps(evidence,sort_keys=True),flush=True)
    assert all(entry['phase'] is None and entry['origin'] in ('user-site','global-site') for entry in evidence.values()), (
        'C11_PRIVATE_SIGNATURE_DEPENDENCY_LAYOUT_REFUSED: expected sealed imports under both existing identities')


def docker(*args):
    return subprocess.check_output(('docker','--host=unix:///var/run/docker.sock',*args),text=True,timeout=15,
                                   stderr=subprocess.STDOUT if args[0]=='logs' else None).strip()


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def _keys(directory, kind):
    key=directory/kind
    subprocess.run(('openssl','genpkey','-algorithm','Ed25519','-out',str(key)),check=True,timeout=4)
    der=subprocess.check_output(('openssl','pkey','-in',str(key),'-pubout','-outform','DER'),timeout=4)
    assert der[:12]==bytes.fromhex('302a300506032b6570032100') and len(der)==44
    return key,der[12:].hex()


def _sign(key, domain, body):
    src=key.parent/'sign-input'
    src.write_bytes(domain+b'\0'+body)
    return subprocess.check_output(('openssl','pkeyutl','-sign','-rawin','-inkey',str(key),'-in',str(src)),timeout=4)


def _daemon_identity():
    path='/var/run/docker.sock'
    before=os.stat(path)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as engine:
        engine.settimeout(2)
        engine.connect(path)
        pid,uid,_=struct.unpack('3i',engine.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        # Socket activation may report the root listener (PID 1), not dockerd.
        # The child identity remains independently bound to the exact inspect.
        assert uid==0 and pid>=1
        ticks=_start_ticks(pid)
        after=os.stat(path)
        assert os.path.samestat(before,after)
        return [after.st_dev,after.st_ino],pid,ticks


def _start_ticks(pid):
    return int((Path('/proc')/str(pid)/'stat').read_text().rpartition(')')[2].split()[19])


def _kernel(pid):
    p=Path('/proc')/str(pid)
    out={}
    for name in ('pid','net','cgroup'):
        st=(p/'ns'/name).stat()
        out[name+'_namespace']=[st.st_dev,st.st_ino]
    out['start_ticks']=_start_ticks(pid)
    return out,(p/'cgroup').read_text()


def probe(image, scratch, mode=None):
    if sys.platform!='linux' or not re.fullmatch(r'sha256:[a-f0-9]{64}',image):
        raise AssertionError('C11_OPERATIONAL_NAMESPACE_NOT_EXACT_LINUX_IMAGE')
    owner=mode=='--owner-witness'
    if owner:
        assert os.geteuid()==0 and os.getegid()==0
        _report_dependency_layout(image)
    else:
        assert mode is None and os.geteuid()!=0
    with tempfile.TemporaryDirectory(prefix='namespace-',dir=scratch) as tmp, \
         tempfile.TemporaryDirectory(prefix='witness-owner-',dir=scratch) as secret, \
         socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
        if owner:
            os.chown(tmp,0,2000)
            os.chmod(tmp,0o750)
        writer_path=Path(tmp)/'writer.lock'
        if not owner:
            writer_path.touch(mode=0o600,exist_ok=False)
        listener.bind(f'{tmp}/probe.sock')
        socket_node=Path(tmp)/'probe.sock'
        if owner:
            os.chown(socket_node,0,2000)
        socket_node.chmod(0o660)
        listener.listen(1)
        listener.settimeout(6)
        if owner:
            release,release_pub=_keys(Path(secret),'release')
            policy,policy_pub=_keys(Path(secret),'policy')
            digest=lambda s:sha256(s.encode()).hexdigest()
            expected={k:digest(k) for k in ('install_sha','reservation_sha','runtime','catalog','scope_digest')}
            expected['role']='candidate'
            ids={k:[1,i] for i,k in enumerate(('control','state','reservation','writer','ledger','journal'),1)}
            epoch='a'*32
            role=_canon(dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1',**expected,epoch=epoch,
                            old_image=digest('old_image'),**{k:ids[k] for k in ('control','state','writer','ledger','journal')}))
            host=digest('isolated-host-fixture')
            # Bind the actual default classic local engine socket used by this fixture.
            daemon,daemon_pid,daemon_ticks=_daemon_identity()
            (Path(tmp)/'witness-pins.json').write_bytes(_canon(dict(
                release=release_pub,policy=policy_pub,expected=expected,role_sha=sha256(role).hexdigest(),host=host,daemon=daemon)))

            pinfile=Path(tmp)/'witness-pins.json'
            os.chown(pinfile,0,2000)
            pinfile.chmod(0o440)
        account='1000:2000' if owner else f'{os.getuid()}:{os.getgid()}'
        fixture_args=('owner-witness',) if owner else ('legacy-ofd',)
        writable_lock=() if owner else ('--mount',f'type=bind,src={writer_path},dst=/c11-op-test/writer.lock')
        cid=docker('create','--pull','never','--network','none','--read-only','--cgroupns','private','--cap-drop','ALL',
                   '--security-opt=no-new-privileges','--user',account,
                   '--env','HOME=/home/ftuser',
                   '--mount',f'type=bind,src={tmp},dst=/c11-op-test,readonly',
                   *writable_lock,
                   '--entrypoint','python',image,'-P','-B','-c',CHILD,*fixture_args)
        if re.fullmatch('[a-f0-9]{64}',cid) is None:
            raise AssertionError('C11_OPERATIONAL_NAMESPACE_UNBOUND_FIXTURE')
        try:
            docker('start',cid)
            try:
                child=listener.accept()[0]
            except TimeoutError as exc:
                # This is the exact isolated child, not service-wide logs.
                diagnostic=docker('logs','--tail','20',cid)
                raise AssertionError('C11_OPERATIONAL_NAMESPACE_EXPECTED_PID1_CONNECTION: '+diagnostic) from exc
            with child:
                child.settimeout(4)
                sender,uid,gid=struct.unpack('3i',child.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                expected_ids=(1000,2000) if owner else (os.getuid(),os.getgid())
                assert (uid,gid)==expected_ids and sender>1
                before=json.loads(docker('inspect',cid))[0]
                assert (before['Id'],before['Image'],before['State']['Pid'],before['State']['Running'])==(
                    cid,image,sender,True)
                assert before['HostConfig']['NetworkMode']=='none' and before['HostConfig']['PidMode'] in ('','private')
                report=json.loads(child.recv(256))
                assert set(report)=={'peer','pid','pidns'} and report['pidns']!=os.readlink('/proc/self/ns/pid')
                assert report['peer'][1:]==([0,0] if owner else [os.getuid(),os.getgid()])
                assert report['peer'][0] in (0,os.getpid())
                assert report['pid']==1
                child.sendall(cid.encode('ascii'))
                cgroup_observation=json.loads(child.recv(256))
                assert set(cgroup_observation)=={'exact_selected_cgroup_visible','hidden_root'}
                assert all(type(value) is bool for value in cgroup_observation.values())
                if before['HostConfig']['CgroupnsMode']=='private':
                    assert cgroup_observation==dict(exact_selected_cgroup_visible=False,hidden_root=True)
                if owner:
                    claim=json.loads(child.recv(1024))
                    assert set(claim)=={'local','challenge'} and re.fullmatch('[a-f0-9]{64}',claim['challenge'])
                    pidfd=os.pidfd_open(sender)
                    try:
                        import select,time
                        alive=select.poll();alive.register(pidfd,select.POLLIN)
                        identity,host_cgroup=_kernel(sender)
                        assert claim['local']==identity and not alive.poll(0)
                        assert host_cgroup.strip().rsplit('/',1)[-1] in (cid,'docker-'+cid+'.scope')
                        found=json.loads(docker('inspect',cid))[0]
                        assert (found['Id'],found['Image'],found['State']['Pid'],found['State']['Running'])==(cid,image,sender,True)
                        assert _kernel(sender)==(identity,host_cgroup) and not alive.poll(0)
                        assert _daemon_identity()==(daemon,daemon_pid,daemon_ticks)
                        now=time.time_ns()//1_000_000
                        grant=dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1',**ids,**expected,epoch=epoch,
                                   wallet_usdt=1000,dry_run=True,held_count=1,issued_ms=now-50,expires_ms=now+15_000,
                                   publication=[2,3,4,5],generation_floor=1,cid=cid,image=image[7:],
                                   **{k:digest(k) for k in ('old_image','prior_cid','nonce','backup_sha','trades_sha','journal_sha','bootproof_sha','network_id')})
                        raw=_canon(grant); grant_sha=sha256(raw).hexdigest()
                        boot_keys=set('epoch role install_sha reservation_sha scope_digest old_image image prior_cid cid backup_sha bootproof_sha nonce runtime catalog control state writer ledger journal held_count network_id'.split())
                        bindings={k:grant[k] for k in boot_keys}
                        boot=_canon(dict(bindings,schema='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1',grant_sha=grant_sha))
                        witness=_canon(dict(bindings,schema='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_INSTANCE_V1',
                            grant_sha=grant_sha,reservation=grant['reservation'],publication=grant['publication'],
                            host=host,daemon=daemon,host_pid=sender,host_cgroup=host_cgroup,
                            challenge=claim['challenge'],issued_ms=now,expires_ms=now+10_000,**identity))
                        packet=dict(grant=raw,signature=_sign(release,b'C11/OPERATIONAL-SAME-ACCOUNT-SELECTED/V1',raw),
                            role=role,rs=_sign(release,b'C11/OPERATIONAL-SAME-ACCOUNT-ROLE/V1',role),
                            ps=_sign(policy,b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-ROLE/V1',role),
                            boot=boot,bs=_sign(policy,b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-BOOT/V1',boot),
                            witness=witness,ws=_sign(policy,b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-INSTANCE/V1',witness))
                        assert _kernel(sender)==(identity,host_cgroup) and not alive.poll(0)
                        child.sendall(_canon({k:v.hex() for k,v in packet.items()}))
                        expected=b'authenticated-private-witness-fixture-only'
                        try:
                            ack=child.recv(128)
                        except TimeoutError:
                            ack=b''
                            actual='deadline'
                        else:
                            actual='EOF' if not ack else 'unexpected-object'
                        if ack!=expected:
                            marker=rb'C11_PRIVATE_WITNESS_CHILD_FAILED (?:packet|legacy-private-refusal|signature-dependency|grant|role|boot|witness|negative-bindings|negative-signature|ready-ack) (?:HOLD|ASSERTION|SOCKET_TIMEOUT|IMPORT_ERROR|WIRE_FORMAT|RUNTIME_ERROR)'
                            log=docker('logs','--tail','12',cid).encode('utf-8')
                            hit=re.fullmatch(marker,ack) or next((m for row in log.splitlines() if (m:=re.fullmatch(marker,row))),None)
                            failure=hit.group().decode('ascii') if hit else 'C11_PRIVATE_WITNESS_CHILD_NO_TYPED_ERROR'
                            raise AssertionError(f'{failure}; expected=authenticated-private-witness-fixture-only; actual={actual}')
                        assert not alive.poll(0)
                    finally:
                        os.close(pidfd)
                    child.sendall(b'fixture-release')
                    assert docker('wait',cid)=='0'
                    print('C11_OPERATIONAL_OWNER_WITNESS_FIXTURE',json.dumps({
                        'host_verified_exact_child_pid':True,'distinct_pid_namespace':True,
                        'child_peer_pid_visible':report['peer'][0]!=0,'child_peer_uid_gid_visible':True,
                        'packaged_uid_gid':True,'signed_private_instance_fixture':True,
                        'authorized_to_start':False,**cgroup_observation},sort_keys=True))
                    return
                with writer_path.open('r+b') as writer, writer_path.open('r+b') as competitor:
                    fcntl.flock(writer,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    packet=b'writer:'+b'a'*64
                    assert child.sendmsg([packet],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array('i',[writer.fileno()]))])==len(packet)
                    transfer=json.loads(child.recv(256))
                    assert transfer in (
                        dict(policy_refused=True,ofd_visible=False,native_entered=False),
                        dict(policy_refused=True,ofd_visible=True,native_entered=True))
                    if transfer['native_entered']:
                        writer.close()
                    try:
                        fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        pass
                    else:
                        raise AssertionError('C11_OPERATIONAL_NAMESPACE_SECOND_WRITER_ADMITTED')
                    child.sendall(b'fixture-complete')
            assert docker('wait',cid)=='0'
            print('C11_OPERATIONAL_NAMESPACE_FIXTURE',json.dumps({
                'host_verified_exact_child_pid':True,'distinct_pid_namespace':True,
                'child_peer_pid_visible':report['peer'][0]!=0,
                'child_peer_uid_gid_visible':True,'authorized_to_start':False,**transfer,**cgroup_observation},sort_keys=True))
        finally:
            docker('rm','-f',cid)


if __name__=='__main__':
    probe(*sys.argv[1:])
