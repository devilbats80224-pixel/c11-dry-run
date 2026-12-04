#!/bin/sh
# Exercise a doc-only candidate under current protected main, without creating a ref.
set -eu
test "$#" = 0
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
base=$(gh api repos/devilbats80224-pixel/c11-dry-run/branches/main --jq .commit.sha)
printf '%s\n' "$base" | grep -Eq '^[0-9a-f]{40}$'
tmp=$(mktemp -d "${RUNNER_TEMP:-/tmp}/c11-doc-proof-shadow.XXXXXX")
export GIT_INDEX_FILE="$tmp/index"
git read-tree "$base"
note=docs/version-records/doc-fast-shadow-probe.md
blob=$(printf '%s\n' '# C11 fast path fixture' '## 基於哪一版' "$base" \
  '## 改了什麼' '新增隔離的快速驗證文件樣本' \
  '## 解決了什麼' '確認純文件只比對之前驗過的原碼' \
  '## 尚未解決或未驗證' '本文件不部署任何執行器或服務' \
  '## 保留項目與驗證' '不可自動合併、改策略或取得交易權限' | git hash-object -w --stdin)
GIT_AUTHOR_NAME='C11 CI sandbox' GIT_AUTHOR_EMAIL='actions@users.noreply.github.com'
GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
export GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
git update-index --add --cacheinfo "100644,$blob,$note"
docs=$(printf '%s\n' 'scratch doc-only proof; no remote ref' | git commit-tree "$(git write-tree)" -p "$base")
non_doc=$(printf 'pass\n' | git hash-object -w --stdin)
git update-index --add --cacheinfo "100644,$non_doc,hosted_worker/source/c11_worker/fast-shadow-must-refuse.py"
changed=$(printf '%s\n' 'scratch code-change refusal; no remote ref' | git commit-tree "$(git write-tree)" -p "$base")
unset GIT_INDEX_FILE
if python3 -I -B hosted_worker/c11_doc_fast_proof.py "$base" "$changed" >"$tmp/negative.json"; then
    echo 'C11_DOC_SHADOW_UNSAFE_CODE_ACCEPTED' >&2
    exit 1
fi
jq -e '.state=="FULL_CHECKS_REQUIRED" and .reason=="C11_DOC_FAST_ONLY_ONE_NEW_VERSION_NOTE"' "$tmp/negative.json" >/dev/null
if ! python3 -I -B hosted_worker/c11_doc_fast_proof.py "$base" "$docs" >"$tmp/doc.json"; then
    cat "$tmp/doc.json"
    printf '%s\n' '### C11 文件快檢仍需原有流程' \
        '- 步驟：以本次 GitHub runner 查回正式主線驗收證據。' \
        '- 預期：同一受保護提交、必要檢查、精確受測 Git tree。' \
        '- 實際及首個可確認原因：' >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    cat "$tmp/doc.json" >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 2
fi
jq -e '.state=="C11_DOC_ONLY_VERIFIED_BASELINE_NO_HEAVY_RERUN" and .activation_authorized==false' "$tmp/doc.json" >/dev/null
cat "$tmp/doc.json"
