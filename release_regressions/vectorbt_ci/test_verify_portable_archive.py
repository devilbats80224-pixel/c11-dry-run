"""Focused positive/negative controls for allowlisted staging, no archive writes."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile

spec = importlib.util.spec_from_file_location("verifier", Path(__file__).with_name("verify_portable_archive.py"))
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

data = b"synthetic historical fixture\n"
pin = hashlib.sha256(data).hexdigest()
name = "payload/research/data.bin"


def pack(file, actual_names=(name,), malicious_symlink=False, corrupt=False, path=name):
    manifest = {"format": 1, "scope": "C11_NOV_HISTORICAL_INPUTS", "files": [
        {"path": path, "sha256": pin, "original_sha256": pin, "bytes": len(data)}]}
    with tarfile.open(file, "w:gz") as tar:
        raw = json.dumps(manifest).encode()
        m = tarfile.TarInfo("MANIFEST.json")
        m.size = len(raw)
        tar.addfile(m, io.BytesIO(raw))
        for n in actual_names:
            info = tarfile.TarInfo(n)
            body = b"x" * len(data) if corrupt else data
            if malicious_symlink:
                info.type = tarfile.SYMTYPE
                info.linkname = "/unsafe"
                tar.addfile(info)
            else:
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))


with tempfile.TemporaryDirectory() as s:
    tmp = Path(s)
    archive, stage = tmp / "a.tar.gz", tmp / "verified"
    pack(archive)
    outer = hashlib.sha256(archive.read_bytes()).hexdigest()
    got = module.verified_stage(archive, outer, stage)
    assert got["verified_files"] == 1 and (stage / name).read_bytes() == data
    forbidden = tmp / "not-created"
    for params, expected in (
        ({"malicious_symlink": True}, "C11_ARCHIVE_UNEXPECTED_MEMBER_OR_TYPE"),
        ({"actual_names": (name, name,)}, "C11_ARCHIVE_UNEXPECTED_MEMBER_OR_TYPE"),
        ({"actual_names": ()}, "C11_ARCHIVE_REQUIRED_MEMBER_MISSING"),
        ({"actual_names": ("../no",)}, "C11_ARCHIVE_UNSAFE_PATH"),
        ({"path": "payload/../../no"}, "C11_ARCHIVE_UNSAFE_PATH"),
        ({"corrupt": True}, "C11_ARCHIVE_MEMBER_DIGEST_MISMATCH"),
        ({}, "C11_ARCHIVE_OUTER_DIGEST_MISMATCH"),
    ):
        pack(archive, **params)
        outer = hashlib.sha256(archive.read_bytes()).hexdigest() if params else "0" * 64
        try:
            module.verified_stage(archive, outer, forbidden)
        except ValueError as e:
            assert str(e) == expected, (str(e), expected)
            assert not forbidden.exists()
        else:
            raise AssertionError(expected)
    print("C11_ARCHIVE_STAGING_PASS 1 positive 7 negative cases")
