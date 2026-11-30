# Warm recovery integration: protected source custody and pinned CI transport

## 基於哪一版
f6f5130882eac045d80a147e562072d0b736b64d

(#112; parent #82 49624d3515f7d9f322d7f334a65317856819588b). Integrates #106 redirect handling and #109 exact-parent artifact transport at 416170c, and #110's shared-budget regression at 4caef93.

## 改了什麼
The required hosted build acquires and verifies the two pinned public replay bundles once, and downstream application checks load the build artifact with verified fixture SHA-256 and exact effective-merge identity. The required warm-missing-analysis case additionally checks current-scope protected delivery of already canonical data at rollover under exhausted shared budget. Adds no workflow changes and no duplicated version records.

## 解決了什麼
Removes redundant downstream downloads that failed with HTTP 618 before cases could execute. Combines restricted pre-fence data-only custody coverage inherited from #112 with the independent durable-input/fresh-authority budget pressure regression inherited from #110.

## 尚未解決或未驗證
No fresh-scope consumer for staged-only rows is added here. A BERA-style staged row does not yet reach strategy, and canonical warm recovery evidence must not be applied to data-only custody. A build must still obtain the pinned bytes, or fail with an explicit safe transport reason. No active deployment is implied.

## 保留項目與驗證
Retain runtime, strategy, protection and quota semantics, exact artifact/image/fixture binding, and offline containers. Logs expose no user or ledger data. No canonical candle, readiness, order or callback is manufactured by custody.
