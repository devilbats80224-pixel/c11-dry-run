# Provider-response-only market data admission

## 基於哪一版
d966bc3c6a21483ec49f0309a3501a667656f680

Exact #125 head before shared meter changes.

## 改了什麼
Adds deterministic native and typed market-data acceptance tests to the existing ARM packaged shared-meter gate, including actual authenticated transport response handling and exact retry boundary.

## 解決了什麼
First baseline refusal proven: a structurally valid original market request has no weight header before its first public response, so the local meter rejects it before any provider throttle is observed.

## 尚未解決或未驗證
Known-red baseline commit. Provider-only admission implementation and subsequent hosted green still pending; no active runtime conclusions.

## 保留項目與驗證
Tests require shared debit accounting, original scope and clock checks, typed route identity separation, provider Retry-After and unverified response rejection. No keys or orders.
