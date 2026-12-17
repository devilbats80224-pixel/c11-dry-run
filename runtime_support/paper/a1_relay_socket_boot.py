"""Bind only the reserved fresh-epoch Unix listener, drop authority, exec relay."""
from hashlib import sha256
import os
from pathlib import Path
import re
import socket
import stat
import sys

ROOT=Path("/data/trading/c11-supervisor-fresh")
PACKAGE=ROOT/"relay-package"
FILES=("paper_public_relay.py","weight_catalog.py","cold_archive_identity.py","exact_symbol.py")
ERR="C11_A1_RELAY_SOCKET_BOOT_REFUSED"


def exact_package(root, digest):
    if not re.fullmatch("[a-f0-9]{64}",digest):
        raise ValueError(ERR)
    manifest=root/"BROKER-SHA256SUMS"
    for item in (root,manifest,*(root/name for name in FILES)):
        f=item.lstat()
        if (f.st_uid!=0 or f.st_mode&0o022 or stat.S_ISLNK(f.st_mode)
                or item!=root and (not stat.S_ISREG(f.st_mode) or f.st_nlink!=1)):
            raise ValueError(ERR)
    raw=manifest.read_bytes()
    if len(raw)>1024 or sha256(raw).hexdigest()!=digest:
        raise ValueError(ERR)
    rows=raw.decode("ascii").splitlines()
    want={name:sha256((root/name).read_bytes()).hexdigest() for name in FILES}
    if sorted(rows)!=sorted(f"{h}  {name}" for name,h in want.items()):
        raise ValueError(ERR)


def install_exact_classifier_compatibility(relay):
    """Normalize only the trusted no-query public classifier route on old host Python."""
    from weight_catalog import Dose
    exact = frozenset(("https://fapi.binance.com/fapi/v1/exchangeInfo",
                       "https://fapi.binance.com/fapi/v1/time"))
    original = relay.classify_official
    missing = frozenset(url for url in exact if original(url) == relay.UNKNOWN)
    if missing:
        # The byte-identical relay applies canonical envelope, method and
        # delimiter checks before this callback. No URL is rewritten.
        def exact_classify(url):
            return Dose(1) if url in missing else original(url)
        relay.classify_official = exact_classify


def main(argv):
    try:
        if (os.geteuid()!=0 or len(argv)!=3 or not re.fullmatch("[a-f0-9]{32}",argv[0])
                or not re.fullmatch("[1-9][0-9]{2,5}",argv[2])):
            raise ValueError(ERR)
        epoch,digest,uid=argv
        uid=int(uid)
        if uid in (1000,2000):raise ValueError(ERR)
        exact_package(PACKAGE,digest)
        sys.path.insert(0,str(PACKAGE))
        try:
            import paper_public_relay
            install_exact_classifier_compatibility(paper_public_relay)
            serve_listener=paper_public_relay.serve_listener
        finally:
            del sys.path[0]
        control=ROOT/"epochs"/epoch/"control"
        for path in (ROOT,ROOT/"epochs",control.parent,control):
            f=path.lstat()
            if not stat.S_ISDIR(f.st_mode) or f.st_uid!=0 or f.st_mode&0o022:
                raise ValueError(ERR)
        st=control.lstat()
        if stat.S_IMODE(st.st_mode)!=0o750 or st.st_gid!=2000 or os.listdir(control):
            raise ValueError(ERR)
        name=control/"public-market.sock"
        if len(str(name).encode())>=104:raise ValueError(ERR)
        previous=os.umask(0o117)
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
                listener.bind(str(name))
                os.chown(name,0,2000,follow_symlinks=False)
                os.chmod(name,0o660)
                listener.listen(32)
                # SO_PEERCRED identifies the original root listener, while its
                # implementation will perform public TLS as unprivileged UID.
                os.setgroups([])
                os.setresgid(uid,uid,uid)
                os.setresuid(uid,uid,uid)
                serve_listener(listener)
        finally:os.umask(previous)
    except (OSError,ValueError,TypeError):
        print(ERR,file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main(sys.argv[1:]))
