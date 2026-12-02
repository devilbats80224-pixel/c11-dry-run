# C11｜由實際需求時間戳補資料並接原策略
## 基於哪一版
e726f0706c5bc7455679eb328f874eab40baacf0
GitHub #151；依據同一原生程式整合 #152、#153、#154、#155、#156、#157、#158、#159 與 #161–#168 的具體變更。
## 改了什麼
- #152（三項接收 guards，3d7ba8e）：有效已發回應與當輪原生請求並存時保留可驗證資料，不重發、不交給額外策略。
- #153 / #159（9c881bd）：歷史 RPD 與 NW 前綴只補缺少且沒有在途的 1m 時戳；連續才重建原流程使用的 5m 或 15m。
- #154（fc487c5）：當舊回應仍有資料證明、新候選仍被驗證、暖機已到當輪收盤，沿既有同脈絡季鐘起點續接，原 callback 只一次。
- #155 / #156（f0b699e）：即時備援不猜在途請求尺寸，同幣用實際區間；零散缺口分開，合法短回應落庫後下輪只補剩下的。
- #157（2510d507）：已驗證的歷史掃描短回應只保留合法的既有請求子集，沒回的分鐘保持待補；原生當輪、單一具證明 K 線不採用部分資料。
- #158（3963856）：普通歷史 checkpoint 續接扣除已落庫、在途和等待落庫後，才送確切缺少的歷史分鐘。
- #161（dba1bea）：同一原憑證只有在已生效的單向縮緊期限不晚於第一次證明時才續接；不因原欄位比生效期限晚一毫秒拒絕。通過一次原生回呼、唯一原憑證、更寬或已過期仍拒絕。
- #162（735cc16）：正在補末端且已有分鐘，僅請求實際未取得之時戳。原路徑只有一組由同合約、收盤、世代、真正票據和接收時間驗證的分段證明能得到同一回呼。
- #163（19ddec2）：獨立 15m 每根先採既有 15m、合格 1m 或仍在途實際區間，只有剩餘的缺口直抓；無合格 1m 才用合法 15m，可以不捏造分鐘。
- #164（b4faf36）：同一末端分段的短回應逐行驗證、只保留真正線路及已收盤原始列，未回時戳重新計算。混合測試同一輪另一幣進 15m 備援，本幣仍只補剩餘缺口與做一次原判斷。
- #165：收到同幣、同輪、同授權之真實 HTTP 200 標頭而回應本文仍未到時，避免重送完全相同末端；只搶先送出意圖、不知道實際線路時不能占用。
- #166 → #167 → #168 是一組：現役原生刷新重用同商品已完成資料，減去同商品同時段已在途。缺的 15m 由共用非同步 owner 按各幣實缺並行，短回覆保存已驗列，僅重試其餘時戳。原策略認獨立且已落庫直抓 15m 與最後十根真實 1m、同收盤 RPD5；原本 1m 派生路徑不變，缺真實輸入不假造也不計策略拒單。
- 整合衝突同時保存 #165 真實 response-header 見證，及 #167 獨立 15m IPC 語意與 #168 來源型別；不允許不同 timeframe 共用模糊權限。

### 完整 Worker 紅燈修正
舊 #167 足本案例進入 15m 取數路徑、有候選與待補區間，但 +2/+7/+12 秒都未真正派送。追到 EntryFeed 每次有效觀察都重建候選物件，async owner 誤用 Python 物件身分使等候中的 READY 或短回應在下一輪被丟掉。現在只以經當輪重新驗證的完全同一公告（幣、交易對、世代、名次、比率、來源時間）延續已存在取數，保留原及新觀察各自有效期，不延長舊期限。回歸修前會在落庫讀回失敗，修後同公告可補，真換公告、過期、退榜仍拒絕。

第二個獨立問題在資料補完後才露出：同世代原策略先在 +42.429 秒見證期限，正常游標稍後建立的同一請求卻拿 +42.451 秒，真正 200 已驗仍被暖機拒絕。只在送線前把可核同發布、同合約、同一輪的原 HOLD 納入期限上界；回呼授權沒有放寬。多組不等的單調時鐘落差證明不是寫死 22 毫秒；換發布或逾期不能借用。

完整 Worker 測試現以真早期狀態表述：不就緒對照只抽走實際在需求窗的一根 15m，必須查那一根、仍不得有策略回呼；被測幣的 15m 和真實 1m 取得後，必須在同收盤只回呼一次。缺 analyzer、SQLite busy 的注入改到真正的第一次快取、第一次狀態提交，不以固定 +7 秒假裝觸發；仍須觀察缺失、寫入拒絕與下一次成功，未縮減任何行為驗收。

