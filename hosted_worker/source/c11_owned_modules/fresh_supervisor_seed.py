"""Initialize only a newly allocated isolated native paper volume."""
from contextlib import closing
from pathlib import Path
import os
import re
import socket
import fcntl
import sqlite3
import stat
import struct

from paper_runtime import PaperState
from startup_status import ARCHIVE, LEDGER

ROOT = Path("/c11-paper")
GUARD = "C11_FRESH_SEED_SCOPE_REQUIRED"


def verify_seed_environment(root):
    if root != ROOT or (os.getuid(), os.getgid()) != (1000, 2000):
        raise PermissionError(GUARD)
    item=root.lstat()
    if not stat.S_ISDIR(item.st_mode) or stat.S_IMODE(item.st_mode)!=0o700 or (
            item.st_uid,item.st_gid)!=(1000,2000):
        raise PermissionError(GUARD)
    rows=[x.split(" - ",1) for x in Path("/proc/self/mountinfo").read_text().splitlines()]
    selected=[(p.split(),q.split()) for p,q in rows if p.split()[4]==str(ROOT)]
    if (len(selected)!=1 or selected[0][1][0] not in ("ext4","xfs","btrfs")
            or not {"rw","nosuid","nodev","noexec"}<=set(selected[0][0][5].split(","))
            or not (os.statvfs("/").f_flag & os.ST_RDONLY)
            or any(p.split()[4].startswith(str(ROOT)+"/") for p,_ in rows)
            or any(Path(name).exists() for name in ("/var/run/docker.sock","/oi20-provider-secret",
                       "/run/openmarket-credential","/run/c11-paper-supervisor","/oi20-docker-publication"))
            or any(re.match(r"^(FREQTRADE__|BINANCE|CCXT_|OPENMARKET_)",k,re.I) for k in os.environ)):
        raise PermissionError(GUARD)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
        interfaces={n for _,n in socket.if_nameindex() if
            struct.unpack_from("H",fcntl.ioctl(probe,0x8913,struct.pack("16s16x",n.encode())),16)[0]&1}
    if interfaces - {"lo"}:
        raise PermissionError(GUARD)


def seed_empty(root):
    """Create native empty schemas only. Caller holds the same native writer."""
    expected_lock="c11-paper.writer.lock"
    # PaperState itself may create the safe lock, but no other inode permitted.
    if set(os.listdir(root))-{expected_lock}:
        raise FileExistsError(GUARD)
    from causal_bars import CausalBars
    from freqtrade.persistence import Order,Trade,init_db
    from native_position_observer import NativePositionObserver

    with PaperState() as state:
        state.check_locked()
        if set(os.listdir(root))!={expected_lock}:
            raise FileExistsError(GUARD)
        ledger=root/LEDGER
        init_db("sqlite:///"+str(ledger))
        try:
            if Trade.get_trades().first() is not None or Order.session.query(Order).count():
                raise ValueError(GUARD)
        finally:
            Trade.session.remove()
            Trade.session.get_bind().dispose()
        with closing(sqlite3.connect(ledger)) as db:
            if db.execute("PRAGMA journal_mode=DELETE").fetchone()!=("delete",):
                raise ValueError(GUARD)
        CausalBars(root/"causal-candles.sqlite").db.close()
        NativePositionObserver(root,ledger).store.db.close()
        for name in (LEDGER,ARCHIVE,expected_lock):
            f=(root/name).lstat()
            if (not stat.S_ISREG(f.st_mode) or stat.S_IMODE(f.st_mode)!=0o600
                    or (f.st_uid,f.st_gid)!=(1000,2000) or f.st_nlink!=1):
                raise PermissionError(GUARD)
        state.check_locked()


def main():
    import sys
    if sys.argv[1:]!=["--fresh-empty-native-state"]:
        return 2
    previous=os.umask(0o077)
    try:
        verify_seed_environment(ROOT)
        if os.listdir(ROOT):
            raise FileExistsError(GUARD)
        seed_empty(ROOT)
        print("C11_FRESH_EMPTY_NATIVE_SCHEMA_CREATED")
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        print(GUARD,file=sys.stderr)
        return 2
    finally:
        os.umask(previous)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
