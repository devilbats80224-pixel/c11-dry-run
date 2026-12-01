# Renewed-scope staged native-minute handoff (known-red acceptance)

## 基於哪一版
3c1b4a71c9e52ade2036f7fe14cce49fd8a8a6fb

#114 preserves protected data custody and pinned hosted fixtures.

## 改了什麼
Extends the existing required ARM packaged custody test with an explicitly known-red owner handoff acceptance. The synthetic replay uses actual queue budget accounting, original scope reconstruction and the original revisit entrypoint; no production source changes.

## 解決了什麼
First failure identified: a validated, independently persisted closing-quarter source survives rollover and the new candidate is current, but saturation correctly denies a fresh request. The original warm implementation cannot discover a selected scope in the wire-owned cover map and therefore refuses before any data-only preparation.

## 尚未解決或未驗證
The staged record is not accepted by the new scope yet. No callback, canonical RPD/ATR readiness, result, or orders were obtained. A correct repair needs a separate fresh data-only authority, existing as-of state and genuine source evidence; it must not insert a fake wire-owned receipt or bypass canonical data conflict handling.

## 保留項目與驗證
The protected custody positive and seven denial cases still run first. No request was emitted or charged by the fresh fixture, no old lease reused, no private snapshot used, and no static production policy or quotas changed. Do not merge this known-red branch.
