#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/c11-native-verify.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
swiftc "$here/verify-pinned-signature.swift" -o "$tmp/verify"
# CryptoKit P-256 and RFC 8032 Ed25519 known-answer tests.
"$tmp/verify" --self-test
# Verify the actual stdin/exit-code transport, not only direct function calls.
pin=d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a
sig=e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b
printf '{"message":"","pin":"%s","signature":"%s"}' "$pin" "$sig" | "$tmp/verify"
if printf '{"message":"","message":"","pin":"%s","signature":"%s"}' "$pin" "$sig" | "$tmp/verify"; then exit 1; fi
# Stdin is bounded, shape is strict, and the program returns only a verdict.
printf '{"pin":"00","message":"61","signature":"00"}' | "$tmp/verify" && exit 1
if /usr/bin/head -c 25000 /dev/zero | "$tmp/verify"; then exit 1; fi
printf '%s\n' C11_MAC_PINNED_SIGNATURE_VERIFIED_WITHOUT_INSTALL
# Use the actual binary through shared receipt semantics, with no Python crypto.
swiftc "$here/sign-test-receipt.swift" -o "$tmp/fixture-sign"
python3 -I -B "$here/test-native-receipt.py" "$tmp/verify" "$tmp/fixture-sign"
(CDPATH='' cd -- "$here/.." && python3 -B -m unittest test_mac_policy_boot test_mac_admin_registration)

swiftc "$here/sign-current-policy.swift" -o "$tmp/sign-current-policy"
"$tmp/sign-current-policy" --self-test
if printf '%s' '{}' | "$tmp/sign-current-policy"; then exit 1; fi
printf '%s\n' C11_MAC_POLICY_SIGNER_REFUSES_UNENROLLED_INVOCATION

swiftc "$here/sign-independent-release.swift" -o "$tmp/sign-independent-release"
python3 -I -B "$here/test-independent-release-signer.py" "$tmp/sign-independent-release"
C11_NATIVE_RELEASE_REVIEW_TEST_BINARY="$tmp/sign-independent-release" python3 -I -B "$here/../test_independent_release_review.py"

# Offline/ephemeral only, intentionally excluded from the installed policy archive.
swiftc "$here/fresh-epoch-envelope.swift" -o "$tmp/fresh-epoch-envelope"
"$tmp/fresh-epoch-envelope" --self-test-isolated-signers
python3 -I -B "$here/test-fresh-epoch-envelope.py" "$tmp/fresh-epoch-envelope"
python3 -I -B "$here/test-fresh-policy-package.py" "$tmp/fresh-epoch-envelope" "$tmp/verify"


python3 -I -B "$here/../test_mac_enrollment_seal.py"

sh "$here/test-staged-policy-bundle.sh" "$@"

# Keychain lookups require the actual owner Mac. CI proves public pin validation
# using process-local keys only, and never creates an enrolled key.
swiftc "$here/read-enrollment-public-roles.swift" -o "$tmp/read-enrollment-public-roles"
"$tmp/read-enrollment-public-roles" --self-test
if "$tmp/read-enrollment-public-roles" --arbitrary-label 2>/dev/null; then
    echo "public role reader accepted a caller-supplied key selector" >&2
    exit 1
fi
