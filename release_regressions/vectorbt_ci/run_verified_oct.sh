#!/bin/bash
# Requires an independently approved archive SHA and an already-built exact
# hosted Python/VectorBT image. Does not pull, publish, or fetch data.
set -euo pipefail
if [[ $# != 5 ]]; then
  printf '%s\n' 'Usage: run_verified_oct.sh ARCHIVE SHA256 LOCAL_IMAGE_ID IDEAL|STRESS NEW_OUTPUT_DIR' >&2
  exit 2
fi
archive=$1
pin=$2
image=$3
mode=$4
receipt_dir=$5
if [[ ! $image =~ ^sha256:[a-f0-9]{64}$ ]] || [[ $mode != IDEAL && $mode != STRESS ]] || [[ -e $receipt_dir || -L $receipt_dir ]]; then
  printf '%s\n' 'C11_HOSTED_INPUT_ARGUMENT_INVALID' >&2
  exit 2
fi
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
temp_base=${RUNNER_TEMP:-/tmp}
if [[ $temp_base != /* || $temp_base == *,* || $temp_base == *$'\n'* ]]; then
  printf '%s\n' 'C11_HOSTED_INPUT_TEMP_PATH_INVALID' >&2
  exit 2
fi
scratch=$(mktemp -d "$temp_base/c11-vectorbt-verified.XXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
python3 -I -B "$script_dir/verify_oct_portable_archive.py" "$archive" "$pin" "$scratch/input" > "$scratch/input-proof.json"
# The archive intentionally retains the old Mac-sized watcher. After every
# source hash is proved, adapt only the scratch wrapper to the Linux runner.
# The Docker cgroup remains 3 GiB and the original 240s deadline is unchanged.
python3 -I -B - "$scratch/input/payload/run_frozen_oct.py" <<'PYTHON'
from hashlib import sha256
from pathlib import Path
import sys

path = Path(sys.argv[1])
original = path.read_bytes()
if sha256(original).hexdigest() != "5e2eabfd7cc680d012865025876d99dd5d7bfa7cad82a8e93f3a05070724d931":
    raise SystemExit("C11_OCT_WRAPPER_PIN_MISMATCH")
old = b"resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>840*1024"
new = b"resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>2304*1024"
if original.count(old) != 1:
    raise SystemExit("C11_OCT_WRAPPER_WATCHDOG_UNVERIFIED")
path.write_bytes(original.replace(old, new))
print("C11_OCT_LINUX_WRAPPER_RSS_2304_MIB_CGROUP_3072_MIB")
PYTHON
if [[ ! -f $scratch/input/payload/run_frozen_oct.py || $(docker image inspect --format '{{.Id}}' "$image") != "$image" ]]; then
  printf '%s\n' 'C11_HOSTED_INPUT_RUNNER_OR_IMAGE_UNVERIFIED' >&2
  exit 2
fi
mkdir -- "$receipt_dir"
receipt_dir=$(cd -- "$receipt_dir" && pwd -P)
if [[ $receipt_dir == *,* || $receipt_dir == *$'\n'* ]]; then
  printf '%s\n' 'C11_HOSTED_OUTPUT_PATH_INVALID' >&2
  exit 2
fi
cp -- "$scratch/input-proof.json" "$receipt_dir/input-proof.json"
docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 256 --memory 3g --cpus 2 \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$scratch/input/payload,dst=/opt/c11-frozen,readonly" \
  --mount "type=bind,src=$receipt_dir,dst=/out" \
  --env C11_FROZEN_ISOLATED_CI=1 --env HOME=/tmp --env OPENBLAS_NUM_THREADS=1 \
  --env NUMBA_NUM_THREADS=1 --env NUMBA_CACHE_DIR=/tmp/numba \
  --entrypoint python "$image" -I -B /opt/c11-frozen/run_frozen_oct.py OCT "$mode" --out /out/result
