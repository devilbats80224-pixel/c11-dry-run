"""Verify exact imported module bytes without running any runtime or remote command."""
from hashlib import sha256
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / "docs/independent-module-provenance.json").read_bytes())
assert manifest["schema"] == "c11-independent-module-consolidation-v1"
expected = set()
for module in manifest["components"]:
    assert re.fullmatch(r"[0-9a-f]{40}", module["sourceCommit"])
    for record in module["paths"]:
        name = record["path"]
        assert name.startswith(("deployment/a1/", "research/nautilus-marketdata/"))
        path = root / name
        assert path.resolve().is_relative_to(root) and path.is_file() and not path.is_symlink() and name not in expected
        expected.add(name)
        data = path.read_bytes()
        assert sha256(data).hexdigest() == record["currentSha256"], name
        if record["currentSha256"] == record["sourceSha256"]:
            from hashlib import sha1
            assert sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == record["sourceBlob"], name
        else:
            assert isinstance(record.get("changeNote"), str) and record["changeNote"].strip(), name
assert len(expected) == 26, "all exact imported paths retained"
print("Independent module provenance: 26 reviewed source paths verified")
