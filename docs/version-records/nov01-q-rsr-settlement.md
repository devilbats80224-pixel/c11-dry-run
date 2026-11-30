# Q native old-stop settlement on the same RSR/RED wallet

## 基於哪一版
8fad6b3280b431eb94ec68f4d14f67d41ac9c91a
Exact #100, whose native RSR armed-trail exit follows the actual RED fill. Carries forward the independently verified #99 Q predecessor evidence as test-only inputs without changing either base branch.

## 改了什麼
Extend the same Q Trade's causal history before and after the RSR exit, from fixed official Binance 1m/1h/5m quantity archives. Assert the .02968 original stop is crossed by the historical minute without giving the native decision that minute's unclosed OHLC. Use an explicitly labeled historical-threshold bid proxy to call the original Freqtrade stop decision and native market sell. Require one SQL sell, historical fee/funding math, slot reconciliation, and the official reference total/free wallet.

## 解決了什麼
Executable regression for chronological RSR 12:42 and Q 14:06 Taipei closes in the same isolated native wallet. Tests the consequence important for POWR 15:45: RED alone remains, reference realized 902.74470759 U and free 852.77158759 U. This is expected behavior under the controlled historical proxy, not an observed exchange fill.

## 尚未解決或未驗證
No actual historical L2 depth or exact intraminute stop timestamp is available. No POWR/LA order, later position continuation, broad-window equivalence, or operational Mac switch is claimed.

## 保留項目與驗證
Retain the known archive Q stop, quantity, fees and five funding observations from archived official receipt SHA 45083f876b0ad26bc95ba5bf4af417e845372d693e653ba7bf51a9eb769ff78f. Existing #100 RSR check still runs. No production code, real trading, main, deployment or active ledger is modified.
