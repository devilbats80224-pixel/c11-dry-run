#!/bin/sh
# All workload is isolated; source SHA refers to the actual PR merge, not the old reference.
set -eu
stage=prepare
on_error() {
    status=$?
    if [ "$status" -ne 0 ]; then
        {
            echo '### C11 exact November shard failed'
            printf 'Step: %s, shard %s.\n' "$stage" "${group:-unassigned}"
            echo 'Expected: current sealed candidate and both historical routes complete.'
            printf 'Actual / first confirmed stage: exit %s at %s. See preceding error.\n' "$status" "$stage"
        } >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    fi
}
trap on_error EXIT
[ "$#" -eq 5 ] || exit 64
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
a=$1
prepared=$2
out=$3
group=$4
expected=$5
actual=$(git -C "$d" rev-parse HEAD)
test "$actual" = "$expected"
(cd "$prepared" && sha256sum -c INPUT_SHA256SUMS)
mkdir -p "$out"
python3 -I -B "$d/replay_artifact_envelope.py" "$a" "$actual" \
    566dcb2865792e8f7ffdab8e0b223fb273ba303ecd8c3710fd10c7e66fac9b6a \
    078ac05c01d6fd2b1aed5910adf21e7f99ed9c13f86c626edf61adbec5341f9c "$out"
stage=exact-image-load
docker load -i "$a/image.tar.gz"
image=$(cat "$a/image.iid")
test "$(docker image inspect --format '{{.Id}} {{.Architecture}}' "$image")" = "$image arm64"
mkdir -m 0777 "$out"/traces "$out"/primary-state "$out"/modeled-state
chmod 0777 "$out"/traces
stage=current-native-and-modeled-replay
start=$(date +%s.%N)
lane() {
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --env TMPDIR=/local-state \
        --mount "type=bind,src=$d,dst=/tools,readonly" \
        --mount "type=bind,src=$prepared,dst=/prepared,readonly" \
        --mount "type=bind,src=$out/traces,dst=/out" \
        --mount "type=bind,src=$out/$1-state,dst=/local-state" \
        --entrypoint python "$image" -B -c 'import sys,runpy; sys.path.insert(0,"/tools"); runpy.run_module("c11_replay_reference",run_name="__main__")' \
        run /prepared "$1" "$group"
}
lane primary > "$out/traces/primary.log" 2>&1 & first=$!
lane modeled > "$out/traces/modeled.log" 2>&1 & second=$!
pri=0; mod=0
wait "$first" || pri=$?
wait "$second" || mod=$?
printf 'C11_NOVEMBER_SHARD %s primary=%s modeled=%s\n' "$group" "$pri" "$mod"
if [ "$pri/$mod" != 0/0 ]; then
    grep -hE 'Error:|^Error |^ERROR' "$out/traces/primary.log" "$out/traces/modeled.log" | head -4 || :
    exit 2
fi
awk -v s="$start" -v e="$(date +%s.%N)" 'BEGIN {printf "%.3f\n",e-s}' > "$out/traces/seconds.txt"
stage=exact-evidence-export
cp "$a/source.sha" "$a/image.iid" "$out/traces/"
