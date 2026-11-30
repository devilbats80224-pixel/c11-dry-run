# November 1 POWR native trade and trail in the same historical wallet

## 基於哪一版
f73b750fc04a8edaf48550da19953ab2364c55a7
Exact #101 after native Q and RSR close in the same simulated ledger. POWR official signal/order and separate causal route evidence are carried from #95/#102/#103; none of those branches is modified.

## 改了什麼
Advance the actual incumbent RED's native holding basis to the POWR clock, using official closed minute/hour candles and quantity records. Derive POWR native entry, size and isolated fill in the same native paper ledger. Continue both original holdings to the archived POWR trail, then exercise the real native sell method under an explicit historical-threshold quote proxy and read back SQLite order and campaign reconciliation.

## 解決了什麼
Checks original quantity 22,872 at .06264, 5x, 286.540416 stake, slot 1, then original 17:32 trail exit at .06490 and net +64.15234790 U after historical fee/funding. Requires RED remain the only holding, nine native orders, and the reference wallet 966.89705549 U realized/916.92393549 U free. RED funding uses original native update with pinned and as-of historical inputs, not an arbitrary wallet override.

## 尚未解決或未驗證
Historical threshold bid/ask proxies are not real contemporaneous L2 or real trades. Native LA entry and subsequent settlement, complete ranked roster, full-period parity, and Mac promotion are outside this draft.

## 保留項目與驗證
Keeps #101 chronology and SQL, and independent POWR signal/trail checks. No production changes, order on exchange, live run, ledger touch, merge, or deploy.
