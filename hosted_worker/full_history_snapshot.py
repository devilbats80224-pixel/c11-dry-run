"""Materialize verified public history without contacting the venue on a bundle hit."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
from subprocess import run
import sys
import tarfile
import tempfile

FOLDERS = {"c11-history-public", "lista-public", "nov01-public"}
MAX_FILE = 1024 * 1024
VENUE = "https://data.binance.vision/data/futures/um/daily/"
MANIFEST = Path(__file__).with_name("fixtures") / "ci-full-official-history-v1.json"


def digest(raw):
    return sha256(raw).hexdigest()


def load_manifest(manifest=MANIFEST):
    entries = json.loads(Path(manifest).read_text())["inputs"]
    if not entries or len(entries) > 1000:
        raise ValueError("C11_HISTORY_SNAPSHOT_INVENTORY_INVALID")
    for name, record in entries.items():
        match = re.fullmatch(r"(c11-history-public|lista-public|nov01-public)/"
                             r"([A-Z0-9]+)-(1m|5m|15m|1h|metrics)-(\d{4}-\d{2}-\d{2})\.zip", name)
        if not match:
            raise ValueError("C11_HISTORY_SNAPSHOT_MEMBER_INVALID")
        _, symbol, kind, _ = match.groups()
        folder = f"metrics/{symbol}" if kind == "metrics" else f"klines/{symbol}/{kind}"
        if (record["url"] != f"{VENUE}{folder}/{name.split('/')[1]}"
                or not re.fullmatch("[0-9a-f]{64}", record["sha256"])):
            raise ValueError("C11_HISTORY_SNAPSHOT_SOURCE_INVALID")
    if {name.split("/")[0] for name in entries} != FOLDERS:
        raise ValueError("C11_HISTORY_SNAPSHOT_GROUPS_INVALID")
    return entries


def read_bundle(bundle, entries):
    verified = {}
    if bundle is None or not bundle.is_file():
        return verified
    seen = set()
    with tarfile.open(bundle, mode="r|gz") as source:
        for member in source:
            if (member.name not in entries or member.name in seen or not member.isfile()
                    or not 0 < member.size <= MAX_FILE):
                raise ValueError("C11_HISTORY_SNAPSHOT_MEMBER_INVALID")
            seen.add(member.name)
            data = source.extractfile(member).read(MAX_FILE + 1)
            if digest(data) == entries[member.name]["sha256"]:
                verified[member.name] = data
    return verified


def fetch(url):
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "public.zip"
        run(["curl", "-fsSL", "--retry", "2", "--max-time", "30", "--max-filesize", str(MAX_FILE),
             "-o", str(path), url], check=True)
        return path.read_bytes()


def stage(entries, output, bundle=None, download=fetch):
    try:
        staged = read_bundle(bundle, entries)
    except (OSError, EOFError, tarfile.TarError, ValueError) as exc:
        print(f"C11_HISTORY_SNAPSHOT_ARCHIVE_REFUSED {type(exc).__name__}", flush=True)
        staged = {}
    missing = sorted(entries.keys() - staged)
    def fill(name):
        data = download(entries[name]["url"])
        if not 0 < len(data) <= MAX_FILE or digest(data) != entries[name]["sha256"]:
            raise ValueError(f"C11_HISTORY_SNAPSHOT_PUBLISHED_DIGEST_MISMATCH {name}")
        return name, data
    if missing:
        with ThreadPoolExecutor(max_workers=8) as pool:
            staged.update(pool.map(fill, missing))
    for name, data in staged.items():
        target = output / name
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        with target.open("xb") as sink:
            sink.write(data)
        if name.startswith("nov01-public/"):
            with target.with_suffix(".zip.CHECKSUM").open("x", encoding="ascii") as sink:
                sink.write(f"{entries[name]['sha256']}  {target.name}\n")
    return len(entries) - len(missing), len(missing)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    snapshot = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    hit, fallback = stage(load_manifest(), out, snapshot)
    print(f"C11_HISTORY_SNAPSHOT_PASS archived={hit} official_fallback={fallback}", flush=True)