復原測試以原生模擬上游在下單／程序退出前獨立見證的實際時鐘驗算成交收據，不再把同步測例的 +12 秒當唯一正常值；保留價、量、原 order ID、原停損、不重複成交比對。換榜保護反例先依現有釘住的歷史回覆載入已收到的 15m，專測舊輪仍在途的真實 1m，再驗新輪零新增線路與原策略回呼；不是放寬時效或補造市場訊號。

OPG 收到原生 15m 完整真實回覆，但既有回呼需要先分析該資料才可提交修正。補上同商品、同一輪、同世代、同票據驗證結果與有效期限的唯讀 analyzer 資料路徑；只填既有實缺、不新增線路、不把未提交 15m 寫成 canonical，也不建立任何決策權限。過期、換榜、缺列、錯商品與太早讀皆拒絕，原 OPG 複核、修正提交與策略恰一次回呼仍是完整驗收。

### 接替關係
本整合草稿接替 #160 作唯一可提交的候選；#160 保存較早的獨立測試證據，不另合併。#152–#159、#161–#165 的改動由此整合吸收；#166 同步中間版由 #167 共用非同步路徑接替，#168 延續該路徑到原策略輸入與發布，三者不分開進 main。若其後有紅燈修補，先納入本候選並更新來源記錄，舊 SHA 綠燈不沿用。

### 精確來源與回歸索引
以 `hosted_worker/adaptive_source_reconciliation.json` 對照每項來源的程式路徑、可識別實作與同封裝可執行測試。索引通過不代表測試成功；完整 Worker Cases、隔離啟動、帳本承接及實際收盤另驗。

|來源 PR|完整來源提交|同封裝回歸|
|---|---|---|
|#152|`3d7ba8ed2402cf0031e14b8ca2ec4b34ea50a38b`|`test_primary_parallel_receipt.py`|
|#153|`0ad12a6614cc0cb3329bd470b677b24d9c86bf45`|`test_foreground_exact_gap.py`|
|#154|`fc487c5495abcbb365f803dcfb3290c1d9262826`|`test_protected_native_minute_custody.py`|
|#155|`885a1f5da41372bcdf7c273105f13d1910f84932`|`test_live_terminal_dynamic_coverage.py`|
|#156|`f0b699ecbf05cdb0cc88312e98d23d290042ef53`|`test_warm_exact_gap_fallback.py`|
|#157|`2510d507c8621bcdc8b0607c703190f8ef9c601f`|`test_authenticated_partial_sweep.py`|
|#158|`3963856e4e7d070427742d490f972c830b972c40`|`test_ordinary_exact_history.py`|
|#159|`9c881bd372ce152a11ddcca9d409af1cdb444834`|`test_nw_exact_gap.py`|
|#161|`e3a8b49b5afa800c95e3ae5f4d863687bf1bf321`|`test_warm_effective_deadline.py`|
|#162|`735cc16db66daffd52fc3e7fc6b522eddb806830`|`test_terminal_receipt_constituents.py`|
|#163|`19ddec2335b56a4001a400d114b2691d5b8022c3`|`test_backup_exact_15m_gaps.py`|
|#164|`b4faf36644fa6373588a83866ec8fb551fd6d4db`|`test_terminal_authenticated_subset.py`|
|#165|`1935a5d70a8444b6f3bd6489e312c8492721ef80`|`test_reciprocal_terminal_wire_ownership.py`|
|#166|`a6b91be1457984aa28efb021a3e4a9b6c6a93ffa`|`test_active_native_15m_gap_pipeline.py`|
|#167|`e20e31bb8013cb7c796ed4aa3ad88f77bcfc7aa2`|`test_async_exact_quarter.py`|
|#168|`135b7b848609e1fd3e3aca685d15720845404fd6`|`test_direct_terminal_strategy_input.py`|

