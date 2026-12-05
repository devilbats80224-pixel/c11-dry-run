# Run independent, exact-image cases in small bounded groups. Never skip a case.
package_pool() {
    pool_limit=$1 pool_dir=$2 pool_summary=$3 pool_callback=$4
    shift 4
    case "$pool_limit" in 1|2|3|4) ;; *) return 2 ;; esac
    [ "$#" -gt 0 ] || return 2
    mkdir -m 700 "$pool_dir" || return 2
    pool_failed=0
    while [ "$#" -gt 0 ]; do
        pool_pids='' pool_names='' pool_count=0
        while [ "$#" -gt 0 ] && [ "$pool_count" -lt "$pool_limit" ]; do
            pool_case=$1; shift
            case "$pool_case" in ''|*[!a-zA-Z0-9_.-]*|.*) return 2 ;; esac
            if ! mkdir -m 700 "$pool_dir/$pool_case"; then return 2; fi
            (
                GITHUB_STEP_SUMMARY="$pool_dir/$pool_case/summary"
                export GITHUB_STEP_SUMMARY
                "$pool_callback" "$pool_case"
            ) > "$pool_dir/$pool_case/output" 2>&1 &
            pool_pids="$pool_pids $!"
            pool_names="$pool_names $pool_case"
            pool_count=$((pool_count+1))
        done
        for pool_pid in $pool_pids; do
            if ! wait "$pool_pid"; then pool_failed=1; fi
        done
        for pool_case in $pool_names; do
            cat "$pool_dir/$pool_case/output" || pool_failed=1
            if [ -f "$pool_dir/$pool_case/summary" ]; then
                cat "$pool_dir/$pool_case/summary" >> "$pool_summary" || pool_failed=1
            fi
        done
    done
    return "$pool_failed"
}
