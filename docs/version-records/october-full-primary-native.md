# 十月全窗 NW15 原生策略轉接器

## 基於哪一版
701dd4a7f2c0731c45cfed927518314210cf84ad

串流 reader 的原始測試基於 2eb6870。僅 hosted 測試。

## 改了什麼
每時鐘接收已可見的公有歷史行情，保留編譯端選定的 5m/15m 歷史來源；沿用既有實際策略 callback（當根 15m 須 1m 合成，歷史直接 15m 不會被默默覆蓋）。RPD 由 SHA 綁定、連續 400 已收 5m 暖機，不跳過空洞或換日重設；缺資料或同一 E 沒有 RPD 明確記 UNAVAILABLE。預設錨點月首 E 減 400 根；如 compiler 有更晚個別起點，must 由已鎖 SHA 的 manifest 提供 `rpd_seed_open_ms` 映射，且策略輸出需相同連續性檢驗。階段明示 MODELED_HISTORICAL_CLOSED_ARCHIVE_NOT_ORIGINAL_RUNTIME。

## 解決了什麼
接上已封裝的實際 C11NativePaperCandidate，驗證 strategy loader 路徑與 Freqtrade 2026.10；單候選探針不注入期待訊號。單日可先驗 288 clocks / 4,527 模型候選鍵 / 1,503 NW15，不會被解讀為全月。

## 尚未解決或未驗證
沒有實際 OpenMarket 收據或「原始排名承接」證明，無錢包/訂單/成交；官方分鐘仍不完整則維持 UNKNOWN。未上傳 fixture 或在 Docker/Actions 運行。單候選本機只讀真實來源（NIGHTUSDT E=1790786700000）已確認 259 歷史 15m、15 個當根 1m、同 E RPD、前後 USD-OI；本機沒有 Freqtrade，不宣稱封裝策略實跑。

## 保留項目與驗證
- 小型介面測試：`python3 hosted_worker/test_october_full_primary_native.py`，需 runner 的因果行情模組 import path；暖機缺失、RPD 有缺口不改錨、歷史 15m 不被 1m 覆蓋均受保護。
- 封裝容器映像以 --network none、--read-only 運行。唯讀掛載 adapter/reader/test/october_contiguous_primary 四檔到同一目錄及 Day 00 fixture。容器內執行 `python -B /tests/test_october_full_primary_native.py /data <day-00.partial-reader-manifest.json SHA>`。成功需一個真實回呼；不預設 signal，印出 native terminal reason。
- 可選完整 Day 00：`python -B /tests/october_full_primary_native.py /data <manifest SHA> /data/ELIGIBILITY_5M.json /out/trace.jsonl --day-zero`（/out 需隔離可寫），不先執行任何交易循環。

保留所有原本 GitHub Actions 及既有 cached-stale 案例，另在該並行檢查驗收精確封裝的十月首日。第一個全天測試是月度讀取器的前置驗證，不是整月結果。來源含另外核對的 39 個公開成交 K 線檔，沒有替換原回測。
