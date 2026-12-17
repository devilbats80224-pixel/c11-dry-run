#!/bin/sh
# Use the verified Worker package; bind tests and independent host adapter, never Worker source.
set -eu
[ "$#" -eq 3 ] || exit 64
image=$1
out=$(CDPATH= cd -- "$2" && pwd)
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
artifact=$(CDPATH= cd -- "$3" && pwd)
if ! (cd "$artifact" &&
      sha256sum --check SHA256SUMS >/dev/null &&
      test ! -L a1-fresh-boot.pyz && test ! -L a1-fresh-supervise.pyz &&
      test "$(grep -Ec '^[0-9a-f]{64}  a1-fresh-(boot|supervise)\.pyz$' SHA256SUMS)" = 2 &&
      test "$(grep -Ec '^[0-9a-f]{64}  a1-fresh-boot\.pyz$' SHA256SUMS)" = 1 &&
      test "$(grep -Ec '^[0-9a-f]{64}  a1-fresh-supervise\.pyz$' SHA256SUMS)" = 1 &&
      test -f a1-fresh-boot.pyz && test -f a1-fresh-supervise.pyz); then
    printf '%s\n' '### C11 fresh host install package' \
        '- Step: verify published archive manifest on exact Worker test runner.' \
        '- Expected: one checked manifest entry per regular host package.' \
        '- Actual: C11_PACKAGED_A1_PUBLISHED_HOST_PROOF_MISMATCH' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    echo 'C11_PACKAGED_A1_PUBLISHED_HOST_PROOF_MISMATCH' >&2
    exit 2
fi
set -- --mount "type=bind,src=$artifact/a1-fresh-supervise.pyz,dst=/ci/a1-fresh-supervise.pyz,readonly" --mount "type=bind,src=$artifact/a1-fresh-boot.pyz,dst=/ci/a1-fresh-boot.pyz,readonly"
for test in "$d"/test_fresh_epoch_*.py; do
    set -- "$@" --mount "type=bind,src=$test,dst=/ci/${test##*/},readonly"
done
for host in a1_fresh_registry.py a1_fresh_boot.py fresh_policy_boot.py independent_release_review.py launcher_policy_relay.py host_release_readiness.py; do
    set -- "$@" --mount "type=bind,src=$d/../release_regressions/$host,dst=/ci/$host,readonly"
done
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges --user 1000:2000 \
    --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
    --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
    -e C11_TEST_OFFLINE_NATIVE_LEDGER=1 -e C11_TEST_PACKAGED_FRESH_EPOCH=1 "$@" --entrypoint python "$image" -B -c '
import importlib.util,sys,unittest,subprocess
launcher="/ci/a1-fresh-boot.pyz"
probe=subprocess.run([sys.executable,"-E",launcher,"--help"],capture_output=True,text=True)
assert probe.returncode==0 and "--signing-fd" in probe.stdout, "C11_PACKAGED_A1_BOOT_ENTRY_MISSING"
blocked=subprocess.run([sys.executable,"-E",launcher,"--directory-fd","3","--signing-fd","4","--request-fd","5","--reply-fd","6","--diagnostic-fd","7"],capture_output=True,text=True)
assert blocked.returncode==1 and blocked.stderr.strip()=="C11_A1_FRESH_DESCRIPTOR_REFUSED", "C11_PACKAGED_A1_UNENROLLED_DID_NOT_REFUSE"
sys.path[:0]=["/opt/c11_owned_modules","/ci","/ci/a1-fresh-supervise.pyz"]
for name in ("fresh_epoch_admission","fresh_epoch_readonly","fresh_epoch_receipt"):
    module=importlib.util.find_spec(name)
    assert module is not None and module.origin.startswith("/opt/"), "C11_PACKAGED_FRESH_MODULE_MISSING: "+name
supervisor="/ci/a1-fresh-supervise.pyz"
sprobe=subprocess.run([sys.executable,"-E",supervisor,"--help"],capture_output=True,text=True)
assert sprobe.returncode==0 and "--signing-fd" in sprobe.stdout, "C11_PACKAGED_A1_SUPERVISOR_ENTRY_MISSING"
unsigned=subprocess.run([sys.executable,"-E",supervisor,"--native-supervisor-start","0"*64],capture_output=True,text=True)
assert unsigned.returncode==2 and unsigned.stderr.strip()=="PAPER_SUPERVISOR_REFUSED", "C11_PACKAGED_SUPERVISOR_UNINSTALLED_DID_NOT_REFUSE"
registry_help=subprocess.run([sys.executable,"-E",supervisor,"--registry-tool","--help"],capture_output=True,text=True)
assert registry_help.returncode==0 and "{initialize,preflight}" in registry_help.stdout, "C11_PACKAGED_A1_REGISTRY_ENTRY_MISSING"
sblocked=subprocess.run([sys.executable,"-E",supervisor,"--directory-fd","3","--signing-fd","4","--request-fd","5","--reply-fd","6","--diagnostic-fd","7"],capture_output=True,text=True)
assert sblocked.returncode==1 and sblocked.stderr.strip()=="C11_A1_FRESH_SUPERVISOR_REFUSED", "C11_PACKAGED_A1_SUPERVISOR_UNENROLLED_DID_NOT_REFUSE"
prepared=subprocess.run([sys.executable,"-E",supervisor,"--prepare-native-epoch","invalid"],capture_output=True,text=True)
assert prepared.returncode==2 and prepared.stderr.strip()=="C11_A1_INSTALL_BRIDGE_REFUSED", "C11_PACKAGED_PREPARE_EPOCH_ENTRANCE_MISSING"
suite=unittest.defaultTestLoader.discover("/ci",pattern="test_fresh_epoch_*.py")
def case_ids(group):
    for case in group:
        if isinstance(case, unittest.TestSuite):
            yield from case_ids(case)
        else:
            yield case.id()
