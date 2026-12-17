#!/usr/bin/env bash
# Hosted VM only. Root tests a namespace it just created on synthetic scratch.
set -euo pipefail
test "$RUNNER_ENVIRONMENT" = github-hosted
test "$GITHUB_REF" = refs/heads/test/a1-private-namespace-mount-proof
test "$(uname -m)" = aarch64
dir=$(mktemp -d "${RUNNER_TEMP:?}/c11-private.XXXXXXXX")
test "$(findmnt -n -T "$dir" -o FSTYPE)" = ext4
outer="$dir/outer"
pid=
finish() {
    code=$?
    trap - EXIT
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    if mountpoint -q "$outer"; then sudo -n umount "$outer" || code=2; fi
    if [ "$code" -eq 0 ]; then echo C11_SYNTHETIC_OUTER_ROLLBACK_CLEAR; fi
    exit "$code"
}
trap finish EXIT
echo STAGE_1_OFFICIAL_ARM64_ARTIFACT
repo=devilbats80224-pixel/c11-dry-run
gh api "repos/$repo/actions/artifacts/17106187561/zip" > "$dir/package.zip"
test "$(wc -c < "$dir/package.zip" | tr -d ' ')" = 400276909
test "$(sha256sum "$dir/package.zip" | cut -d' ' -f1)" = 19a7e04e07bcf801445ea0a3162bf90f16db624cd1b3e31b85ec991a2dfe9583
gh attestation verify "$dir/package.zip" -R "$repo" \
    --predicate-type "https://github.com/$repo/release-artifact/v1" \
    --signer-workflow "$repo/.github/workflows/c11-release-provenance-signer.yml" \
    --signer-digest 762a4a7ccfe9136f268c9128f10c40f5eefb0a59 \
    --source-ref refs/heads/main --source-digest 42b4496d62a900b8890a98d1e3a5336adb9da7df \
    --deny-self-hosted-runners --format json > "$dir/proof.json"
jq -e 'length>0 and all(.[]; .verificationResult.statement.predicate.authorization == false and .verificationResult.statement.predicate.purpose == "artifact_provenance_only")' "$dir/proof.json" >/dev/null
unzip -p "$dir/package.zip" image.tar.gz >"$dir/image.tar.gz"
want=$(unzip -p "$dir/package.zip" SHA256SUMS | awk '$2=="image.tar.gz"{print $1}')
test "$(sha256sum "$dir/image.tar.gz" | cut -d' ' -f1)" = "$want"
tar -xzOf "$dir/image.tar.gz" manifest.json | jq -e 'length==1 and .[0].RepoTags==null' >/dev/null
mkdir "$outer"
sudo -n mount --bind "$outer" "$outer"
sudo -n mount --make-shared "$outer"
outside=$(findmnt -n -M "$outer" -o ID,PROPAGATION,SOURCE)
case "$outside" in *" shared "*) ;; *) exit 2;; esac
for path in state control public; do test ! -e "$outer/$path"; done
cat > "$dir/inner.sh" <<'INNER'
#!/usr/bin/env bash
set -euo pipefail
dir=$1
base=$dir/outer
daemon=
cleanup() {
  rc=$?
  trap - EXIT
  if [ -n "$daemon" ]; then kill "$daemon" 2>/dev/null || true; wait "$daemon" 2>/dev/null || true; fi
  for path in public control state; do
      if mountpoint -q "$base/$path"; then umount "$base/$path" || rc=2; fi
  done
  if mountpoint -q /run; then umount /run || rc=2; fi
  exit "$rc"
}
trap cleanup EXIT
echo STAGE_2_CLONED_NAMESPACE_PRIVATE
test "$(findmnt -n -M "$base" -o PROPAGATION)" = private
install -d -m 0700 -o 1000 -g 2000 "$base/state"
install -d -m 0750 -o root -g 2000 "$base/control" "$base/public"
for path in state control public; do
  mount --bind "$base/$path" "$base/$path"
  mount -o remount,bind,rw,nosuid,nodev,noexec "$base/$path"
  test "$(findmnt -n -M "$base/$path" -o FSTYPE)" = ext4
  test "$(findmnt -n -M "$base/$path" -o PROPAGATION)" = private
  flags=",$(findmnt -n -M "$base/$path" -o OPTIONS),"
  for f in rw nosuid nodev noexec; do
    case "$flags" in *,"$f",*) ;; *) echo "INNER_HOST_MISSING_REQUIRED_FLAG=$f"; exit 2;; esac
  done
done
: > "$dir/inner-bound"
for wait_step in $(seq 1 30); do
  test -f "$dir/outer-unaffected" && break
  sleep 1
done
test -f "$dir/outer-unaffected"
echo STAGE_3_DEDICATED_SOCKET_NO_OUTER_DAEMON
mount -t tmpfs -o rw,nosuid,nodev,noexec,mode=0755 tmpfs /run
test ! -S /run/docker.sock
mkdir "$dir/private-engine-data" /run/c11-private
printf '{"features":{"containerd-snapshotter":false}}\n' > "$dir/private-dockerd.json"
dockerd --config-file "$dir/private-dockerd.json" --host "unix:///run/docker.sock" \
    --data-root "$dir/private-engine-data" --exec-root /run/c11-private \
    --pidfile /run/c11-private.pid --storage-driver vfs --bridge none --iptables=false --ip6tables=false \
    --ip-forward=false --ip-masq=false --userland-proxy=false --exec-opt native.cgroupdriver=cgroupfs \
    --cgroup-parent "c11-private-proof-${dir##*.}" >"$dir/daemon.log" 2>&1 &
