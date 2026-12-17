# A1 一次核准安裝，純模擬新帳不再逐帳簽章

## 基於哪一版
9d1f85c9917a70f2fc2b54dadff6d56537d71952

## 改了什麼
獨立新帳入口受已封裝並核准安裝的 immutable host profile 保護。該監督服務在已核准的唯讀小控制掛載生成短期限 epoch 許可，不使用交易所金鑰、不要求操作者再簽，開原生策略的 1000 USDT 純模擬前並持有獨立新帳單一 writer。原生 child 另核同一專用許可、消耗回執、實際 PID1 與 mount identity。原舊帳啟動和簽發路徑不變。經既有 OI20 唯讀出版同一來源做原生即時讀取，不做資料外送或換供應者。

## 解決了什麼
整合前分支已驗的候選內容進同一可審核發行；未安裝 pin 時完全拒絕，不允許測試開關、帳名變更或空帳代替主機授權。現有 archive 摘要只額外允許逐檔審查過的精確 startup-only byte pins，原有歷史入口和遞迴 graph 比對、出入場及回放檢查不變。

## 尚未解決或未驗證
A1 正式獨立 supervised runtime 安裝未執行。CI 會跑兩個隔離 native scope，對其真實策略 callback 使用明示合成的已批准行情測試資料，正式真 OI20、第一次真實收盤與 runtime 冷啟動需另驗。舊帳並未搬移。

## 保留項目與驗證
不下單、不讀寫實盤帳、不建立真實金鑰。候選固定映像、交易關閉、單一 writer、空帳 lineage 與 root-owned RO 允許名單保留，沒有改歷史策略。

## 封裝與回歸細目
- 合併先前候選的同安裝重複空帳配置、原生交易所 transport 公開 GET 拒絕私帳／送單、原生 OI20 首框綁定及後續 rolling。
- pyz 綁定已核准安裝 profile 後，從唯一符合該 profile 的停妥 OCI 工作選出 exact CID，驗證映像、原生入口、兩個專用 volume 與既有唯讀 OI20，才寫入一次性許可並啟動。未安裝仍拒絕。
- ARM64 候選要驗兩個全新實際 root-owned 隔離掛載、真實 native admission、原生策略回呼與清空帳本；行情資料為合成測試，正式 A1 不算完成。
- 發行只新增這一份版本紀錄。歷史證據重綁涵蓋歷史 anchor 與現行 protected main 已有唯讀驗證模組的精確轉換，不重用修改歷史交易（或可達 graph）的證據。
- 掛載驗收使用顯式設定 `nosuid,nodev,noexec` 的隔離 Docker tmpfs 與逐路徑 `ro/rw`，不放寬原生檢查。兩個測試新帳沿用同一合成出版卷及一次安裝 pin，且各持不同 permit。普通 bind 未保留旗標的正式 persistent volume 不可視為等效；正式主機須先驗實際持久掛載旗標。
