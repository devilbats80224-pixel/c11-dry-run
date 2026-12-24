#!/bin/sh
set -eu
[ "$#" = 3 ] || exit 64
case "$2" in build|build-only|build-proof|package-entry|standing-handoff|warm|warm-clean-restart|warm-missing-analysis|warm-renewed-custody|warm-renewed-custody-held|warm-primary-renewal-race|warm-unicode|warm-ready-basis|warm-terminal-gap|warm-divergent-fallback|warm-mixed-history-pressure|early-roster-return|auto-stale|reviewed-partial|reviewed-opg|cached-blank|cached-stale|pinned-remote-blank|pinned-remote-stale|pinned-remote-no-listing|prepared-blank|prepared-stale|prepared-return|unseeded-on-demand|archive-source-outage|background-blank|mixed-blank|mixed-unusable|mixed-retained-blank|mixed-advanced|mixed-retained-thin-classifier|mixed-advanced-direct-conflict|mixed-adaptive-partial) ;; *) exit 64;; esac
out=$1
artifact=$3
base=sha256:1bb9a6b11a4dae39444331aa324b139dcd635f6a1c586ce9ecccac17994edc0c
fixture_sha=566dcb2865792e8f7ffdab8e0b223fb273ba303ecd8c3710fd10c7e66fac9b6a
warm_sha=078ac05c01d6fd2b1aed5910adf21e7f99ed9c13f86c626edf61adbec5341f9c
d=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
prepare_full_history() {
    # The archive is public data only. Its full digest and every ZIP are pinned.
    snapshot="$out/full-official-history.tar.gz"
    if ! python3 -I -B "$d/fetch_release_fixture.py" \
        "https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1/c11-full-official-history-v1.tar.gz" \
        4a2eb23b6c3ec0f3e0a17e7ca2c6319721c22814897f1a62fa9e45dcafab2c57 "$snapshot"; then
        echo C11_HISTORY_SNAPSHOT_FALLBACK_TO_PINNED_PUBLIC_FILES >&2
    fi
    python3 -I -B "$d/full_history_snapshot.py" "$out" "$snapshot"
    python3 -B "$d/../release_regressions/verify_public_archive_transport.py" "$out/c11-history-public"
    PYTHONPATH="$d/../release_regressions" python3 -B "$d/nov01_public_archive_fixture.py" "$out/nov01-public" --verify-only
    python3 -I -B "$d/native_history_scheduler/lista_public_tape.py" "$out/lista-public"
}
standing_handoff() {
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --user 1000:2000 \
        --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --mount "type=bind,src=$d/test_standing_native_consume.py,dst=/ci/test_standing_native_consume.py,readonly" \
        --mount "type=bind,src=$d/test_standing_launch_wire.py,dst=/ci/test_standing_launch_wire.py,readonly" \
        --mount "type=bind,src=$d/test_standing_default_entry.py,dst=/ci/test_standing_default_entry.py,readonly" \
        --mount "type=bind,src=$d/test_standing_release_receipt.py,dst=/ci/test_standing_release_receipt.py,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys
sys.path.insert(0, "/opt/c11_owned_modules")
runpy.run_path("/ci/test_standing_native_consume.py",run_name="__main__")
runpy.run_path("/ci/test_standing_launch_wire.py",run_name="__main__")
runpy.run_path("/ci/test_standing_default_entry.py",run_name="__main__")' >"$out/standing-native-consume.log" 2>&1; then
        failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$out/standing-native-consume.log" | tail -n 1 || true)"
        printf '%s\n' '### C11 standing release native consumption' \
          '- Case: two isolated test releases, native startup receipt, factory claim and inherited recheck pipe; intervening closed/open positions, repeat, identity mismatch and revoked policy.' \
          '- Expected: one marker per verified release, no history factory claim after revocation.' \
          "- Actual / first confirmed phase: ${failure:-native test in setup or import; see standing-native-consume.log}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        cat "$out/standing-native-consume.log"
        return 1
    fi
    cat "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_NATIVE_LEDGER_ID_SURVIVES_INTERVENING_TRADES' "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_TWO_RELEASES_NATIVE_LOCK_REVOKED_BEFORE_CONSUME' "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_NATIVE_HISTORY_STARTUP_RECEIPT_PASS' "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_MAC_MAPPED_FILE_IS_DATA_NOT_TRUST_PASS' "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_DEFAULT_ENTRY_ROUTES_WITHOUT_LEGACY_FALLBACK_PASS' "$out/standing-native-consume.log"
    grep -Fx 'C11_STANDING_LAUNCH_WIRE_AUTHENTIC_RECHECK_PASS' "$out/standing-native-consume.log"
    if ! python3 -B "$d/../release_regressions/test_docker_policy_attach.py" "$image" >"$out/docker-policy-attach.log" 2>&1; then
        reason="$(grep -Eo 'C11_[A-Z0-9_]+' "$out/docker-policy-attach.log" | tail -1 || true)"
        printf '%s\n' '### C11 Mac-to-container policy transport' \
          '- Failed step: exact packaged Docker attach test.' \
          '- Expected: four distinct native-startup-shaped probes and exact replies over Docker attach.' \
          "- Actual / first confirmed stage: ${reason:-see attach fixture log}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        cat "$out/docker-policy-attach.log"
        return 1
    fi
    cat "$out/docker-policy-attach.log"
    grep -Fx 'C11_DOCKER_ATTACHED_POLICY_PIPE_PASS' "$out/docker-policy-attach.log"
}
mkdir -m 700 "$out"
if [ "$2" = build ] || [ "$2" = build-only ]; then
    python3 -I -B "$d/test_adaptive_source_reconciliation.py"
    python3 -I -B "$d/../release_regressions/test_c11_continuous_trace.py"
    python3 -I -B "$d/../release_regressions/test_c11_profit_acceptance.py"
    fixture_url=https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1/c11-ci-paper-replay-v1.tar.gz
    warm_url=https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1/c11-ci-warm-replay-v1.tar.gz
    python3 -I -B "$d/fetch_release_fixture.py" "$fixture_url" "$fixture_sha" "$out/input.tgz"
    python3 -I -B "$d/fetch_release_fixture.py" "$warm_url" "$warm_sha" "$out/warm-input.tgz"
else
    effective_merge=$(git -C "$d" rev-parse HEAD)
    python3 -I -B "$d/replay_artifact_envelope.py" "$artifact" "$effective_merge" "$fixture_sha" "$warm_sha" "$out"
fi
mkdir -m 700 "$out/fixture"
tar -xzf "$out/input.tgz" --directory "$out/fixture" --no-same-owner --no-same-permissions
# Only make the reviewed fixture mounts readable to UID 1000, not the run log folder.
find "$out/fixture" -type d -exec chmod 0755 '{}' +
find "$out/fixture" -type f -exec chmod 0444 '{}' +
mkdir -m 755 "$out/warm"
tar -xzf "$out/warm-input.tgz" --directory "$out/warm" --no-same-owner --no-same-permissions
find "$out/warm" -type d -exec chmod 0755 '{}' +
find "$out/warm" -type f -exec chmod 0444 '{}' +
cp "$d/warm_acceptance.py" "$out/warm/warm_acceptance.py"
chmod 0444 "$out/warm/warm_acceptance.py"
for helper in fixture_async_quarter_owner.py paper_lifecycle_receipts.py paper_lifecycle_tape.py paper_lifecycle_replay.py; do
    cp "$d/$helper" "$out/warm/$helper"
    chmod 0444 "$out/warm/$helper"
done
if [ "$2" = build ] || [ "$2" = build-only ]; then
    # These directories are inputs to full-build cases, not to the sealed
    # candidate or its package-entry and clean-handoff checks.
    if [ "$2" = build ]; then prepare_full_history; fi
    mkdir -p "$artifact"
    docker pull --platform linux/arm64 "docker.io/freqtradeorg/freqtrade@$base"
    python3 -I -B "$d/stage.py" "$d/source" "$out/prepare-input" "$base" "$out/warm/baked_catalog" "$out/fixture/jct"
    catalog_pin=$(sha256sum "$out/prepare-input/opt/c11-reviewed-cold-prefix/catalog.json" | awk '{print $1}')
    chmod 0755 "$out/prepare-input"
    docker run --rm --pull never --network none --read-only --user 1000:2000 --cap-drop ALL \
      --security-opt=no-new-privileges -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 \
      --mount "type=bind,src=$out/prepare-input/opt,dst=/raw-build,readonly" \
      --mount "type=bind,src=$d/build_prepared_checkpoint.py,dst=/prepare.py,readonly" \
      --entrypoint python "docker.io/freqtradeorg/freqtrade@$base" -B /prepare.py "$catalog_pin" >"$out/prepared-prefix.json"
    # Package only the exact independently reviewed reference, never the
    # host's potentially CPU-dependent rederived floating-point bytes.
    prepared_pin=002fd0a569094afef11b4ae6b14722e616598aaff20b4ed8734b5934f10cb820
    reference="$d/fixtures/jct-reviewed-prefix.json"
    printf '%s  %s\n' "$prepared_pin" "$reference" | sha256sum -c -
    python3 -B "$d/test_prepared_reproduction.py"
    python3 -I -B "$d/verify_prepared_reproduction.py" "$reference" "$out/prepared-prefix.json"
    python3 -I -B "$d/stage.py" "$d/source" "$out/stage" "$base" \
      "$out/warm/baked_catalog" "$out/fixture/jct" "$reference" "$prepared_pin"
    DOCKER_BUILDKIT=0 docker build --pull=false --network=none --iidfile "$artifact/image.iid" "$out/stage"
    image=$(cat "$artifact/image.iid")
    sha256sum "$out/stage/opt/c11_owned_modules/release_stage_runtime.json" | awk '{print $1}' >"$artifact/runtime.sha"
    git -C "$d" rev-parse HEAD >"$artifact/source.sha"
    docker save -o "$out/image.tar" "$image"
    gzip -1c "$out/image.tar" >"$artifact/image.tar.gz"
    rm "$out/image.tar"
    cp "$out/input.tgz" "$artifact/input.tgz"
    cp "$out/warm-input.tgz" "$artifact/warm-input.tgz"
    (cd "$artifact" &&
        printf '%s  %s\n' "$fixture_sha" input.tgz "$warm_sha" warm-input.tgz | sha256sum -c - &&
        sha256sum image.tar.gz image.iid runtime.sha source.sha input.tgz warm-input.tgz >SHA256SUMS)
else
    # The envelope was authenticated before any local image is accepted.
    image=$(cat "$artifact/image.iid")
    printf '%s\n' "$image" | grep -Eq '^sha256:[a-f0-9]{64}$'
    if ! docker image inspect "$image" >/dev/null 2>&1; then
        docker load -i "$artifact/image.tar.gz"
    fi
fi
if [ "$2" = build ] || [ "$2" = build-only ]; then
    # Same archive as the independently attested OCI, without owner consent,
    # enrollment, protected evidence files, registry, keys or live state.
    python3 -I -B "$d/../release_regressions/package_a1_fresh_boot.py" "$artifact/a1-fresh-boot.pyz"
    python3 -I -B "$d/../release_regressions/package_a1_fresh_boot.py" "$artifact/a1-fresh-supervise.pyz" --supervisor
    (cd "$artifact" && sha256sum a1-fresh-boot.pyz a1-fresh-supervise.pyz >>SHA256SUMS)
fi
printf '%s\n' "$image" | grep -Eq '^sha256:[a-f0-9]{64}$'
test "$(docker image inspect --format '{{.Id}} {{.Architecture}}' "$image")" = "$image arm64"
runtime_pin=$(cat "$artifact/runtime.sha")
echo "C11_EXACT_REPLAY_IMAGE $image $runtime_pin"
# Artifact authentication and Docker identity checks above always run on
# this runner. Reuse only the build job's same-merge, same-envelope probes.
. "$d/exact_launch_snapshot.sh"
snapshot_source=$(cat "$artifact/source.sha")
snapshot_digest=$(sha256sum "$artifact/SHA256SUMS" | awk '{print $1}')
if ! launch_mode=$(package_launch_check "$2" "${C11_LAUNCH_SNAPSHOT:-}" "$snapshot_source" "$snapshot_digest"); then
    printf '%s\n' '### Packaged launch snapshot mismatch' \
        "- Case: $2; expected: startup tests passed for this exact merge and envelope." \
        '- Actual: C11_EXACT_LAUNCH_SNAPSHOT_MISMATCH; runner verified a different receipt.' \
        >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
if [ "$launch_mode" = fresh ]; then
# Closed market fixtures must remain reproducible after their archival review
# dates; only this network-disabled test sets the review clock. The default
# image entry below still has no activation authorization and checks real time.
docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges \
    --mount "type=bind,src=$d/../release_regressions/check_effective_launch.py,dst=/launch-checker.py,readonly" \
    --entrypoint python "$image" -B -c '
import os,runpy,sys,time
# The real absolute-path entry has this script directory automatically.
# Recreate only that entry directory for the inline check, not PYTHONPATH.
sys.path.insert(0, "/opt/c11_owned_modules")
from history_startup_receipt import Hold,_env_guard
from release_stage import check
_env_guard(os.environ)
profile=runpy.run_path("/launch-checker.py")["startup_environment"]
assert profile([key+"="+value for key,value in os.environ.items()])=="pinned"
assert profile(["PYTHONPATH=/opt/unreviewed"])=="rejected"
try:
    _env_guard(dict(os.environ, PYTHONPATH="/opt/unreviewed"))
