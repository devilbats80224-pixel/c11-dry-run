#!/bin/sh
# Independent candidate-package route evaluator; no live settings or ledger.
set -eu
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
a=$1
w=$2
expected=$3
part=$4
printf '%s\n' "$part" | grep -Eq '^[0-7]$'
test "$expected" = "$(git -C "$d" rev-parse HEAD)"
test "$expected" = "$(cat "$a/source.sha")"
image=$(cat "$a/image.iid")
test "$(docker image inspect --format '{{.Id}} {{.Architecture}}' "$image")" = "$image arm64"
repo='https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1'
source_pin='eaf1da04a47e5c5bacaedd3139edf92d6596c5e343e20510ad3ced6709058156'
oi_pin='ff32571e1e02867e1ebe5d0dec6f5b424621146d1b9154e6b156932dbf1eb42e'
mkdir -p -m 0755 "$w" "$w/source" "$w/oi" "$w/out" "$w/state"
chmod 0777 "$w/out" "$w/state"
python3 -I -B "$d/fetch_release_fixture.py" "$repo/c11-nov-16-source-shards-v1.tar" "$source_pin" "$w/source.tar"
python3 -I -B "$d/fetch_release_fixture.py" "$repo/c11-nov-16-original-oi-inputs-v1.tar" "$oi_pin" "$w/oi.tar"
python3 -I -B - "$w" <<'PY'
from pathlib import Path
from shutil import copyfileobj
import sys,tarfile
root=Path(sys.argv[1])
scopes={'source':{'manifest.json',*(f'day{i:02d}/prototype.jsonl.gz' for i in range(1,17))},
        'oi':{'manifest.json','issues.json',*(f'day{i:02d}.json.gz' for i in range(1,17))}}
for cohort,expected in scopes.items():
    with tarfile.open(root/f'{cohort}.tar','r') as a:
        m=a.getmembers()
        assert len(m)==len(expected) and {e.name for e in m}==expected
        for v in m:
            assert v.isreg() and 0<v.size<12_000_000
            dst=root/cohort/v.name
            dst.parent.mkdir(parents=True,exist_ok=True)
            with a.extractfile(v) as src,dst.open('xb') as stream:
                copyfileobj(src,stream)
            dst.chmod(0o444)
PY
(
rc=0
docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --env TMPDIR=/local-state \
  --mount "type=bind,src=$d,dst=/c11-tools,readonly" \
  --mount "type=bind,src=$w/source,dst=/source,readonly" \
  --mount "type=bind,src=$w/oi,dst=/oi,readonly" \
  --mount "type=bind,src=$w/out,dst=/out" \
  --mount "type=bind,src=$w/state,dst=/local-state" \
  --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/c11-tools"]
part=sys.argv[1]
# One complete selector regression, while all eight actual routes independently
# read and verify both the selected source shard and the original OI endpoints.
if part=="0":
    sys.argv=["/c11-tools/test_nov_no_shift_oi_selector.py","/source","/oi"]
    runpy.run_path(sys.argv[0],run_name="__main__")
sys.argv=["/c11-tools/nov_modeled_nw5_sweep.py","/source","/oi","/out/nov-modeled-routes.jsonl",
          "--partition-count","8","--partition-index",part]
runpy.run_path(sys.argv[0],run_name="__main__")
' "$part" 2>&1 || rc=$?
printf '%s\n' "$rc" >"$w/out/exit-code"
) | tee "$w/out/nov-modeled-routes.log"
if [ "$(cat "$w/out/exit-code")" != 0 ]; then
    first="$(grep -E 'Error:|C11_NOV.*[A-Z_]{8,}' "$w/out/nov-modeled-routes.log" | grep -v 'PROGRESS' | head -1 || :)"
    printf '%s\n' '### November sixteen-day modeled NW5 / sweep evidence' \
      '- Failed step: isolated candidate-package modeled route and verification.' \
      '- Expected: exact selected modeled keys across 4,608 clocks; unknowns stay unavailable and no live publisher rank is minted.' \
      "- Actual / first confirmed failure: ${first:-see route log}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
python3 -I -B "$d/test_nov_modeled_route_trace.py" "$w/source" "$w/oi" "$w/out/nov-modeled-routes.jsonl" "$part"
