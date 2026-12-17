#!/bin/sh
# Synthetic Linux/ARM64 proof. All account/control/market data are in one
# dedicated temporary Docker tmpfs volume. Never attach the daemon to a worker.
set -eu
[ "$#" -eq 2 ] || exit 64
image=$1
out=$2
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
parent=$(mktemp -d "$out/c11-supervisor-fixture.XXXXXXXX")
v="c11-paper-proof-${parent##*.}"
holder=
finish() {
    if [ -n "$holder" ]; then docker rm -f "$holder" >/dev/null 2>&1 || true; fi
    docker volume rm "$v" >/dev/null 2>&1 || true
    rmdir "$parent" 2>/dev/null || true
}
trap finish EXIT
docker volume create --driver local --opt type=tmpfs --opt device=tmpfs \
     --opt o=rw,nosuid,nodev,noexec,mode=0755 "$v" >/dev/null
holder=$(docker run -d --pull never --network none --read-only --cap-drop ALL \
     --security-opt=no-new-privileges --user 1000:2000 \
     --mount "type=volume,src=$v,dst=/bench,volume-nocopy" \
     --entrypoint /bin/sh "$image" -c 'exec sleep 180')
setup() {
    docker run --rm --pull never --network none --read-only --cap-drop ALL --cap-add CHOWN \
         --cap-add FOWNER --cap-add DAC_OVERRIDE --security-opt=no-new-privileges --user 0:0 \
         --mount "type=volume,src=$v,dst=/bench,volume-nocopy" \
         --mount "type=bind,src=$d/supervisor_mount_setup_fixture.py,dst=/ci/setup.py,readonly" \
         --mount "type=bind,src=$d/../runtime_support,dst=/ci/runtime_support,readonly" \
         --entrypoint python "$image" -B /ci/setup.py "$@"
}
setup directories
for epoch in one two; do
    state_mount="type=volume,src=$v,dst=/c11-paper,volume-subpath=state-$epoch,volume-nocopy"
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
         --security-opt=no-new-privileges --user 1000:2000 \
         --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --mount "$state_mount" \
         --mount "type=bind,src=$d/supervisor_fresh_namespace_fixture.py,dst=/ci/supervisor_fixture.py,readonly" \
         --entrypoint python "$image" -B -c 'import runpy,sys;sys.path.insert(0,"/opt/c11_owned_modules");runpy.run_path("/ci/supervisor_fixture.py")' --prepare-only
    setup permit "$epoch"
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
         --security-opt=no-new-privileges --user 1000:2000 \
         --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --mount "$state_mount" \
         --mount "type=volume,src=$v,dst=/run/c11-paper-supervisor,volume-subpath=control-$epoch,volume-nocopy,readonly" \
         --mount "type=volume,src=$v,dst=/oi20-docker-publication,volume-subpath=publish,volume-nocopy,readonly" \
         --mount "type=volume,src=$v,dst=/opt/c11_owned_modules/stage_pin.py,volume-subpath=image/stage_pin.py,volume-nocopy,readonly" \
         --mount "type=volume,src=$v,dst=/opt/c11_owned_modules/paper_supervisor_install.json,volume-subpath=image/paper_supervisor_install.json,volume-nocopy,readonly" \
         --mount "type=bind,src=$d/test_direct_terminal_strategy_input.py,dst=/ci/direct_terminal_fixture.py,readonly" \
         --mount "type=bind,src=$d/supervisor_fresh_namespace_fixture.py,dst=/ci/supervisor_fixture.py,readonly" \
         --entrypoint python "$image" -B -c 'import fcntl,runpy,socket,struct,sys
from pathlib import Path
sys.path.insert(0,"/opt/c11_owned_modules")
for row in Path("/proc/self/mountinfo").read_text().splitlines():
    fields=row.split()
    if fields[4] in ("/c11-paper","/run/c11-paper-supervisor","/oi20-docker-publication"):
        flags=set(fields[5].split(","))
        missing=({"rw" if fields[4]=="/c11-paper" else "ro","nosuid","nodev","noexec"}-flags)
        if missing:
            raise AssertionError("C11_SUPERVISOR_MOUNT_FLAGS_MISSING "+fields[4]+" "+",".join(sorted(missing)))
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
    active={name for _,name in socket.if_nameindex()
            if struct.unpack_from("H",fcntl.ioctl(probe,0x8913,struct.pack("16s16x",name.encode())),16)[0]&1}
assert active=={"lo"},"C11_SUPERVISOR_PROOF_NETWORK_NOT_ISOLATED"
runpy.run_path("/ci/supervisor_fixture.py")' "$epoch" >"$out/fresh-native-namespace-$epoch.log" 2>&1
    grep '^C11_FRESH_NAMESPACE_NATIVE_DECISION ' "$out/fresh-native-namespace-$epoch.log" | grep '"unpatched_root_install_verification": true' | grep '"native_source_open": true'
done
python3 - "$out" <<'PY'
import json,sys
from pathlib import Path
prefix="C11_FRESH_NAMESPACE_NATIVE_DECISION "
out=Path(sys.argv[1])
one,two=(json.loads(next(line[len(prefix):] for line in (out/f"fresh-native-namespace-{e}.log")
                        .read_text().splitlines() if line.startswith(prefix))) for e in ("one","two"))
assert one["installation_sha256"] == two["installation_sha256"], "C11_SUPERVISOR_SAME_INSTALL_REQUIRED"
assert one["grant_sha256"] != two["grant_sha256"], "C11_SUPERVISOR_DISTINCT_GRANTS_REQUIRED"
print("C11_SUPERVISOR_TWO_EPOCHS_SAME_INSTALL_PASS")
PY
