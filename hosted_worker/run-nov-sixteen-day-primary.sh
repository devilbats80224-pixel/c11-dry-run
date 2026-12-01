#!/bin/sh
# Exact candidate image, archive-only; no live configuration or profile.
set -eu
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
a=$1
w=$2
expected="$3"
repo='https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1'
pin='eaf1da04a47e5c5bacaedd3139edf92d6596c5e343e20510ad3ced6709058156'
test "$expected" = "$(git -C "$d" rev-parse HEAD)"
test "$expected" = "$(cat "$a/source.sha")"
(cd "$a" && sha256sum -c SHA256SUMS)
docker load -i "$a/image.tar.gz"
image=$(cat "$a/image.iid")
test "$(docker image inspect --format '{{.Id}} {{.Architecture}}' "$image")" = "$image arm64"
mkdir -p -m 0755 "$w" "$w/source" "$w/out" "$w/state"
chmod 0777 "$w/out" "$w/state"
python3 -I -B "$d/fetch_release_fixture.py" "$repo/c11-nov-16-source-shards-v1.tar" "$pin" "$w/fixture.tar"
python3 -I -B - "$w/fixture.tar" "$w/source" <<'PY'
import sys,tarfile
from pathlib import Path
from shutil import copyfileobj
expected={"manifest.json",*(f"day{i:02d}/prototype.jsonl.gz" for i in range(1,17))}
root=Path(sys.argv[2])
with tarfile.open(sys.argv[1],"r") as a:
    names=a.getmembers()
    assert len(names)==17 and {f.name for f in names}==expected
    for f in names:
        assert f.isreg() and 0<f.size<12_000_000
        p=root/f.name
        p.parent.mkdir(parents=True,exist_ok=True)
        with p.open("xb") as out, a.extractfile(f) as src:
            copyfileobj(src,out)
        p.chmod(0o444)
PY
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --env TMPDIR=/local-state \
  --mount "type=bind,src=$d,dst=/c11-tools,readonly" \
  --mount "type=bind,src=$w/source,dst=/source,readonly" \
  --mount "type=bind,src=$w/out,dst=/out" \
  --mount "type=bind,src=$w/state,dst=/local-state" \
  --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/c11-tools"]
sys.argv=["/c11-tools/nov_sixteen_day_native_primary.py","/source","/out/nov-primary.jsonl"]
runpy.run_path(sys.argv[0],run_name="__main__")
' >"$w/out/nov-primary.log" 2>&1; then
    cat "$w/out/nov-primary.log"
    first="$(grep -E 'Error:|C11_NOV16_' "$w/out/nov-primary.log" | head -1)"
    printf '%s\n' '### November full continuous archive diagnostic' \
      '- Failed step: actual packaged NW15, one continuous state over all sixteen days.' \
      '- Expected: 4,608 clocks, 45,860 modeled keys; valid individual outcomes and original strategy callbacks.' \
      "- Actual / first confirmed failure: ${first:-see full native replay log}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
cat "$w/out/nov-primary.log"
python3 -I -B - "$w/out/nov-primary.log" "$w/out/nov-primary.jsonl" <<'PY'
import json,sys
from collections import Counter
from pathlib import Path
prefix='C11_NOV16_PACKAGED_PRIMARY '
logs=[s[len(prefix):] for s in Path(sys.argv[1]).read_text().splitlines() if s.startswith(prefix)]
assert len(logs)==1
y=json.loads(logs[0]); c=Counter(); reasons=Counter()
assert y["orders"]==y["historical_rank_receipts"]==0
assert y["canonical_wide_bar_equivalence"]=="NOT_ESTABLISHED"
with Path(sys.argv[2]).open() as f:
    for line in f:
        x=json.loads(line)
        c[x["terminal"]]+=1
        c["actual_callbacks"]+=x["actual_callbacks"]
        if x["terminal"]=="UNAVAILABLE": reasons[x["reason"]]+=1
assert sum(v for k,v in c.items() if k!="actual_callbacks")==45860
assert c["actual_callbacks"]==y["counts"].get("actual_callbacks") and c["actual_callbacks"]>0
assert c["NOT_DUE"]==30555
print("C11_NOV16_INDEPENDENT_TRACE_COUNTS",dict(c),dict(reasons))
PY
