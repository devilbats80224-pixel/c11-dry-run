# November 1 POWR archived native primary

## 基於哪一版
69acd9271650f83c080237cb158ce157c262b4fb
Exact checked #92 AKE/Q native-paper branch. POWR remains independent of RSR/RED and BLESS.

## 改了什麼
Adds eight fixed SHA-256 pins and verifies their corresponding official Binance Data Vision files. The test reads continuous closed 1m input (October 28–November 1 up to the case), rebuilds the original retained prefix, and closes its native terminal RPD with November 1 official 5m candles. Added GitHub Actions execution and a first confirmed failure summary. No production logic, strategy thresholds, runtime configuration or ledger changes.

## 解決了什麼
Proves the original archived POWRUSDT attempt at 2026-11-01 15:45 Asia/Taipei (07:45 UTC, `1793519100000`) can be derived from causal public data. The last 1m closed price is 0.06264, RPD is PASS, and the original NW15 calculation generates a signal. The original entry-trend callback marks `enter_long=1` and `enter_tag=c11_primary` on the 1m-derived frame.

## 尚未解決或未驗證
Still unproven here: full ranked universe, captured real-publication receipt, competing decisions, native sizing, order/fill and position continuation, month-level parity, and Mac Dry Run acceptance. No merge or deployment.

## 保留項目與驗證
Retains the original five-minute visibility convention. Only the 07:40 UTC USD OI points on October 31 and November 1 are used, 1,192,863.4992924 versus 3,276,878.98307. Removing the required current point must not substitute a later metric. The [official Binance announcement](https://www.binance.com/kk-KZ/support/announcement/detail/c40a1707de63466f9aa14fd046c75e81) and archived November source receipt agree on POWRUSDT USDⓈ-M perpetual launch UTC 2023-10-27 02:30 (`1698373800000`).
