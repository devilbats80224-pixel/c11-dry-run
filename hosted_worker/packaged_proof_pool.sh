# Independent exact-image cases; free slots claim another case immediately.
package_pool() {
    pool_limit=$1 pool_dir=$2 pool_summary=$3 pool_callback=$4
    shift 4
    case "$pool_limit" in 1|2|3|4) ;; *) return 2 ;; esac
    [ "$#" -gt 0 ] || return 2
    mkdir -m 700 "$pool_dir" || return 2
    # Check the closed inventory before starting any worker. Duplicate names
    # cannot share logs or accidentally be counted as one passing test.
    for pool_case do
        case "$pool_case" in ''|*[!a-zA-Z0-9_.-]*|.*) return 2 ;; esac
        mkdir -m 700 "$pool_dir/$pool_case" || return 2
    done
    pool_pids='' pool_count=0 pool_failed=0
    while [ "$pool_count" -lt "$pool_limit" ] && [ "$pool_count" -lt "$#" ]; do
        (
            for pool_case do
                pool_one="$pool_dir/$pool_case"
                # Same local filesystem, atomic exclusive claim.
                if mkdir "$pool_one/running" 2>/dev/null; then
                    (
                        GITHUB_STEP_SUMMARY="$pool_one/summary"
                        export GITHUB_STEP_SUMMARY
                        "$pool_callback" "$pool_case"
                    ) > "$pool_one/output" 2>&1 &
                    pool_child=$!
                    if wait "$pool_child"; then
                        printf '0\n' >"$pool_one/status"
                    else
                        printf '%s\n' "$?" >"$pool_one/status"
                    fi
                fi
            done
        ) &
        pool_pids="$pool_pids $!"
        pool_count=$((pool_count+1))
    done
    for pool_pid in $pool_pids; do
        if ! wait "$pool_pid"; then pool_failed=1; fi
    done
    for pool_case do
        pool_one="$pool_dir/$pool_case"
        pool_status=$(cat "$pool_one/status" 2>/dev/null || printf '%s' missing)
        if [ "$pool_status" != 0 ]; then
            pool_failed=1
            printf '%s\n' '### Exact-image packaged regression' \
              "- Case: $pool_case" '- Expected: a completed case that exits zero.' \
              "- Actual: exit status $pool_status. See its separate case log." >>"$pool_summary"
        fi
        cat "$pool_one/output" || pool_failed=1
        if [ -f "$pool_one/summary" ]; then
            cat "$pool_one/summary" >>"$pool_summary" || pool_failed=1
        fi
    done
    return "$pool_failed"
}
