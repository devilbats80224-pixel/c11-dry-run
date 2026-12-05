# An authenticated same-run snapshot of two immutable-image startup probes.
package_launch_check() {
    case "$1:$2" in
        build:*|build-only:*|standing-handoff:*|package-entry:*|*:) printf '%s\n' fresh; return 0;;
    esac
    if [ "$2" = "$3:$4" ] &&
       printf '%s\n' "$3:$4" | grep -Eq '^[0-9a-f]{40}:[0-9a-f]{64}$'; then
        printf '%s\n' reuse
        return 0
    fi
    printf '%s\n' 'C11_EXACT_LAUNCH_SNAPSHOT_MISMATCH' >&2
    return 1
}
