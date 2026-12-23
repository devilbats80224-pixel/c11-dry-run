"""Offline source/manifest parity check for the exact prior A1 paper program.

This proves content continuity, not consent, selection, or bootability. Run
only on a trusted protected checkout and an isolated exported /opt tree.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

OLD_SOURCE = "c6169b499e0b9070a37975e675ff4cc3e2a5d634"
OLD_TREE = "14ba1bc4209880c9ca43ada89558946a74179bf9"
OLD_RUNTIME = "c32074cbb305da58bb4d46f25944a0c6836d47c528d7c26a992f8a27d659f4c4"
OLD_IMAGE = "sha256:9233b4eca3367c927be6577faa4ec5cb48c83a787998901595ab167b1f0aef20"
# The selector in this draft is not activation authority. Changing these leaves
# needs independent protected release approval and an exact candidate boot test.
CHANGEABLE = frozenset({
    "/opt/c11/paper_runtime.py",
    "/opt/c11_owned_modules/operational_writer_reservation.py",
    "/opt/c11_owned_modules/operational_predecessor.py",
    "/opt/c11_owned_modules/operational_selected_grant.py",
    "/opt/c11_owned_modules/one_shot.py",
    "/opt/c11_owned_modules/release_stage.py",
    "/opt/c11_worker/v4_entry.py",
})
HEX = re.compile(r"[a-f0-9]{64}")
PATH = re.compile(r"/opt/c11[A-Za-z0-9_/-]*(?:\.[A-Za-z0-9_/-]+)*\.(?:py|json)")
REFUSED = "C11_OLD_PAPER_BASELINE_MISMATCH"


def require(value):
    if not value:
        raise ValueError(REFUSED)


def digest(raw):
    return sha256(raw).hexdigest()


def no_duplicates(pairs):
    value = {}
    for k, v in pairs:
        require(k not in value)
        value[k] = v
    return value


def file_map(raw):
    require(type(raw) is bytes and 0 < len(raw) < 256_000)
    obj = json.loads(raw, object_pairs_hook=no_duplicates)
    require(type(obj) is dict and type(obj.get("files")) is dict)
    require(obj.get("release_enabled") is False)
    for name, checksum in obj["files"].items():
        require(PATH.fullmatch(name) and str(PurePosixPath(name)) == name and
                ".." not in PurePosixPath(name).parts and type(checksum) is str and HEX.fullmatch(checksum))
    return obj


def check_pair(old_raw, proposed_raw, *, allowed_delta, read_old, read_proposed, source_files):
    old, proposed = file_map(old_raw), file_map(proposed_raw)
    a, b = old.pop("files"), proposed.pop("files")
    delta = {p for p in a.keys() | b.keys() if a.get(p) != b.get(p)}
    require(old == proposed and delta == allowed_delta.keys() and delta <= CHANGEABLE)
    require(all(type(h) is str and HEX.fullmatch(h) and b.get(p) == h for p,h in allowed_delta.items()))
    require({p for p in a if p.endswith(".py")} == source_files.keys())
    require(all(a[p] == digest(raw) for p,raw in source_files.items()))
    require(all(digest(read_old(p)) == h for p,h in a.items()))
    require(all(digest(read_proposed(p)) == h for p,h in b.items()))
    return {"activation_authorized":False, "prior_image":OLD_IMAGE, "prior_source":OLD_SOURCE,
            "prior_runtime":digest(old_raw), "rollback_runtime":digest(proposed_raw),
            "old_executable_count":len(source_files), "unchanged_runtime_objects":len(set(a)-delta)}


def check_export(checkout, old, proposed, allowed_delta):
    def read_export(root, path):
        root = root.resolve(strict=True)
        candidate = root / path.removeprefix("/opt/")
        require(candidate.resolve(strict=True) == candidate and candidate.is_file())
        with candidate.open("rb") as fd:
            raw = fd.read(16_000_001)
        require(len(raw) <= 16_000_000)
        return raw

    manifest="/opt/c11_owned_modules/release_stage_runtime.json"
    old_raw, proposed_raw = read_export(old,manifest),read_export(proposed,manifest)
    require(digest(old_raw)==OLD_RUNTIME)
    old_map=file_map(old_raw)["files"]
    require(len(old_map)==248 and sum(p.endswith(".py") for p in old_map)==231)
    def git(*args):
        return subprocess.check_output(["git","-C",str(checkout),*args],
                                       stderr=subprocess.DEVNULL,timeout=30)
    require(git("rev-parse",OLD_SOURCE+"^{tree}").decode().strip()==OLD_TREE)
    names=set(git("ls-tree","-rz","--name-only",OLD_SOURCE).decode().split("\0"))
    src={}
    for p in old_map:
        if p.endswith(".py"):
            rel=p.removeprefix("/opt/")
            alternatives=["hosted_worker/source/"+rel]
            if rel.startswith("c11_owned_modules/"):
                alternatives.append("native_ccxt_projection/"+Path(rel).name)
            matches=[name for name in alternatives if name in names]
            require(len(matches)==1)
            src[p]=git("show",OLD_SOURCE+":"+matches[0])
    return check_pair(old_raw,proposed_raw,allowed_delta=allowed_delta,source_files=src,
                      read_old=lambda p:read_export(old,p),read_proposed=lambda p:read_export(proposed,p))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("checkout","old_opt_export","rollback_opt_export","approved_exact_delta_json"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args(argv)
    try:
        raw=args.approved_exact_delta_json.read_bytes()
        require(len(raw)<=1024)
        delta=json.loads(raw,object_pairs_hook=no_duplicates)
        require(type(delta) is dict)
        print(json.dumps(check_export(args.checkout,args.old_opt_export,args.rollback_opt_export,delta),sort_keys=True))
    except (OSError,ValueError,subprocess.SubprocessError):
        parser.exit(1,REFUSED+"\n")


if __name__=="__main__":
    main()