## 解決了什麼
修前重現：15 分鐘有效 200 回應失去落庫；3 個歷史缺口重抓 30；2 個未持有歷史缺口重抓 45；備援把查詢段落尾端當實際收盤導致零請求；已有在途原行情還額外再問一次；暖機其實已可用而接手沒有讀取舊輪確切狀態。各項案例對齊覆核後在這個封裝逐一執行，普通歷史另有零缺口、零散和跨 1,485 個分鐘多頁情境。
## 尚未解決或未驗證
這個 PR 不宣稱所有 Mac 真實候選都能收到原策略判斷，或不需確認最終映像、現役帳本及回測一致性。保留既有安全的完整單段證明和已驗證 15m 備援協議；不是所有上游回應都可當有效歷史、亦不延伸到任何下單或實盤部署。
## 保留項目與驗證
維持原策略買賣與歷史輸入、原始候選有效授權、時間界線、持倉與帳本，不新增策略門檻或固定總列數。CI 必須使用同一候選 ARM64 封裝驗證全部案例，再對 exact 最新 HEAD 與 GitHub 合併候選產生報告。此草稿不得合併或切換現役。

### Granted historical page during original scope ownership

The automatic stale-checkpoint replay exposed a same-generation race: the
native plan claimed its warm 1m ticket while a distinct, earlier historical
1m page was already granted. The page remained inside its exact lease and
current publication, but the no-new-overlapping-wire guard rejected its
delivery. The packaged parallel custody regression reproduces this as 15
expected closed minutes versus 0 before the fix. Afterward it retains 15
immutable raw minutes under the same receipt, with 0 for the unmetered,
wrong-ticket, out-of-range and removed-source controls. It creates neither a
wider candle nor authorization to evaluate the strategy. The original plan,
no-new-overlap guard, and genuine terminal receipt type remain separate.

### Original minute receipt visible to the analyzer

The cached-stale candidate had a separate ordering: its original one-minute
ticket went out before optional history was admitted; the receipt verified,
but the analyzer only looked for persisted candles (or an original 15m
receipt). Canonical storage remained correctly uncommitted until the original
strategy callback, so the analyzer could not produce the very frame needed
to call it. An authenticated original 1m receipt now supplies only missing
minute rows to the in-memory analyzer while its exact pair, symbol, close,
generation, ticket, original lease and observation clock are current. It
cannot fabricate data, replace durable rows, write candles, award a strategy
verdict, or cause another request. The existing original atomic commit and
applicable proof checks are unchanged.

### Managed peer protection and an independent candidate's 15m cache

With a reconciled open peer, Freqtrade intentionally bypassed early flat
strategy advice, but the same bypass also sent an unrelated active
candidate to the original broad asynchronous refresh. The sealed 1f50
fixture reproduced a 499-row request on a missing volatile candidate cache,
even with its authentic raw custody already capable of reconstructing the
correct decision after the protected phase. It did not produce an extra
decision. This is market-data routing, not a strategy change.

Use the original in-cycle held-pair snapshot and current accepted candidate
source to route only non-held candidate futures 15m to the direct owned gap
path. The exact original refresh of held peers and other inputs happens
first and is preserved when the snapshot is unknown. Do not grant early
strategy advice, change the held ledger, or use a missing candidate cache
as permission for a broad 499-row request. The replay now deliberately
drops only the independent candidate's volatile 15m cache before renewal,
and retains one genuine native callback plus unchanged actual held
protection and zero new wires as acceptance criteria.

### 同一候選整合核對：#169–#172

以 #172 封裝查核的原始提交為主線，原生與輔助路線保持一份版本紀錄。#169、#171、#172 完整程式與測試歷史保留；#170 的四份程式／CI檔案變更單獨套入，未重新加入其獨立版記錄。#171 與 #172 的獨立版記錄被本段吸收，其程式與測試未刪除。

|來源|來源提交|驗收保留|
|---|---|---|
|#169|`c0e8e6ee198c176a955655cd7aaecbcd4f83c553`|原 16 條來源與封裝案例、受管持倉保護和獨立候選 15m 復用。|
|#170|`b73d5f022db923df7418a35d617573571b996577`|`test_compiled_owner_no_ticket_quota.py`，移除程式自設 96 張請求票限制，保留去重及供應商 429/418。|
|#171|`9eaf8e1ed600533f099a15ad55bdc8cad1c8a40e`|`test_warm_exact_gap_fallback.py`，依原策略實際資料需求決定 1m 進場範圍；30 分鐘原出場脈絡不變。|
|#172|`837325536086c0a3a87e7a497f210620a2ae78c6`|`test_terminal_authenticated_subset.py`，保留本範圍有來源的稀疏資料，只補真實缺口，並要求正式封裝獨立證明原策略回呼一次。|

只有各獨立修正與最終整合的最新提交都經 Actions 驗證後方可評估合併。這不意味所有歷史儲存內容都有可驗來源；#172 仍限於同世代可驗明來源及有效視窗，沒有將普通舊資料提升為現行決策證明。
