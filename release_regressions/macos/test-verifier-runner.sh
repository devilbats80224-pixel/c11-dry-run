#!/bin/sh
set -eu
gate=$1
exact=0123456789abcdef0123456789abcdef01234567
for case in 'Linux arm64' 'Darwin x86_64'; do
  set -- $case
  if sh "$gate" "$1" "$2" "$exact" "$exact"; then exit 1; fi
done
if sh "$gate" Darwin arm64 "$exact" ffffffffffffffffffffffffffffffffffffffff; then exit 1; fi
if sh "$gate" Darwin arm64 invalid invalid; then exit 1; fi
test "$(sh "$gate" Darwin arm64 "$exact" "$exact")" = "C11_NATIVE_MAC_RUNNER_VERIFIED $exact"