except Hold as e:
    assert str(e) == "HISTORY_ENV_INJECTION_REFUSED"
else:
    raise AssertionError("C11_STARTUP_IMPORT_INJECTION_NOT_REJECTED")
time.time_ns = lambda: 1795773600000000000
check()
print("C11_PACKAGED_IMPORT_ROOTS_AND_INJECTION_NEGATIVE_PASS")'
if docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt=no-new-privileges "$image" >"$out/activation.log" 2>&1; then
    echo "CI_IMAGE_UNEXPECTEDLY_ENABLED"
    exit 2
fi
grep -Fx 'C11_NO_NEW_BAKED_OWNER_AUTHORIZATION_NO_OPERATIONAL_ENTRY' "$out/activation.log"
else
    printf 'C11_CURRENT_PACKAGE_LAUNCH_SNAPSHOT %s:%s\n' "$snapshot_source" "$snapshot_digest"
fi
if [ "$2" = build-only ]; then exit 0; fi
if [ "$2" = build-proof ] || [ "$2" = build ]; then
    sh "$d/check-fresh-epoch-package.sh" "$image" "$out" "$artifact"
fi
if [ "$2" = build-proof ]; then prepare_full_history; fi
if [ "$2" = build ] || [ "$2" = build-proof ]; then
    oct_root=https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/c11-ci-replay-fixtures-v1
    python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/october-opening-public-tape.json.gz" \
        0c0df7eb05fec6f724747ad18abd2440a396309d1a68852100e3f484c220abb9 "$out/october-opening.json.gz"
    gzip -dc "$out/october-opening.json.gz" >"$out/october-opening.json"
    chmod 0444 "$out/october-opening.json"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/october_opening_primary.py,dst=/oct-opening-test.py,readonly" \
        --mount "type=bind,src=$out/october-opening.json,dst=/oct-opening-input.json,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0] = ["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
sys.argv=["/oct-opening-test.py","/oct-opening-input.json"]
runpy.run_path(sys.argv[0], run_name="__main__")' >"$out/oct-opening-test.log" 2>&1; then
        cat "$out/oct-opening-test.log"
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '%s\n' '### C11 October opening native probe' \
              '- Failed step: packaged NW15 callback on the 17 modeled opening candidates.' \
              '- Expected: preserve verified inputs and produce explicit per-candidate outcomes without treating unknown as no signal.' \
              '- Actual: packaged probe failed; its first exception is in the ARM64 build step.' >>"$GITHUB_STEP_SUMMARY"
        fi
        exit 2
    fi
    cat "$out/oct-opening-test.log"
    python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/october-contiguous-8h.json.gz" \
        9f75ba11cb58b5ce41121856b02799c68f63011bb757db4085daebab322c1f20 "$out/oct-contiguous.json.gz"
    python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/october-modeled-roster-v1.json.gz" \
        82d8416cd1bbd3f96b1e98be7a9ad1ad2c8c5cfff3cdc7139a0b8a8a1f85c715 "$out/oct-roster.json.gz"
    gzip -dc "$out/oct-contiguous.json.gz" >"$out/oct-contiguous.json"
    gzip -dc "$out/oct-roster.json.gz" >"$out/oct-roster.json"
    chmod 0444 "$out/oct-contiguous.json" "$out/oct-roster.json"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/october_contiguous_primary.py,dst=/oct-contiguous-test.py,readonly" \
        --mount "type=bind,src=$d/../release_regressions/october_native_clock/contiguous_receipts.py,dst=/oct-diagnostics.py,readonly" \
        --mount "type=bind,src=$out/oct-contiguous.json,dst=/oct-contiguous-data.json,readonly" \
        --mount "type=bind,src=$out/oct-roster.json,dst=/oct-roster.json,readonly" \
        --entrypoint python "$image" -B -c '
import json,runpy,sys
sys.path[:0] = ["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
sys.argv=["/oct-contiguous-test.py","/oct-contiguous-data.json","/oct-roster.json","/tmp/oct-trace.jsonl"]
runpy.run_path(sys.argv[0], run_name="__main__")
with open("/oct-contiguous-data.json") as src, open(sys.argv[-1]) as view:
    status=runpy.run_path("/oct-diagnostics.py")["validate"](view,json.load(src)["clocks"])
    print("C11_OCT_CONTIGUOUS_INDEPENDENT_COVERAGE",json.dumps(status,sort_keys=True),flush=True)
' >"$out/oct-contiguous.log" 2>&1; then
        cat "$out/oct-contiguous.log"
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '%s\n' '### C11 October continuous native probe' \
              '- Failed case: October Taipei 00:00–08:00, modeled candidate replay.' \
              '- Expected: 96 ordered clocks and one explicit row per candidate and route without fabricating unknown verdicts.' \
              '- Actual: replay or independent trace validation failed; inspect the first failing predicate in the ARM64 build.' >>"$GITHUB_STEP_SUMMARY"
        fi
        exit 2
    fi
    cat "$out/oct-contiguous.log"
    if ! (
        python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/october-8h-route-oi.json.gz" \
            0fd4237b8545aaa157d3c5353b3adedf76594a819516d27ff74be0ae1fc09c61 "$out/oct-route-oi.json.gz" &&
        gzip -dc "$out/oct-route-oi.json.gz" >"$out/oct-route-oi.json" &&
        chmod 0444 "$out/oct-route-oi.json"
    ) >"$out/oct-route-transport.log" 2>&1; then
        cat "$out/oct-route-transport.log"
        printf '%s\n' '### Required October modeled route evidence' \
          '- Failed step: fetch and verify the public baseline OI fixture.' \
          '- Expected: approved gzip bytes matching recorded digest.' \
          '- Actual / first cause: asset download, hash verification, or decode failed; see transport log.' \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 2
    fi
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/october_contiguous_routes.py,dst=/oct-routes/october_contiguous_routes.py,readonly" \
        --mount "type=bind,src=$d/october_contiguous_primary.py,dst=/oct-routes/october_contiguous_primary.py,readonly" \
        --mount "type=bind,src=$out/oct-contiguous.json,dst=/oct-contiguous-data.json,readonly" \
        --mount "type=bind,src=$out/oct-roster.json,dst=/oct-roster.json,readonly" \
        --mount "type=bind,src=$out/oct-route-oi.json,dst=/oct-route-oi.json,readonly" \
        --entrypoint python "$image" -B -c '
import json,runpy,sys
sys.path[:0] = ["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/oct-routes"]
sys.argv=["/oct-routes/october_contiguous_routes.py","/oct-contiguous-data.json","/oct-roster.json","/oct-route-oi.json","/tmp/oct-route-trace.jsonl"]
runpy.run_path(sys.argv[0],run_name="__main__")
with open(sys.argv[-1]) as src:
    status=json.loads(src.readline())
    assert status["rows"]==status["actual_callbacks"]==2758, ("C11_OCT_ROUTE_SCOPE",status)
    assert status["orders"]==status["original_publisher_receipts"]==0, ("C11_OCT_ROUTE_SCOPE_PROMOTION",status)
    for route in ("c11_nw5","c11_supplement"):
        tally={reason:n for name,reason,n in status["outcomes"] if name==route}
        want={"PRIOR_NEGATIVE_OI_BOUNDARY_MISSING":1068,"NATIVE_LISTING_OR_RETAINED_RPD_LINEAGE_UNAVAILABLE":311}
        assert tally==want, ("C11_OCT_BASELINE_ROUTE_BOUNDARIES",route,want,tally)
    assert status["analytical_callbacks"]==311, ("C11_OCT_NW5_ANALYTICAL_KEY_COUNT",status)
    print("C11_OCT_ROUTE_BASELINE_REQUIRED_STRUCTURAL_COVERAGE_PASS",flush=True)
' >"$out/oct-route.log" 2>&1; then
        cat "$out/oct-route.log"
        actual="$(grep -E 'C11_OCT|Traceback' "$out/oct-route.log" | tail -1)"
        printf '%s\n' '### Required October modeled route evidence' \
          '- Failed step: actual packaged NW5 and supplement historical evidence readers.' \
          '- Case: baseline frozen 00:00–08:00; both routes across all 1,379 modeled keys.' \
          '- Expected: 2,758 reader attempts, zero publisher receipts/orders, exact unavailable source counts, separate NW5 analytical core.' \
          "- Actual / first confirmed error: ${actual:-see first failure in packaged route log}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 2
    fi
    cat "$out/oct-route.log"
    grep -Fx 'C11_OCT_ROUTE_BASELINE_REQUIRED_STRUCTURAL_COVERAGE_PASS' "$out/oct-route.log"
    if ! (
        python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/october-retained-prefix-v1.json.gz" \
            a31c3c803a98a81d7442b9671a703bad12fe78d5871193b3bd24151d6e72e168 "$out/oct-retained-prefix.json.gz" &&
        chmod 0444 "$out/oct-retained-prefix.json.gz" &&
        docker run --rm --pull never --network none --read-only --cap-drop ALL \
          --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
          --mount "type=bind,src=$d/test_october_retained_prefix.py,dst=/oct-retained-test.py,readonly" \
          --mount "type=bind,src=$out/oct-retained-prefix.json.gz,dst=/oct-retained.json.gz,readonly" \
          --mount "type=bind,src=$out/oct-contiguous.json.gz,dst=/oct-carry.json.gz,readonly" \
          --entrypoint python "$image" -B -c '
import runpy,sys
from inspect import getfile
from pathlib import Path
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports"]
t=runpy.run_path("/oct-retained-test.py")
for name, root in (("CausalBars","/opt/c11_worker"),("ColdPrefixAdmission","/opt/c11_owned_modules"),("retained_minute_prefix","/opt/c11_owned_modules")):
    assert Path(getfile(t[name])).is_relative_to(root), ("C11_OCT_RETAINED_WRONG_PACKAGE",name)
t["main"]("/oct-retained.json.gz","/oct-carry.json.gz")
' &&
        grep -Fqx 'C11_OCT_RETAINED_DIAGNOSTIC markets=14 exact_seed_1m_per_market=6015 known_five_rpd_window=1344 known_five_rpd_including_prewindow=2841 last_required=1790812500000 stop_exclusive=1790812800000 basis=closed_archive_only' "$out/oct-retained.log"
    ) >>"$out/oct-retained.log" 2>&1; then
        cat "$out/oct-retained.log"
        first="$(grep -E 'AssertionError|Error:|C11_FIXTURE_' "$out/oct-retained.log" | head -1)"
        printf '%s\n' '### October retained-state candidate regression' \
          '- Failed step: verified history import and exact packaged retained-state installation.' \
          '- Expected: fourteen 6,015-minute seeds, 1,344 consecutive RPD state observations, last 07:55 Taipei.' \
          "- Actual / first confirmed failure: ${first:-expected aggregate receipt absent; inspect the packaged step output}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 2
    fi
    cat "$out/oct-retained.log"
    python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/november-opening-public-tape.json.gz" \
        f721dcb691ebf22d80dcd80e661bdcf97054af1c7e7f0de555a462301b4f4031 "$out/nov-opening.json.gz"
    gzip -dc "$out/nov-opening.json.gz" >"$out/nov-opening.json"
    chmod 0444 "$out/nov-opening.json"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/october_opening_primary.py,dst=/archived-opening.py,readonly" \
        --mount "type=bind,src=$out/nov-opening.json,dst=/nov-opening.json,readonly" \
        --entrypoint python "$image" -B -c '
import json,runpy,sys
from pathlib import Path
sys.path[:0] = ["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
data=runpy.run_path("/archived-opening.py")["run"](
    Path("/nov-opening.json"), E=1793462400000,
    expected_symbols=tuple("AIOTUSDT COWUSDT ESPORTSUSDT GWEIUSDT HANAUSDT HOTUSDT HYPERUSDT LSKUSDT REDUSDT RSRUSDT RUNEUSDT SLPUSDT SWARMSUSDT TURTLEUSDT UAIUSDT WETUSDT".split()),
    pin="d47a23c014cd5ec77b8b5204c5831ee482a8f080cf65ea87d3ca8bc305af6d62",
    schema="c11-nov-open-primary-input-v1",
    input_source="MODELED_BINANCE_USD_OI_NO_OPENMARKET_PUBLICATION")
assert len(data["rows"])==16 and data["routes"]==("c11_primary",) and data["complete_month"] is False
print("C11_NOV_OPENING_PACKAGED",json.dumps(data,ensure_ascii=False,sort_keys=True),flush=True)
' >"$out/nov-opening.log" 2>&1; then
        cat "$out/nov-opening.log"
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '%s\n' '### C11 November opening native probe' \
              '- Failed case: first November modeled close, all 16 candidates.' \
              '- Expected: independently pinned OHLCV plus OI results from the packaged primary callback.' \
              '- Actual: primary probe failed; exact first failed predicate in ARM64 build output.' >>"$GITHUB_STEP_SUMMARY"
        fi
        exit 2
    fi
    cat "$out/nov-opening.log"
    python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/november-contiguous-8h.json.gz" \
        c4ea37bd148ef4ce7bf2fbaf0a3e15efc7fcac572f4b5fb2e1aae98256e88d20 "$out/nov-contiguous.json.gz"
    chmod 0444 "$out/nov-contiguous.json.gz"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/october_contiguous_primary.py,dst=/october_contiguous_primary.py,readonly" \
        --mount "type=bind,src=$d/nov_eight_hour_primary.py,dst=/nov-eighth-test.py,readonly" \
        --mount "type=bind,src=$d/../release_regressions/october_native_clock/contiguous_receipts.py,dst=/nov-diagnostics.py,readonly" \
        --mount "type=bind,src=$out/nov-contiguous.json.gz,dst=/nov-contiguous.json.gz,readonly" \
        --entrypoint python "$image" -B -c '
import json,runpy,sys
from pathlib import Path
sys.path[:0] = ["/","/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
tester=runpy.run_path("/nov-eighth-test.py")
tape=Path("/nov-contiguous.json.gz")
output=Path("/tmp/nov-trace.jsonl")
tester["run"](tape,output)
with output.open() as view:
    status=runpy.run_path("/nov-diagnostics.py")["validate"](view,tester["read_tape"](tape)["clocks"])
    print("C11_NOV_CONTIGUOUS_INDEPENDENT_COVERAGE",json.dumps(status,sort_keys=True),flush=True)
' >"$out/nov-contiguous.log" 2>&1; then
        cat "$out/nov-contiguous.log"
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '%s\n' '### C11 November continuous native probe' \
              '- Failed case: November 1 Taipei 00:00–08:00 modeled opening candidate replay.' \
              '- Expected: all 96 ordered clocks and a trace per candidate and route.' \
              '- Actual: replay or trace validation failed; inspect the first failed predicate in the ARM64 log.' >>"$GITHUB_STEP_SUMMARY"
        fi
        exit 2
    fi
    cat "$out/nov-contiguous.log"
    if ! (
        mkdir -m 755 "$out/nov-aiot-listing" &&
        python3 -I -B "$d/fetch_release_fixture.py" "$oct_root/november-aiot-retained-v1.json.gz" \
          677f2ce71bf27c9332b375e44472b8ecc6ef3ee5c24ae6f1067e51bd56d90206 "$out/nov-aiot-source.json.gz" &&
        name=AIOTUSDT-1m-2025-04-30.zip &&
        url="https://data.binance.vision/data/futures/um/daily/klines/AIOTUSDT/1m/$name" &&
        curl -fsS --proto '=https' --max-time 30 --retry 2 -o "$out/nov-aiot-listing/$name" "$url" &&
        curl -fsS --proto '=https' --max-time 30 --retry 2 -o "$out/nov-aiot-listing/$name.CHECKSUM" "$url.CHECKSUM" &&
        chmod 0444 "$out/nov-aiot-source.json.gz" "$out/nov-aiot-listing/$name" "$out/nov-aiot-listing/$name.CHECKSUM" &&
        docker run --rm --pull never --network none --read-only --cap-drop ALL \
          --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
          --mount "type=bind,src=$d/test_nov_aiot_retained_terminal.py,dst=/nov-aiot-test.py,readonly" \
          --mount "type=bind,src=$d/../release_regressions,dst=/ci-public,readonly" \
          --mount "type=bind,src=$out/nov-aiot-source.json.gz,dst=/nov-aiot.json.gz,readonly" \
          --mount "type=bind,src=$out/nov-aiot-listing,dst=/listing,readonly" \
          --entrypoint python "$image" -B -c '
import runpy,sys
from inspect import getfile
from pathlib import Path
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/ci-public"]
t=runpy.run_path("/nov-aiot-test.py")
for name, root in (("CausalBars","/opt/c11_worker"),("AutoColdAdmission","/opt/c11_owned_modules")):
    assert Path(getfile(t[name])).is_relative_to(root), ("C11_NOV_AIOT_WRONG_PACKAGE",name)
t["exercise"](t["inputs"](Path("/nov-aiot.json.gz"), Path("/listing/AIOTUSDT-1m-2025-04-30.zip"), Path("/listing/AIOTUSDT-1m-2025-04-30.zip.CHECKSUM")))
' &&
        grep -Fqx 'C11_NOV_AIOT_NATIVE_RETAINED_RPD_ATR_TERMINAL_NO_RANK 1793462400000 6015 15' "$out/nov-aiot.log"
    ) >>"$out/nov-aiot.log" 2>&1; then
        cat "$out/nov-aiot.log"
        first="$(grep -E 'ValueError|AssertionError|Error:|curl:|C11_FIXTURE_' "$out/nov-aiot.log" | head -1)"
        printf '%s\n' '### November AIOT retained-state terminal' \
          '- Failed step: public-source verification or exact packaged native reconstruction.' \
          '- Expected: 6,015 retained 1m bars plus 15 terminal bars, RPD and ATR/ER at the first November close, zero fabricated rank.' \
          "- Actual / first confirmed failure: ${first:-expected exact terminal receipt absent; see test output}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 2
    fi
    cat "$out/nov-aiot.log"
    if ! sh "$d/check_packaged_release_facts.sh" "$image" "$out/release-facts-proof"; then
        printf '%s\n' 'C11_ACTIVATION_ASSET_REGRESSION_FAILED: expected complete release accepted and missing/tampered releases refused; actual probe result is above.'
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '%s\n' '### C11 packaged activation assets' '- Failed step: verify actual startup asset gate on packaged image.' '- Expected: full manifest and eight receipts pass; missing or altered assets are refused.' '- Actual: packaged startup asset regression failed; failing case and first reason are in the build log.' >>"$GITHUB_STEP_SUMMARY"
        fi
        exit 2
    fi
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges \
        --mount "type=bind,src=$d/test_baked_predecessor.py,dst=/predecessor-test.py,readonly" \
        --mount "type=bind,src=$d/../release_regressions,dst=/c11-ci-tools,readonly" \
        --entrypoint python "$image" -B /predecessor-test.py
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev \
        --mount "type=bind,src=$d/native_history_scheduler,dst=/lista-fixture,readonly" \
        --mount "type=bind,src=$d/test_managed_position_cycle.py,dst=/managed-position-cycle.py,readonly" \
        --mount "type=bind,src=$out/lista-public,dst=/lista-public,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0] = ["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy","/lista-fixture"]
sys.argv = ["/lista-fixture/lista_native_cold_replay.py","/lista-public"]
runpy.run_path(sys.argv[0], run_name="__main__")'
    docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --user 1000:2000 \
        --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700 \
        --mount "type=bind,src=$d/../release_regressions,dst=/c11-ci-tools,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys
sys.path[:0]=["/c11-ci-tools","/opt/c11_owned_modules","/opt/c11","/opt/c11_worker"]
runpy.run_path("/c11-ci-tools/native_paper_maintenance_lock_replay.py",run_name="__main__")'
    standing_handoff
    reservation_import_check='
from hashlib import sha256
from pathlib import Path
import sys
import binding, exact_symbol, operational_writer_reservation
root = Path(sys.argv[1]).resolve(strict=True)
for module, parent in ((binding, "c11_owned_modules"), (exact_symbol, "c11_worker"),
                       (operational_writer_reservation, "c11_owned_modules")):
    path = Path(module.__file__).resolve(strict=True)
    if path != root / parent / (module.__name__ + ".py"):
        raise RuntimeError("C11_RESERVATION_IMPORT_ORIGIN_MISMATCH: " + module.__name__)
    print(module.__name__, sha256(path.read_bytes()).hexdigest())
'
    if ! reservation_packaged=$(docker run --rm --pull never --network none --read-only \
        --cap-drop ALL --security-opt=no-new-privileges --entrypoint python "$image" -I -B -c \
        "import sys; sys.path[:0] = ['/opt/c11_owned_modules', '/opt/c11_worker']
$reservation_import_check" /opt); then
        printf '%s\n' '### Account reservation package imports' \
            '- Step: import the real owner/worker sources from the exact immutable image.' \
            '- Case: operational_writer_reservation, binding, exact_symbol.' \
            '- Expected: correct packaged origins and three byte digests; actual: import or origin check failed, see first traceback above.' \
            >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 1
    fi
    reservation_pythonpath="$d/..:$d/source/c11_owned_modules:$d/source/c11_worker"
    if ! reservation_host=$(PYTHONPATH="$reservation_pythonpath" python3 -P -B -c "$reservation_import_check" "$d/source") \
            || [ "$reservation_host" != "$reservation_packaged" ]; then
        printf '%s\n' '### Account reservation package imports' \
            '- Step: compare the host test imports to the already verified image sources.' \
            '- Case: operational_writer_reservation, binding, exact_symbol.' \
            '- Expected: exact origin and same three byte digests; actual: host import, origin or byte mismatch, see first traceback above.' \
            >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 1
    fi
    printf '%s\n' 'C11_ACCOUNT_RESERVATION_HOST_IMPORTS_MATCH_IMMUTABLE_IMAGE'
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_account_start_reservation.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_owner_enrollment_plan.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_independent_restore_review.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_external_recovery_receiver.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_owner_backup_exchange.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_same_epoch_transition.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_rollback_baseline.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_owner_daemon_inventory.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_owner_selected_capsule.py
    PYTHONPATH="$reservation_pythonpath" python3 -P -B -m unittest discover -s "$d/../runtime_support" -p test_a1_owner_selected_preboot.py
    . "$d/packaged_proof_pool.sh"
    run_packaged_proof_case() (
        test_name=$1
        fixture_test_name=$test_name
        set --
        case "$test_name" in
          test_operational_namespace_boundary.py)
            python3 -I -B "$d/$test_name" "$image" "$out" || exit $?
            # Synthetic host owner only; the sealed PID 1 remains 1000:2000,
            # networkless, read-only and without added container capabilities.
            sudo -n -- /usr/bin/python3 -I -B "$d/$test_name" "$image" "$out" --owner-witness
            exit $?
            ;;
          test_owner_volume_backing_lifecycle.py)
            python3 -I -B "$d/$test_name" "$image" "$out"
            exit $?
            ;;
          archived-stbl-terminal-receipt)
            fixture_test_name=test_terminal_authenticated_subset.py
            set -- --mount "type=bind,src=$out/warm/warm_fixture,dst=/archived-stbl,readonly" \
                -e C11_ARCHIVED_STBL_FIXTURE=/archived-stbl
            ;;
          test_primary_entry_hour_isolation.py|test_approved_ake_weak_exit.py|test_ake_unseeded_route.py)
            set -- --mount "type=bind,src=$out/c11-history-public,dst=/c11-history-public,readonly" \
                --mount "type=bind,src=$d/../release_regressions/historical_public_inputs.py,dst=/ake-input-tools/historical_public_inputs.py,readonly" \
                --mount "type=bind,src=$d/ake_native_archive_tape.py,dst=/ake-input-tools/ake_native_archive_tape.py,readonly" \
                --mount "type=bind,src=$d/test_approved_ake_weak_exit.py,dst=/ake-input-tools/test_approved_ake_weak_exit.py,readonly" \
                --mount "type=bind,src=$out/nov01-public,dst=/nov01-public,readonly" \
                --mount "type=bind,src=$d/nov01_gwei_warm_peer.py,dst=/ake-input-tools/nov01_gwei_warm_peer.py,readonly"
            ;;
          test_paper_docker_native_lock.py)
            set -- --tmpfs /c11-paper:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700
            ;;
          test_operational_selected_grant.py)
            set -- --mount "type=bind,src=$d/../runtime_support/paper/a1_owner_public_signature.py,dst=/owner-signature-verifier.py,readonly"
            ;;
          test_standing_release_gate.py)
            set -- --mount "type=bind,src=$d/test_standing_release_receipt.py,dst=/test_standing_release_receipt.py,readonly"
            ;;
          test_nov01_native_ingress.py|test_nov01_native_peer.py|test_nov01_q_native_sweep.py|test_nov01_rsr_native_primary.py|test_nov01_powr_native_primary.py|test_nov01_la_native_primary.py)
            set -- --mount "type=bind,src=$d/nov01_native_ingress.py,dst=/nov01-input-tools/nov01_native_ingress.py,readonly" \
                --mount "type=bind,src=$out/nov01-public,dst=/nov01-public,readonly" \
                --mount "type=bind,src=$d/../release_regressions/historical_public_inputs.py,dst=/nov01-input-tools/historical_public_inputs.py,readonly" \
                --mount "type=bind,src=$d/nov01_la_native_order.py,dst=/nov01-input-tools/nov01_la_native_order.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_la_native_primary.py,dst=/nov01-input-tools/test_nov01_la_native_primary.py,readonly"
            ;;
        esac
        if [ "$test_name" = test_ake_unseeded_route.py ]; then
            mkdir -m 755 "$out/ake-q-integrated"
            set -- "$@" \
                --mount "type=bind,src=$out/ake-q-integrated,dst=/ake-q-integrated,readonly" \
                --mount "type=bind,src=$d/native_wallet_entry_evidence.py,dst=/ake-input-tools/native_wallet_entry_evidence.py,readonly" \
                --mount "type=bind,src=$d/nov01_ake_q_wallet.py,dst=/ake-input-tools/nov01_ake_q_wallet.py,readonly" \
                --mount "type=bind,src=$d/nov01_q_hold_for_rsr.py,dst=/ake-input-tools/nov01_q_hold_for_rsr.py,readonly" \
                --mount "type=bind,src=$d/nov01_rsr_same_wallet.py,dst=/ake-input-tools/nov01_rsr_same_wallet.py,readonly" \
                --mount "type=bind,src=$d/nov01_red_tagged_wallet.py,dst=/ake-input-tools/nov01_red_tagged_wallet.py,readonly" \
                --mount "type=bind,src=$d/nov01_red_native_fill.py,dst=/ake-input-tools/nov01_red_native_fill.py,readonly" \
                --mount "type=bind,src=$d/nov01_rsr_native_exit.py,dst=/ake-input-tools/nov01_rsr_native_exit.py,readonly" \
                --mount "type=bind,src=$d/nov01_q_rsr_settlement.py,dst=/ake-input-tools/nov01_q_rsr_settlement.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_powr_native_primary.py,dst=/ake-input-tools/test_nov01_powr_native_primary.py,readonly" \
                --mount "type=bind,src=$d/nov01_powr_native_order.py,dst=/ake-input-tools/nov01_powr_native_order.py,readonly" \
                --mount "type=bind,src=$d/nov01_powr_same_wallet.py,dst=/ake-input-tools/nov01_powr_same_wallet.py,readonly" \
                --mount "type=bind,src=$d/fixtures/nov01-la-public/REDUSDT-funding-before-la.json,dst=/ake-input-tools/REDUSDT-funding-before-la.json,readonly" \
                --mount "type=bind,src=$d/nov01_la_same_wallet_handoff.py,dst=/ake-input-tools/nov01_la_same_wallet_handoff.py,readonly" \
                --mount "type=bind,src=$d/nov01_la_same_wallet_settlement.py,dst=/ake-input-tools/nov01_la_same_wallet_settlement.py,readonly" \
                --mount "type=bind,src=$d/fixtures/nov01-la-public/LAUSDT-funding-exit-bracket.json,dst=/ake-input-tools/LAUSDT-funding-exit-bracket.json,readonly" \
                --mount "type=bind,src=$d/nov01_la_native_order.py,dst=/ake-input-tools/nov01_la_native_order.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_la_native_primary.py,dst=/ake-input-tools/test_nov01_la_native_primary.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_red_native_primary.py,dst=/ake-input-tools/test_nov01_red_native_primary.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_rsr_native_primary.py,dst=/ake-input-tools/test_nov01_rsr_native_primary.py,readonly" \
                --mount "type=bind,src=$d/test_nov01_q_native_sweep.py,dst=/ake-input-tools/test_nov01_q_native_sweep.py,readonly"
        fi
        provenance_log="$out/provenance-test-$test_name.log"
        if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
            --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
            "$@" \
            --mount "type=bind,src=$d/$fixture_test_name,dst=/provenance-test.py,readonly" \
            --entrypoint python "$image" -B -c '
