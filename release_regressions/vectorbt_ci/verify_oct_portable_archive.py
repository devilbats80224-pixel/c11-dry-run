"""Verify and stage an independently pinned, regular-file C11 input archive."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import hmac
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile

HASH = re.compile(r"[a-f0-9]{64}\Z")
PATH_COMPONENT = re.compile(r"[A-Za-z0-9_.-]{1,120}\Z")
MANIFEST = "MANIFEST.json"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_EXPANDED = 512 * 1024 * 1024  # OCT-only verified snapshot uses about 487 MiB


def fail(reason):
    raise ValueError(reason)


def safe_path(name):
    if not isinstance(name, str):
        fail("C11_ARCHIVE_PATH_TYPE")
    path = PurePosixPath(name)
    if (not path.parts or len(path.parts) > 16 or name != str(path) or
            any(x in (".", "..") or not PATH_COMPONENT.fullmatch(x) for x in path.parts)):
        fail("C11_ARCHIVE_UNSAFE_PATH")
    return path


def unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            fail("C11_ARCHIVE_MANIFEST_DUPLICATE_KEY")
        result[key] = value
    return result


def parse_manifest(raw):
    doc = json.loads(raw, object_pairs_hook=unique_json_keys)
    if not isinstance(doc, dict) or doc.keys() != {"format", "scope", "files"}:
        fail("C11_ARCHIVE_MANIFEST_SCHEMA")
    if type(doc["format"]) is not int or doc["format"] != 1 or doc["scope"] != "C11_OCT_HISTORICAL_INPUTS":
        fail("C11_ARCHIVE_MANIFEST_IDENTITY")
    entries = doc["files"]
    if not isinstance(entries, list) or not 0 < len(entries) < MAX_MEMBERS:
        fail("C11_ARCHIVE_MEMBER_COUNT")
    files = {}
    for r in entries:
        if not isinstance(r, dict) or r.keys() != {"path", "sha256", "original_sha256", "bytes"}:
            fail("C11_ARCHIVE_FILE_SCHEMA")
        name = str(safe_path(r["path"]))
        if not name.startswith("payload/") or name in files:
            fail("C11_ARCHIVE_DUPLICATE_MEMBER")
        if any(not isinstance(r[k], str) or not HASH.fullmatch(r[k])
               for k in ("sha256", "original_sha256")):
            fail("C11_ARCHIVE_FILE_DIGEST_FORMAT")
        if type(r["bytes"]) is not int or not 0 <= r["bytes"] <= MAX_EXPANDED:
            fail("C11_ARCHIVE_FILE_SIZE")
        files[name] = r
    if sum(r["bytes"] for r in files.values()) > MAX_EXPANDED:
        fail("C11_ARCHIVE_EXPANDED_LIMIT")
    return files


def verified_stage(archive, external_pin, destination):
    if not isinstance(external_pin, str) or not HASH.fullmatch(external_pin):
        fail("C11_ARCHIVE_INDEPENDENT_PIN_REQUIRED")
    if archive.stat().st_size > MAX_EXPANDED:
        fail("C11_ARCHIVE_COMPRESSED_LIMIT")
    with archive.open("rb") as original:
        observed = file_digest(original, "sha256").hexdigest()
        if not hmac.compare_digest(observed, external_pin):
            fail("C11_ARCHIVE_OUTER_DIGEST_MISMATCH")
        original.seek(0)
        with tarfile.open(fileobj=original, mode="r|gz") as bundle:
            first = bundle.next()
            if (first is None or first.name != MANIFEST or first.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    or not 0 < first.size <= MAX_MANIFEST_BYTES):
                fail("C11_ARCHIVE_MANIFEST_NOT_FIRST")
            manifest = bundle.extractfile(first)
            if manifest is None:
                fail("C11_ARCHIVE_MANIFEST_UNREADABLE")
            raw = manifest.read()
            records = parse_manifest(raw)
            seen = set()
            with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
                stage = Path(scratch) / "verified"
                stage.mkdir()
                while (member := bundle.next()) is not None:
                    name = str(safe_path(member.name))
                    if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or name not in records or name in seen:
                        fail("C11_ARCHIVE_UNEXPECTED_MEMBER_OR_TYPE")
                    expected = records[name]
                    if member.size != expected["bytes"]:
                        fail("C11_ARCHIVE_MEMBER_LENGTH_MISMATCH")
                    source = bundle.extractfile(member)
                    if source is None:
                        fail("C11_ARCHIVE_MEMBER_UNREADABLE")
                    target = stage / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    h = sha256()
                    count = 0
                    with target.open("xb") as out:
                        while block := source.read(1024 * 1024):
                            h.update(block)
                            count += len(block)
                            out.write(block)
                    if count != expected["bytes"] or not hmac.compare_digest(h.hexdigest(), expected["sha256"]):
                        fail("C11_ARCHIVE_MEMBER_DIGEST_MISMATCH")
                    seen.add(name)
                if seen != set(records):
                    fail("C11_ARCHIVE_REQUIRED_MEMBER_MISSING")
                (stage / MANIFEST).write_bytes(raw)
                destination.mkdir(mode=0o700)
                try:
                    stage.replace(destination)
                except BaseException:
                    destination.rmdir()
                    raise
    return {
        "scope": "C11_OCT_HISTORICAL_INPUTS_ONLY_NOT_REPLAY_RESULT",
        "archive_sha256": observed,
        "manifest_sha256": sha256(raw).hexdigest(),
        "verified_files": len(seen),
    }


if __name__ == "__main__":
    ap = ArgumentParser()
    ap.add_argument("archive", type=Path)
    ap.add_argument("expected_sha256")
    ap.add_argument("destination", type=Path)
    args = ap.parse_args()
    try:
        result = verified_stage(args.archive, args.expected_sha256, args.destination)
    except (ValueError, OSError, tarfile.TarError) as e:
        reason = str(e) if isinstance(e, ValueError) and str(e).startswith("C11_ARCHIVE_") else type(e).__name__
        raise SystemExit(reason) from None
    print(json.dumps(result, sort_keys=True))
