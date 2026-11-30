# November 1 POWR causal native trail before LA

## 基於哪一版
bcc5ac5fcbf48e67109ae6297b0bb89e0176e0f3
Exact checked #95 causal POWR native entry signal. Independent of #101/#102 native wallet and order sequence.

## 改了什麼
Adds official 1h archive pin and the original native Holding/ATR recurrence on causal public 1m, 5m, 1h and quantity inputs, starting from the independently documented historical entry 22,872 contracts at .06264, original .05889 hard floor, and .00001 tick. It creates no trade or order. The original archived trail is checked at the published 17:30 clock and as-of the eventual trigger minute.

## 解決了什麼
Derives .06490 archived trail; independently observes the prior candle low .06503 above it and the 17:32 Taipei completed candle opening .06511 and low .06478. The production native selector recognizes ORIGINAL_ARMED_TRAIL_INTRABAR for a controlled threshold quote, not for the above-floor control. The future 17:32 OHLC is never visible to the decision store before its close.

## 尚未解決或未驗證
No contemporaneous depth, intraminute execution timestamp, paper order, SQL settlement, or actual LA sizing is asserted. The native wallet accepting and later closing POWR remains a distinct combined acceptance step.

## 保留項目與驗證
Original margin 286.540416 U is 22,872 × .06264 / 5; no assumptions about additional capital. Funding source archived from Binance official endpoint, full source SHA-256 454c1370047fd40fdfdaec3e79ad49b37ce86b9aefe33e260b0633bf7a7477b3. Only 2026-11-01 08:00:00.003 UTC, rate -.00975809 and mark .06237, falls in the original holding interval. Original funding +13.9201753405176 U, modeled net +64.15234790 U, and accounting benchmark before LA totals 966.89705549 U realized and 916.92393549 U available after the continuing RED margin. No operational state or live credentials are used.
