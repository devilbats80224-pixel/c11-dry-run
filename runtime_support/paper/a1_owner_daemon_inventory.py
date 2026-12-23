"""Local owner Docker census input: no endpoint discovery fallback or mutation."""
import http.client
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct

DENIED="C11_OWNER_DAEMON_CENSUS_REFUSED"
CID=re.compile(r'[a-f0-9]{64}')
VOLUME=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
MAX_RESPONSE=2_000_000


def need(ok):
    if not ok:
        raise PermissionError(DENIED)


def _pids(proc):
    result=set()
    for child in proc.iterdir():
        if not child.name.isascii() or not child.name.isdecimal():
            continue
        try:
            name=(child/'comm').read_text().strip()
        except FileNotFoundError: # transient unrelated process
            continue
        if name=='dockerd': result.add(int(child.name))
    return result


def _process(proc,pid):
    p=proc/str(pid)
    before=int((p/'stat').read_text().rsplit(') ',1)[1].split()[19])
    process=(p/'exe').stat()
    namespace=(p/'ns/mnt').stat()
    sock=(p/'root/run/docker.sock').lstat()
    need(stat.S_ISSOCK(sock.st_mode) and sock.st_uid==0
         and int((p/'stat').read_text().rsplit(') ',1)[1].split()[19])==before)
    return (before,process.st_dev,process.st_ino,namespace.st_dev,namespace.st_ino,sock.st_dev,sock.st_ino)


def _strict_pairs(pairs):
    output={}
    for key,value in pairs:
        need(key not in output)
        output[key]=value
    return output


class _UnixDocker(http.client.HTTPConnection):
    def __init__(self,path,pid,timeout=2,*,ordinary_peer=None):
        super().__init__('localhost',timeout=timeout)
        self.path,self.pid=str(path),pid
        self.ordinary_peer=ordinary_peer

    def connect(self):
        s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            s.settimeout(self.timeout)
            s.connect(self.path)
            peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if self.ordinary_peer is None:
                need(peer[0]==self.pid and peer[1]==0)
            else:
                self.ordinary_peer(peer)
        except BaseException:
            s.close()
            raise
        self.sock=s

    def get(self,path):
        self.request('GET',path,headers={'Connection':'close','Accept':'application/json'})
        try:
            response=self.getresponse()
            need(response.status==200)
            body=response.read(MAX_RESPONSE+1)
            need(0<len(body)<=MAX_RESPONSE)
            return json.loads(body,object_pairs_hook=_strict_pairs)
        finally:
            self.close()


def _container_mounts(client):
    records=client.get('/containers/json?all=1')
    need(type(records) is list and len(records)<=256)
    output={}
    for item in records:
        cid=item['Id']
        need(type(cid) is str and CID.fullmatch(cid) and cid not in output
             and type(item['Mounts']) is list and len(item['Mounts'])<=64)
        mounts=[]
        for m in item['Mounts']:
            # Do not inspect Config.Env, command, labels, or credentials.
            need(type(m['Type']) is str and type(m['Source']) is str and
                 type(m['Destination']) is str and type(m['RW']) is bool)
            mounts.append((m['Type'],m['Source'],m['Destination'],m['RW'],m.get('Name')))
        output[cid]=(item['State'],tuple(sorted(mounts)))
    return output


def _volumes(client):
    records=client.get('/volumes')
    need(type(records) is dict and records.get('Warnings') in (None,[]) and type(records['Volumes']) is list
         and len(records['Volumes'])<=256)
    output={}
    for item in records['Volumes']:
        name=item['Name']
        need(type(name) is str and VOLUME.fullmatch(name) and name not in output
             and type(item['Driver']) is str and type(item['Mountpoint']) is str)
        options=item.get('Options') or {}
        need(type(options) is dict and set(options)<={'device','o','type'}
             and all(type(v) is str for v in options.values()))
        output[name]=(item['Driver'],item['Mountpoint'],tuple(sorted(options.items())))
    return output



def _mountpoints(proc,pid):
    points=[]
    escapes={'040':' ','011':'\t','012':'\n','134':'\\'}
    for line in (proc/str(pid)/'mountinfo').read_text().splitlines():
        head,sep,_=line.partition(' - ')
        fields=head.split()
        need(sep and len(fields)>=6 and fields[4].startswith('/'))
        points.append(re.sub(r'\\([0-7]{3})',lambda m:escapes[m[1]],fields[4]))
    need(0<len(points)<=4096)
    return tuple(sorted(set(points)))


def installed_snapshot(expected):
    return _installed_snapshot(expected)


