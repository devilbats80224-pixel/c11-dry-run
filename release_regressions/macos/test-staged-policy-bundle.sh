#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/c11-policy-stage.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
app="$tmp/PaperRelease.app"
/usr/bin/python3 -I -B "$here/stage-policy-bundle.py" "$app"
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
# Syntax and actual entry verified without accepting any enrollment or ticket.
"$app/Contents/MacOS/paper-release-policy" --inspect | grep -qx 'C11_MAC_POLICY_BOOTSTRAP_PACKAGED_NOT_ENROLLED'
if "$app/Contents/MacOS/paper-release-policy" --fixture-ticket; then exit 1; fi
if "$app/Contents/MacOS/paper-release-policy" --probe-connection; then exit 1; fi
printf '\n' >> "$app/Contents/Resources/paper-policy.pyz"
if "$app/Contents/MacOS/paper-release-policy" --inspect; then exit 1; fi
echo 'C11_MAC_POLICY_BUNDLE_REFUSES_ALTERED_PAYLOAD'