import runpy,sys
# Fixtures are mounted outside the sealed package; the actual entry
# already receives this script directory from Python.
sys.path.insert(0, "/opt/c11_owned_modules")
from pathlib import Path
if Path("/ake-input-tools").is_dir():
    sys.path.append("/ake-input-tools")
if Path("/nov01-input-tools").is_dir():
    sys.path.append("/nov01-input-tools")
runpy.run_path("/provenance-test.py", run_name="__main__")' >"$provenance_log" 2>&1; then
            cat "$provenance_log"
            if [ "$test_name" = test_incumbent_position_detail.py ]; then
                printf '%s\n' '### C11 incumbent position evidence diagnostic' \
                    '- Step: actual sealed NativeEvidence and bound order-detail sink.' \
                    '- Cases: incumbent campaign/early/current holding first false, positive position parity, unrelated exit scope.' \
                    '- Expected: same result and first denial; allowlisted subtype only on the originally bound attempt.' \
                    '- Actual / first failing case: see isolated synthetic fixture assertion and traceback above.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_warm_typed_conflict.py ] || [ "$test_name" = test_protected_native_minute_custody.py ]; then
                failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 native terminal observation custody' \
                    '- Step: packaged original warm owner commit and immutable candle selection.' \
                    '- Case: genuine typed or same-close archived terminal receipt differs from the earlier immutable candles.' \
                    '- Expected: authenticate the exact complete terminal input, retain both observations, and read the scoped frame without overwriting raw candles.' \
                    "- Actual / first confirmed reason: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_paper_docker_worker_proof.py ] || [ "$test_name" = test_paper_docker_native_lock.py ]; then
                printf '%s\n' '### C11 packaged paper Docker handoff refused' \
                    '- Step: worker entry and proof binding on the actual candidate image.' \
                    '- Expected: only the sealed dry-run selector admits the exact runtime, scope and ledger.' \
                    '- Actual and first failing case: see the isolated fixture traceback above.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_equal_rpd_candle_custody.py ]; then
                failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 exact equivalent terminal observations' \
                    '- Step: packaged original publisher, after causal rows and original RPD are durable.' \
                    '- Case: an identical authenticated minute receipt arrived before the already-committed canonical rows.' \
                    '- Expected: preserve the durable rows, honor the later availability clock, and call the current original strategy exactly once.' \
                    "- Actual / first confirmed reason: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_held_expired_nontouch_resume.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 simulated holding gap with original observations' \
                    '- Step: resume a held position state after a late ordinary closed minute.' \
                    '- Expected: match the on-time no-action state; never backdate receipts, use late features or replay an expired exit.' \
                    "- Actual / first mismatch: ${failure:-see isolated packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_fresh_trail_exit_handoff.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 confirmed current trailing-stop handoff' \
                    '- Step/case: the just-closed canonical minute proves an already published original trail touch when the live sample did not capture it.' \
                    '- Expected: recheck only in its current decision minute, use one native paper market exit, retain native price, and never dispatch a historical touch.' \
                    "- Actual / first mismatch: ${failure:-see isolated packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_late_candidate_terminal_data.py ]; then
                failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 late same-close native strategy handoff' \
                    '- Step: original owner reads the packaged late strategy input.' \
                    '- Cases: a publication changes before the first read, a fenced candidate receives durable data in the first minute, a late candidate can request exact terminal gaps while a disjoint prefix is pending, or its exact anchor survives an advancing RPD cursor.' \
                    '- Expected: use one current native decision for eligible durable data; if an invoked read lost its generation, only a neutral outcome may renew once. Never use old, absent or unverified authority.' \
                    "- Actual / first confirmed reason: ${failure:-see isolated fixture traceback above}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_renewed_typed_terminal.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 shared terminal data across a fresh publication' \
                    '- Step/case: valid shared 1m response committed before old publication expiry; same close stays ranked at next generation.' \
                    '- Expected: the current owner proves existing canonical evidence, publishes one original callback, and does not resend transport.' \
                    "- Actual / first mismatch: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_typed_rpd_hold_unspent.py ]; then
                failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 typed terminal RPD pre-decision hold' \
                    '- Step: warm data owner, provisional analyzer revisit, original native publication.' \
                    '- Case: authenticated minutes are visible before RPD; history catches up with and without another original receipt.' \
                    '- Expected: no callback without RPD, unchanged proof not replayed; as actual RPD becomes ready, retained or original observation reaches strategy exactly once without requiring additional wire.' \
                    "- Actual / first confirmed reason: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_prepared_cold_checkpoint.py ]; then
                failure="$(grep -E '^(AssertionError|ValueError):' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 sealed historical catalogue' \
                    '- Failed step: packaged startup source verification.' \
                    '- Case: reviewed checkpoint before expiry and at the exact expiry boundary; invalid pin/chronology controls.' \
                    '- Expected: trust only valid evidence; retire expired source without interrupting startup or reauthorizing it.' \
                    "- Actual / first confirmed mismatch: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_archive_fallback_wire_evidence.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 historical archive fallback' \
                    '- Failed step: packaged historical response routing.' \
                    '- Case: isolated historical reply with valid wire provenance; fixture label records HTTP/clock/scope/grant and observed fallback call count.' \
                    '- Expected: authenticated empty 200 or eligible unavailable response can request verified archive; malformed or unsent data and exchange throttling cannot.' \
                    "- Actual / first confirmed mismatch: ${failure:-see packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_advanced_checkpoint_long_gap.py ]; then
                failure="$(grep -Eo 'C11_(OPG|BLESS|MANTRA|ADVANCED)_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; see packaged fixture traceback}"
                printf '%s\n' '### C11 retained-history owner install' \
                    '- Failed step: packaged native retained-history install.' \
                    '- Case: advanced stale RPD; OPG with an expired exception, and BLESS/MANTRA-shaped same-close publication rotation; unrelated holdings.' \
                    '- Expected: expired generation never installs or decides; current generation installs retained state, preserves held peers and confirmed terminal input, and reaches exactly one original strategy callback.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_compiled_owner_no_ticket_quota.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 original paper-Worker registration has no arbitrary ticket cap' \
                    '- Failed step: real compiled owner and native adapter registration.' \
                    '- Case: six same-close authorized generations, each with 20 candidates and one exact warm ticket.' \
                    '- Expected: 120 unique current tickets, no duplicates or stale generation, actual 429/418 broker pause unchanged.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_active_native_15m_gap_pipeline.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 authenticated native data ready for analysis' \
                    '- Failed step: packaged active Worker analyzer before the original atomic commit.' \
                    '- Case: sparse historical gaps and already verified original 1m/15m receipts; wrong scope, short and stale controls.' \
                    '- Expected: complete current frame from authentic minutes or direct 15m, no extra wire, no premature store change, no bad inputs.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_primary_parallel_receipt.py ]; then
                failure="$(grep -E '^(AssertionError|[A-Za-z]+Error):' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; see packaged fixture traceback}"
                printf '%s\n' '### C11 already-granted terminal data during native acquisition' \
                    '- Failed step: packaged original-owner IPC and SQLite readback.' \
                    '- Case: already-granted HTTP 200 for precisely 15 minutes; original same-symbol wire scheduled before owner drain.' \
                    '- Expected: 15 ordinary native minutes retained; no second wire, wider bars or independent typed entry authority; removed scope refused.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_foreground_exact_gap.py ] || [ "$test_name" = test_nw_exact_gap.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 exact NW/RPD history request' \
                    '- Failed step: packaged recent-history RPD tick and canonical write.' \
                    '- Case: only three prior 1m timestamps missing across two quarters in the NW or RPD route; all siblings stored.' \
                    '- Expected: request precisely three rows (2+1), preserve existing rows and rebuild the necessary wider inputs.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_protected_native_minute_custody.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 renewed same-close warm handoff' \
                    '- Failed step: packaged native custody, canonical frame and once-only callback.' \
                    '- Case: verified original 1m becomes visible, its rank expires, refreshed rank remains current and RPD warmup already completed the close.' \
                    '- Expected: use saved exact anchor and second-generation authority, no new wire, callback once; absent anchor or removed rank remains refused.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_live_terminal_dynamic_coverage.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 dynamic owner coverage of the terminal minute' \
                    '- Failed step: packaged original owner interval and foreground fallback.' \
                    '- Case: valid original ranges of various widths, completed or retired range, previous minute and neighboring symbol.' \
                    '- Expected: suppress only overlapping current physical ownership; otherwise fetch the missing timestamp once.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_warm_exact_gap_fallback.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 warm terminal gap planning' \
                    '- Failed step: packaged current symbol warm fallback, partial-response readback and retry.' \
                    '- Case: sparse local holes, separate in-flight ownership, independently validated short reply and next cycle.' \
                    '- Expected: request only missing unowned times; preserve received subset and retry only what remains.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_ordinary_exact_history.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 ordinary checkpoint continuation gaps' \
                    '- Failed step: packaged ordinary history planning, canonical data completion and checkpoint.' \
                    '- Case: stored minutes around two holes and one independently in-flight minute.' \
                    '- Expected: only two uncovered timestamps, no false wider bars, later local restore advances original checkpoint once.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_warm_effective_deadline.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 original same-close effective deadline' \
                    '- Failed step: packaged original planner, admitted receipt, and warm frame ownership.' \
                    '- Case: frozen ticket immutable expiry differs by one millisecond, but current strict cutoff equals the witnessed hold.' \
                    '- Expected: reuse exact receipt only while stricter frozen cutoff is current; reject truly wider and expired cases.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_terminal_receipt_constituents.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 exact terminal receipt constituents' \
                    '- Failed step: packaged terminal timestamp planner, shared metering, SQLite and original warm handoff.' \
                    '- Case: one missing minute, independently verified constituent wires, uncharged pretend and wrong/stale scope.' \
                    '- Expected: do not request an already confirmed minute; only scope-matching charged fragments compose; strategy callback once.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_entry_snapshot_exit_priority.py ]; then
                failure="$(grep -E '^(AssertionError|[A-Za-z]+Error):' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 exit priority and optional held snapshot' \
                    '- Step: packaged original exit and isolated SQLite contention.' \
                    '- Case: valid protective exit just before minute cutoff while optional snapshot storage is locked.' \
                    '- Expected: same native protection result without waiting for optional persistence; restore busy timeout and be able to flush after lock release.' \
                    "- Actual / first confirmed reason: ${failure:-inspect isolated packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_incumbent_entry_evidence.py ]; then
                failure="$(grep -Eo 'C11_INCUMBENT_FIRST_CAUSE_NOT_REPORTED|C11_INVARIANT_DIAGNOSTIC_MUST_NOT_SEND_ORDER|C11_EXPIRED_EXIT_BECAME_ACTIONABLE|C11_ENTRY_SIZING_FIXTURE_NO_EXACT_EXIT_STATE' "$provenance_log" | head -1)"
                printf '%s\n' '### C11 original incumbent order facts' \
                    '- Step: installed mature holding evidence and first entry sizing input.' \
                    '- Case: mature holding at E+11s and late same-quarter E+663s, newer mutable cursor, missing evidence, changed size, pending orders and expiry.' \
                    '- Expected: same exact archived mark for valid entry evidence; no old exit, rewind, pending-order bypass or use after the quarter.' \
                    "- Actual / first confirmed reason: ${failure:-inspect isolated packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_incumbent_original_atr_projection.py ]; then
                failure="$(grep -Eo 'C11_ATR_[A-Z_]{3,70}' "$provenance_log" | tail -1)"
                printf '%s\n' '### C11 original-clock mature position ATR/ER' \
                    '- Step: installed feature recurrence using a prior immutable quarter anchor.' \
                    '- Case: original quarter arrived late but all original closed minute inputs were timely, plus missing/late and wrong-anchor controls.' \
                    '- Expected: recover exact read-only feature based on actual receipt times; no historical order or canonical write.' \
                    "- Actual / first confirmed reason: ${failure:-inspect packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_entry_archive_half_custody.py ]; then
                failure="$(grep -Eo 'C11_(TRUSTED_ARCHIVE_HALF_TERMINAL_BASIS|ARCHIVE_HALF_REWROTE_NATIVE_SOURCE)' "$provenance_log" | head -1)"
                printf '%s\n' '### C11 admitted entry-sizing candles' \
                    '- Failed step: packaged archived half-size decision.' \
                    '- Case: independently fetched 5m/15m disagree or are incomplete.' \
                    '- Expected: complete timely native minutes resolve the original decision without overwriting raw history; missing/late minutes do not.' \
                    "- Actual / first confirmed reason: ${failure:-inspect packaged fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_direct_terminal_strategy_input.py ]; then
                failure="$(grep -E '^(AssertionError|ValueError):' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 direct terminal and authentic minutes' \
                    '- Step: actual shared 15m receipt, durable strategy inputs and owner publisher.' \
                    '- Case: terminal 15m and 1m differ; ten true closing minutes and independent RPD are available.' \
                    '- Expected: exact strategy callback once, no duplicate wire; missing one genuine minute gives input-incomplete.' \
                    "- Actual / first confirmed reason: ${failure:-inspect isolated fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_primary_parallel_receipt.py ]; then
                printf '%s\n' '### C11 accepted market receipt drained after transport expiry' \
                    '- Step: packaged shared forwarder → owner drain → causal SQLite readback.' \
                    '- Case: grant E+56.532s, HTTP 200 E+56.620s, accepted E+56.912s, owner commit E+61.671s.' \
                    '- Expected: all 15 authenticated closed minutes persist without a duplicate request or a trade permission.' \
                    "- Actual / first confirmed reason: $(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_async_exact_quarter.py ]; then
                failure="$(grep -E '^(AssertionError|owner_child_protocol.PeerHold):' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 parallel exact 15m data-only receipts' \
                    '- Step: packaged async child wire and shared owner receipts.' \
                    '- Case: two overlapping symbols, short response and dropped peer.' \
                    '- Expected: both accepted before either finishes; only remaining open timestamp retried, no fabricated minute.' \
                    "- Actual / first confirmed reason: ${failure:-inspect isolated fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_backup_exact_15m_gaps.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 exact independent 15m fallback' \
                    '- Failed step: packaged warmed basis, exact direct fallback and SQLite readback.' \
                    '- Case: mixed existing 15m, individually projectable 1m, in-flight 15m, short direct reply and terminal unavailable.' \
                    '- Expected: only true unowned unavailable 15m timestamps use backup. No fabricated minute or redundant wide wire.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_history_rejection.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 reviewed history scope receipt' \
                    '- Failed step: packaged history intake and scope diagnostics.' \
                    '- Case: current qualifying but previously excluded scope; control eligible row and subthreshold row.' \
                    '- Expected: one sanitized exclusion receipt; other eligible candidate is not delayed.' \
                    "- Actual / first confirmed reason: ${failure:-see isolated fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_original_prewire_reason.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                printf '%s\n' '### C11 original minute first wire refusal' \
                    '- Failed step: installed original public queue and private diagnostic receipt.' \
                    '- Case: never-sent request under simultaneous protection and lost rank; positive and unobserved controls.' \
                    '- Expected: first observed reason exactly once; no claim under an earlier refusal and no guess when the hook was not reached.' \
                    "- Actual / first confirmed reason: ${failure:-see isolated fixture traceback}." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = archived-stbl-terminal-receipt ]; then
                printf '%s\n' '### C11 exact archived STBL contingency' \
                    '- Failed step: pinned archive minute intake, metered fallback and installed original strategy.' \
                    '- Expected: exact 15 retained minutes and one same-window native receipt; no duplicated advice.' \
                    '- Actual / first confirmed cause: inspect the isolated assertion in the preceding test log.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_terminal_authenticated_subset.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 authenticated terminal partial reply' \
                    '- Failed step: packaged child and native IPC terminal constituent retention.' \
                    '- Case: sparse closed minutes, one physical pending range, short reply, stale/wrong scope, actual canonical strategy advice.' \
                    '- Expected: exact missing requests, retry only the remainder, canonical strategy advice once, no foreign, uncharged, or late proof.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_primary_parallel_receipt.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 already-granted historical and terminal data custody' \
                    '- Failed step: packaged physical receipt handoff into immutable owner storage.' \
                    '- Case: exact current scope receives an already-granted page while the original candidate plan becomes owned; stale, foreign and unmetered negatives.' \
                    '- Expected: all admitted closed minutes are retained once without a new wire, wider candle or strategy authorization.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_reciprocal_terminal_wire_ownership.py ]; then
                failure="$(grep -E '^AssertionError:' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; inspect packaged fixture traceback}"
                printf '%s\n' '### C11 reciprocally owned confirmed terminal wire' \
                    '- Failed step: packaged shared physical response headers, original planning and actual warm handoff.' \
                    '- Case: optional actual 200 headers first, original route becomes ready, plus other symbol and reservation or expiry negatives.' \
                    '- Expected: one physical target wire and one actual callback; different symbol proceeds; unseen/elapsed headers cannot defer.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            if [ "$test_name" = test_original_revisit_offer.py ]; then
                failure="$(grep -Eo 'C11_[A-Z0-9_]+' "$provenance_log" | tail -n 1)"
                failure="${failure:-no safe assertion code; see packaged fixture traceback}"
                printf '%s\n' '### C11 same-close original strategy offer' \
                    '- Failed step: packaged native original revisit.' \
                    '- Case: feature warmup completed the exact close before the original owner planned it.' \
                    '- Expected: same-contract preterminal anchor makes one original terminal route available; missing anchor stays fenced.' \
                    "- Actual / first confirmed reason: $failure." >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
            fi
            exit 2
        fi
        cat "$provenance_log"
        if [ "$test_name" = archived-stbl-terminal-receipt ]; then
            if [ "$(grep -Fxc C11_ARCHIVED_STBL_ACTUAL_TERMINAL_BYTES_DURABLY_COMMITTED "$provenance_log")" != 1 ] ||
               [ "$(grep -Fxc C11_ARCHIVED_STBL_INSTALLED_ORIGINAL_STRATEGY_RECEIPT_ONCE "$provenance_log")" != 1 ]; then
                printf '%s\n' '### C11 archived STBL receipts missing' \
                    '- Expected: one exact archived durability marker and one original strategy receipt; actual: at least one marker missing or repeated.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
                return 1
            fi
        fi
        if [ "$test_name" = test_terminal_authenticated_subset.py ]; then
            if [ "$(grep -Fxc C11_SPARSE_INSTALLED_ORIGINAL_STRATEGY_ONCE_RETRY_EXACT "$provenance_log")" != 1 ]; then
                printf '%s\n' '### C11 sparse canonical callback missing' \
                    '- Step: packaged original strategy callback evidence.' \
                    '- Expected: exactly one real C11 strategy callback; actual: missing or repeated marker.' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
                return 1
            fi
        fi
    )
    set --
    for test_name in test_incumbent_original_atr_projection.py test_entry_archive_half_custody.py test_entry_snapshot_exit_priority.py test_incumbent_entry_evidence.py test_compiled_owner_no_ticket_quota.py test_direct_terminal_strategy_input.py test_async_exact_quarter.py test_active_native_15m_gap_pipeline.py test_backup_exact_15m_gaps.py test_terminal_receipt_constituents.py test_terminal_authenticated_subset.py archived-stbl-terminal-receipt test_primary_parallel_receipt.py test_reciprocal_terminal_wire_ownership.py test_arbitrary_exact_minute_history.py test_late_candidate_terminal_data.py test_foreground_exact_gap.py test_nw_exact_gap.py test_live_terminal_dynamic_coverage.py test_warm_exact_gap_fallback.py test_ordinary_exact_history.py test_authenticated_partial_sweep.py test_typed_terminal_receipt.py test_uncached_provenance.py test_cold_minute_retention.py test_resident_terminal_veto.py test_exact_end_rpd_veto.py test_historical_rpd_sample.py test_nw5_pending_not_veto.py test_original_oi_value_clock.py test_nw5_installed_usd_oi.py test_sweep_installed_usd_oi.py test_original_1m_wire.py test_original_prewire_reason.py test_history_rejection.py test_reviewed_opg_catalog.py test_recent_gap_refill.py test_independent_terminal_market_sources.py test_mixed_close_history_budget.py test_reconfirm_queue_binding.py test_original_revisit_offer.py test_warm_effective_deadline.py test_staged_revisit_not_spent.py test_typed_rpd_hold_unspent.py test_renewed_typed_terminal.py test_equal_rpd_candle_custody.py test_warm_commit_refusal.py test_warm_typed_conflict.py test_managed_position_cycle.py test_entry_verdict_receipt.py test_incumbent_position_detail.py test_entry_verdict_production_sink.py test_prior_close_entry_isolated.py test_paper_entry_slippage.py test_paper_exit_market_nonveto.py test_paper_full_exit_market_nonveto.py test_primary_execution_handoff.py test_primary_entry_hour_isolation.py test_native_no_quote_volume_limit.py test_approved_ake_weak_exit.py test_ake_unseeded_route.py test_nov01_native_ingress.py test_nov01_native_peer.py test_nov01_q_native_sweep.py test_nov01_rsr_native_primary.py test_nov01_powr_native_primary.py test_nov01_la_native_primary.py test_held_expired_nontouch_resume.py test_paper_held_current_risk_resume.py test_held_early2_market_integration.py test_fresh_trail_exit_handoff.py test_paper_historical_adjustment.py test_standing_release_receipt.py test_standing_release_gate.py test_paper_docker_worker_proof.py test_paper_docker_native_lock.py test_operational_writer_transfer.py test_paper_inherited_writer.py test_operational_writer_transport_receipt.py test_operational_selected_grant.py test_operational_namespace_boundary.py test_owner_volume_backing_lifecycle.py test_single_character_gate_readback.py test_stale_analyzed_cache_revisit.py test_current_analysis_trace.py test_original_unwired_retry.py test_protected_native_minute_custody.py test_startup_binding_recheck.py test_prepared_cold_checkpoint.py test_terminal_1m_first.py test_terminal_warmup_priority.py test_idle_cold_preparation.py test_stale_cursor_minute_bridge.py test_retained_minute_cold_prefix.py test_bootstrap_minute_ranges.py test_unusable_old_state_bootstrap.py test_rebuilt_state_continuation.py test_bounded_official_archive.py test_archive_fallback_wire_evidence.py test_advanced_checkpoint_long_gap.py test_advanced_peer_holding_bootstrap.py test_kava_venue_history_alignment.py; do
        set -- "$@" "$test_name"
    done
    package_pool 3 "$out/packaged-proof-cases" "${GITHUB_STEP_SUMMARY:-/dev/null}" run_packaged_proof_case "$@"
    exit 0
