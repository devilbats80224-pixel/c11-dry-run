"""Stage a verified archived observer copy; never mutate the source or ledger."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import NamedTemporaryFile

ARCHIVES = {
    'observer-native-owned-v1.sqlite': ('native-freqtrade-paper', 'ledger'),
    'docker-observer.sqlite': ('paper-market-openmarket-oi20-v1', 'publication'),
}
QUERY = 'ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815'
PIN = re.compile(r'[a-f0-9]{64}\Z')


def _require(ok, code):
    if not ok:
        raise ValueError(code)


def _binding(value, key):
    _require(type(value) is str and len(value) < 512, 'C11_ARCHIVE_BINDING_FORMAT')
    d = json.loads(value)
    _require(type(d) is dict and type(d.get(key)) is str and PIN.fullmatch(d[key]),
             'C11_ARCHIVE_BINDING_FORMAT')
    expect = {key: d[key]}
    if key == 'publication':
        expect['query_sha256'] = QUERY
    _require(value == json.dumps(expect, sort_keys=True, separators=(',', ':')),
             'C11_ARCHIVE_BINDING_FORMAT')
    return value


def _identity(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def stage_archive_binding(*, source, destination, source_sha, expected_binding, destination_binding):
    """Copy an authorized quiescent archive into an unused private stage.

    Caller supplies previously verified immutable source digest and independently
    observed old/new host identity bindings. This is not authorization, a
    release artifact, or permission to mount a staged copy as a live volume.
    Historical rows keep their original publication/ledger identity.
    """
    src, dst = Path(source), Path(destination)
    _require(src.name in ARCHIVES and src.name == dst.name and src.is_absolute()
             and dst.is_absolute() and src.parent.resolve() == src.parent
             and dst.parent.resolve() == dst.parent and src.parent != dst.parent
             and dst.parent.stat().st_uid == os.getuid()
             and stat.S_IMODE(dst.parent.stat().st_mode) == 0o700 and not os.path.lexists(dst),
             'C11_ARCHIVE_STAGE_PATH')
    bucket, key = ARCHIVES[src.name]
    _require(type(source_sha) is str and PIN.fullmatch(source_sha)
             and _binding(expected_binding,key) != _binding(destination_binding,key),
             'C11_ARCHIVE_STAGE_SCOPE')
    companions = lambda: any(os.path.lexists(str(src)+ext) for ext in ('-wal','-shm','-journal'))
    _require(not companions(), 'C11_ARCHIVE_SOURCE_NOT_QUIESCENT')
    tmp = None
    try:
        with os.fdopen(os.open(src,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as inp:
            st = os.fstat(inp.fileno())
            _require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 100<=st.st_size<=8*1024**3,
                     'C11_ARCHIVE_SOURCE_FILE')
            with NamedTemporaryFile(dir=dst.parent,prefix='.observer-copy-',delete=False) as out:
                tmp=Path(out.name)
                h=sha256()
                header=inp.read(100)
                _require(header[:16]==b'SQLite format 3\0' and header[18:20]==b'\x01\x01',
                         'C11_ARCHIVE_SOURCE_NOT_QUIESCENT')
                h.update(header)
                out.write(header)
                total=len(header)
                for block in iter(lambda:inp.read(1024*1024),b''):
                    total+=len(block)
                    _require(total<=st.st_size,'C11_ARCHIVE_SOURCE_CHANGED')
                    h.update(block)
                    out.write(block)
                _require(total==st.st_size and h.hexdigest()==source_sha
                         and _identity(st)==_identity(os.fstat(inp.fileno()))==_identity(src.lstat())
                         and not companions(), 'C11_ARCHIVE_SOURCE_CHANGED')
                out.flush()
                os.fsync(out.fileno())
        c=sqlite3.connect(tmp,timeout=1)
        try:
            c.execute('PRAGMA trusted_schema=OFF')
            _require(c.execute("select type from sqlite_schema where name='source_bucket'").fetchone()==('table',)
                     and not c.execute("select 1 from sqlite_schema where type='trigger'").fetchone(),
                     'C11_ARCHIVE_SOURCE_SCHEMA')
            _require(c.execute('pragma quick_check').fetchone()==('ok',),'C11_ARCHIVE_INTEGRITY')
            with c:
                count=c.execute('update source_bucket set binding=? where source=? and binding=?',
                                (destination_binding,bucket,expected_binding)).rowcount
                _require(count==1,'C11_ARCHIVE_SOURCE_BINDING_MISMATCH')
            _require(c.execute('pragma quick_check').fetchone()==('ok',),'C11_ARCHIVE_INTEGRITY')
        finally:
            c.close()
        with tmp.open('rb') as f:
            digest=file_digest(f,'sha256').hexdigest()
            os.fsync(f.fileno())
        try:
            os.link(tmp,dst)
        except FileExistsError as e:
            raise ValueError('C11_ARCHIVE_STAGE_PATH') from e
        return dict(state='STAGED_ARCHIVE_COPY_NOT_ACTIVATED', archive=src.name,
                    original_sha=source_sha,destination_sha=digest)
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)
