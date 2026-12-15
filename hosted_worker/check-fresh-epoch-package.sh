#!/bin/sh
# Use the verified Worker package; bind tests and independent host adapter, never Worker source.
set -eu
[ "$#" -eq 2 ] || exit 64
image=$1
out=$2
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
set --
for test in "$d"/test_fresh_epoch_*.py; do
    set -- "$@" --mount "type=bind,src=$test,dst=/ci/${test##*/},readonly"
done
for host in a1_fresh_boot.py fresh_policy_boot.py independent_release_review.py launcher_policy_relay.py host_release_readiness.py; do
    set -- "$@" --mount "type=bind,src=$d/../release_regressions/$host,dst=/ci/$host,readonly"
done
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges --user 1000:2000 \
    --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
    --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
    -e C11_TEST_OFFLINE_NATIVE_LEDGER=1 -e C11_TEST_PACKAGED_FRESH_EPOCH=1 "$@" --entrypoint python "$image" -B -c '
import importlib.util,sys,unittest
sys.path[:0]=["/opt/c11_owned_modules","/ci"]
for name in ("fresh_epoch_admission","fresh_epoch_readonly","fresh_epoch_receipt"):
    module=importlib.util.find_spec(name)
    assert module is not None and module.origin.startswith("/opt/"), "C11_PACKAGED_FRESH_MODULE_MISSING: "+name
suite=unittest.defaultTestLoader.discover("/ci",pattern="test_fresh_epoch_*.py")
result=unittest.TextTestRunner(verbosity=2).run(suite)
expected=46
assert result.wasSuccessful() and not result.skipped and result.testsRun==expected, (
    "C11_PACKAGED_FRESH_CASES_FAILED: expected=%d actual=%d skipped=%d failures=%d errors=%d" %
    (expected,result.testsRun,len(result.skipped),len(result.failures),len(result.errors))
)
print("C11_PACKAGED_FRESH_EPOCH_PROOF_PASS")
' >"$out/fresh-epoch-package.log" 2>&1; then
    reason=$(grep -Eo 'C11_[A-Z0-9_]+' "$out/fresh-epoch-package.log" | head -1 || true)
    counts=$(grep -Eo 'expected=[0-9]+ actual=[0-9]+ skipped=[0-9]+ failures=[0-9]+ errors=[0-9]+' "$out/fresh-epoch-package.log" | tail -1 || true)
    printf '%s\n' '### Fresh paper epoch packaged verification' \
        '- Failed step: run the fresh-account tests against the verified, sealed package.' \
        '- Expected: native empty ledger, live-order scope rejected, old scope refused, 46 cases, no skipped tests.' \
        "- Actual / first confirmed phase: ${reason:-image startup or test setup; see fresh-epoch-package.log}. ${counts:-No test count recorded.}" \
        >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$out/fresh-epoch-package.log"
    exit 2
fi
cat "$out/fresh-epoch-package.log"
grep -Fx C11_PACKAGED_FRESH_EPOCH_PROOF_PASS "$out/fresh-epoch-package.log"