fi
package_entry() {
    mkdir -m 700 "$out/launch-paper"
    sandbox="$(cd "$out/launch-paper" && pwd -P)"
    inspect_launch() {
        sh "$d/inspect_disposable_package_launch.sh" "$image" "$sandbox" "$out/launch.json" "$@"
    }
    validate_launch() {
        python3 -I -B "$d/../release_regressions/check_ci_package_launch.py" \
            "$image" "$(cat "$artifact/source.sha")" "$sandbox" <"$out/launch.json"
    }
    inspect_launch || return $?
    validate_launch || return 1
    inspect_launch --entrypoint /bin/sh || return $?
    result="$(validate_launch || true)"
    test "$result" = C11_CI_LAUNCH_WRONG_IMAGE_OR_ENTRY || return 1
    inspect_launch --mount "type=bind,src=$sandbox,dst=/opt/c11_worker,readonly" || return $?
    result="$(validate_launch || true)"
    test "$result" = C11_CI_LAUNCH_CODE_SHADOW || return 1
    echo C11_CI_LAUNCH_NEGATIVE_WRONG_ENTRY_AND_CODE_SHADOW_REJECTED
}
warm() {
    pin=$runtime_pin
    missing=no
    renewal_race=no
    unicode=no
    custody=no
    custody_held=no
    if [ "$2" = warm-renewed-custody ] || [ "$2" = warm-renewed-custody-held ]; then custody=yes; fi
    if [ "$2" = warm-renewed-custody-held ]; then custody_held=yes; fi
    ready_basis=no
    terminal_gap=no
    divergent_fallback=no
    mixed_history_pressure=no
    lifecycle=no
    if [ "$2" = warm ] || [ "$2" = warm-clean-restart ]; then lifecycle=yes; fi
    if [ "$2" = warm-clean-restart ]; then C11_CI_DURABLE_FILL_RESTART=clean; fi
    if [ "$2" = warm-divergent-fallback ]; then divergent_fallback=yes; fi
    if [ "$2" = warm-mixed-history-pressure ]; then mixed_history_pressure=yes; fi
    if [ "$2" = warm-ready-basis ]; then ready_basis=yes; fi
    if [ "$2" = warm-terminal-gap ]; then terminal_gap=yes; fi
    if [ "$2" = warm-unicode ]; then unicode=yes; fi
    renewal_budget=no
    if [ "$2" = warm-missing-analysis ]; then missing=yes; renewal_budget=yes; fi
    if [ "$2" = warm-primary-renewal-race ]; then renewal_race=yes; fi
    docker run --rm --pull never --network none --read-only --user 1000:2000 \
      --cpus 1 --memory 768m --pids-limit 64 --cap-drop ALL --security-opt=no-new-privileges \
      --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
      --tmpfs /c11-paper:rw,nosuid,nodev,uid=1000,gid=2000,mode=0700 \
      --mount "type=bind,src=$out/warm/warm_fixture,dst=/fixture,readonly" \
      --mount "type=bind,src=$out/warm,dst=/proof,readonly" \
      -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e C11_CI_DURABLE_FILL_RESTART="${C11_CI_DURABLE_FILL_RESTART:-no}" -e C11_WARM_PAPER_LIFECYCLE_CASE="$lifecycle" -e C11_WARM_MISSING_ANALYSIS_CASE="$missing" -e C11_WARM_PRIMARY_RENEWAL_RACE="$renewal_race" -e C11_WARM_RENEWAL_SHARED_BUDGET="$renewal_budget" -e C11_WARM_RENEWED_CUSTODY="$custody" -e C11_WARM_RENEWED_CUSTODY_HELD="$custody_held" -e C11_WARM_UNICODE_CASE="$unicode" -e C11_WARM_READY_BASIS_CASE="$ready_basis" -e C11_WARM_TERMINAL_GAP_CASE="$terminal_gap" -e C11_WARM_DIVERGENT_FALLBACK_CASE="$divergent_fallback" -e C11_MIXED_HISTORY_PRESSURE="$mixed_history_pressure" -e C11_EXACT_FINAL_RUNTIME_SHA="$pin" \
      -e C11_ARCHIVE_CATALOG_CHECK_MS=1795773600000 -e C11_OFFLINE_EXPECT_BAKED_SCOPE=no -e C11_FUNCTIONAL_TRIAL=yes -e C11_INTENT_CASE=flat \
      --entrypoint python "$image" -B /proof/warm_acceptance.py >"$out/warm-runtime.log" 2>&1 || {
        if [ "$custody" = yes ]; then
            echo C11_HOSTED_WORKER_CASE_FAILED "$2"
            {
                echo '### Renewed protected staged-data Worker'
                echo 'Expected: a genuine old HOLD, fenced raw custody and one native retained decision at the exact fresh close with no extra wire.'
                printf 'Actual: verified original callback receipt absent.
'
                grep -E '^C11_CUSTODY_(STAGE [A-Z_]{4,50}|FAILURE [A-Za-z]{4,30} [0-9]{1,5}( C11_[A-Z0-9_]{4,85}){0,4})$' "$out/warm-runtime.log" | tail -4 || :
                { grep -E '^C11_CUSTODY_OLD_INGRESS_COUNTS( [0-9]{1,3}){9}$' "$out/warm-runtime.log" | tail -4; } || :
                { grep -E '^C11_CUSTODY_OLD_((HOOK_COUNTS|RANK_COUNTS)( [0-9]{1,3}){2}|OFFER [A-Z_]{5,42}( [0-9]{1,3}){7})$' "$out/warm-runtime.log" | tail -4; } || :
                { grep -E '^C11_CUSTODY_READ_REFUSAL [A-Z_]{5,70} -?[0-9]{1,6}$' "$out/warm-runtime.log" | tail -4; } || :
                extra_wire="$(grep -E '^C11_CUSTODY_FRESH_EXTRA_WIRE_COUNTS( [0-9]{1,4}){4}$' "$out/warm-runtime.log" | tail -1 || :)"
                if [ -n "$extra_wire" ]; then
                    printf '%s\n' 'Fresh archived fixture request counts (total, 1m, 5m, 15m):' "$extra_wire"
                fi
                printf '%s\n' 'Old offer fields: result, reconciled, protected, native peer handled, exact boundary, eligible rank count, target authenticated, custody hook calls.'
                printf '%s\n' 'Old ingress fields: reconciled, protected, peer handler completed, covered, verified, selected, current, time reserve available, custody created.'
                printf 'Last completed setup: verified artifact, then the stages listed above.
'
            } | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
        elif [ "$terminal_gap" = yes ]; then
            echo C11_HOSTED_WORKER_CASE_FAILED warm-terminal-gap
            if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
                printf '### C11 terminal-minute refresh
- Expected: the second ranked candidate obtains exactly one closed 1m candle, persists it and composes 15m.
- Actual: the native run did not provide the matched receipt.
- Last successful stage: immutable image and fixture verified.
' >>"$GITHUB_STEP_SUMMARY"
            fi
        elif [ "$ready_basis" = yes ]; then
            if grep -q 'C11_READY_BASIS_REQUESTED_WIDE_WIRE' "$out/warm-runtime.log"; then
                reason=C11_READY_BASIS_REQUESTED_WIDE_WIRE
            else
                reason=C11_READY_BASIS_WORKER_NO_COMPLETION
            fi
            printf '%s\n' "$reason"
            if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
                printf '### Warm Worker: ready 1m basis\n- Expected: original Worker uses local projection without direct 5m/15m.\n- Actual: %s.\n- Last successful stage: verified immutable image and replay inputs.\n' "$reason" >>"$GITHUB_STEP_SUMMARY"
            fi
        else
            echo C11_HOSTED_WORKER_CASE_FAILED warm-original-callback
            # Do not print fixture rows or trace payloads. Keep the exact
            # assertion site/type and bounded allowlisted reason codes.
            detail="$(python3 - "$out/warm-runtime.log" <<'PYFAIL'
from pathlib import Path
import re,sys
rows=Path(sys.argv[1]).read_text(errors='replace').splitlines()
frame=re.compile(r'^  File "/proof/(?:warm_acceptance|paper_lifecycle_replay|paper_lifecycle_receipts|paper_lifecycle_tape)\.py", line ([0-9]{1,5}), in [A-Za-z_<>]+$')
fault=re.compile(r'^(AssertionError|StopIteration|ValueError|TypeError|KeyError|UnboundLocalError|AttributeError|OperationalError|RuntimeError)(?::|$)')
code=re.compile(r'\b(?:C11_[A-Z0-9_]{4,85}|NO_PAPER_ORDER_TEST_BOUNDARY)\b')
sites=[m[1] for row in rows if (m:=frame.fullmatch(row))]
errors=[(m[1],sorted(set(code.findall(row)))) for row in rows if (m:=fault.match(row))]
if errors:
    name, reasons=errors[-1]
    counts=[row.split()[1:] for row in rows if re.fullmatch(r'C11_LATE_DELIVERY_COUNTS [0-9]+ [0-9]+ [0-9]+',row)]
    if counts:
        cb,inputs,wire=counts[-1]
        print('late delivery (expected callbacks=1, native input reads=1, new requests=0): actual callbacks='+cb+', native input reads='+inputs+', new requests='+wire)
    flows=[row for row in rows if re.fullmatch(r'C11_LATE_DELIVERY_FLOW(?: (?:STRATEGY|RANK|POLICY|EXPIRY|RESOLVE)_(?:ENTER|VALUE|NONE|EXCEPTION)){1,42}',row)]
    if flows:
        print(flows[-1])
    depth=[row for row in rows if re.fullmatch(r'C11_LIFECYCLE_DEPTH_COUNTS(?: [0-9]{1,5}){3}',row)]
    if depth:
        print(depth[-1])
    managed=[row for row in rows if re.fullmatch(r'C11_LIFECYCLE_MANAGED_COUNTS(?: [0-9]{1,4}){8}',row)]
    if managed:
        print('occupied entry: slots, created, global-lock, create calls, signal calls, execute calls, depth reads, market calls: '+managed[-1])
    race=[row for row in rows if re.fullmatch(r'C11_RENEWAL_RACE_COUNTS [0-9]+ [0-9]+ [0-9]+',row)]
    if race:
        print('renewal (expected old crossing=1, completed native read=1, verdicts=2): '+race[-1])
    renewal_stage=[row for row in rows if re.fullmatch(r'C11_RENEWAL_RACE_LAST_STAGE [0-9]+ [0-9]+ [0-9]+',row)]
    if renewal_stage:
        print('renewal follow-up (callbacks, claimed, readable): '+renewal_stage[-1])
    clock=[row for row in rows if re.fullmatch(r'C11_LIFECYCLE_CLOCK_OFFSETS(?: -?[0-9]{1,16}){3}',row)]
    if clock:
        print(clock[-1])
    fields=[row for row in rows if re.fullmatch(r'C11_LIFECYCLE_RISK_FIELD [A-Za-z0-9_]{1,24}',row)]
    if fields:
        print(fields[-1])
    crash=[row for row in rows if re.fullmatch(r'C11_CRASH_(?:DURABLE_NATIVE_FILL_BEFORE_ACK|REOPENED_FATE [01] [01] [0-9]+)',row)]
    for row in crash:
        print(row)
    numbers=re.compile(r'^AssertionError: \((?:.C11_LIFECYCLE_UNEXPECTED_DEPTH_FETCH.), \[\((?:[0-9, ]{0,40})\)\]\)$')
    for row in rows:
        if numbers.fullmatch(row):
            print(row)
    evidence=[(kind, codes) for kind,codes in errors[:-1] if codes]
    if evidence:
        inner, reasons_inner=evidence[-1]
        print('prior bounded fixture error: '+inner+'; '+', '.join(reasons_inner))
    print('first failing fixture site: '+(sites[-1] if sites else 'unknown')+'; '+name+'; '+(', '.join(reasons) if reasons else 'no allowlisted code'))
else:
    print('no exception signature; last confirmed stage: immutable image and fixture loaded')
PYFAIL
)"
            printf '%s\n' "$detail"
            if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
                { echo '### Warm Worker replay failed'; echo 'Expected: original callback once in this close, with required stored provenance.'; printf 'Actual: %s\n' "$detail"; } >>"$GITHUB_STEP_SUMMARY"
            fi
        fi
        return 1
    }
    if [ "${C11_CI_DURABLE_FILL_RESTART:-no}" = yes ]; then
        grep -Fx C11_PACKAGED_REOPENED_DURABLE_FILL_STOP_REACHES_NATIVE_TRANSPORT "$out/warm-runtime.log" || return 1
        grep -Fx C11_PACKAGED_FRESH_PROCESS_EXACT_PROTECTIVE_SELL_PERSISTED "$out/warm-runtime.log" || return 1
    elif [ "${C11_CI_DURABLE_FILL_RESTART:-no}" = clean ]; then
        for marker in C11_CLEAN_HANDOFF_OLD_WORKER_DURABLE_POSITION C11_CLEAN_HANDOFF_FRESH_WORKER_SAME_TRADE_AND_STOP C11_CLEAN_HANDOFF_SAME_POSITION_PROTECTIVE_SELL_PERSISTED; do
            grep -Fx "$marker" "$out/warm-runtime.log" || return 1
        done
    elif [ "$lifecycle" = yes ]; then
        grep -Fx C11_PACKAGED_OCCUPIED_WITH_ROOM_ORIGINAL_ENTRY_PERSISTS_BUY "$out/warm-runtime.log" || return 1
        grep -Fx C11_PACKAGED_PAPER_FILL_AND_FIRST_RISK_WITH_DIFFERENT_ASK "$out/warm-runtime.log" || return 1
    fi
    if [ "$custody" = yes ]; then
        if [ "$custody_held" = yes ]; then
            grep -Fx C11_CUSTODY_HELD_PEER_NATIVE_PROTECTION_THEN_ONE_FRESH_CALLBACK "$out/warm-runtime.log" || return 1
        fi
        grep -Fx C11_CUSTODY_ORIGINAL_NATIVE_CALLBACK_AND_CANONICAL_FRAME_NO_WIRE "$out/warm-runtime.log"
        return
    fi
    if [ "$renewal_race" = yes ]; then
        grep -Fx C11_PACKAGED_WARM_RENEWAL_RACE_ONE_READ_NO_NEW_WIRE_OR_INTENT "$out/warm-runtime.log"
        return
    fi
    if [ "$terminal_gap" = yes ]; then
        grep -Fx C11_TERMINAL_GAP_WORKER_ONLY_1M_AND_DURABLE "$out/warm-runtime.log"
        return
    fi
    if [ "$ready_basis" = yes ]; then
        grep -E '^C11_FULL_WORKER_READY_BASIS_NO_DIRECT_WIDE [0-9]+$' "$out/warm-runtime.log"
        return
    fi
      grep -Fx C11_LEGACY_WIDE_DID_NOT_MASK_RAW_MINUTE_GAP "$out/warm-runtime.log" &&
      grep -Fx NATIVE_FALLBACK_15M_WITH_DURABLE_1M_AND_ORIGINAL_CALLBACK "$out/warm-runtime.log" &&
      grep -E '^C11_UNREADY_PEER_DOES_NOT_DELAY_ORIGINAL_CALLBACK [0-9]+$' "$out/warm-runtime.log" ||
      { echo C11_HOSTED_WORKER_CASE_FAILED warm-original-callback; return 1; }
    if [ "$renewal_budget" = yes ]; then
      test "$(grep -Fxc C11_WARM_BUDGET_FRESH_SCOPE_ONE_CALLBACK_WITHOUT_EXTRA_WIRE "$out/warm-runtime.log")" = 1
    fi
    if [ "$missing" = yes ]; then
      count="$(grep -E -c '^C11_LATE_ORIGINAL_RESULT (NW15_PRIMARY_SIGNAL|NO_SIGNAL) (PASS|VETO)$' "$out/warm-runtime.log" || :)"
      if [ "$count" != 3 ] || ! grep -Fxq 'C11_FRESH_READY_OFFSET_MS 62000' "$out/warm-runtime.log" ||
          ! awk '/^C11_FRESH_READY_OFFSET_MS / && $2>0 && $2<60000 { ok=1 } END { exit !ok }' "$out/warm-runtime.log"; then
          { echo 'C11_FRESH_DELIVERY_RECEIPT_MISSING'; echo 'Expected: known original results before previous nominal expiry, under exhausted shared budget at +31462ms and at +62000ms.'; echo "Actual: $count recognized known-result receipts. Last successful stage: original Worker fixture process."; } | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
          return 1
      fi
      grep -E '^C11_(LATE_ORIGINAL_RESULT (NW15_PRIMARY_SIGNAL|NO_SIGNAL) (PASS|VETO)|FRESH_READY_OFFSET_MS [0-9]+)$' "$out/warm-runtime.log"
    fi
    if [ "$mixed_history_pressure" = yes ]; then
      grep -Fx C11_MIXED_SYNTHETIC_HISTORY_ACCOUNTED_BEFORE_REAL_STRATEGY "$out/warm-runtime.log"
      grep -Fx C11_MIXED_WARM_REAL_SQLITE_WRITE_HELD "$out/warm-runtime.log"
      grep -Fx C11_MIXED_WARM_ATOMIC_SQLITE_BUSY_RECORDED "$out/warm-runtime.log"
      grep -Fx C11_WARM_OVERLAP_OLD_BAR_AND_NEW_CALLBACK_BOTH_PRESERVED "$out/warm-runtime.log"
      grep -Fx C11_COMBINED_HISTORY_PRESSURE_AND_SAME_CLOSE_REVISIT_PASS "$out/warm-runtime.log"
    fi
    if [ "$divergent_fallback" = yes ]; then
      grep -Fx C11_DIVERGENT_FALLBACK_DID_NOT_BLOCK_ORIGINAL_DECISION "$out/warm-runtime.log"
      grep -Fx C11_ORIGINAL_TERMINAL_ANALYSIS_CACHED_FROM_VERIFIED_MINUTES "$out/warm-runtime.log"
    fi
    if [ "$missing" = yes ]; then
      python3 -I -B "$d/check_entry_verdict_receipts.py" "$out/warm-runtime.log" || return 1
      grep -Fx ACTUAL_ANALYZED_FRAME_MISSING "$out/warm-runtime.log"
      grep -Fx C11_RAW_REFILL_AND_ORIGINAL_CALLBACK_WITH_MISSING_ANALYZED_CACHE "$out/warm-runtime.log"
    fi
    if [ "$unicode" = yes ]; then
      grep -Fx C11_UNICODE_ORIGINAL_CONTRACT_IN_PROVIDER_AND_NATIVE_WIRE "$out/warm-runtime.log"
    fi
}
reviewed_opg() {
    docker run --rm --pull never --network none --read-only --user 1000:2000 \
      --cpus 1 --memory 768m --pids-limit 64 --cap-drop ALL --security-opt=no-new-privileges \
      --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
      --tmpfs /c11-paper:rw,nosuid,nodev,uid=1000,gid=2000,mode=0700 \
      --mount "type=bind,src=$d/fixtures/reviewed-opg-public,dst=/fixture,readonly" \
      --mount "type=bind,src=$d/reviewed_opg_acceptance.py,dst=/replay-opg.py,readonly" \
      --mount "type=bind,src=$d/fixture_async_quarter_owner.py,dst=/fixture_async_quarter_owner.py,readonly" \
      --mount "type=bind,src=$out/warm/warm_fixture,dst=/original,readonly" \
      -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e C11_ARCHIVE_CATALOG_CHECK_MS=1795773600000 \
      --entrypoint python "$image" -B /replay-opg.py >"$out/opg-replay.log" 2>&1 &&
      grep -Fq 'C11_EXPIRED_OPG_REVIEW_STARTUP_NONBLOCKING_NO_REAUTHORIZATION' "$out/opg-replay.log" &&
      grep -Fq 'C11_RETIRED_HISTORY_RELEASES_ADAPTIVE_RAW_ACQUISITION' "$out/opg-replay.log" &&
      grep -Fq 'PASS_WHOLE_RECONFIRMED_OPG_WORKER_CORRECTED_NATIVE_CALLBACK_ONCE' "$out/opg-replay.log" || {
        reason=ORIGINAL_CORRECTION_CALLBACK_NOT_PROVEN
        if grep -q 'C11_EXPIRED_OPG_REVIEW_ABORTS_PAPER_STARTUP' "$out/opg-replay.log"; then
            reason=EXPIRED_HISTORY_REVIEW_ABORTS_UNRELATED_PAPER_STARTUP
        elif grep -q 'C11_EXPIRED_REVIEW_STILL_BLOCKS_AUTOMATIC_DATA_RECOVERY' "$out/opg-replay.log"; then
            reason=EXPIRED_REVIEW_STILL_EXCLUDES_CANDIDATE_FROM_RAW_QUEUE
        elif grep -q 'Permission denied' "$out/opg-replay.log"; then
            reason=FIXTURE_NOT_READABLE
        elif grep -q 'RUNTIME_MANIFEST_PIN' "$out/opg-replay.log"; then
            reason=IMAGE_PIN_INVALID
        fi
        echo "C11_HOSTED_WORKER_CASE_FAILED reviewed-opg $reason"
        if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
            printf '### Reviewed OPG history\n- Expected: original callback once and preserved canonical rows.\n- Actual: %s.\n- Last successful stage: exact artifact and pinned inputs selected.\n' "$reason" >>"$GITHUB_STEP_SUMMARY"
        fi
        return 1
    }
    echo 'C11_REVIEWED_OLD_CORRECTIONS_AND_ORIGINAL_STRATEGY_PASS'
}
mixed() {
    case "$1" in mixed-blank|mixed-unusable|mixed-retained-blank|mixed-advanced|mixed-retained-thin-classifier|mixed-advanced-direct-conflict|mixed-adaptive-partial) ;; *) exit 64;; esac
    if sh "$d/native_history_scheduler/run_jct_worker_review.sh" "$image" "$out/fixture/jct"         "$out/fixture/stopped-paper-only.tgz" "$out/mixed" no "$1" >"$out/mixed.log" 2>&1; then
        if python3 -I -B - "$out/mixed.log" "${1#mixed-}" <<'PY_MIXED'
