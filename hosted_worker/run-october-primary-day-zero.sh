#!/bin/sh
# Run independent day-zero validation on the same candidate image.
set -eu
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
a=$1; w=$2; image=$3
test "$(cat "$a/source.sha")" = "$(git -C "$d" rev-parse HEAD)"
test "$(cat "$a/image.iid")" = "$image"
test "$(docker image inspect --format '{{.Id}} {{.Architecture}}' "$image")" = "$image arm64"
mkdir -p -m 0755 "$w/source" "$w/out"
chmod 0777 "$w/out"
asset='https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1/c11-october-primary-day-00-v1.tar'
sha='a15d6d940fadda4aa06bb65904256c97fdd84aa7debbfb25a4711eec26e4fe9c'
pin='e12a23ca4225e76d6b2af34443c70ba9d067e373b7a3025849294865bb449999'
python3 -I -B "$d/fetch_release_fixture.py" "$asset" "$sha" "$w/source.tar"
python3 -I -B - "$w/source.tar" "$w/source" <<'PY'
import sys,tarfile
from pathlib import Path
from shutil import copyfileobj
expected={'ELIGIBILITY_5M.json','day-00.jsonl.gz','day-00.partial-reader-manifest.json'}
with tarfile.open(sys.argv[1],"r") as a:
    files=a.getmembers()
    assert len(files)==3 and {x.name for x in files}==expected
    for x in files:
        assert x.isreg() and 0<x.size<10_000_000
        p=Path(sys.argv[2])/x.name
        with p.open("xb") as out, a.extractfile(x) as src:
            copyfileobj(src,out)
        p.chmod(0o444)
PY
log="$w/out/october-primary.log"
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
  --mount "type=bind,src=$d,dst=/tests,readonly" \
  --mount "type=bind,src=$w/source,dst=/data,readonly" \
  --mount "type=bind,src=$w/out,dst=/out" \
  --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/tests"]
pin=sys.argv[1]
sys.argv=["/tests/test_october_full_primary_native.py","/data",pin]
runpy.run_path(sys.argv[0],run_name="__main__")
sys.argv=["/tests/october_full_primary_native.py","/data",pin,"/data/ELIGIBILITY_5M.json","/out/oct-primary.jsonl","--day-zero"]
runpy.run_path(sys.argv[0],run_name="__main__")
' "$pin" >"$log" 2>&1; then
    cat "$log"
    first="$(grep -E 'Error:|C11_OCT_' "$log" | head -1)"
    printf '%s\n' '### October Day 00 native strategy trace' \
     '- Failed step: packaged strategy callback and 288 audited close clocks.' \
     '- Expected: 4,527 modeled candidates, 1,503 due, actual callbacks (no expected signal injected).' \
     "- Actual / first confirmed failure: ${first:-see diagnostic log}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
cat "$log"
python3 -I -B - "$w/out/oct-primary.jsonl" <<'PY'
import json,sys
from collections import Counter
from pathlib import Path
r=[json.loads(x) for x in Path(sys.argv[1]).read_text().splitlines()]
seen=Counter(x["terminal"] for x in r)
assert len(r)==4527 and seen["NOT_DUE"]==3024
assert 0<sum(x["actual_callbacks"] for x in r)<=1503
print("C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS",dict(seen),sum(x["actual_callbacks"] for x in r))
PY
