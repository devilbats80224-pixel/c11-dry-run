# C11：AIOT 原生暖機與當輪行情驗收

## 基於哪一版
2eb6870c5f0978b25d493ce3eeec18a91a9dcd24

獨立驗收分支，不改策略、工作流程、正式執行設定或已有模擬帳本。

## 改了什麼
新增限 AIOTUSDT 的原生暖機測試。只讀、依 SHA-256 載入 6,015 根含報價成交額的暖機分鐘 K 及後續 15 根當輪分鐘 K，走未修改的 AutoColdAdmission、CausalBars 與 ATR/ER checkpoint。驗證真實上市日首次開盤、暖機缺口拒絕、未收盤不可讀、錯誤上市時間不能取用，以及收盤後 RPD5、ATR/ER 5m／15m 到達同一截止時間。無網路呼叫，不建立持倉或委託。

## 解決了什麼
證明這筆歷史情境具備可重現的原生暖機與終端指標，不需用分析用均量替代真實報價成交額。Binance 官方[合約上市公告](https://www.binance.com/en/support/announcement/detail/a92157dc9064414f82142dbda7c47701)載明 2025-04-30 12:30 UTC，與[官方上市日分鐘 K 原始檔](https://data.binance.vision/data/futures/um/daily/klines/AIOTUSDT/1m/AIOTUSDT-1m-2025-04-30.zip)及[官方 SHA-256](https://data.binance.vision/data/futures/um/daily/klines/AIOTUSDT/1m/AIOTUSDT-1m-2025-04-30.zip.CHECKSUM)校對一致，上市日為 690 根連續分鐘 K。此上市事實與 2026-11-01 模擬收盤時計分開處理。

## 尚未解決或未驗證
不主張有當時的實際行情接收時間、OpenMarket 原始排名、帳本前態、策略入場決定或交易。現有原生模組已在本機單一 Python 測試驗證；尚未由候選封裝的 GitHub Actions 執行。

## 保留項目與驗證
本機離線原生測試通過。GitHub ARM64 改以既有公開來源核對精確上市日
ZIP 與官方 SHA sidecar，再用完全離線封裝跑原生重建及負例；兩層
資料 SHA 與套件模組來源均須核對。不改任何策略、發單或掛單路徑。