import json
from pathlib import Path
import sys
events=[]
for line in Path(sys.argv[1]).read_text(errors='replace').splitlines():
    if not line.startswith('{"status": "C11_FINAL_MIXED_PACKAGED_PASS"'):
        continue
    events.append(json.loads(line))
assert len(events)==1, 'C11_MIXED_RESULT_COUNT'
e,=events
assert e['variant']==sys.argv[2]
if e['variant'] in ('advanced','advanced-direct-conflict'):
    assert e['generation'] in (7,8) and e['historical_requests']==0 and e['old_advanced_archived'] is True
else:
    assert e['generation']==(7 if e['variant'] in ('retained-blank','retained-thin-classifier') else 8)
assert e['callback_count']==e['read_count']==1
assert e['original_status'] in ('NO_SIGNAL','NW15_PRIMARY_SIGNAL') and e['rpd'] in ('PASS','VETO')
print('C11_FINAL_MIXED_PACKAGED_PASS',e['variant'],e['original_status'],e['rpd'])
PY_MIXED
        then
            if [ "$1" = mixed-adaptive-partial ]; then
                grep -Ex 'C11_ADAPTIVE_AUTONOMOUS_HISTORY_TO_ORIGINAL_DECISION [1-9][0-9]*' "$out/mixed.log" || return 1
            fi
            if [ "$1" = mixed-retained-blank ]; then
                grep -Ex 'C11_JCT_TYPED_SOURCE_PRECEDENCE( [0-9]{1,9}){9}' "$out/mixed.log" || return 1
            fi
            return 0
        fi
    fi
    printf '%s\n' "C11_FINAL_MIXED_PACKAGED_FAIL $1"
    # Never expose fixture rows, user data, URLs, or database values. Print
    # only allowlisted code locations and assertion/exception classifications.
    python3 -I -B - "$out/mixed.log" "$1" <<'PY_MIXED_FAILURE' | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