def _installed_snapshot(expected,*,ordinary_policy=None):
    """Only a separately enrolled complete daemon identity map is accepted.

    Return evidence to the existing private owner controller, never stdout.
    Docker is queried by fixed local Unix path with verified process peer;
    the collector does not claim to fence daemon state by observation.
    """
    need(os.geteuid()==0 and hasattr(socket,'SO_PEERCRED') and type(expected) is dict
         and 1<=len(expected)<=4 and all(type(p) is int and p>1 for p in expected))
    proc=Path('/proc')
    need(_pids(proc)==set(expected))
    result={}
    for pid,pin in sorted(expected.items()):
        need(type(pin) is tuple and len(pin)==7 and all(type(v) is int and v>0 for v in pin)
             and _process(proc,pid)==pin)
        path=proc/str(pid)/'root/run/docker.sock'
        docker=(_UnixDocker(path,pid) if ordinary_policy is None else
                _UnixDocker(path,pid,ordinary_peer=ordinary_policy(pid,pin)))
        containers,storage,mount_points=_container_mounts(docker),_volumes(docker),_mountpoints(proc,pid)
        need(_container_mounts(docker)==containers and _volumes(docker)==storage
             and _mountpoints(proc,pid)==mount_points and _process(proc,pid)==pin)
        result[pid]={'containers':containers,'volumes':storage,'mount_points':mount_points}
    need(_pids(proc)==set(expected) and all(_process(proc,pid)==pin for pid,pin in expected.items()))
    return result


def _path_components(root, name):
    """Exact daemon-namespace path, refusing symlink/unknown traversal."""
    need(type(name) is str and name.startswith('/') and name!='/' and '\x00' not in name)
    atoms=name[1:].split('/')
    need(all(atom not in ('','.','..') for atom in atoms))
    chosen=root
    chain=[]
    for index,part in enumerate(atoms):
        chosen=chosen/part
        info=chosen.lstat()
        need(not stat.S_ISLNK(info.st_mode) and
             (index==len(atoms)-1 or stat.S_ISDIR(info.st_mode)))
        chain.append((info.st_dev,info.st_ino))
    return tuple(chain)


def _volume_paths(volume):
    driver,mount,options=volume
    need(driver=='local')
    opts=dict(options)
    if not opts:
        return (mount,)
    kind=opts.get('type')
    if kind=='tmpfs':
        need(opts.get('device')=='tmpfs')
        return (mount,)
    if kind in ('none','bind'):
        need('bind' in (opts.get('o') or '').split(','))
        return mount,opts.get('device')
    if kind=='overlay':
        need(opts.get('device') in ('overlay','none'))
        layers={}
        for item in opts.get('o','').split(','):
            key,sep,value=item.partition('=')
            if key in ('lowerdir','upperdir','workdir'):
                need(sep and key not in layers and value)
                layers[key]=value
            else:
                need(item in ('rw','ro','nosuid','nodev','noexec','relatime'))
        need(set(layers)=={'lowerdir','upperdir','workdir'})
        return (mount,*layers['lowerdir'].split(':'),layers['upperdir'],layers['workdir'])
    raise PermissionError(DENIED)


def check_scope(snapshot, *, namespace_roots, state_ancestor_chain, protected,
                scoped_daemon, scoped_volume, predecessor, successor, predecessor_running=False, retired=()):
    # Existing same-account contract still requires an actual distinct successor.
    need(type(successor) is str and CID.fullmatch(successor) and predecessor != successor)
    return _check_scope(snapshot, namespace_roots=namespace_roots, state_ancestor_chain=state_ancestor_chain,
                        protected=protected, scoped_daemon=scoped_daemon, scoped_volume=scoped_volume,
                        predecessor=predecessor, successor=successor, predecessor_running=predecessor_running,
                        retired=retired)


def check_retired_ordinary_scope(snapshot, *, namespace_roots, state_ancestor_chain, protected,
                                 scoped_daemon, scoped_volume, predecessor):
    """Only the exact stopped historical account may see this ledger for a new-epoch release."""
    return _check_scope(snapshot, namespace_roots=namespace_roots, state_ancestor_chain=state_ancestor_chain,
                        protected=protected, scoped_daemon=scoped_daemon, scoped_volume=scoped_volume,
                        predecessor=predecessor, successor=None)


def check_active_ordinary_scope(snapshot, *, namespace_roots, state_ancestor_chain, protected,
                                scoped_daemon, scoped_volume, predecessor):
    """Read-only pre-stop proof of the exact active original paper writer."""
    return _check_scope(snapshot,namespace_roots=namespace_roots,state_ancestor_chain=state_ancestor_chain,
                        protected=protected,scoped_daemon=scoped_daemon,scoped_volume=scoped_volume,
                        predecessor=predecessor,successor=None,predecessor_running=True,ordinary_active=True)


