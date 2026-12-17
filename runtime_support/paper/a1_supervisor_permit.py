"""Automatically create a fresh nonsecret permit inside the approved supervisor.

This isn't an enrollment command, credential service, or Docker launcher.
There is no stand-alone generic CLI: the protected installed supervisor supplies
the fixed matching profile and the exact, already allocated volume descriptors.
"""
from hashlib import sha256
import json
import os
import re
import secrets
import stat
import time

HEX=re.compile(r"[a-f0-9]{64}",re.ASCII)
NAMES=("trades.c11.paper.sqlite","observer-native-owned-v1.sqlite","c11-paper.writer.lock")


def _canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def _sid(fd, name):
    info=os.stat(name,dir_fd=fd,follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600
            or info.st_nlink!=1 or (info.st_uid,info.st_gid)!=(1000,2000)):
        raise ValueError("PAPER_SUPERVISOR_NATIVE_FILE_REFUSED")
    return [info.st_dev,info.st_ino]


def create_epoch_permit(*, authority_fd, fresh_state_fd, installed_profile, installed_pin,
                        generation_floor, authenticated_successor=None):
    """Create one permit with O_EXCL; callers cannot provide nonce, time or wallet."""
    if (os.geteuid()!=0 or not isinstance(installed_pin,str) or not HEX.fullmatch(installed_pin)
            or sha256(_canonical(installed_profile)).hexdigest()!=installed_pin
            or installed_profile.get("schema")!="C11_SUPERVISOR_INSTALL_V1"
            or installed_profile.get("paper_only") is not True
            or type(generation_floor) is not int or not 0<generation_floor<2**53):
        raise PermissionError("PAPER_SUPERVISOR_NOT_INSTALLED")
    authority,state=os.fstat(authority_fd),os.fstat(fresh_state_fd)
    if (not stat.S_ISDIR(authority.st_mode) or not stat.S_ISDIR(state.st_mode)
            or (authority.st_uid,authority.st_gid)!=(0,2000) or stat.S_IMODE(authority.st_mode)!=0o750
            or (state.st_uid,state.st_gid)!=(1000,2000) or stat.S_IMODE(state.st_mode)!=0o700
            or (authority.st_dev,authority.st_ino)==(state.st_dev,state.st_ino)):
        raise PermissionError("PAPER_SUPERVISOR_NAMESPACE_REFUSED")
    ledger,archive,writer=(_sid(fresh_state_fd,name) for name in NAMES)
    if (len({tuple(item) for item in (ledger,archive,writer)})!=3
            or any(item[0]!=state.st_dev for item in (ledger,archive,writer))):
        raise ValueError("PAPER_SUPERVISOR_NATIVE_FILE_REFUSED")
    now=time.time_ns()//1_000_000
    if authenticated_successor is not None:
        from .a1_supervisor_successor import CheckedSuccessor
        if (type(authenticated_successor) is not CheckedSuccessor or
                authenticated_successor.authority!=(authority.st_dev,authority.st_ino) or
                authenticated_successor.state!=(state.st_dev,state.st_ino) or
                authenticated_successor.files!=(tuple(ledger),tuple(archive),tuple(writer))):
            raise PermissionError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
    message=dict(schema="C11_SUPERVISOR_PURE_EPOCH_V1",install_sha=installed_pin,
                         epoch=secrets.token_hex(32),issued_ms=now,expires_ms=now+60_000,
                         state_volume=[state.st_dev,state.st_ino],ledger=ledger,archive=archive,
                         writer=writer,generation_floor=generation_floor,
                         mode="FRESH_PAPER_EPOCH_V1",dry_run=True,wallet_usdt=1000)
    if authenticated_successor is not None:
        message["successor"]=authenticated_successor.proof()
    data=_canonical(message)
    fd=os.open("epoch.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
               0o440,dir_fd=authority_fd)
    with os.fdopen(fd,"wb") as slot:
        # The daemon owns only its dedicated one-epoch newly-created file.
        os.fchown(slot.fileno(),0,2000)
        os.fchmod(slot.fileno(),0o440)
        slot.write(data)
        slot.flush()
        os.fsync(slot.fileno())
    os.fsync(authority_fd)
    return sha256(data).hexdigest()
