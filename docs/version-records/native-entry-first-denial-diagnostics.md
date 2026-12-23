# Native paper entry: bounded first-denial diagnostics

## 基於哪一版
ec214f7fe433c74c680ee2fdd5895427ca827db7

## 改了什麼
The existing order verdict, source/clock checks, strategy, sizing, risk, and fail-closed result are unchanged. The protected diagnostic sink may additionally report one allowlisted first cause for the same candidate and window after the existing order refusal. It accepts no free text and reports no private holding fields.

An incumbent binding mismatch remains a refusal. Only if this process has already verified a matching persisted aggregate may it classify a changed component group using bounded in-memory v1 fingerprints. A legacy or unobserved baseline is reported as unavailable. No fingerprints are emitted or persisted and no holding row is rewritten by this diagnostic. A diagnostic sink failure does not affect the decision.

## 解決了什麼
The existing generic denial no longer hides distinct receipt, rank, lease, or observed incumbent-binding causes. These diagnostics do not alter entry decisions.

## 尚未解決或未驗證
Prior receipts lack the detail needed to identify the original incident's precise failing condition. The candidate has not passed hosted ARM64 full history verification and is not deployed.

## 保留項目與驗證
The existing packaged production-sink fixture verifies the old terminal verdict and the new tightly scoped detail, with invalid payloads denied. The source fixture exercises the exact primary entry gate for stale receipt, missing/reranked/mismatched candidate, unchanged ratio threshold, expiry, and success.

Full history checks reuse the exact frozen public fixtures for October and all eight November primary and modeled partitions; the existing required gates remain in force.