from pathlib import Path
import json
import re
import sys
rows=Path(sys.argv[1]).read_text(errors='replace').splitlines()
typed_note=[r for r in rows if re.fullmatch(r'C11_JCT_TYPED_SOURCE_PRECEDENCE( [0-9]{1,9}){9}',r)]
if typed_note:
    print('- Typed source chronology: '+typed_note[-1])
where=re.compile(r'^  File "(?:/fixture-driver/|/opt/c11_owned_modules/)([a-z0-9_]+\.py)", line ([0-9]{1,5}), in [A-Za-z_<>]+$')
error=re.compile(r'^([a-zA-Z_.]*(?:Error|Exception|Refused|Hold))(?::|$)')
known=re.compile(r'\bC11_[A-Z0-9_]{5,80}\b')
stage=re.compile(r'^C11_MIXED_STAGE [A-Z_0-9]{4,50}$')
loc=[f'{m[1]}:{m[2]}' for l in rows if (m:=where.fullmatch(l))]
why=[(m[1],known.findall(l)) for l in rows if (m:=error.match(l))]
marks=[l for l in rows if stage.fullmatch(l)]
print('### Combined original Worker replay: '+sys.argv[2])
if sys.argv[2]=='mixed-advanced-direct-conflict':
    print('- Expected: preserve the original historical direct candle; original strategy reads the verified 1m alternative once.')
    if any(l.startswith('C11_RETAINED_DIRECT_OVERLAP_WRITE_CONFLICT ') for l in rows):
        print('- First confirmed failure: a conflicting cached 15m is still rolling back verified state before strategy delivery.')
