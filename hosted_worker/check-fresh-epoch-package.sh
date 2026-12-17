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
sys.path[:0]=["/opt/c11_owned_modules","/ci"]
for name in ("fresh_epoch_admission","fresh_epoch_readonly","fresh_epoch_receipt"):
    module=importlib.util.find_spec(name)
    assert module is not None and module.origin.startswith("/opt/"), "C11_PACKAGED_FRESH_MODULE_MISSING: "+name
supervisor="/ci/a1-fresh-supervise.pyz"
sprobe=subprocess.run([sys.executable,"-E",supervisor,"--help"],capture_output=True,text=True)
assert sprobe.returncode==0 and "--signing-fd" in sprobe.stdout, "C11_PACKAGED_A1_SUPERVISOR_ENTRY_MISSING"
registry_help=subprocess.run([sys.executable,"-E",supervisor,"--registry-tool","--help"],capture_output=True,text=True)
assert registry_help.returncode==0 and "{initialize,preflight}" in registry_help.stdout, "C11_PACKAGED_A1_REGISTRY_ENTRY_MISSING"
sblocked=subprocess.run([sys.executable,"-E",supervisor,"--directory-fd","3","--signing-fd","4","--request-fd","5","--reply-fd","6","--diagnostic-fd","7"],capture_output=True,text=True)
assert sblocked.returncode==1 and sblocked.stderr.strip()=="C11_A1_FRESH_SUPERVISOR_REFUSED", "C11_PACKAGED_A1_SUPERVISOR_UNENROLLED_DID_NOT_REFUSE"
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
expected=54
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
        '- Expected: native empty ledger, live-order scope rejected, old scope refused, 54 cases including installed first-frame descriptor and native local bootstrap exactly once, no skipped tests.' \
        "- Actual / first confirmed phase: ${reason:-image startup or test setup; see fresh-epoch-package.log}. ${counts:-No test count recorded.}" \
        >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$out/fresh-epoch-package.log"
    exit 2
fi
cat "$out/fresh-epoch-package.log"
grep -Fx C11_PACKAGED_FRESH_EPOCH_PROOF_PASS "$out/fresh-epoch-package.log"

# Root ownership is exercised only in a disposable, network-none ARM64 fixture.
if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges --user 0:0 --cap-add DAC_OVERRIDE \
    --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=0,gid=0,mode=0700 \
    -e HOME=/home/ftuser -e C11_TEST_A1_SUPERVISOR_ROOT=1 "$@" --entrypoint python "$image" -B -c '
import sys,site,glob,unittest
for p in glob.glob("/home/ftuser/.local/lib/python*/site-packages"):
    site.addsitedir(p)
sys.path[:0]=["/opt/c11_owned_modules","/ci"]
assert unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(["test_fresh_epoch_a1_host","test_fresh_epoch_a1_registry"])).wasSuccessful(), "C11_PACKAGED_A1_SUPERVISOR_ROOT_FAILED"
' >"$out/a1-fresh-supervisor.log" 2>&1; then
    printf '%s\n' '### A1 fresh supervisor root fixture' '- Failed step: actual isolated root-owned supervisor and pinned launcher with distinct synthetic signer roles.' '- Expected: exact artifact and scope enter once; wrong input and replay refused; worker sees no protected capability.' '- Actual: see a1-fresh-supervisor.log for earliest error and expected vs actual values.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$out/a1-fresh-supervisor.log"
    exit 2
fi
cat "$out/a1-fresh-supervisor.log"

# Same sealed candidate, two independent disposable paper namespaces. Only
# synthetic closed-data evidence enters this fixture; no publisher credentials.
for epoch in one two; do
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --user 1000:2000 \
        --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --tmpfs /tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --mount "type=bind,src=$d/test_direct_terminal_strategy_input.py,dst=/ci/direct_terminal_fixture.py,readonly" \
        --entrypoint python "$image" -B -c '
import fcntl,json,runpy,socket,struct,sys
from pathlib import Path
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
from paper_runtime import PaperState,private_mount
from freqtrade.persistence import Order,Trade,init_db
from paper_standalone_entry import startup_config
from startup_status import LEDGER
root=Path("/c11-paper")
private_mount()
assert not list(root.iterdir()), "C11_FRESH_FIXTURE_STATE_NOT_EMPTY"
config=startup_config({"wallet_usdt":1000,"ledger":str(root/LEDGER)},["SYNTH/USDT:USDT"])
assert config["dry_run"] is True and config["dry_run_wallet"] == 1000, "C11_FRESH_FIXTURE_WALLET"
assert not any(config["exchange"].get(key) for key in ("apiKey","secret","password")), "C11_FRESH_FIXTURE_NOT_PUBLIC"
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    up={name for _,name in socket.if_nameindex()
        if struct.unpack_from("H",fcntl.ioctl(probe,0x8913,struct.pack("16s16x",name.encode())),16)[0]&1}
assert up=={"lo"}, "C11_FRESH_FIXTURE_HAS_NETWORK"
assert not Path("/proc/net/route").read_text().splitlines()[1:], "C11_FRESH_FIXTURE_HAS_IPV4_ROUTE"
assert all(row.split()[-1]=="lo" for row in Path("/proc/net/ipv6_route").read_text().splitlines()), "C11_FRESH_FIXTURE_HAS_IPV6_ROUTE"
with PaperState() as state:
    state.check_locked()
    assert not (root/LEDGER).exists(), "C11_FRESH_FIXTURE_LEDGER_INHERITED"
    init_db(config["db_url"])
    assert not Trade.get_trades().all() and Order.session.query(Order).count()==0, "C11_FRESH_FIXTURE_LEDGER_NOT_EMPTY"
    result=runpy.run_path("/ci/direct_terminal_fixture.py")
    assert not Trade.get_trades().all() and Order.session.query(Order).count()==0, "C11_FRESH_FIXTURE_CALLBACK_OPENED_ORDER"
    assert len(result["seen"])==1, "C11_FRESH_FIXTURE_NATIVE_CALLBACK_COUNT"
    print("C11_FRESH_NAMESPACE_NATIVE_DECISION "+json.dumps(
        {"epoch":sys.argv[1],"wallet_usdt":1000,"market":"SYNTHETIC_PUBLIC_FIXTURE",
         "callbacks":len(result["seen"]),"state": result["seen"][0].state,
         "reason":result["seen"][0].reason,"network":"none","inherited_ledger":False},sort_keys=True))
' "$epoch" >"$out/fresh-native-namespace-$epoch.log" 2>&1; then
        tail -40 "$out/fresh-native-namespace-$epoch.log"
        printf '%s\n' \
          "### Independent paper namespace: $epoch" \
          '- Expected: same candidate, empty /c11-paper, 1000 USDT, no network, one original native callback.' \
          '- Actual: first failure is in mount/setup or callback; see above traceback.' \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 2
    fi
    grep '^C11_FRESH_NAMESPACE_NATIVE_DECISION ' "$out/fresh-native-namespace-$epoch.log"
done
