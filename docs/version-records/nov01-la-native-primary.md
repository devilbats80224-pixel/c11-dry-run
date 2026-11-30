# November 1 LA archived native primary

## 基於哪一版
69acd9271650f83c080237cb158ce157c262b4fb
Exact checked #92 AKE/Q native-paper branch. LA is independent of POWR and RSR/RED.

## 改了什麼
Adds eight fixed SHA-256 pins and validates official Binance Data Vision files. The test rebuilds the retained prefix from continuous closed 1m data and computes the terminal RPD with official November 1 5m candles. Added GitHub Actions execution and a scoped failure summary. No production, configuration or strategy gate changes.

## 解決了什麼
Proves the original archived LAUSDT attempt at 2026-11-01 20:15 Asia/Taipei (12:15 UTC, `1793535300000`) is derivable from causal public data. Last 1m close 0.05793, RPD PASS, NW15_PRIMARY_SIGNAL; original entry-trend callback sets `enter_long=1` and `enter_tag=c11_primary` on the 1m-derived frame.

## 尚未解決或未驗證
Does not prove actual source-publication receipt, historical full ranked universe, wallet readiness, competing decisions, order sizing/fill or position continuation. No merge, deployment or operational state changes.

## 保留項目與驗證
Keeps the archived five-minute visibility convention. Official USD OI at 12:10 UTC was 2,320,765.42635 on October 31 and 3,588,823.809472 on November 1. Removing the required OI point must not substitute later data. The [Binance announcement](https://www.binance.com/en/support/announcement/detail/f123a26bb0ae488b9f94e2571b2976aa) and archived November source receipt agree on LAUSDT perpetual launch 2025-06-05 09:00 UTC (`1749114000000`).
