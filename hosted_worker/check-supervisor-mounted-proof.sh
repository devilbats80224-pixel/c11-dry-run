#!/bin/sh
# Linux hosted CI: synthetic account and public data only. Root exists only
# inside sandboxed initializer containers. No engine/control sock is mounted.
set -eu
[ "$#" -eq 3 ] || exit 64
image=$1
out=$2
epoch=$3
case $epoch in one|two) ;; *) exit 64;; esac
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
parent=$(mktemp -d /dev/shm/c11-paper-host-fixture.XXXXXXXX)
# Kernel local tmpfs must be available with controlled lifetime; do not
# downgrade the production mount policy on a different workstation.
trap 'docker run --rm --pull never --network none --read-only --cap-drop ALL --cap-add DAC_OVERRIDE --security-opt=no-new-privileges --user 0:0 --mount "type=bind,src=$parent,dst=/bench" --entrypoint /bin/sh "$image" -c "rm -rf /bench/control /bench/publish /bench/state /bench/image" >/dev/null 2>&1 || true; rmdir "$parent" 2>/dev/null || true' EXIT
chmod 0777 "$parent"
mkdir "$parent/control" "$parent/publish" "$parent/state" "$parent/image"
docker run --rm --pull never --network none --read-only --cap-drop ALL --cap-add CHOWN     --cap-add FOWNER --cap-add DAC_OVERRIDE --security-opt=no-new-privileges --user 0:0     --mount "type=bind,src=$parent,dst=/bench"     --mount "type=bind,src=$d/supervisor_mount_setup_fixture.py,dst=/ci/setup.py,readonly"     --entrypoint python "$image" -B /ci/setup.py directories
docker run --rm --pull never --network none --read-only --cap-drop ALL     --security-opt=no-new-privileges --user 1000:2000     --mount "type=bind,src=$parent/state,dst=/c11-paper"     --mount "type=bind,src=$d/supervisor_fresh_namespace_fixture.py,dst=/ci/supervisor_fixture.py,readonly"     --entrypoint python "$image" -B -c 'import runpy,sys;sys.path.insert(0,"/opt/c11_owned_modules");runpy.run_path("/ci/supervisor_fixture.py")' --prepare-only
docker run --rm --pull never --network none --read-only --cap-drop ALL --cap-add CHOWN     --cap-add FOWNER --cap-add DAC_OVERRIDE --security-opt=no-new-privileges --user 0:0     --mount "type=bind,src=$parent,dst=/bench"     --mount "type=bind,src=$d/supervisor_mount_setup_fixture.py,dst=/ci/setup.py,readonly"     --mount "type=bind,src=$d/../runtime_support,dst=/ci/runtime_support,readonly"     --entrypoint python "$image" -B /ci/setup.py permit
docker run --rm --pull never --network none --read-only --cap-drop ALL     --security-opt=no-new-privileges --user 1000:2000     --mount "type=bind,src=$parent/state,dst=/c11-paper"     --mount "type=bind,src=$parent/control,dst=/run/c11-paper-supervisor,readonly"     --mount "type=bind,src=$parent/publish,dst=/oi20-docker-publication,readonly"     --mount "type=bind,src=$parent/image/stage_pin.py,dst=/opt/c11_owned_modules/stage_pin.py,readonly"     --mount "type=bind,src=$parent/image/paper_supervisor_install.json,dst=/opt/c11_owned_modules/paper_supervisor_install.json,readonly"     --mount "type=bind,src=$d/test_direct_terminal_strategy_input.py,dst=/ci/direct_terminal_fixture.py,readonly"     --mount "type=bind,src=$d/supervisor_fresh_namespace_fixture.py,dst=/ci/supervisor_fixture.py,readonly"     --entrypoint python "$image" -B -c 'import fcntl,runpy,socket,struct,sys
sys.path.insert(0,"/opt/c11_owned_modules")
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
    active={name for _,name in socket.if_nameindex()
            if struct.unpack_from("H",fcntl.ioctl(probe,0x8913,struct.pack("16s16x",name.encode())),16)[0]&1}
assert active=={"lo"},"C11_SUPERVISOR_PROOF_NETWORK_NOT_ISOLATED"
runpy.run_path("/ci/supervisor_fixture.py")' "$epoch" >"$out/fresh-native-namespace-$epoch.log" 2>&1
grep '^C11_FRESH_NAMESPACE_NATIVE_DECISION ' "$out/fresh-native-namespace-$epoch.log" | grep '"unpatched_root_install_verification": true'
