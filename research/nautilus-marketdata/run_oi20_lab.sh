#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo 'Usage: PYTHON=.venv/bin/python bash run_oi20_lab.sh VERIFIED_PUBLICATION_VOLUME [seconds]' >&2
  exit 2
fi
volume="$1"
[[ "$volume" =~ ^[a-zA-Z0-9_.-]+$ ]]
docker volume inspect "$volume" >/dev/null
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
image=sha256:9bf8241734b241667cc877f4aa9196f2d96b84420476455dacad802dff1e6035
docker run --rm --pull never --read-only --cap-drop ALL --security-opt=no-new-privileges \
  --user 1000:2000 --mount "type=volume,src=$volume,dst=/research-publication,readonly" \
  --mount "type=bind,src=$root/oi20_c11_reader.py,dst=/research-reader.py,readonly" \
  --entrypoint python "$image" -I -B /research-reader.py "${2:-105}" |
  "${PYTHON:-python3}" -B "$root/oi20_live.py"
