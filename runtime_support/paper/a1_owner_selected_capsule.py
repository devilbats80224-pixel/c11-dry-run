"""Publish exactly the independently attested selected-Worker capsule.

The existing root maintenance controller owns the canonical reservation OFD.
This component has no launch, backend command, signer or permission interface.
It reads fixed previously authenticated custody; it never mints approval.
"""
from hashlib import sha256
import json
import os
import time
from pathlib import Path
import re
import stat

from .a1_owner_enrollment_plan import _read_fixed_owner_record, _canonical
from .a1_owner_daemon_inventory import installed_snapshot,check_scope,_path_components,require_fixed_cli_daemon
from .a1_owner_public_signature import pinned_keys, verify_capsule_signatures

DENIED='PAPER_OWNER_SELECTED_CAPSULE_REFUSED'
RESERVATION='account-transition.lock'
HOLD='account-transition.hold'
FILE='operational-selected.{}.json'
HEX=re.compile(r'[a-f0-9]{64}')


def require(value):
    if not value:
        raise PermissionError(DENIED)


def _same_physical_owner_lease(control, reservation):
    """Verify the controller's exact OFD, not merely contention by someone."""
    root=os.fstat(control)
    handle=os.fstat(reservation)
    require(stat.S_ISDIR(root.st_mode) and root.st_uid==0 and root.st_gid==2000
            and stat.S_IMODE(root.st_mode)==0o750
            and stat.S_ISREG(handle.st_mode) and handle.st_uid==0 and handle.st_gid==2000
            and stat.S_IMODE(handle.st_mode)==0o440 and handle.st_nlink==1 and handle.st_size==0
            and os.path.samestat(handle,os.stat(RESERVATION,dir_fd=control,follow_symlinks=False)))
    rows=[x.split() for x in Path(f'/proc/self/fdinfo/{reservation}').read_text().splitlines()
          if x.startswith('lock:')]
    require(len(rows)==1 and len(rows[0])==9)
    row=rows[0]
    require(re.fullmatch(r'[0-9]+:',row[1]) and row[2:5]==['FLOCK','ADVISORY','WRITE']
            and row[5]==str(os.getpid()) and row[7:]==['0','EOF'])
    m=re.fullmatch(r'([a-fA-F0-9]+):([a-fA-F0-9]+):([0-9]+)',row[6])
    require(m is not None and (int(m[1],16),int(m[2],16),int(m[3]))==
            (os.major(handle.st_dev),os.minor(handle.st_dev),handle.st_ino))
    return [root.st_dev,root.st_ino],[handle.st_dev,handle.st_ino]


