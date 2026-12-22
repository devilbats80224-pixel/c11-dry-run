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
    def __init__(self,path,pid,timeout=2):
        super().__init__('localhost',timeout=timeout)
        self.path,self.pid=str(path),pid

    def connect(self):
        s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            s.settimeout(self.timeout)
            s.connect(self.path)
            peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            need(peer[0]==self.pid and peer[1]==0)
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


def installed_snapshot(expected):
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
        docker=_UnixDocker(proc/str(pid)/'root/run/docker.sock',pid)
        containers,storage=_container_mounts(docker),_volumes(docker)
        need(_container_mounts(docker)==containers and _volumes(docker)==storage
             and _process(proc,pid)==pin)
        result[pid]={'containers':containers,'volumes':storage}
    need(_pids(proc)==set(expected) and all(_process(proc,pid)==pin for pid,pin in expected.items()))
    return result