else:
    print('- Expected: one original decision and canonical read after a real missing minute is resolved and the same-close roster changes.')
diag={}
for line in rows:
    if line.startswith('C11_MIXED_DIAGNOSTICS '):
        try: diag=json.loads(line.split(' ',1)[1])
        except ValueError: pass
safe={}
for key in ('generation','age_ms','covers','warm_scopes','terminal_rows','history_requests','callback_count','read_count'):
    val=diag.get(key)
    if type(val) is int and 0<=val<=1000000:safe[key]=val
for key in ('proof','slot','minute'):
    val=diag.get(key)
    if type(val) is str and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{1,80}',val):safe[key]=val
if type(diag.get('minute_pending')) is bool:safe['minute_pending']=diag['minute_pending']
if type(diag.get('statuses')) is list:
    safe['statuses']=[x for x in diag['statuses'] if type(x) is str and
                      re.fullmatch(r'[A-Z][A-Z0-9_]{1,80}',x)][:16]
print('- Actual: '+(json.dumps(safe,sort_keys=True) if safe else 'no complete combined receipt.'))
print('- Last successful stage: '+(marks[-1].split(' ',1)[1] if marks else 'fixture driver or image setup'))
if why:
    kind, codes=why[-1]
    print('- First available diagnosed error: '+kind+' at '+(loc[-1] if loc else 'driver/setup')
          + (' ('+', '.join(codes)+')' if codes else ''))
else:
    print('- First available diagnosed error: no Python error signature; check mounted inputs or driver startup.')
