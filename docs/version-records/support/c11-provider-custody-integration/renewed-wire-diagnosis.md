# C11 occupied renewal extra request diagnostic

## 基於哪一版
90ea7540578bb2a554b07b9df392fd533aa2462e

## 改了什麼
Expose only the synthetic case's count of additional requests after renewed
publication and counts for 1m, 5m and 15m, never request URLs or input rows.
No production code or assertion is changed and nothing removed.

## 解決了什麼
At exact sibling 41b4971, hosted job 142510981542 failed
C11_CUSTODY_RENEWED_WIRE_NOT_ZERO after the original callback assertion.
The test now differentiates a raw patch from a wide fallback when the
failure reproduces.

## 尚未解決或未驗證
The cause and runtime repair are not established.

## 保留項目與驗證
Keep the true held-peer gate, exact original callback, zero extra wire and
native persistence conditions. The existing arm64 occupied custody case
exercises the diagnostic path on failure. No skipped required check.
