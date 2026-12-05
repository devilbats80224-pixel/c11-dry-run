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
# Check the interpreter selected by the real Swift entry on the packaged zip.
if ! /usr/bin/python3 -I -S -B - "$app/Contents/Resources/paper-policy.pyz" <<'PYMAC'
import sys
sys.path.insert(0, sys.argv[1])
from mac_protected_issuer_entry import issue_from_installed_proof
assert callable(issue_from_installed_proof)
print("C11_MAC_SYSTEM_PYTHON_PACKAGED_ISSUER_IMPORT_PASS")
PYMAC
then
    echo 'C11_MAC_SYSTEM_PYTHON_ISSUER_IMPORT_FAILED: expected issuer import from exact staged package; see first missing dependency above' >&2
    exit 1
fi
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
from mac_admin_registration import PROGRAM, register_installed

case = dict(schema="C11_MAC_PAPER_ENROLLMENT_V1", client_uid=501,
            release_pin="a"*64,
            policy_pin=("046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296"
                        "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5"),
            verifier_sha256="c"*64, signer_sha256="d"*64)
assert parse_enrollment(frame(case)) == case
assert PROGRAM.startswith("/Library/Application Support/Pokadot/PaperRelease.app/")
assert __import__("os").geteuid() != 0
try:
    register_installed()
except PermissionError as exc:
    assert str(exc) == "C11_MAC_ADMIN_TRUST_NOT_READY"
else:
    raise AssertionError("unenrolled packaged registration was accepted")

for field, bad_pin in (("policy_pin", "b"*64), ("policy_pin", "04"+"b"*128),
                       ("policy_pin", "04"+"ff"*64), ("release_pin", "04"+"00"*64)):
    try:
        parse_enrollment(frame(dict(case, **{field: bad_pin})))
    except PermissionError:
        pass
    else:
        raise SystemExit(f"C11_MAC_PACKAGED_SIGNER_FORMAT: expected invalid {field} refused; actual accepted")
print("C11_MAC_PACKAGED_SIGNER_FORMAT_MATCH")
PY_PACKAGED
# Syntax and actual entry verified without accepting any enrollment or ticket.
"$app/Contents/MacOS/paper-release-policy" --inspect | grep -qx 'C11_MAC_POLICY_BOOTSTRAP_PACKAGED_NOT_ENROLLED'
if "$app/Contents/MacOS/paper-release-policy" --fixture-ticket; then exit 1; fi
if "$app/Contents/MacOS/paper-release-policy" --register-detached; then exit 1; fi
if "$app/Contents/MacOS/paper-release-policy" --probe-connection; then exit 1; fi
printf '\n' >> "$app/Contents/Resources/paper-policy.pyz"
if "$app/Contents/MacOS/paper-release-policy" --inspect; then exit 1; fi
echo 'C11_MAC_POLICY_BUNDLE_REFUSES_ALTERED_PAYLOAD'
if [ -n "$archive" ]; then
    # The tampered extraction is disposable; never export it as the candidate.
    (set -C; cat "$tmp/staged.tar.gz" > "$archive")
    echo 'C11_TESTED_MAC_STAGING_ARTIFACT_UNSIGNED_NOT_ENROLLED'
fi