PY_MIXED_FAILURE
    return 1
}
cold() {
    remote=no
    prepared=no
    no_listing=no
    background=no
    pinned_no_discovery=no
    archive_outage=no
    on_demand=no
    case "$1" in
        background-blank) mode=yes; cached=yes; background=yes;;
        unseeded-on-demand) mode=early-roster-return; cached=no; on_demand=yes;;
        archive-source-outage) mode=early-roster-return; cached=no; archive_outage=yes;;
        prepared-blank) mode=yes; cached=yes; prepared=yes;;
        prepared-stale) mode=auto-stale; cached=yes; prepared=yes;;
        prepared-return) mode=early-roster-return; cached=yes; prepared=yes;;
        cached-blank) mode=early-roster-return; cached=yes;;
        cached-stale) mode=auto-stale; cached=yes;;
        pinned-remote-blank) mode=early-roster-return; cached=no; remote=yes;;
        pinned-remote-no-listing) mode=early-roster-return; cached=no; remote=yes; pinned_no_discovery=yes;;
        pinned-remote-stale) mode=auto-stale; cached=no; remote=yes;;
        *) mode=$1; cached=no;;
    esac
    if C11_REPLAY_ON_DEMAND="$on_demand" C11_REPLAY_ARCHIVE_OUTAGE="$archive_outage" C11_REPLAY_PINNED_REMOTE="$remote" C11_REPLAY_PINNED_WITHOUT_DISCOVERY="$pinned_no_discovery" C11_REPLAY_VERIFIED_RAW_CACHE="$cached" C11_REPLAY_PREPARED_CHECKPOINT="$prepared" C11_REPLAY_NO_LISTING_ORIGIN="$no_listing" C11_REPLAY_BACKGROUND_REVIEWED="$background" sh "$d/native_history_scheduler/run_jct_worker_review.sh" "$image" "$out/fixture/jct" \
        "$out/fixture/stopped-paper-only.tgz" "$out/$mode" no "$mode" >"$out/$mode.log" 2>&1; then
        if python3 -I -B "$d/verify-replay.py" "$mode" "$out/$mode.log" "$cached" "$remote" "$prepared" "$no_listing" "$background" "$pinned_no_discovery" "$archive_outage" "$on_demand"; then
            return 0
        fi
    fi
    # CI jobs are public; do not print raw fixture diagnostics or archive rows.
    echo "C11_HOSTED_WORKER_CASE_FAILED $mode"
    python3 -I -B - "$out/$mode.log" <<'PY_COLD_FAILURE' | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
from pathlib import Path
import re,sys
rows=Path(sys.argv[1]).read_text(errors='replace').splitlines()
places=re.compile(r'^  File "(?:/fixture-driver/|/opt/c11_owned_modules/|/opt/c11_worker/)([a-z0-9_]+\.py)", line ([0-9]{1,5}), in [A-Za-z_<>]+$')
types=re.compile(r'^([A-Za-z_.]*(?:Error|Exception|Refused|Hold))(?::|$)')
codes=re.compile(r'\b(?:C11|JCT|UNWITNESSED)_[A-Z0-9_]{4,80}\b')
trace=[]
failure=[]
for line in rows:
    if m:=places.fullmatch(line):
        trace.append(f'{m[1]}:{m[2]}')
    if m:=types.match(line):
        failure.append((m[1],codes.findall(line)))
if failure:
    name,markers=failure[-1]
    print('- Worker replay stopped: '+name+' at '+(trace[-1] if trace else 'driver/setup')
          +(' ('+', '.join(markers[:6])+')' if markers else ''))
else:
    print('- Worker replay stopped before a safe exception or a terminal receipt was available.')
PY_COLD_FAILURE
    if grep -q 'C11_REPLAY_FIXTURE_NOT_READABLE' "$out/$mode.log"; then
        echo "C11_REPLAY_FIXTURE_NOT_READABLE $mode"
    elif grep -q 'Permission denied' "$out/$mode.log"; then
        echo "C11_REPLAY_PERMISSION_ERROR $mode"
    elif grep -q 'docker: ' "$out/$mode.log"; then
        echo "C11_REPLAY_DOCKER_START_ERROR $mode"
    else
        python3 -I -B "$d/verify-replay.py" "$mode" "$out/$mode.log" "$cached" "$remote" "$prepared" "$no_listing" "$background" "$pinned_no_discovery" "$archive_outage" "$on_demand" || true
    fi
    return 1
}
oct_night_historical() {
    log="$out/oct-night.log"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/test_night_archived_decision.py,dst=/night-test.py,readonly" \
        --mount "type=bind,src=$d/fixtures/night-oct-causal.json,dst=/night-public.json,readonly" \
        --mount "type=bind,src=$d/../release_regressions/october_source_coverage,dst=/oct-source-tools,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys,unittest
from pathlib import Path
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports","/opt/c11_worker/strategy"]
import C11NativePaperCandidate
assert Path(C11NativePaperCandidate.__file__).is_relative_to("/opt/c11_worker/strategy")
suite=unittest.defaultTestLoader.discover("/oct-source-tools")
assert unittest.TextTestRunner().run(suite).wasSuccessful()
sys.argv=["/night-test.py","/night-public.json"]
runpy.run_path(sys.argv[0],run_name="__main__")' >"$log" 2>&1; then
        actual="$(grep -E 'AssertionError: C11_OCT_NIGHT_' "$log" | tail -1)"
        printf '%s\n' '### Archived NIGHT entry decisions' \
          '- Step: actual packaged Freqtrade callback with pinned October OHLCV and OI inputs.' \
          '- Cases: same-symbol flat VETO 17:45, flat KEEP 18:45, and unavailable/future minute controls.' \
          '- Expected: exact original strategy rejection or one native allow receipt, never a receipt from missing/future input.' \
          "- Actual / first confirmed reason: ${actual:-runner or import stopped before an assertion; see case log}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        cat "$log"
        return 1
    fi
    cat "$log"
    grep -F 'C11_OCT_NIGHT_ARCHIVE_DECISION flat_veto ' "$log"
    grep -F 'C11_OCT_NIGHT_ARCHIVE_DECISION flat_keep ' "$log"
    grep -Fx 'C11_OCT_NIGHT_MISSING_AND_FUTURE_MINUTES_STAY_UNKNOWN' "$log"
}
oct_night_native_settlement() {
    log="$out/oct-night-settlement.log"
    if ! docker run --rm --pull never --network none --read-only --cap-drop ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,noexec \
        --mount "type=bind,src=$d/test_night_native_settlement.py,dst=/night-test/settlement.py,readonly" \
        --mount "type=bind,src=$d/test_night_archived_decision.py,dst=/night-test/test_night_archived_decision.py,readonly" \
        --mount "type=bind,src=$d/fixtures/night-oct-causal.json,dst=/night-public.json,readonly" \
        --mount "type=bind,src=$d/fixtures/night-oct-paper-entry.json,dst=/night-entry.json,readonly" \
        --mount "type=bind,src=$d/verify_night_retained_public.py,dst=/night-test/verify_night_retained_public.py,readonly" \
        --mount "type=bind,src=$d/fixtures/night-oct-retained-1m.json,dst=/night-retained.json,readonly" \
        --mount "type=bind,src=$d/fixtures/night-oct-retained-source.json,dst=/night-retained-source.json,readonly" \
        --entrypoint python "$image" -B -c '
import runpy,sys
from pathlib import Path
sys.path[:0]=["/opt/c11_owned_modules","/night-test"]
import native_worker
assert Path(native_worker.__file__)==Path("/opt/c11_worker/native_worker.py")
sys.argv=["/night-test/settlement.py","/night-public.json","/night-entry.json","/night-retained-source.json","/night-retained.json"]
runpy.run_path(sys.argv[0],run_name="__main__")' >"$log" 2>&1; then
        actual="$(grep -E 'AssertionError:|OperationalException:|C11_NIGHT_' "$log" | tail -1)"
        printf '%s\n' '### NIGHT isolated native paper order' \
          '- Step: packaged original Freqtrade callback to SQLite trades and journal.' \
          '- Cases: unbound ATR source refusal first; archived ATR downstream control; real retained ATR reconstruction and historical 1m-open quote proxy.' \
          '- Expected: first candidate refused without an order; downstream case one actual simulated fill and exact persisted quantity/stake.' \
          "- Actual / first confirmed reason: ${actual:-runner/import without a stable decision; see fixture log}." \
          >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        cat "$log"
        return 1
    fi
    cat "$log"
    grep -F 'C11_NIGHT_REAL_ORDER_PATH_REJECTS_UNBOUND_ATR_ORIGIN ' "$log"
    grep -Fx 'C11_NIGHT_NATIVE_ATR_RECONSTRUCTED_BEFORE_ENTRY ATR_ER_KNOWN 1791024300000' "$log"
    grep -F 'C11_NIGHT_HISTORICAL_BAR_OPEN_PROXY_NATIVE_PAPER_FILL_PERSISTED ARCHIVED_ATR ' "$log"
    grep -F 'C11_NIGHT_HISTORICAL_BAR_OPEN_PROXY_NATIVE_PAPER_FILL_PERSISTED RECONSTRUCTED_ATR ' "$log"
}
case "$2" in package-entry)
    package_entry
    # Both suites consume the same read-only image but use separate test
    # databases and output directories. Require both regardless of order.
    (oct_night_historical; oct_night_native_settlement) >"$out/october-suite.log" 2>&1 &
    oct_pid=$!
    sh "$0" "$1-clean-handoff" warm-clean-restart "$3" >"$out/clean-handoff-suite.log" 2>&1 &
    handoff_pid=$!
    oct_rc=0
    handoff_rc=0
    wait "$oct_pid" || oct_rc=$?
    wait "$handoff_pid" || handoff_rc=$?
    cat "$out/october-suite.log" "$out/clean-handoff-suite.log"
    if [ "$oct_rc" -ne 0 ] || [ "$handoff_rc" -ne 0 ]; then
        printf '### Parallel packaged proof\n- Step: exact candidate package replay.\n- Cases: archived October and isolated warm ledger handoff.\n- Expected: both processes return 0.\n- Actual / first confirmed cause: October exit=%s and handoff exit=%s. Refer to the case-specific failure above.\n' \
          "$oct_rc" "$handoff_rc" >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
        exit 1
    fi
    echo C11_PACKAGE_PARALLEL_OCTOBER_AND_LEDGER_HANDOFF_PASS
    ;;
    standing-handoff)
        package_entry
        standing_handoff
        printf '%s\n' C11_STANDING_HANDOFF_EXACT_IMAGE_NO_HISTORICAL_REPLAY_PASS
        ;;
    warm-missing-analysis)
        warm "$@"
        sh "$0" "$1-renewed-custody" warm-renewed-custody "$3"
        sh "$0" "$1-renewed-custody-held" warm-renewed-custody-held "$3"
        ;;
    cached-stale)
        cold "$2"
        if [ -n "${C11_ARCHIVED_MARKET_SHA:-}" ]; then
            test "$C11_ARCHIVED_MARKET_SHA" = "$effective_merge"
        else
            sh "$d/run-october-primary-day-zero.sh" "$3" "$out/october-day-zero" "$image"
        fi
        ;;
    warm|warm-clean-restart|warm-renewed-custody|warm-renewed-custody-held|warm-primary-renewal-race|warm-unicode|warm-ready-basis|warm-terminal-gap|warm-divergent-fallback|warm-mixed-history-pressure) warm "$@";; reviewed-opg) reviewed_opg;; mixed-blank|mixed-unusable|mixed-retained-blank|mixed-advanced|mixed-retained-thin-classifier|mixed-advanced-direct-conflict|mixed-adaptive-partial) mixed "$2";; *) cold "$2";; esac

# Cross-symbol-independent NW15 diagnostics, each with all sixteen days.
# Keep existing gate tests above; normal case failure remains terminal.
nov_partition=
case "$2" in
    cached-blank) nov_partition=0;;
    pinned-remote-stale) nov_partition=1;;
    auto-stale) nov_partition=2;;
    prepared-return) nov_partition=3;;
    early-roster-return) nov_partition=4;;
    mixed-blank) nov_partition=5;;
    mixed-unusable) nov_partition=6;;
    warm-terminal-gap) nov_partition=7;;
esac
if [ -n "$nov_partition" ] && [ -n "${C11_ARCHIVED_MARKET_SHA:-}" ]; then
    test "$C11_ARCHIVED_MARKET_SHA" = "$effective_merge"
    if [ -n "${C11_FRESH_MODELED_SHA:-}" ]; then
        test "$C11_FRESH_MODELED_SHA" = "$effective_merge"
        test -n "${C11_FRESH_MODELED_RECEIPTS:-}"
        log="$out/fresh-modeled-readback.log"
        if ! sh "$d/run-nov-sixteen-day-modeled-routes.sh" "$3" "$out/november-modeled-routes" "$effective_merge" "$nov_partition" >"$log" 2>&1; then
            cat "$log"
            exit 1
        fi
        cat "$log"
        python3 -I -B "$d/c11_fresh_modeled_receipt.py" write "$effective_merge" "$log" "$C11_FRESH_MODELED_RECEIPTS" "$nov_partition" "$image" "${GITHUB_RUN_ATTEMPT:?expected exact attempt}"
        echo "C11_ARCHIVED_NOVEMBER_PRIMARY_ONLY_REBOUND $nov_partition"
    else
        echo "C11_ARCHIVED_NOVEMBER_EVIDENCE_REBOUND $nov_partition"
    fi
elif [ -n "$nov_partition" ]; then
    sh "$d/run-nov-sixteen-day-primary.sh" "$3" "$out/november-continuous" "$effective_merge" "$nov_partition" &
    primary_pid=$!
    sh "$d/run-nov-sixteen-day-modeled-routes.sh" "$3" "$out/november-modeled-routes" "$effective_merge" "$nov_partition" &
    route_pid=$!
    primary_rc=0
    route_rc=0
    wait "$primary_pid" || primary_rc=$?
    wait "$route_pid" || route_rc=$?
    test "$primary_rc" = 0 && test "$route_rc" = 0
fi