def _readonly_capsule(review, sha):
    fd=os.open('verified-operational-capsule.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
               dir_fd=review)
    try:
        a=os.fstat(fd)
        require(stat.S_ISREG(a.st_mode) and a.st_uid==0 and a.st_nlink==1
                and stat.S_IMODE(a.st_mode)==0o400 and 0<a.st_size<=19000)
        raw=os.pread(fd,19001,0)
        b=os.fstat(fd)
        require(a.st_size==len(raw) and (a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(b.st_size,b.st_mtime_ns,b.st_ctime_ns)
                and os.path.samestat(a,os.stat('verified-operational-capsule.json',dir_fd=review,follow_symlinks=False))
                and sha256(raw).hexdigest()==sha)
        return raw
    finally:
        os.close(fd)



def _check_capsule_payload(raw, policy, now_ms):
    outer=json.loads(raw)
    require(type(outer) is dict and set(outer)=={'grant','signature','boot','boot_signature'}
            and _canonical(outer)==raw
            and all(type(x) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',x) for x in outer.values()))
    grant_raw,boot_raw=(bytes.fromhex(outer[k]) for k in ('grant','boot'))
    grant,boot=json.loads(grant_raw),json.loads(boot_raw)
    require(type(grant) is dict and type(boot) is dict and _canonical(grant)==grant_raw
            and _canonical(boot)==boot_raw and sha256(grant_raw).hexdigest()==policy['grant_sha']
            and grant.get('schema')=='C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1'
            and boot.get('schema')=='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1'
            and boot.get('grant_sha')==policy['grant_sha']
            and type(grant.get('issued_ms')) is int and type(grant.get('expires_ms')) is int
            and grant['issued_ms']<=now_ms<grant['expires_ms']<=grant['issued_ms']+120000)
    for field in ('epoch','role','control','reservation','cid','image','prior_cid','old_image','backup_sha','bootproof_sha','network_id'):
        require(grant.get(field)==policy[field] and (field=='reservation' or boot.get(field)==policy[field]))
    return outer


def _create_exact(directory, name, bytes_):
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o440,dir_fd=directory)
    try:
        os.fchown(fd,0,2000)
        os.fchmod(fd,0o440)
        require(os.write(fd,bytes_)==len(bytes_))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.fsync(directory)



def _owner_pointer(directory, name, cap):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
    try:
        a=os.fstat(fd)
        raw=os.pread(fd,cap+1,0)
        b=os.fstat(fd)
        require(stat.S_ISREG(a.st_mode) and a.st_uid==0 and a.st_gid==2000 and a.st_nlink==1
                and stat.S_IMODE(a.st_mode)==0o440 and 0<len(raw)==a.st_size<=cap
                and (a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(b.st_size,b.st_mtime_ns,b.st_ctime_ns)
                and os.path.samestat(a,os.stat(name,dir_fd=directory,follow_symlinks=False)))
        return raw,(a.st_dev,a.st_ino,a.st_mtime_ns,a.st_ctime_ns)
    finally:
        os.close(fd)


def _advance_verified_hold(review, control, policy, recheck, inventory):
    desired=(policy['grant_sha']+'\n').encode()
    if policy['role']=='candidate':
        try:
            os.stat(HOLD,dir_fd=control,follow_symlinks=False)
        except FileNotFoundError:
            _create_exact(control,HOLD,desired)
            return
    retired=_read_fixed_owner_record(review,'verified-retired-selected-capsule.json')
    require(set(retired)=={'schema','epoch','old_grant_sha','old_capsule_sha','old_selected_cid',
                          'new_grant_sha','new_backup_sha','census_sha','outcome','consumed_sha'}
            and retired['schema']=='C11_OWNER_SELECTED_PRIOR_RETIRED_V1'
            and all(type(retired[k]) is str and HEX.fullmatch(retired[k]) for k in
                    ('old_grant_sha','old_capsule_sha','old_selected_cid','consumed_sha'))
            and retired['outcome']==('candidate-failed-held' if policy['role']=='rollback' else 'completed-retired')
            and retired['old_selected_cid']==policy['prior_cid']
            and retired['epoch']==policy['epoch'] and retired['new_grant_sha']==policy['grant_sha']
            and retired['new_backup_sha']==policy['backup_sha'] and retired['census_sha']==policy['census_sha']
            and retired['old_grant_sha']!=policy['grant_sha'])
    prior=[engine['containers'][retired['old_selected_cid']] for engine in inventory.values()
           if retired['old_selected_cid'] in engine['containers']]
    require(len(prior)==1 and prior[0][0]=='exited')
    old_pointer=_owner_pointer(control,HOLD,65)
    require(old_pointer[0]==(retired['old_grant_sha']+'\n').encode())
    old_capsule,_=_owner_pointer(control,FILE.format(retired['old_grant_sha']),19000)
    require(sha256(old_capsule).hexdigest()==retired['old_capsule_sha'])
    outer=json.loads(old_capsule)
    require(type(outer) is dict and _canonical(outer)==old_capsule
            and set(outer)=={'grant','signature','boot','boot_signature'})
    grant_raw=bytes.fromhex(outer['grant'])
    previous=json.loads(grant_raw)
    require(type(previous) is dict and _canonical(previous)==grant_raw
            and sha256(grant_raw).hexdigest()==retired['old_grant_sha']
            and previous.get('cid')==retired['old_selected_cid'] and previous.get('epoch')==retired['epoch'])
    outcome=_read_fixed_owner_record(review,'verified-retired-selected-outcome.json')
    require(outcome==dict(schema='C11_OWNER_NATIVE_SELECTED_OUTCOME_V1',epoch=retired['epoch'],
                          cid=retired['old_selected_cid'],grant_sha=retired['old_grant_sha'],
                          consumed_sha=retired['consumed_sha'],outcome=retired['outcome']))
    # Keep both the old capsule and a durable literal copy of its pointer.
    _create_exact(control,'operational-selected.'+retired['old_grant_sha']+'.retired-hold',old_pointer[0])
    staged='operational-selected.'+policy['grant_sha']+'.next-hold'
    _create_exact(control,staged,desired)
    recheck()
    # All sanctioned pointer writers require this same physical EX OFD.
    # Compare the actual old inode/content, then atomically install new.
    require(_owner_pointer(control,HOLD,65)==old_pointer)
    os.replace(staged,HOLD,src_dir_fd=control,dst_dir_fd=control)
    os.fsync(control)
    require(_owner_pointer(control,HOLD,65)[0]==desired)


def publish_selected_capsule(*, review_fd, control_fd, reservation_fd, verified_cutover):
    """Root-only last step before starting the selected stopped instance.

    verified_cutover is the independently observed *same transaction* custody
    recheck, not booleans from the CLI, capsule, environment or sudo options.
    The caller retains the same EX OFD through native readiness ACK. There is
    no retry or cleanup on uncertain writes; preserve prior capsule bytes.
    """
    require(os.geteuid()==0)
    control,reservation=_same_physical_owner_lease(control_fd,reservation_fd)
    policy=_read_fixed_owner_record(review_fd,'verified-operational-capsule-readback.json')
    required={'schema','epoch','role','control','reservation','capsule_sha','grant_sha',
              'cid','image','prior_cid','old_image','backup_sha','bootproof_sha','daemon_identities','census_sha','trust_pin','selected_daemon','state_volume','retired_original','network_id'}
    require(set(policy)==required and policy['schema']=='C11_OWNER_SELECTED_VERIFIED_CAPSULE_V1'
            and policy['role'] in ('candidate','rollback') and policy['control']==control
            and policy['reservation']==reservation
            and type(policy['epoch']) is str and re.fullmatch(r'[a-f0-9]{32}',policy['epoch'])
            and all(type(policy[k]) is str and HEX.fullmatch(policy[k]) for k in
                    ('capsule_sha','grant_sha','cid','image','prior_cid','old_image','backup_sha','bootproof_sha','census_sha','trust_pin','network_id')))
    actual_keys=required-{'schema','capsule_sha','grant_sha','daemon_identities'}
    require(type(verified_cutover) is dict and set(verified_cutover)==actual_keys
            and all(verified_cutover[k]==policy[k] for k in actual_keys))
    saved=policy['daemon_identities']
    require(type(saved) is dict and all(type(k) is str and re.fullmatch('[1-9][0-9]{0,9}',k)
                                      and type(v) is list for k,v in saved.items()))
    pins={int(k):tuple(v) for k,v in saved.items()}
    def recheck():
        require(_same_physical_owner_lease(control_fd,reservation_fd)==(control,reservation))
        # Root's externally reviewed census also checks effective ancestry
        # and continuously enforced mutation scope. Docker readback alone
        # is never accepted as a universal writer fence.
        actual=installed_snapshot(pins)
        require(sha256(_canonical(actual)).hexdigest()==policy['census_sha'])
        roots={pid:Path('/proc')/str(pid)/'root' for pid in pins}
        daemon=policy['selected_daemon']
        require(type(daemon) is int and daemon in roots)
        from .a1_fresh_install_bridge import EPOCHS
        state=str(EPOCHS/policy['epoch']/'state')
        parent=_path_components(roots[daemon],state)
        protected={parent[-1]}
        for name in ('c11-paper.writer.lock','trades.c11.paper.sqlite','intents.sqlite'):
            chain=_path_components(roots[daemon],state+'/'+name)
            require(chain[:-1]==parent)
            protected.add(chain[-1])
        require(len(protected)==4)
        retired=policy['retired_original']
        require(type(retired) is list and len(retired)==(1 if policy['role']=='rollback' else 0)
                and all(type(x) is str and HEX.fullmatch(x) for x in retired))
        if retired:
            # The old container is preserved for audit; never start an exited
            # consumed instance. Only admit this exact, independently verified
            # retired alias in the current exclusive owner scope.
            from .a1_supervisor_runtime import _call,_listing
            original=_listing(_call(('inspect','--type','container',retired[0])),DENIED)
            require(original['Id']==retired[0] and original['Image']=='sha256:'+policy['old_image']
                    and original['State']['Status']=='exited' and original['State']['Pid']==0
                    and original['State']['Running'] is False and original['HostConfig']['RestartPolicy']['Name']=='no')
        check_scope(actual,namespace_roots=roots,state_ancestor_chain=parent,protected=frozenset(protected),
                    scoped_daemon=daemon,scoped_volume=policy['state_volume'],
                    predecessor=policy['prior_cid'],successor=policy['cid'],retired=tuple(retired))
        return actual
    recheck()
    blob=_readonly_capsule(review_fd,policy['capsule_sha'])
    parsed=_check_capsule_payload(blob,policy,time.time_ns()//1_000_000)
    anchor=_read_fixed_owner_record(review_fd,'verified-standing-public-trust.json')
    verify_capsule_signatures(parsed,*pinned_keys(anchor,policy['trust_pin'],_canonical))
    # Retain the immutable capsule by content; activate only its digest
    # pointer after repeated owner/census proof. A prior HOLD never overwritten.
    name=FILE.format(policy['grant_sha'])
    _create_exact(control_fd,name,blob)
    census=recheck()
    _advance_verified_hold(review_fd,control_fd,policy,recheck,census)
    recheck()
    return policy['grant_sha']


def _state_record(directory, name):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
    try:
        a=os.fstat(fd)
        require(stat.S_ISREG(a.st_mode) and (a.st_uid,a.st_gid)==(1000,2000)
                and a.st_nlink==1 and stat.S_IMODE(a.st_mode)==0o600 and 0<a.st_size<=4096)
        raw=os.pread(fd,4097,0)
        b=os.fstat(fd)
        require(a.st_size==len(raw) and (a.st_mtime_ns,a.st_ctime_ns)==(b.st_mtime_ns,b.st_ctime_ns)
                and os.path.samestat(a,os.stat(name,dir_fd=directory,follow_symlinks=False)))
        document=json.loads(raw)
        require(type(document) is dict)
        return document,raw
    finally:
        os.close(fd)



def _ready_commit(directory, name):
    """Missing barrier is transient; present malformed barrier is fatal."""
    leaf=name+'.commit'
    fd=os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
    try:
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and (info.st_uid,info.st_gid)==(1000,2000)
                and info.st_nlink==1 and stat.S_IMODE(info.st_mode)==0o600 and info.st_size==0
                and os.path.samestat(info,os.stat(leaf,dir_fd=directory,follow_symlinks=False)))
        os.fsync(fd)
        os.fsync(directory)
    finally:
        os.close(fd)


def _check_ack(ack,consumed_raw,consumed,status,grant,grant_sha,ticks):
    require(set(ack)=={'schema','approval_sha','consumed_sha','epoch','cid','runtime','start_ticks','at_ms'}
            and ack['schema']=='C11_NATIVE_SELECTED_READY_V1' and ack['approval_sha']==grant_sha
            and ack['consumed_sha']==sha256(consumed_raw).hexdigest()
            and ack['epoch']==grant['epoch'] and ack['cid']==grant['cid'] and ack['runtime']==grant['runtime']
            and type(ack['start_ticks']) is int and ack['start_ticks']==ticks
            and set(consumed)=={'schema','approval_sha','manifest_sha','catalog_sha','at_ms'}
            and consumed['schema']=='c11-compatible-six-consumed-v1'
            and consumed['approval_sha']==grant_sha and consumed['manifest_sha']==grant['runtime']
            and consumed['catalog_sha']==grant['catalog']
            and set(status)=={'phase','code','wall_ms'} and status['phase'] in ('NATIVE_WORKER_READY','NATIVE_RUN_ENTERED')
            and status['code']=='OK' and all(type(x) is int for x in (consumed['at_ms'],ack['at_ms'],status['wall_ms']))
            and grant['issued_ms']<=consumed['at_ms']<=status['wall_ms']<=ack['at_ms']<=grant['expires_ms'])



class SelectedAckPending(Exception):
    """Only a missing prepublication barrier is an eligible transient."""


def _verify_proc_fields(status_text, raw_env, expected_env, *, hostname, home):
    fields={}
    for line in status_text.splitlines():
        k,sep,value=line.partition(':')
        if sep and k in {'Uid','Gid','CapInh','CapPrm','CapEff','CapBnd','CapAmb','NoNewPrivs'}:
            require(k not in fields)
            fields[k]=value.split()
    require(fields.get('Uid')==['1000']*4 and fields.get('Gid')==['2000']*4 and fields.get('NoNewPrivs')==['1'])
    for key in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb'):
        value=fields.get(key)
        require(type(value) is list and len(value)==1 and re.fullmatch(r'0{16}',value[0]))
    require(type(raw_env) is bytes and 0<len(raw_env)<=65536 and raw_env.endswith(b'\0'))
    actual={}
    for raw in raw_env[:-1].split(b'\0'):
        k,sep,v=raw.partition(b'=')
        require(sep and k and k not in actual)
        actual[k]=v
    expected={}
    for entry in expected_env:
        k,sep,v=entry.encode().partition(b'=')
        require(sep and k and k not in expected)
        expected[k]=v
    # Docker may supply these two noncredential values outside Config.Env.
    # Compare, never accept arbitrary extra environment or print any value.
    if b'HOSTNAME' in actual and b'HOSTNAME' not in expected:
        require(type(hostname) is str and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}',hostname))
        expected[b'HOSTNAME']=hostname.encode()
    if b'HOME' in actual and b'HOME' not in expected:
        require(type(home) is str and re.fullmatch(r'/(?:[A-Za-z0-9_.-]+/?)*',home)
                and not any(x in ('.','..') for x in home.split('/')))
        expected[b'HOME']=home.encode()
    require(actual==expected)


def _inspect_selected_kernel(pid,expected_env,hostname,*,expected_control,expected_state):
    from .a1_fresh_install_bridge import verify_no_outbound_default
    p=Path('/proc')/str(pid)
    net=(p/'ns/net').stat()
    require(not os.path.samestat(net,Path('/proc/self/ns/net').stat()))
    for where,expected in (('run/c11-paper-supervisor',expected_control),('c11-paper',expected_state)):
        mount=(p/'root'/where).stat()
        require(stat.S_ISDIR(mount.st_mode) and [mount.st_dev,mount.st_ino]==expected)
    verify_no_outbound_default((p/'net/route').read_text(),(p/'net/ipv6_route').read_text())
    with (p/'environ').open('rb') as fd:
        raw=fd.read(65537)
    # The exact read-only image supplies UID 1000's default HOME. Refuse
    # ambiguous or absent passwd identity only if Docker injected HOME.
    home=None
    if not any(item.startswith('HOME=') for item in expected_env) and any(v.startswith(b'HOME=') for v in raw.split(b'\0')):
        fd=os.open(p/'root/etc/passwd',os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        try:
            st=os.fstat(fd)
            require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_mode&0o022==0 and 0<st.st_size<=65536)
            data=os.pread(fd,65537,0)
            require(len(data)==st.st_size and os.path.samestat(st,(p/'root/etc/passwd').lstat()))
        finally:
            os.close(fd)
        homes=[entry[5] for line in data.decode().splitlines() if len(entry:=line.split(':'))==7 and entry[2]=='1000']
        require(len(homes)==1)
        home=homes[0]
    _verify_proc_fields((p/'status').read_text(),raw,expected_env,hostname=hostname,home=home)
    require(os.path.samestat(net,(p/'ns/net').stat()))
    return net.st_dev,net.st_ino


def _verify_started_instance(row,cid,image,expected_pid=None):
    state=row['State']
    pid=state['Pid']
    require(row['Id']==cid and row['Image']==image and state['Running'] is True and state['Status']=='running'
            and type(pid) is int and pid>1 and (expected_pid is None or pid==expected_pid))
    return pid


def _start_exact_inspect(backend,listing,*,cid,image,check_daemon):
    check_daemon()
    backend(('start',cid))       # do not use display text as authority
    check_daemon()
    measured=listing(backend(('inspect','--type','container',cid)),DENIED)
    return _verify_started_instance(measured,cid,image)


def verify_native_selected_ack(*, control_fd, reservation_fd, state_fd, grant, grant_sha, selected_daemon, daemon_pin, expected_pid, state_volume):
    """Exact native ABI ACK while root still owns the same reservation.

    A caller may poll the packet before first real candle; a successful ACK is
    not itself the strategy or simulated-market acceptance receipt.
    """
    require(os.geteuid()==0 and type(grant) is dict and type(grant_sha) is str and HEX.fullmatch(grant_sha)
            and sha256(_canonical(grant)).hexdigest()==grant_sha
            and all(type(grant.get(k)) is str and HEX.fullmatch(grant[k]) for k in ('cid','image','nonce')))
    lease=_same_physical_owner_lease(control_fd,reservation_fd)
    require(lease==(grant['control'],grant['reservation']))
    expected_pointer=(grant_sha+'\n').encode()
    require(_owner_pointer(control_fd,HOLD,65)[0]==expected_pointer)
    account=os.fstat(state_fd)
    require([account.st_dev,account.st_ino]==grant['state'])
    from .a1_supervisor_runtime import _call,_listing,_capture_operational_peer,_unique_writer_pid
    selected=grant['cid']
    require_fixed_cli_daemon(selected_daemon,daemon_pin)
    status=_listing(_call(('inspect','--type','container',selected)),DENIED)
    from .a1_supervisor_runtime import _read_installed
    from .a1_oci_scope import verify_running_envelope,verify_selected_named_network,verify_selected_mount_declaration
    from .a1_fresh_install_bridge import outbound_disabled_network
    installed=_read_installed()
    network_name=installed.public_network
    network=_listing(_call(('network','inspect',network_name)),DENIED)
    verify_selected_named_network(status,network,installed_name=network_name,expected_id=grant['network_id'],running=True)
    outbound_disabled_network()
    verify_running_envelope(status,installed_image='sha256:'+grant['image'],public_network=network_name,
                            installed_environment_sha256=installed.environment_sha256)
    verify_selected_mount_declaration(status,state_volume=state_volume,publisher_volume=installed.publisher_volume)
    pid=_verify_started_instance(status,selected,'sha256:'+grant['image'],expected_pid)
    pidfd=os.pidfd_open(pid)
    try:
        peer=_capture_operational_peer(selected,pid,pidfd)
        require(list(peer['ledger'])==grant['ledger'] and list(peer['writer'])==grant['writer'])
        require(peer['cgroup'].rsplit('/',1)[-1] in (selected,'docker-'+selected+'.scope'))
        name=grant['nonce']
        ready='c11-native-selected.'+name+'.ready'
        worker_net=_inspect_selected_kernel(pid,status['Config']['Env'],status['Config']['Hostname'],
                                            expected_control=grant['control'],expected_state=grant['state'])
        require(_capture_operational_peer(selected,pid,pidfd)==peer)
        try:
            _ready_commit(state_fd,ready)
        except FileNotFoundError as exc:
            raise SelectedAckPending from exc
        try:
            consumed,consumed_raw=_state_record(state_fd,'c11-compatible-six.review-'+name+'.consumed')
            ack,ack_raw=_state_record(state_fd,ready)
        except FileNotFoundError as exc:
            raise PermissionError(DENIED) from exc
        try:
            startup,_=_state_record(state_fd,'c11-native-owned-startup-status.json')
        except FileNotFoundError as exc:
            raise PermissionError(DENIED) from exc
        _check_ack(ack,consumed_raw,consumed,startup,grant,grant_sha,peer['start_ticks'])
        _unique_writer_pid(Path('/proc/locks').read_text(),
                           os.stat('c11-paper.writer.lock',dir_fd=state_fd,follow_symlinks=False),pid)
        after=_listing(_call(('inspect','--type','container',selected)),DENIED)
        _verify_started_instance(after,selected,'sha256:'+grant['image'],pid)
        verify_running_envelope(after,installed_image='sha256:'+grant['image'],public_network=network_name,
                                installed_environment_sha256=installed.environment_sha256)
        current_net=_listing(_call(('network','inspect',network_name)),DENIED)
        verify_selected_named_network(after,current_net,installed_name=network_name,expected_id=grant['network_id'],running=True)
        verify_selected_mount_declaration(after,state_volume=state_volume,publisher_volume=installed.publisher_volume)
        outbound_disabled_network()
        require(_inspect_selected_kernel(pid,after['Config']['Env'],after['Config']['Hostname'],
                                         expected_control=grant['control'],expected_state=grant['state'])==worker_net
                and _capture_operational_peer(selected,pid,pidfd)==peer
                and _same_physical_owner_lease(control_fd,reservation_fd)==lease
                and _owner_pointer(control_fd,HOLD,65)[0]==expected_pointer)
        require_fixed_cli_daemon(selected_daemon,daemon_pin)
        return dict(state='NATIVE_SELECTED_READY',ack_sha=sha256(ack_raw).hexdigest(),
                    grant_sha=grant_sha,first_closed_decision_verified=False)
    finally:
        os.close(pidfd)


def _await_native_selected(read, limit, *, clock=time.monotonic, pause=time.sleep):
    while clock()<limit:
        try:
            return read()
        except SelectedAckPending:
            pause(.15)
    raise PermissionError(DENIED)


def start_published_selected(*, review_fd, control_fd, reservation_fd, state_fd, grant_sha):
    """Owner dispatcher for one already published capsule and its native ACK.

    Existing maintenance transaction retains the exact reservation OFD.
    No shell, alternate daemon/CID, wait past expiry, or retry is supported.
    """
    require(os.geteuid()==0 and type(grant_sha) is str and HEX.fullmatch(grant_sha))
    policy=_read_fixed_owner_record(review_fd,'verified-operational-capsule-readback.json')
    require(policy.get('grant_sha')==grant_sha and _owner_pointer(control_fd,HOLD,65)[0]==(grant_sha+'\n').encode())
    lease=_same_physical_owner_lease(control_fd,reservation_fd)
    require(lease==(policy.get('control'),policy.get('reservation')))
    raw,_=_owner_pointer(control_fd,FILE.format(grant_sha),19000)
    require(sha256(raw).hexdigest()==policy['capsule_sha'])
    outer=_check_capsule_payload(raw,policy,time.time_ns()//1_000_000)
    trust=_read_fixed_owner_record(review_fd,'verified-standing-public-trust.json')
    verify_capsule_signatures(outer,*pinned_keys(trust,policy['trust_pin'],_canonical))
    grant=json.loads(bytes.fromhex(outer['grant']))
    account=os.fstat(state_fd)
    require([account.st_dev,account.st_ino]==grant['state'])
    from .a1_supervisor_runtime import _call,_listing
    old_id,cid=grant['prior_cid'],grant['cid']
    daemon=policy['selected_daemon']
    daemon_pin=tuple(policy['daemon_identities'][str(daemon)])
    require_fixed_cli_daemon(daemon,daemon_pin)
    old=_listing(_call(('inspect','--type','container',old_id)),DENIED)
    new=_listing(_call(('inspect','--type','container',cid)),DENIED)
    from .a1_supervisor_runtime import _read_installed
    from .a1_oci_scope import verify_created_envelope,verify_selected_named_network,verify_selected_mount_declaration
    from .a1_fresh_install_bridge import outbound_disabled_network
    installed=_read_installed()
    network=_listing(_call(('network','inspect',installed.public_network)),DENIED)
    verify_created_envelope(new,installed_image='sha256:'+grant['image'],public_network=installed.public_network,
                            installed_environment_sha256=installed.environment_sha256)
    verify_selected_named_network(new,network,installed_name=installed.public_network,expected_id=grant['network_id'],running=False)
    verify_selected_mount_declaration(new,state_volume=policy['state_volume'],publisher_volume=installed.publisher_volume)
    outbound_disabled_network()
    require(old['Id']==old_id and old['State']['Running'] is False and old['State']['Pid']==0
            and old['State']['Status']=='exited' and old['HostConfig']['RestartPolicy']['Name']=='no'
            and new['Id']==cid and new['Image']=='sha256:'+grant['image'] and new['State']['Running'] is False
            and new['State']['Pid']==0 and new['State']['Status']=='created'
            and new['Config']['User']=='1000:2000' and new['HostConfig']['RestartPolicy']['Name']=='no'
            and new['HostConfig']['ReadonlyRootfs'] is True)
    require(lease==_same_physical_owner_lease(control_fd,reservation_fd))
    pid=_start_exact_inspect(_call,_listing,cid=cid,image='sha256:'+grant['image'],
                             check_daemon=lambda:require_fixed_cli_daemon(daemon,daemon_pin))
    # Native needs the owner EX pledge until its exact ACK. Never start a
    # second candidate when a transport or post-start status is ambiguous.
    limit=min(time.monotonic()+100,time.monotonic()+max(0,(grant['expires_ms']-time.time_ns()//1_000_000)/1000))
    return _await_native_selected(lambda:verify_native_selected_ack(
        control_fd=control_fd,reservation_fd=reservation_fd,state_fd=state_fd,grant=grant,grant_sha=grant_sha,
        selected_daemon=daemon,daemon_pin=daemon_pin,expected_pid=pid,state_volume=policy['state_volume']),limit)


def continue_installed_selection(epoch):
    """Fixed owner-admin continuation of an already fenced, stopped epoch.

    This never stops the incumbent. Fresh mode, user-supplied path/role and
    caller proof are not alternatives to protected verified owner records.
    """
    import fcntl
    from contextlib import ExitStack
    from .a1_fresh_install_bridge import EPOCHS,prepare_operational_enrollment,_review_operational_enrollment
    from .a1_supervisor_runtime import INSTALL_PATH,DIR_FLAGS
    from .a1_independent_restore_review import _source_read
    from .a1_owner_selected_preboot import _document
    from .a1_owner_daemon_inventory import _process
    require(os.geteuid()==0 and type(epoch) is str and re.fullmatch(r'[a-f0-9]{32}',epoch))
    pre=prepare_operational_enrollment(epoch)
    with ExitStack() as closing:
        def opened(name,parent=None):
            fd=os.open(name,DIR_FLAGS,dir_fd=parent)
            closing.callback(os.close,fd)
            return fd
        installation=opened(INSTALL_PATH)
        reviews=opened('operational-owner-reviews',installation)
        review=opened(epoch,reviews)
        epochs=opened(EPOCHS)
        account=opened(epoch,epochs)
        state=opened('state',account)
        control=opened('control',account)
        reservation=os.open(RESERVATION,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=control)
        closing.callback(os.close,reservation)
        fcntl.flock(reservation,fcntl.LOCK_EX|fcntl.LOCK_NB)
        measured_control,measured_reservation=_same_physical_owner_lease(control,reservation)
        plan=_document(review,epoch)
        phase=_read_fixed_owner_record(review,'verified-selected-prestop-observation.json')
        policy=_read_fixed_owner_record(review,'verified-operational-capsule-readback.json')
        restore=_read_fixed_owner_record(review,'verified-external-restore.json')
        grant_bytes=_readonly_capsule(review,policy['capsule_sha'])
        outer=_check_capsule_payload(grant_bytes,policy,time.time_ns()//1_000_000)
        trust=_read_fixed_owner_record(review,'verified-standing-public-trust.json')
        verify_capsule_signatures(outer,*pinned_keys(trust,policy['trust_pin'],_canonical))
        grant=json.loads(bytes.fromhex(outer['grant']))
        role=grant['role']
        require(phase==dict(schema='C11_OWNER_SELECTED_PRESTOP_OBSERVED_V1',epoch=epoch,
                           incumbent_cid=plan['incumbent_cid'],account_sha=pre['stage_pin'],
                           preboot_sha=sha256(_canonical(plan)).hexdigest())
                and grant['epoch']==epoch and grant['reservation_sha']==pre['stage_pin']
                and grant['control']==measured_control and grant['reservation']==measured_reservation
                and grant['image']==plan[role+'_image'] and grant['bootproof_sha']==plan[role+'_bootproof']
                and grant['old_image']==plan['incumbent_image'] and grant['network_id']==plan['network_id']
                and (role!='candidate' or grant['prior_cid']==plan['incumbent_cid'])
                and policy['retired_original']==([plan['incumbent_cid']] if role=='rollback' else [])
                and restore.get('schema')=='C11_OWNER_EXTERNAL_RESTORE_CONFIRMED_V1'
                and restore.get('epoch')==epoch and restore.get('external_restore_sha')==grant['backup_sha'])
        # Do not provision or widen a daemon route. The independently
        # reviewed launch boundary must already exist, with root-only sockets.
        gate=_read_fixed_owner_record(review,'verified-owner-selected-writer-fence.json')
        require(set(gate)=={'schema','epoch','account_sha','daemon_identities','activation_bootproof_sha'}
                and gate['schema']=='C11_OWNER_SELECTED_WRITER_FENCE_V1' and gate['epoch']==epoch
                and gate['account_sha']==pre['stage_pin'] and gate['daemon_identities']==policy['daemon_identities']
                and gate['activation_bootproof_sha']==grant['bootproof_sha'])
        initialized=Path('/proc')
        for key,pin in gate['daemon_identities'].items():
            pid=int(key)
            require(_process(initialized,pid)==tuple(pin))
            api=(initialized/key/'root/run/docker.sock').lstat()
            require(api.st_uid==0 and stat.S_IMODE(api.st_mode)==0o600)
        def publish_under_writer(writer):
            location=EPOCHS/epoch/'state'
            prepared=os.fstat(state)
            require(os.path.samestat(prepared,location.lstat()))
            tr,tc,ti=_source_read(location/'trades.c11.paper.sqlite')
            jr,jc,ji=_source_read(location/'intents.sqlite')
            require([prepared.st_dev,prepared.st_ino]==grant['state']
                    and list(ti)==grant['ledger'] and list(ji)==grant['journal']
                    and tc['held']==jc['active_slots']==grant['held_count']
                    and (tr,jr)==(grant['trades_sha'],grant['journal_sha'])
                    and list((os.fstat(writer).st_dev,os.fstat(writer).st_ino))==grant['writer'])
            actual={k:policy[k] for k in ('epoch','role','control','reservation','cid','image','prior_cid',
                    'old_image','backup_sha','bootproof_sha','census_sha','trust_pin','selected_daemon','state_volume','retired_original','network_id')}
            stamp=publish_selected_capsule(review_fd=review,control_fd=control,reservation_fd=reservation,
                                           verified_cutover=actual)
            return dict(activation_authorized=False,grant_sha=stamp)
        issued=_review_operational_enrollment(state,publish_under_writer)
        return start_published_selected(review_fd=review,control_fd=control,reservation_fd=reservation,state_fd=state,
                                        grant_sha=issued['grant_sha'])
