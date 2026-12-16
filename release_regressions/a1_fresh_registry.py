"""Non-launching, one-purpose A1 registry provisioning and read-only inspection."""
import argparse
import json
import os
import re
import secrets
import sqlite3
import stat
import sys

REGISTRY = 'fresh-registry.sqlite'
PURPOSE = 'paper_only_fresh_epoch'
SCHEMA = ('CREATE TABLE spent_fresh_epoch (nonce TEXT PRIMARY KEY, ticket TEXT NOT NULL, '
          'volume TEXT NOT NULL UNIQUE, scope TEXT NOT NULL)')
DENIED = 'C11_A1_FRESH_REGISTRY_PREFLIGHT_REFUSED'
SOCKET_NAME = re.compile(r'[a-z0-9][a-z0-9._-]{0,55}\.sock\Z')
SIDECARS = ('-wal', '-shm', '-journal')


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def directory(fd, owner):
    d=os.fstat(fd)
    require(fd >= 3 and stat.S_ISDIR(d.st_mode) and d.st_uid == owner
            and stat.S_IMODE(d.st_mode) == 0o700)


def identity(st):
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)


def at(fd,name):
    return os.stat(name,dir_fd=fd,follow_symlinks=False)


def absent(fd,name):
    try:
        at(fd,name)
    except FileNotFoundError:
        return True
    return False


def no_sidecars(fd):
    require(all(absent(fd,REGISTRY+suffix) for suffix in SIDECARS))


def read_registry(fd, owner):
    no_sidecars(fd)
    opened=os.open(REGISTRY,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    try:
        before=os.fstat(opened)
        require(stat.S_ISREG(before.st_mode) and before.st_uid==owner and before.st_nlink==1
                and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=8*1024*1024)
        # Read the opened inode, not a subsequently swapped pathname. A live
        # journal/WAL is deliberately refused, never replayed by this utility.
        from contextlib import closing
        with closing(sqlite3.connect(f'file:/proc/self/fd/{opened}?mode=ro&immutable=1',uri=True)) as db:
            require(db.execute('PRAGMA quick_check').fetchall()==[('ok',)])
            require(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()==[
                ('index','sqlite_autoindex_spent_fresh_epoch_1','spent_fresh_epoch',None),
                ('index','sqlite_autoindex_spent_fresh_epoch_2','spent_fresh_epoch',None),
                ('table','spent_fresh_epoch','spent_fresh_epoch',SCHEMA)])
            count=db.execute('SELECT COUNT(*) FROM spent_fresh_epoch').fetchone()[0]
        no_sidecars(fd)
        require(identity(before)==identity(os.fstat(opened))==identity(at(fd,REGISTRY)))
        return {'registry_device':before.st_dev,'registry_inode':before.st_ino,'consumed_count':count}
    finally:
        os.close(opened)


def initialize(directory_fd, intended_name, purpose, *, _owner=0):
    """Exclusive new install or read-only idempotent check of the same registry."""
    fd=directory_fd
    directory(fd,_owner)
    require(intended_name==REGISTRY and purpose==PURPOSE)
    if not absent(fd,REGISTRY):
        return dict(state='A1_FRESH_REGISTRY_ALREADY_PRESENT',**read_registry(fd,_owner))
    no_sidecars(fd)
    temp='.new-fresh-registry-'+secrets.token_hex(16)
    create=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=fd)
    os.close(create)
    try:
        from contextlib import closing
        with closing(sqlite3.connect(f'file:/proc/self/fd/{fd}/{temp}?mode=rw',uri=True)) as db:
            db.execute(SCHEMA)
            db.commit()
        held=os.open(temp,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            os.fsync(held)
        finally:
            os.close(held)
        try:
            os.link(temp,REGISTRY,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            created=True
        except FileExistsError:
            created=False
    finally:
        os.unlink(temp,dir_fd=fd)
    os.fsync(fd)
    return dict(state='A1_FRESH_REGISTRY_CREATED' if created else 'A1_FRESH_REGISTRY_ALREADY_PRESENT',
                **read_registry(fd,_owner))


def preflight(directory_fd, intended_name, purpose, policy_socket, *, _owner=0):
    """Report inode metadata only. No socket connection, signer or launch."""
    fd=directory_fd
    directory(fd,_owner)
    require(intended_name==REGISTRY and purpose==PURPOSE and type(policy_socket) is str
            and SOCKET_NAME.fullmatch(policy_socket))
    sock=at(fd,policy_socket)
    require(stat.S_ISSOCK(sock.st_mode) and sock.st_uid==_owner and stat.S_IMODE(sock.st_mode)==0o600
            and sock.st_nlink==1)
    info=read_registry(fd,_owner)
    require(identity(sock)==identity(at(fd,policy_socket)))
    return dict(state='A1_FRESH_REGISTRY_SOCKET_CHECKED_NOT_AUTHORIZED',**info,
                socket_device=sock.st_dev,socket_inode=sock.st_ino)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation',choices=['initialize','preflight'])
    p.add_argument('--directory-fd',type=int,required=True)
    p.add_argument('--registry',required=True)
    p.add_argument('--purpose',required=True)
    p.add_argument('--policy-socket')
    args=p.parse_args()
    try:
        base=(args.directory_fd,args.registry,args.purpose)
        if args.operation=='initialize':
            require(args.policy_socket is None)
            result=initialize(*base)
        else:
            result=preflight(*base,args.policy_socket)
        print(json.dumps(result,sort_keys=True))
    except (PermissionError,OSError,sqlite3.Error):
        print(DENIED,file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
