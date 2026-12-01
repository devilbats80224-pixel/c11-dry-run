#!/bin/sh
# Exact candidate image, archive-only; no live configuration or profile.
set -eu
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
a=$1
w=$2
expected="$3"
part="$4"
printf '%s\n' "$part" | grep -Eq '^[0-7]$'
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
(
rc=0
docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --env TMPDIR=/local-state \
  --mount "type=bind,src=$d,dst=/c11-tools,readonly" \
  --mount "type=bind,src=$w/source,dst=/source,readonly" \
  --mount "type=bind,src=$w/out,dst=/out" \
  --mount "type=bind,src=$w/state,dst=/local-state" \
  --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/c11-tools"]
part=sys.argv[1]
sys.argv=["/c11-tools/nov_sixteen_day_native_primary.py","/source","/out/nov-primary.jsonl","--partition-count","8","--partition-index",part]
runpy.run_path(sys.argv[0],run_name="__main__")
' "$part" 2>&1 || rc=$?
printf '%s\n' "$rc" >"$w/out/exit-code"
) | tee "$w/out/nov-primary.log"
if [ "$(cat "$w/out/exit-code")" != 0 ]; then
    first="$(grep -E 'Error:|C11_NOV16_' "$w/out/nov-primary.log" | head -1)"
    printf '%s\n' '### November full continuous archive diagnostic' \
      '- Failed step: actual packaged NW15, one continuous state over all sixteen days.' \
      '- Expected: each symbol partition covers all 4,608 clocks; collectively 45,860 exact modeled keys and actual strategy callback counts.' \
      "- Actual / first confirmed failure: ${first:-see full native replay log}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
python3 -I -B - "$w/out/nov-primary.log" "$w/out/nov-primary.jsonl" "$part" "$w/source" <<'PY'
import gzip,json,sys
from hashlib import sha256
from collections import Counter
from pathlib import Path
prefix='C11_NOV16_PACKAGED_PRIMARY '
logs=[s[len(prefix):] for s in Path(sys.argv[1]).read_text().splitlines() if s.startswith(prefix)]
assert len(logs)==1
y=json.loads(logs[0]); c=Counter(); reasons=Counter()
part=int(sys.argv[3])
keys,due=((5427,1809),(6547,2173),(4177,1393),(7417,2475),
          (7639,2552),(3106,1034),(5709,1921),(5838,1948))[part]
def selected(s): return int.from_bytes(sha256(s.encode("utf-8")).digest()[:8],"big")%8==part
seen=set()
expected=set()
source=Path(sys.argv[4])
for day in range(1,17):
    with gzip.open(source/f"day{day:02d}/prototype.jsonl.gz","rt") as f:
        next(f)
        for _ in range(288):
            row=json.loads(next(f))
            expected.update((row["close_clock"],s) for s in row["modeled_oi"] if selected(s))
assert len(expected)==keys and sum(e%900000==0 for e,_ in expected)==due
assert y["orders"]==y["historical_rank_receipts"]==0
assert y["canonical_wide_bar_equivalence"]=="NOT_ESTABLISHED"
with Path(sys.argv[2]).open() as f:
    for line in f:
        x=json.loads(line)
        k=x["bar_E"],x["symbol"]
        assert k not in seen and k in expected
        seen.add(k)
        assert x["terminal"] in {"UNAVAILABLE","NOT_DUE","SIGNAL","STRATEGY_VETO","NO_SIGNAL"}
        assert x["actual_callbacks"] in (0,1)
        assert (x["terminal"]=="NOT_DUE")==bool(k[0]%900000)
        c[x["terminal"]]+=1
        c["actual_callbacks"]+=x["actual_callbacks"]
        if x["terminal"]=="UNAVAILABLE": reasons[x["reason"]]+=1
assert seen==expected and sum(v for k,v in c.items() if k!="actual_callbacks")==keys
assert c["actual_callbacks"]==y["counts"].get("actual_callbacks") and c["actual_callbacks"]>0
assert c["NOT_DUE"]==keys-due
digest=sha256(Path(sys.argv[2]).read_bytes()).hexdigest()
print("C11_NOV16_INDEPENDENT_TRACE_COUNTS",json.dumps(
    dict(partition=part,partitions=8,counts=c,unavailable=reasons,expected_keys=keys,expected_due=due,trace_sha256=digest),
    sort_keys=True))
PY
