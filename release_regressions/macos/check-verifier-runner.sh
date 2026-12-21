#!/bin/sh
set -eu
if [ "$#" -ne 4 ] || [ "$1" != Darwin ] || [ "$2" != arm64 ]; then
  echo C11_NATIVE_MAC_RUNNER_NOT_DARWIN_ARM64 >&2
  exit 1
fi
if ! printf '%s\n' "$3" | grep -Eq '^[a-f0-9]{40}$' || [ "$3" != "$4" ]; then
  echo C11_NATIVE_MAC_RUNNER_CHECKOUT_MISMATCH >&2
  exit 1
fi
printf 'C11_NATIVE_MAC_RUNNER_VERIFIED %s\n' "$3"