descriptor_case="test_fresh_epoch_a1_host.A1FreshProtected.test_descriptor_directions_and_pipe_identity_before_review"
assert list(case_ids(suite)).count(descriptor_case)==1, "C11_PACKAGED_FRESH_DESCRIPTOR_CASE_MISSING_OR_DUPLICATE"
result=unittest.TextTestRunner(verbosity=2).run(suite)
expected=63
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
        '- Expected: native empty ledger, live-order scope rejected, old scope refused, 63 cases including installed first-frame descriptor, native local bootstrap and supervisor authority exactly once, no skipped tests.' \
        "- Actual / first confirmed phase: ${reason:-image startup or test setup; see fresh-epoch-package.log}. ${counts:-No test count recorded.}" \
        >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$out/fresh-epoch-package.log"
    exit 2
fi
cat "$out/fresh-epoch-package.log"
grep -Fx C11_PACKAGED_FRESH_EPOCH_PROOF_PASS "$out/fresh-epoch-package.log"

# Root ownership is exercised only in a disposable, network-none ARM64 fixture.
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges --user 0:0 --cap-add DAC_OVERRIDE --cap-add CHOWN --cap-add FOWNER \
    --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=0,gid=0,mode=0700 \
    --mount "type=bind,src=$d/successor_linux_fixture.py,dst=/ci/successor_linux_fixture.py,readonly" \
    -e HOME=/home/ftuser -e C11_TEST_A1_SUPERVISOR_ROOT=1 "$@" --entrypoint python "$image" -B -c '
import sys,site,glob,unittest
for p in glob.glob("/home/ftuser/.local/lib/python*/site-packages"):
    site.addsitedir(p)
sys.path[:0]=["/opt/c11_owned_modules","/ci","/ci/a1-fresh-supervise.pyz"]
assert unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(["test_fresh_epoch_a1_host","test_fresh_epoch_a1_registry","successor_linux_fixture"])).wasSuccessful(), "C11_PACKAGED_A1_SUPERVISOR_ROOT_FAILED"
' >"$out/a1-fresh-supervisor.log" 2>&1; then
    printf '%s\n' '### A1 fresh supervisor root fixture' '- Failed step: actual isolated root-owned supervisor and pinned launcher with distinct synthetic signer roles.' '- Expected: exact artifact and scope enter once; wrong input and replay refused; worker sees no protected capability.' '- Actual: see a1-fresh-supervisor.log for earliest error and expected vs actual values.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$out/a1-fresh-supervisor.log"
    exit 2
fi
cat "$out/a1-fresh-supervisor.log"

# The two clean epochs share one mount-backed publisher and install profile.
if ! sh "$d/check-supervisor-mounted-proof.sh" "$image" "$out"; then
    for epoch in one two; do
        if test -f "$out/fresh-native-namespace-$epoch.log"; then
            tail -40 "$out/fresh-native-namespace-$epoch.log"
        fi
    done
    printf '%s\n' '### Independent clean paper namespaces' \
      '- Expected: one actual root-installed synthetic authority, two fresh original ledger volumes, 1000 USDT each, no network, no per-epoch signature and one original native callback each.' \
      '- Actual: OCI mount setup or native worker witness failed; see first refusal above.' \
      >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi

# Candidate packaged native clients, using synthetic public bodies on a real Unix socket.
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges --user 1000:2000 \
    -e C11_TEST_PACKAGED_CLASSIFIER_RELAY=1 \
    --mount "type=bind,src=$d/../release_regressions/test_a1_native_classifier_relay.py,dst=/ci/test_a1_native_classifier_relay.py,readonly" \
    --mount "type=bind,src=$d/../release_regressions/test_a1_native_candle_relay.py,dst=/ci/test_a1_native_candle_relay.py,readonly" \
    --mount "type=bind,src=$d/../runtime_support,dst=/ci/runtime_support,readonly" \
    --entrypoint python "$image" -B -c '
import importlib.util,sys,unittest
sys.path[:0]=["/opt/c11_owned_modules","/ci"]
for name in ("paper_public_relay","public_market","entry_feed","public_history_ccxt","async_native_ccxt","public_oi_receipt","auto_cold_archive","binance_quantity"):
    assert importlib.util.find_spec(name).origin.startswith("/opt/"),"C11_RELAY_NONPACKAGED_CLIENT: "+name
suite=unittest.defaultTestLoader.loadTestsFromNames(["test_a1_native_candle_relay","test_a1_native_classifier_relay"])
r=unittest.TextTestRunner(verbosity=2).run(suite)
assert r.wasSuccessful() and not r.skipped and r.testsRun==9,(
    "C11_PACKAGED_PUBLIC_RELAY_FAILED expected=9 actual=%d skipped=%d failures=%d errors=%d" %
    (r.testsRun,len(r.skipped),len(r.failures),len(r.errors)))
' >"$out/a1-public-market-relay.log" 2>&1; then
    printf '%s\n' '### A1 packaged public relay' \
        '- Failed step: actual packaged sync/async CCXT, current/historical OI and archive at Unix-only relay.' \
        '- Expected: five native regressions, exact payload/sequence/status, denied order and before-wire claim.' \
        '- Actual / first confirmed phase:' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    grep -E '^(FAIL:|ERROR:|AssertionError:|ImportError:|ModuleNotFoundError:)' "$out/a1-public-market-relay.log" | head -6 >>"${GITHUB_STEP_SUMMARY:-/dev/null}" || true
    cat "$out/a1-public-market-relay.log"
    exit 2
fi
cat "$out/a1-public-market-relay.log"
