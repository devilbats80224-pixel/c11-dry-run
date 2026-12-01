# Provider-response-only market data admission

## 基於哪一版
d966bc3c6a21483ec49f0309a3501a667656f680

Exact #125 head before shared meter changes.

## 改了什麼
Shared direct, typed, recovery and native triad candle routes no longer turn missing/stale headers, unknown incumbents, or accumulated weight estimates into provider refusals. OI keeps separate rolling request accounting without denying request 1001 locally. Existing structured current-scope and claim checks remain. Verified 429 and 418 with Retry-After are kept, including race at the last pre-wire claim.

## 解決了什麼
First baseline refusal proven: a structurally valid original market request has no weight header before its first public response, so the local meter rejects it before any provider throttle is observed.

## 尚未解決或未驗證
Hosted candidate validation pending. Separate gap: legacy isolated child history IPC surfaces 429/418 but currently does not forward Retry-After and applies a fixed 60-second value in its owner wrappers. This branch does not change those IPC schemas or claim authentic child Retry-After. No real market or active runtime conclusions.

## 保留項目與驗證
Tests keep shared debit accounting, original scope and clock checks, typed route identity separation, provider Retry-After and unverified response rejection. Previous tests asserted rejection at an estimated weight ceiling or on missing telemetry; the latest requested behavior preserves telemetry but uses an exact 429/418 as the refusal trigger. Inherited warm quota-pressure tests now inject an authenticated mock 429; existing no-wire, valid current rank and native callback assertions stay active. No keys or orders.
