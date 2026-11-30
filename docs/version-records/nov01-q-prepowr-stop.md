# Q native holding prerequisite before POWR

## 基於哪一版
03d05be3adc7c4fd4e8a1a568411f597b54587d7
Exact RSR same-wallet branch with original Q trade already filled and held through the 10:00 Taipei clock. Does not include or depend on RED's independent branch.

## 改了什麼
Advance the same native Q Trade and its existing causal checkpoint one closed-minute at a time through Taipei 14:06 using fixed-checksum official Binance 1m and 1h input. Added native archived-stop timing, price and reference-only funding/fee accounting assertions to the required ARM64 package fixture. No production path changed.

## 解決了什麼
Makes a wrong or missing Q predecessor stop visible at the first divergence. The expected final public candle crosses the original .02968 hard floor; a witnessed crossing must not be written as a venue fill without execution evidence. Archived benchmark funding +5.044698402866767 and modeled net -89.00446660 are computed from the causal predecessor funding records and original modeled stop/fee, not forced into the native trade.

## 尚未解決或未驗證
Actual native stop order fill, slot release, and final wallet reconciliation are separate. Original benchmark after AKE, RSR closure, and Q closure: wallet 902.74470759 and available 852.77158759 before POWR 15:45, with RED alone still open. Before LA 20:15, POWR also closed in the original benchmark; 966.89705549 realized wallet and 916.92393549 available, with RED alone. This draft does not produce or assert those balances in native SQLite.

## 保留項目與驗證
Retains previously verified AKE, Q and RSR prior events. Store handoff remains the same isolated Freqtrade paper ledger and campaign, relying on original order custody and original stop logic. No ledger, live service or real order touched. The hosted test uses the same existing package and CI gates.