daemon=$!
export DOCKER_HOST=unix:///run/docker.sock
for wait_step in $(seq 1 30); do
  docker info >/dev/null 2>&1 && break
  kill -0 "$daemon"
  sleep 1
done
docker info --format '{{.DockerRootDir}}' | grep -Fx "$dir/private-engine-data"
docker load < "$dir/image.tar.gz"
iid=sha256:5c4e4463cb0c7defc997041feb301f9328851eff6a1c01e111e8d035faf6c761
test "$(docker image inspect --format '{{.Architecture}}' "$iid")" = arm64
install -m 0440 -o root -g 2000 /dev/null "$base/control/synthetic-only"
install -m 0440 -o root -g 2000 /dev/null "$base/public/synthetic-only"
for path in state control public; do
  docker volume create --driver local --opt type=none --opt o=bind --opt device="$base/$path" "single-guest-$path" >/dev/null
done
echo STAGE_4_ACTUAL_DOCKER_MOUNTS_LOCK_AND_REOPEN
for phase in initial reopen; do
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
      --security-opt=no-new-privileges --user 1000:2000 \
      --mount type=volume,src=single-guest-state,dst=/c11-paper,volume-nocopy \
      --mount type=volume,src=single-guest-control,dst=/run/c11-paper-supervisor,readonly,volume-nocopy \
      --mount type=volume,src=single-guest-public,dst=/oi20-docker-publication,readonly,volume-nocopy \
      --entrypoint python "$iid" -B -c '
import errno,fcntl,socket,struct,sys
from pathlib import Path
sys.path.insert(0,"/opt/c11_owned_modules")
from paper_runtime import PaperState
from outer_seed_lock import mode
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
    active={n for _,n in socket.if_nameindex() if struct.unpack_from("H",fcntl.ioctl(probe,0x8913,struct.pack("16s16x",n.encode())),16)[0]&1}
assert active<= {"lo"},"C11_UNEXPECTED_NETWORK"
rows=[line.split(" - ",1) for line in Path("/proc/self/mountinfo").read_text().splitlines()]
for index,dst in enumerate(("/c11-paper","/run/c11-paper-supervisor","/oi20-docker-publication"),1):
    wanted="rw" if index==1 else "ro"
    choices=[(pre.split(),post.split()) for pre,post in rows if pre.split()[4]==dst]
    assert len(choices)==1,("C11_MOUNT_NOT_EXACT",dst)
    pre,post=choices[0]
    missing={wanted,"nodev","nosuid","noexec"}-set(pre[5].split(","))
    assert not missing,("C11_GUEST_MOUNT_FLAGS_MISSING",dst,sorted(missing))
    info=Path(dst).stat()
    assert post[0]=="ext4" and sys.argv[index]==f"{info.st_dev}:{info.st_ino}",("C11_GUEST_CHANGED_MOUNT",dst)
    if index>1:
        try:
            with (Path(dst)/"must-not-write").open("xb"):
                pass
        except OSError as error:
            assert error.errno==errno.EROFS,(dst,error.errno)
        else:
            raise AssertionError(("C11_GUEST_WRITABLE_CONTROL",dst))
assert mode()=="ext4"
marker=Path("/c11-paper/persistent-proof-only")
phase=sys.argv[-1]
with PaperState(require_existing=phase=="reopen") as state:
    state.check_locked()
    try:
        with PaperState():
            raise AssertionError("C11_NATIVE_LOCK_NOT_EXCLUSIVE")
    except BlockingIOError:
        pass
    if phase=="initial":
        with marker.open("xb") as f:
            f.write(b"synthetic-private-namespace")
    else:
        assert marker.read_bytes()==b"synthetic-private-namespace"
print("C11_PRIVATE_DOCKER_PERSISTENT_GUEST_PASS",phase)
' "$(stat -c '%d:%i' "$base/state")" "$(stat -c '%d:%i' "$base/control")" "$(stat -c '%d:%i' "$base/public")" "$phase"
done
for path in state control public; do docker volume rm "single-guest-$path" >/dev/null; done
echo C11_PRIVATE_ENGINE_SYNTHETIC_VOLUMES_CLEAR
INNER
sudo -n unshare --mount --net --fork --propagation private /bin/bash "$dir/inner.sh" "$dir" >"$dir/inner.log" 2>&1 &
pid=$!
for wait_step in $(seq 1 30); do
  test -f "$dir/inner-bound" && break
  kill -0 "$pid" 2>/dev/null || break
  sleep 1
done
if ! test -f "$dir/inner-bound"; then cat "$dir/inner.log"; exit 2; fi
test "$(findmnt -n -M "$outer" -o ID,PROPAGATION,SOURCE)" = "$outside"
for path in state control public; do
  test -d "$outer/$path"
  if mountpoint -q "$outer/$path"; then echo C11_MOUNT_PROPAGATED_TO_SHARED_PARENT; exit 2; fi
done
echo C11_OUTER_SHARED_PARENT_UNCHANGED_WHILE_CHILD_MOUNTS_LIVE
: > "$dir/outer-unaffected"
if ! wait "$pid"; then
  pid=
  cat "$dir/inner.log"
  test ! -f "$dir/daemon.log" || tail -30 "$dir/daemon.log"
  exit 2
fi
pid=
cat "$dir/inner.log"
test "$(findmnt -n -M "$outer" -o ID,PROPAGATION,SOURCE)" = "$outside"
for path in state control public; do
  if mountpoint -q "$outer/$path"; then echo C11_FOREIGN_MOUNT_AFTER_EXIT; exit 2; fi
done
echo C11_OUTER_SHARED_PARENT_UNCHANGED_AFTER_CHILD_EXIT
