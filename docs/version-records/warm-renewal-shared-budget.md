# Durable close reauthorization under renewed shared venue budget

## 基於哪一版
49624d3515f7d9f322d7f334a65317856819588b
Exact original #82 checked source. This is a separate warm test and does not change BLESS/MANTRA bootstrap, current deployment, shared capacity or old authority.

## 改了什麼
Adds an independent +31.462s check inside the existing required warm-missing-analysis GitHub ARM64 shard exercising the actual Freqtrade analysis and callback under a fresh current generation and a saturated original shared rate meter. Requires durable original quarters/minute and original RPD identity to stay exactly the same; rejects wrong pair, wrong close, missing durable readiness proof and unreconciled protection; proves one delivery and zero new physical requests in each reconstruction.

## 解決了什麼
Distinguishes the existing post-durable renewal race from the additional use of a fresh publisher authority while renewed acquisition cannot reserve IP capacity. The already-persisted test input can be evaluated, not re-fetched, without reusing the previous authority or relaxing any rate control.

## 尚未解決或未驗證
The observed 05:45 BERA-type case had validated owner-visible transport but no terminal candle or committed strategy proof as of +60 seconds; it cannot use this read-only path. CKB had terminal 1m but incomplete 5m/15m readiness. Neither missing-data case is claimed fixed by the positive regression. The suggested follow-up is prospective exact-source data custody before fencing, then independent fresh-scope protection, not reusing an expired ticket. No live callback, fill, restart, merge or deploy is claimed.

## 保留項目與驗證
Keeps immutable fixture data, existing warm race/regressions, validated sources, original native callback/decision, protection and official shared rate ceiling. Existing live/request and fatal guards remain unchanged.
