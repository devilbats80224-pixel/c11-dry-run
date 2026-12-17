#!/bin/bash
# Dedicated paper engine only. No shared daemon, shared mount mutation or account.
set -euo pipefail
root=/data/trading/c11-supervisor-fresh
private_network=c11-fresh-internal
publisher_volume=oi20-provider-publication-a1-v1
deny() { echo C11_PRIVATE_ENGINE_BOOT_REFUSED >&2; exit 2; }
[[ $(id -u) = 0 && $(uname -m) = aarch64 ]] || deny
[[ ! -L "$root" && $(stat -c '%u %g %a' -- "$root") = "0 0 700" ]] || deny
[[ $(findmnt -n -T "$root" -o FSTYPE) = ext4 ]] || deny
if [[ ${1-} = --enter && $# = 2 ]]; then
    source=$2
    [[ "$source" = /* && "$source" != "$root"* && -d "$source/published" ]] || deny
    exec /usr/bin/unshare --mount --net --fork --propagation private --          /bin/bash "$0" --isolated "$(readlink /proc/self/ns/mnt)" "$(readlink /proc/self/ns/net)" "$source"
fi
[[ ${1-} = --isolated && $# = 4 && $2 != "$(readlink /proc/self/ns/mnt)" &&
        $3 != "$(readlink /proc/self/ns/net)" ]] || deny
pub=$4
awk 'NR>1 && $2=="00000000" && $1!="lo"{bad=1} END{exit bad}' /proc/net/route || deny
[[ ! -L "$pub" && -d "$pub/published" && ! -L "$pub/published" ]] || deny
[[ -f /etc/c11-paper-supervisor/installed.json && ! -L /etc/c11-paper-supervisor/installed.json ]] || deny
/usr/bin/python3 -I -B - /etc/c11-paper-supervisor/installed.json "$pub" "$private_network" <<'PY'
import hashlib,json,os,stat,sys
p,s,n=sys.argv[1:]
f=os.stat(p,follow_symlinks=False)
if not stat.S_ISREG(f.st_mode) or f.st_uid!=0 or f.st_mode&0o022 or f.st_nlink!=1:
    raise SystemExit("C11_PRIVATE_ENGINE_PROFILE_MODE")
with open(p,"rb") as stream:
    install=json.load(stream)
profile=install["profile"]
a=os.stat(s,follow_symlinks=False)
b=os.stat(s+"/published",follow_symlinks=False)
canonical=json.dumps(profile,sort_keys=True,separators=(",",":")).encode()
if (profile["public_mount"]!=[a.st_dev,a.st_ino,b.st_dev,b.st_ino] or profile["paper_only"] is not True
        or hashlib.sha256(canonical).hexdigest()!=install["profile_sha256"] or install["public_network"]!=n):
    raise SystemExit("C11_PRIVATE_ENGINE_PROFILE_MISMATCH")
PY
# These mounts are new in the already private namespace only.
mount --bind "$root" "$root"
mount -o remount,bind,rw,nosuid,nodev,noexec "$root"
mount --bind "$pub" "$pub"
mount -o remount,bind,ro,nosuid,nodev,noexec "$pub"
mount -t tmpfs -o rw,nosuid,nodev,noexec,mode=0755 tmpfs /run
[[ ! -S /run/docker.sock ]] || deny
mkdir -m 0700 /run/c11-private
if [[ ! -e "$root/engine-data" && ! -L "$root/engine-data" ]]; then
    mkdir -m 0700 "$root/engine-data"
else
    [[ ! -L "$root/engine-data" && -d "$root/engine-data" &&
        $(stat -c '%u %g %a' -- "$root/engine-data") = "0 0 700" ]] || deny
fi
printf '%s\n' '{"features":{"containerd-snapshotter":false}}' > /run/c11-private/dockerd.json
dockerd --config-file /run/c11-private/dockerd.json --host unix:///run/docker.sock \
        --data-root "$root/engine-data" --exec-root /run/c11-private \
        --pidfile /run/c11-private.pid --storage-driver vfs --bridge none --iptables=false --ip6tables=false \
        --ip-forward=false --ip-masq=false --userland-proxy=false --exec-opt native.cgroupdriver=cgroupfs \
        --cgroup-parent c11-private-paper &
daemon=$!
trap 'kill "$daemon" 2>/dev/null || true; wait "$daemon" 2>/dev/null || true' EXIT
trap 'exit 2' TERM INT
docker=(/usr/bin/docker --host unix:///run/docker.sock)
for ((i=0; i<25; i++)); do
    "${docker[@]}" info >/dev/null 2>&1 && break
    kill -0 "$daemon"
    sleep 1
done
[[ $("${docker[@]}" info --format '{{.DockerRootDir}}') = "$root/engine-data" ]] || deny
if ! "${docker[@]}" network inspect "$private_network" >/dev/null 2>&1; then
    "${docker[@]}" network create --driver bridge --internal "$private_network" >/dev/null
fi
[[ $("${docker[@]}" network inspect --format '{{.Internal}} {{.Driver}} {{.Scope}}' "$private_network") = "true bridge local" ]] || deny
if ! "${docker[@]}" volume inspect "$publisher_volume" >/dev/null 2>&1; then
    "${docker[@]}" volume create --driver local --opt type=none --opt o=bind,ro --opt "device=$pub" "$publisher_volume" >/dev/null
fi
[[ $("${docker[@]}" volume inspect --format '{{index .Options "o"}} {{index .Options "device"}}' "$publisher_volume") = "bind,ro $pub" ]] || deny
printf 'C11_PRIVATE_PAPER_ENGINE_READY pid=%s\n' "$$"
wait "$daemon"
