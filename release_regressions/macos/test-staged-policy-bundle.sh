#!/bin/sh
set -eu
case $# in
    0) archive='' ;;
    2) test "$1" = --archive; archive=$2; test ! -e "$archive"; test ! -L "$archive" ;;
    *) exit 2 ;;
esac
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/c11-policy-stage.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
app="$tmp/PaperRelease.app"
/usr/bin/python3 -I -B "$here/stage-policy-bundle.py" "$app"
if [ -n "$archive" ]; then
    # Exercise the actual exported bytes through an independent extraction.
    /usr/bin/tar -czf "$tmp/staged.tar.gz" -C "$tmp" PaperRelease.app
    mkdir "$tmp/unpacked"
    /usr/bin/tar -xzf "$tmp/staged.tar.gz" -C "$tmp/unpacked"
    app="$tmp/unpacked/PaperRelease.app"
fi
test -x "$app/Contents/MacOS/paper-release-policy"
register="$app/Contents/MacOS/register-paper-service"
if ! test -x "$register"; then
    echo 'C11_MAC_REGISTRATION_ENTRY_MISSING: candidate lacks the one-time ServiceManagement entry' >&2
    exit 1
fi
# Neither invocation against the unsigned staging app can reach ServiceManagement.
for op in --status --register; do
    if "$register" "$op" >"$tmp/status" 2>"$tmp/error"; then exit 1; fi
    grep -qx C11_MAC_PAPER_REGISTRATION_UNTRUSTED_PACKAGE "$tmp/error"
    test ! -s "$tmp/status"
done

test -x "$app/Contents/MacOS/verify-pinned-signature"
signer="$app/Contents/MacOS/sign-current-policy"
if ! test -x "$signer"; then
    echo 'C11_MAC_PACKAGED_SIGNER_MISSING: expected executable in candidate bundle; actual not found' >&2
    exit 1
fi
"$signer" --self-test
if printf '%s' '{}' | "$signer"; then
    echo 'C11_MAC_PACKAGED_SIGNER_UNEXPECTED_AUTHORIZATION' >&2
    exit 1
fi
test -f "$app/Contents/Resources/paper-policy.pyz"
# Exercise the packaged parser, not just the checkout copy. These are public
# fixture values only; do not create an enrollment or open a real keychain.
/usr/bin/python3 -I -S -B - "$app/Contents/Resources/paper-policy.pyz" <<'PY_PACKAGED'
import sys
sys.path.insert(0, sys.argv[1])
from launcher_policy_relay import frame
from mac_policy_boot import parse_enrollment

case = dict(schema="C11_MAC_PAPER_ENROLLMENT_V1", client_uid=501,
            release_pin="a"*64, policy_pin="04"+"b"*128,
            verifier_sha256="c"*64, signer_sha256="d"*64)
assert parse_enrollment(frame(case)) == case
try:
    parse_enrollment(frame(dict(case, policy_pin="b"*64)))
except PermissionError:
    print("C11_MAC_PACKAGED_SIGNER_FORMAT_MATCH")
else:
    raise SystemExit("C11_MAC_PACKAGED_SIGNER_FORMAT: owner P-256 required; incompatible Ed25519 accepted")
PY_PACKAGED
# Syntax and actual entry verified without accepting any enrollment or ticket.
"$app/Contents/MacOS/paper-release-policy" --inspect | grep -qx 'C11_MAC_POLICY_BOOTSTRAP_PACKAGED_NOT_ENROLLED'
if "$app/Contents/MacOS/paper-release-policy" --fixture-ticket; then exit 1; fi
if "$app/Contents/MacOS/paper-release-policy" --probe-connection; then exit 1; fi
printf '\n' >> "$app/Contents/Resources/paper-policy.pyz"
if "$app/Contents/MacOS/paper-release-policy" --inspect; then exit 1; fi
echo 'C11_MAC_POLICY_BUNDLE_REFUSES_ALTERED_PAYLOAD'
if [ -n "$archive" ]; then
    # The tampered extraction is disposable; never export it as the candidate.
    (set -C; cat "$tmp/staged.tar.gz" > "$archive")
    echo 'C11_TESTED_MAC_STAGING_ARTIFACT_UNSIGNED_NOT_ENROLLED'
fi
