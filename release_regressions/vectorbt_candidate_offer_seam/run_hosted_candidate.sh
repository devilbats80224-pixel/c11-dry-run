#!/bin/bash
# Invoke in the existing hosted VectorBT job after verifying the two read-only inputs.
set -euo pipefail
if [[ $# != 9 ]]; then
  printf '%s\n' 'Usage: run_hosted_candidate.sh WINDOW IMAGE VERIFIED_ARCHIVE_DIR PACKET_DIR NEW_RESULT_DIR PACKAGE_SHA MANIFEST_SHA SCOPE_SHA INPUT_PINS_JSON' >&2
  exit 2
fi
window=$1 image=$2 archive=$3 packet=$4 output=$5
pkg=$6 manifest=$7 scope=$8 raw_pins=$9
for digest in "$pkg" "$manifest" "$scope"; do
  [[ $digest =~ ^[a-f0-9]{64}$ ]]
done
[[ $image =~ ^sha256:[a-f0-9]{64}$ && ( $window == OCT || $window == NOV ) ]]
[[ -z ${DOCKER_HOST-} && -z ${DOCKER_CONTEXT-} && ${GITHUB_ACTIONS-} == true ]]
[[ -f $archive/run_frozen_${window,,}.py && -f $packet/events.jsonl && -f $packet/manifest.json ]]
[[ ! -e $output && ! -L $output ]]
[[ "$(docker image inspect --format '{{.Id}}' "$image")" == "$image" ]]
archive=$(cd -- "$archive" && pwd -P)
packet=$(cd -- "$packet" && pwd -P)
tools=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
mkdir -- "$output"
output=$(cd -- "$output" && pwd -P)
for directory in "$archive" "$packet" "$output" "$tools"; do
  [[ $directory != *,* && $directory != *$'\n'* ]]
done
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
  --security-opt=no-new-privileges --pids-limit 256 --memory 3g --cpus 2 \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$archive,dst=/opt/c11-frozen,readonly" \
  --mount "type=bind,src=$packet,dst=/opt/c11-candidate,readonly" \
  --mount "type=bind,src=$tools,dst=/opt/c11-candidate-runner,readonly" \
  --mount "type=bind,src=$output,dst=/out" \
  --env C11_FROZEN_ISOLATED_CI=1 --env HOME=/tmp \
  --entrypoint python "$image" -I -B /opt/c11-candidate-runner/run_candidate.py "$window" IDEAL \
  --package-sha "$pkg" --manifest-sha "$manifest" --scope-sha "$scope" --input-pins "$raw_pins" \
  >"$output/runner.log" 2>&1; then
  first=$(grep -oE 'C11_(VECTORBT|CANDIDATE)_[A-Z0-9_]{1,90}' "$output/runner.log" |
      grep -v '^C11_VECTORBT_CANDIDATE_START$' | head -n 1 || true)
  printf '%s\n' "### C11 candidate VectorBT, $window" \
    '- Failed step: candidate input verification or continuous portfolio run.' \
    '- Expected: verified complete input and same VectorBT economics produce an independent result.' \
    "- Actual / first confirmed failure: ${first:-no stable error code; no accepted result (see isolated runner artifact)}." \
    | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
  exit 2
fi
test -s "$output/result/comparison.json"
cat "$output/result/comparison.json"