def _check_scope(snapshot, *, namespace_roots, state_ancestor_chain, protected,
                 scoped_daemon, scoped_volume, predecessor, successor, predecessor_running=False, retired=(),
                 ordinary_active=False):
    """Check exact cross-daemon volumes and aliases against the native account.

    This rejects unidentified mounts, including existing stopped/RO aliases.
    It is only an observed proof; installed controller must separately fence
    every eligible writer and compare the same evidence under that fence.
    """
    need(type(snapshot) is dict and set(snapshot)==set(namespace_roots)
         and type(state_ancestor_chain) is tuple and len(state_ancestor_chain)>1
         and state_ancestor_chain[-1] in protected
         and type(scoped_daemon) is int and scoped_daemon in snapshot
         and type(scoped_volume) is str and VOLUME.fullmatch(scoped_volume)
         and type(predecessor) is str and CID.fullmatch(predecessor)
         and (successor is None or type(successor) is str and CID.fullmatch(successor) and predecessor!=successor))
    need(type(predecessor_running) is bool)
    need(type(retired) is tuple and len(retired)<=1
         and all(type(cid) is str and CID.fullmatch(cid) and cid not in (predecessor,successor) for cid in retired))
    expected={predecessor:'running' if predecessor_running else 'exited'}
    if successor is not None:
        expected[successor]='created'
    else:
        need(predecessor_running is ordinary_active and not retired)
    expected.update({cid:'exited' for cid in retired})
    seen=set()
    root_ancestors=set(state_ancestor_chain)
    def inspect(root,name):
        chain=_path_components(root,name)
        direct=chain[-1]
        intersects=bool(set(chain)&protected or direct in root_ancestors)
        return direct,intersects
    for pid,selection in sorted(snapshot.items()):
        root=namespace_roots[pid]
        storage=selection['volumes']
        resolved={}
        for volume,description in storage.items():
            paths=_volume_paths(description)
            hits=[ident for path in paths for ident,hit in (inspect(root,path),) if hit]
            if pid==scoped_daemon and volume==scoped_volume:
                need(bool(hits) and all(x==state_ancestor_chain[-1] for x in hits))
            else:
                need(not hits)
            resolved[volume]=hits
        for cid,(status,mounts) in selection['containers'].items():
            if cid in expected:
                need(pid==scoped_daemon and cid not in seen and expected[cid]==status)
                seen.add(cid)
            state_mounts=0
            for kind,source,destination,rw,name in mounts:
                if kind=='tmpfs':
                    need(not source and name is None and destination!='/c11-paper')
                    continue
                need(kind in ('volume','bind') and (kind!='volume' or name in storage))
                direct,hit=inspect(root,source)
                if kind=='volume':
                    hit=bool(hit or resolved[name])
                if hit:
                    need(cid in expected and pid==scoped_daemon and kind=='volume'
                         and destination=='/c11-paper' and rw is True and name==scoped_volume)
                    if direct!=state_ancestor_chain[-1]:
                        # Docker local-driver stopped volume can report the
                        # dormant _data stub instead of the effective bind.
                        # Treat it as unmounted only with repeated actual
                        # mountinfo, exact backing-device and empty-stub proof.
                        driver,mount,options=storage[name]
                        opt=dict(options); points=selection.get('mount_points')
                        need(status in ('created','exited') and driver=='local' and source==mount
                             and opt.get('type') in ('none','bind') and 'bind' in opt.get('o','').split(',')
                             and _path_components(root,opt.get('device'))[-1]==state_ancestor_chain[-1]
                             and type(points) is tuple and '/' in points
                             and not any(p==source or p.startswith(source+'/') for p in points))
                        stub=root/source.lstrip('/')
                        st=stub.lstat()
                        require_empty=stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode)
                        need(require_empty and not any(stub.iterdir()) and (st.st_dev,st.st_ino)==direct)
                    state_mounts+=1
            need(state_mounts==(1 if cid in expected else 0))
    need(seen==set(expected))
    return True


def require_fixed_cli_daemon(pid, pin):
    return _fixed_cli_daemon(pid, pin)


def _fixed_cli_daemon(pid, pin, *, ordinary_group=None):
    """Check the _call Unix endpoint is the exact enrolled daemon, not a name."""
    require_path=Path('/var/run/docker.sock')
    proc=Path('/proc')
    need(type(pid) is int and pid>1 and _process(proc,pid)==tuple(pin))
    actual=(proc/str(pid)/'root/run/docker.sock').lstat()
    own=require_path.lstat()
    need(stat.S_ISSOCK(own.st_mode) and own.st_uid==0
         and os.path.samestat(own,actual) and (own.st_dev,own.st_ino)==tuple(pin[-2:]))
    mode=stat.S_IMODE(own.st_mode)
    if mode != 0o600:
        need(mode==0o660 and ordinary_group is not None)
        ordinary_group(require_path,own)
    client=_UnixDocker(require_path,pid)
    try:
        client.connect()  # same executable peer, read only; no HTTP mutation
    finally:
        client.close()
    after=require_path.lstat()
    need(_process(proc,pid)==tuple(pin) and os.path.samestat(own,after)
         and (own.st_uid,own.st_gid,own.st_mode,own.st_ctime_ns)==(after.st_uid,after.st_gid,after.st_mode,after.st_ctime_ns))
    if mode != 0o600:
        ordinary_group(require_path,after)
