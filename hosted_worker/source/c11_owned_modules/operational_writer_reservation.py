"""Shared-account ordinary start guard; this is not a selected-writer grant."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

CONTROL = '/run/c11-paper-supervisor'
PROFILE = 'account-reservation.json'
RESERVATION = 'account-transition.lock'
HOLD = 'account-transition.hold'
DENIED = 'C11_ACCOUNT_TRANSITION_RESERVATION_REFUSED'
FLAGS = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
FIELDS = ('control','state','reservation','writer')


def _stat(root, name):
    try:
        return os.stat(name, dir_fd=root, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _id(info):
    return [info.st_dev, info.st_ino]


def _mount(root, scope):
    rows = [r.split(' - ', 1)[0].split() for r in Path('/proc/self/mountinfo').read_text().splitlines()]
    chosen = [r for r in rows if len(r)>5 and r[4]==CONTROL]
    st = os.fstat(root)
    if (len(chosen)!=1 or not {'ro','nosuid','nodev','noexec'}<=set(chosen[0][5].split(','))
            or any(len(r)>5 and r[4].startswith(CONTROL+'/') for r in rows)
            or not os.fstatvfs(root).f_flag&os.ST_RDONLY or not stat.S_ISDIR(st.st_mode)
            or (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))!=(0,2000,0o750)
            or _id(st)!=scope['control'] or _id(os.stat(CONTROL,follow_symlinks=False))!=scope['control']):
        raise PermissionError(DENIED)


def _owned_file(root, fd, name, size_limit):
    st = os.fstat(fd)
    named = _stat(root,name)
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1
            or (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))!=(0,2000,0o440)
            or not 0<=st.st_size<=size_limit or named is None
            or not os.path.samestat(st,named)):
        raise PermissionError(DENIED)
    return st


@contextmanager
def ordinary_admission(state):
    """For deployed common entry only; no receipt, root CLI or bypass here."""
    from binding import canonical, load
    import stage_pin
    pin = getattr(stage_pin,'ACCOUNT_RESERVATION_SHA',None)
    try:
        root = os.open(CONTROL,FLAGS|os.O_DIRECTORY)
    except FileNotFoundError:
        if pin is not None:
            raise PermissionError(DENIED)
        yield None
        return
    try:
        present = tuple(_stat(root,name) is not None for name in (PROFILE,RESERVATION,HOLD))
        if pin is None:
            if any(present):
                raise PermissionError(DENIED)
            yield None
            return
        if not isinstance(pin,str) or re.fullmatch(r'[a-f0-9]{64}',pin) is None or not all(present[:2]):
            raise PermissionError(DENIED)
        fd = os.open(PROFILE,FLAGS,dir_fd=root)
        try:
            a = _owned_file(root,fd,PROFILE,2048)
            raw = os.pread(fd,2049,0)
            b = _owned_file(root,fd,PROFILE,2048)
            if (len(raw)!=a.st_size or a.st_size!=b.st_size or a.st_mtime_ns!=b.st_mtime_ns
                    or a.st_ctime_ns!=b.st_ctime_ns or sha256(raw).hexdigest()!=pin):
                raise PermissionError(DENIED)
        finally:
            os.close(fd)
        scope=load(raw,2048)
        if (type(scope) is not dict or set(scope)!={'schema',*FIELDS} or canonical(scope)!=raw
                or scope['schema']!='C11_SHARED_ACCOUNT_RESERVATION_V1'
                or any(type(scope[k]) is not list or len(scope[k])!=2
                       or any(type(i) is not int or i<0 for i in scope[k]) or scope[k][1]<=0 for k in FIELDS)
                or len({tuple(scope[k]) for k in FIELDS})!=len(FIELDS) or _id(state.lstat())!=scope['state']):
            raise PermissionError(DENIED)
        _mount(root,scope)
        reservation=os.open(RESERVATION,FLAGS,dir_fd=root)
        try:
            if _id(_owned_file(root,reservation,RESERVATION,0))!=scope['reservation']:
                raise PermissionError(DENIED)
            try:
                fcntl.flock(reservation,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise PermissionError(DENIED) from error
            _mount(root,scope)
            if (_id(_owned_file(root,reservation,RESERVATION,0))!=scope['reservation']
                    or _stat(root,HOLD) is not None):
                raise PermissionError(DENIED)
            yield tuple(scope['writer'])
        finally:
            os.close(reservation)
    finally:
        os.close(root)
