#!/bin/sh
# Inspect only a temporary package-entry container, never start it.
set -eu
umask 077
[ "$#" -ge 3 ] || exit 64
image=$1
sandbox=$2
receipt=$3
shift 3
# Only the original three package-entry cases may affect create options.
case "$#" in
    0) ;;
    2) if [ "$1" = --entrypoint ] && [ "$2" = /bin/sh ]; then :
       elif [ "$1" = --mount ] && [ "$2" = "type=bind,src=$sandbox,dst=/opt/c11_worker,readonly" ]; then :
       else exit 64; fi ;;
    *) exit 64;;
esac
run=$(python3 -I -B -c 'import uuid; print(uuid.uuid4().hex)')
name="c11-package-entry-$run"
cid_receipt="$receipt.$run.cid"
find_owned_name() {
    docker container ls -a -q --no-trunc --filter "name=^/$name\$"
}
valid_cid() {
    [ "${#1}" = 64 ] || return 1
    case "$1" in *[!0-9a-f]*) return 1;; esac
}
find_run_label() {
    docker container ls -a -q --no-trunc --filter "label=com.pokadot.c11.entry-test=$run"
}
inspect_owner() {
    actual=$(docker container inspect --format '{{.Id}}|{{.Name}}|{{index .Config.Labels "com.pokadot.c11.entry-test"}}|{{.State.Status}}|{{.Image}}' "$1") || return 1
    [ "$actual" = "$1|/$name|$run|created|$image" ]
}
find_exact_id() {
    docker container ls -a -q --no-trunc --filter "id=$1"
}
case "$image" in sha256:*) valid_cid "${image#sha256:}" || exit 64;; *) exit 64;; esac
existing=$(find_owned_name) || exit 1
[ -z "$existing" ] || exit 1
existing=$(find_run_label) || exit 1
[ -z "$existing" ] || exit 1

# Only a successful native create result may establish custody. A random
# name and label alone are not sufficient: another daemon client may race
# our preflight and create an identical-looking object before our call.
created_cid=
retire() {
    found=$(find_owned_name) || return 1
    labelled=$(find_run_label) || return 1
    [ "$found" = "$labelled" ] || return 1
    emitted=$(cat "$cid_receipt") || return 1
    if [ -z "$created_cid" ]; then
        # A failed/interrupted native create (even if it printed an ID) or
        # missing successful CID cannot establish ownership. Preserve all.
        [ -z "$found" ] && [ -z "$emitted" ] || return 1
        return 0
    fi
    valid_cid "$created_cid" || return 1
    [ "$emitted" = "$created_cid" ] || return 1
    if [ -z "$found" ]; then
        # A renamed exact CID must not be mistaken for successful removal.
        remaining=$(find_exact_id "$created_cid") || return 1
        [ -z "$remaining" ] || return 1
        return 0
    fi
    [ "$found" = "$created_cid" ] || return 1
    inspect_owner "$found" || return 1
    # Never force, never touch attached volumes, never remove any image.
    docker rm "$found" >/dev/null || return 1
    remaining=$(find_exact_id "$found") || return 1
    [ -z "$remaining" ] || return 1
    printf '%s\n' "C11_PACKAGE_ENTRY_CONTAINER_REMOVED $found"
}
finish() {
    status=$1
    trap - 0 HUP INT TERM
    if ! retire; then
        printf '%s\n' "C11_PACKAGE_ENTRY_CONTAINER_CLEANUP_HELD run=$run" >&2
        [ "$status" != 0 ] || status=1
    fi
    exit "$status"
}
# A fresh owner-only proof file is retained beside the normal inspection.
# Refuse to overwrite a pre-existing path, even if the random token collided.
set -C
: > "$cid_receipt"
set +C
trap 'finish $?' 0
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
docker create --pull never --name "$name" --label "com.pokadot.c11.entry-test=$run" \
    --network none --read-only --cap-drop ALL --security-opt=no-new-privileges \
    --mount "type=bind,src=$sandbox,dst=/c11-paper,readonly" "$@" "$image" > "$cid_receipt"
cid=$(cat "$cid_receipt")
valid_cid "$cid" || exit 1
# Assigned only after the Docker command exited zero and the complete native
# CID was validated. Any interruption before this assignment fails closed.
created_cid=$cid
[ "$(find_owned_name)" = "$cid" ] || exit 1
[ "$(find_run_label)" = "$cid" ] || exit 1
inspect_owner "$cid" || exit 1
docker inspect "$cid" > "$receipt"
