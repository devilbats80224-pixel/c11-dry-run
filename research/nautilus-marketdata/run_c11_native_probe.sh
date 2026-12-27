#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
  echo "Usage: PYTHON=.venv/bin/python bash run_c11_native_probe.sh /absolute/c11/hosted_worker /absolute/isolated-image.tar.gz" >&2
  exit 2
fi
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
reference="$(cd "$1" && pwd)"
image=sha256:9bf8241734b241667cc877f4aa9196f2d96b84420476455dacad802dff1e6035
config=sha256:63446048e37a76457a606a4f750dda043602c118743d2f81658e9c8f9366e0ab
tarpath="$2"
actual="$(docker image inspect "$image" --format '{{.Id}} {{.Os}} {{.Architecture}}')"
[[ "$actual" = "$image linux arm64" || "$actual" = "$config linux arm64" ]] || { echo "Unexpected C11 image: $actual" >&2; exit 1; }
# Verify the same pinned OCI archive; don't import a tag or a mutable base.
python3 - "$tarpath" "$image" "$config" <<'PY'
from hashlib import sha256
import json
import sys
import tarfile
with tarfile.open(sys.argv[1], "r:*") as t:
    index = json.load(t.extractfile("index.json"))
    assert any(x["digest"] == sys.argv[2] for x in index["manifests"])
    manifest = t.extractfile("blobs/sha256/" + sys.argv[2][7:]).read()
    assert sha256(manifest).hexdigest() == sys.argv[2][7:]
    assert json.loads(manifest)["config"]["digest"] == sys.argv[3]
PY
driver="$reference/test_night_archived_decision.py"
actual_sha="$(shasum -a 256 "$driver")"
[[ "${actual_sha%% *}" = 37e78bd814fc8a47ca9c07921be6866b1838b8eb4ddaeb11747c9a5d8c9c8223 ]] || { echo 'Unexpected reference driver' >&2; exit 1; }
"${PYTHON:-python3}" -B "$root/c11_tape.py" "$reference/fixtures/night-oct-causal.json" |
  docker run --rm -i --pull never --network none --read-only --cap-drop ALL --security-opt=no-new-privileges \
    --tmpfs /tmp:rw,nosuid,nodev,noexec \
    --mount "type=bind,src=$root/c11_verdict_probe.py,dst=/probe.py,readonly" \
    --mount "type=bind,src=$driver,dst=/reference/test_night_archived_decision.py,readonly" \
    --entrypoint python "$image" -B /probe.py
