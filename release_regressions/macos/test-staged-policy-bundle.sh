#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/c11-policy-stage.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
app="$tmp/PaperRelease.app"
/usr/bin/python3 -I -B "$here/stage-policy-bundle.py" "$app"
test -x "$app/Contents/MacOS/paper-release-policy"
test -x "$app/Contents/MacOS/verify-pinned-signature"
test -f "$app/Contents/Resources/paper-policy.pyz"
# Syntax and actual entry verified without accepting any enrollment or ticket.
"$app/Contents/MacOS/paper-release-policy" --inspect | grep -qx 'C11_MAC_POLICY_BOOTSTRAP_PACKAGED_NOT_ENROLLED'
if "$app/Contents/MacOS/paper-release-policy" --fixture-ticket; then exit 1; fi
printf '\n' >> "$app/Contents/Resources/paper-policy.pyz"
if "$app/Contents/MacOS/paper-release-policy" --inspect; then exit 1; fi
echo 'C11_MAC_POLICY_BUNDLE_REFUSES_ALTERED_PAYLOAD'
