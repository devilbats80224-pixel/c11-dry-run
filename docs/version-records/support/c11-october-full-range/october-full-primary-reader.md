# 十月全窗 NW15 串流讀取與逐候選帳目骨架

## 基於哪一版
`2eb6870c5f0978b25d493ce3eeec18a91a9dcd24`。與舊 8h runner 分開，不改生產。

## 改了什麼
使用信任入口提供的 manifest SHA-256，並校驗壓縮與解壓每日分片、原始 roster SHA-256。完整範圍固定台北十月 8,928 個 5m clocks、129,814 個模型候選鍵、376 個幣、43,274 個 NW15 應判斷鍵。同一個 evaluator 跨天及非候選時段持續接收資料與時鐘；每鍵輸出一次。不接受未來、重寫、重複市場觀察或缺漏時鐘。輸出區分 NOT_DUE、UNAVAILABLE、NO_SIGNAL、SIGNAL、STRATEGY_VETO。

## 解決什麼
定義可直接獨立測試的全窗 reader、資料交付與輸出契約。每一分片只串流解碼，不將月度行情載入記憶體。壓縮檔於交給 evaluator 前已核對 SHA；呼叫端必須將輸出寫暫存，成功通過最終 coverage 後才正式發布且不能連結使用中的帳戶。

## 尚未解決什麼
未建立全月資料、未接上封裝策略、未在 GitHub 跑全窗、未驗證交易帳本/資金費/成交/排名/實際發布器。評估結果不是歷史 OpenMarket publisher receipts。既有 8h native callback helper 可借用，但不直接將 5m/15m 歸類為 1m 派生；需各來源證據與缺口清單。

## 驗證方式
`python3 hosted_worker/test_october_full_primary_reader.py`：289 clocks 小型人工測試，覆蓋真正 roster 空窗、跨日續接、未收盤資料拒絕、漏時鐘、歷史觀察重寫。

## 編譯輸入契約
- `manifest.json`：schema/window/basis/eligible_sha256/sources/shards；sources 將來源名綁定原始文件 SHA，應固定 canonical source precedence 與缺口摘要 SHA（在發布端與 compiler 證實實際原檔，reader 不替代該證明）。shards 為依 00:00 台北日界線排列，每日 `day-NN.jsonl.gz`，帶 range_ms/compressed_sha256/decoded_sha256；GZIP mtime=0。
- 每時鐘一行 compact JSON；即使無候選、無觀察仍有 E/observations。實際 roster 僅從 pinned 來源讀取，JSONL 不可自帶、重新排名、注入期待訊號。
- OHLCV 六欄 [open,high,low,close,volume,quote_volume] 使用 canonical 精確十進字串，保留 source 和 stamp(open ms)；公開歷史 bar 最早 stamp+width 可見。USD OI 點使用 stamp 與 Decimal 字串；只有經來源可見性確認的 timestamp 才可作 visible_ms，不能把晚至數據提前填入。首行可載入已收盤 pre-roll，以每 symbol/kind 嚴格遞增，之後在首個可見時鐘交付。無資料就不產生 observation。
- 本月遞推盡可能不重開 evaluator；讀取側 `advance(E)` 可使用已觀察的資料在無候選時維持 RPD recurrence。使用原生策略的 adapter 負責真實輸出 reason 和 frame-bound signal；不得把缺資料的 UNAVAILABLE 處理成策略拒絕。月度 binary packed columns 規模估 ~120–130 MB 解壓（JSONL 編碼不同，需實測壓縮量，不能將該估算當 JSONL 大小）。
