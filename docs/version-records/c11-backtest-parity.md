# C11：原回測行為與 Dry Run 逐路對照
## 基於哪一版
a5954ca6682778c6066ac02913cc2827b652ca31

來源 main，分支 fix/c11-backtest-parity；功能參考為原 VectorBT 冷封存回測，不以線上未成交推定原策略沒有訊號。
## 改了什麼
新增：以幣種、來源起點、收盤時間與可知時間綁定的 RPD 歷史樣本，與原狀態同一交易寫入。實際候選封裝回歸測試 NW5 與暖機讀取同一根已關閉的 RPD 樣本，並核對較新狀態不回退、不取未來值。
修改：原生封裝驗收加入這個必跑案例。修改：NW5 的 Closed5 輸入未完整先不產生提案，只有已核實的 KEEP 或 VETO 會記入原提案流程。刪除：移除把未知默認成 VETO 的分支；未移除任何原策略或 CI 檢查。
## 解決了什麼
修前 Actions 46320371073 在實際候選封裝重現 NW5 缺少 rpd_sample 的 AttributeError。新增精確收盤歷史讀取，不回動新狀態；歷史不可證明時回報未知，不用較新或較舊列代補。第二次修前 Actions 46321403319 實際封裝重現缺 1 根分鐘 K 仍回傳 keep=False 的提案，會消耗這次進榜的首個機會。
## 尚未解決或未驗證
歷史讀取修正仍須通過最終封裝驗證；升級前未保留的歷史樣本仍待以原料及可信收據重建。缺分鐘的自動回補接線與可追溯時鐘尚未驗收；原版三路完整進出場、歷史 OI 時序、組倉與執行整鏈尚未對齊，禁止把本次局部結果當成可部署。
## 保留項目與驗證
沿用實際候選映像、GitHub hosted 原生測試及所有既有檢查。不修改 Mac 現役容器、模擬帳本、實盤或策略門檻。

比對原版 OI 時鐘的第一階段：新增獨立的原始美元 OI 讀值契約，以決策 E−5 分鐘及該點 24 小時前的值計算，逐項驗可知時間、20% 邊界、缺點及相互矛盾樣本。回歸包括封存的 LYN 真實公開取值及合成負例。此步只證明計算口徑，不變更現役 OI20 入榜權限；尚未把公開行情的正式供應器接到 NW5 或掃低回升，仍不能部署。

原始 OI 公開回應收件與落庫拆開：修前 GitHub Actions 46344792950 在 ARM64 實際封裝報 C11_ORIGINAL_OI_OWNER_RECEIPT_SPLIT_MISSING。新增不可變收件，以真正收件時間記帳，由 SQLite 單一寫入者提交，不把排程等待時間誤認為取數時間；此階段不接線、不部署。

並行公開 OI 收集測試：驗證獨立幣種可同時取數，同一批不重複送，失敗不拖累其他幣。以真封裝驗同一位 owner 落庫，未接現役流程。

ARM64 基準 46346572001 明確紅 C11_ORIGINAL_OI_PARALLEL_OWNER_LANE_MISSING。新增可接既有 executor 的資料收件佇列、同範圍在途排重、原線程落庫及短暫 SQLite 寫入錯誤的收據保留；無法取數不會記為原策略拒單。還未接原生 owner 生命週期或候選資格。

並行收件層 5aad3a8 已通過實際 GitHub packaged 46348105848。新增接線的負向基準：只對當下仍有效且能查回的候選按各自 OI 缺口取數，即使榜單已換，既有工作仍只可落庫原收件、不重送當時的策略。此階段仍無部署。

逐候選 OI 接線基準 46349632620 已在實際封裝紅 C11_ORIGINAL_OI_OWNER_CYCLE_NOT_CONNECTED。加入 owner-only 資料更新循環，分頁讀既有已知資料，不拿頁邊界當陰性；按幣計算最新值及 24h 歷史錨點缺口，僅有效且仍獲核實的候選可發新取數。可獨立收回既有行情證據，不回填舊交易判斷。實際產品 owner 綁定及策略讀取未更動。

逐幣 exact range 補缺 d937d7b 通過 46351061476。下一組封裝回歸直接呼叫真原生 scheduler 的 after_protection/stop 路徑：策略資料暖機未就緒仍可收官方 OI、原同行程背景任務仍執行、主服務退出則收件佇列一併關閉。本提交僅測試。

經 46352588215 實際封裝重現 C11_PUBLIC_OI_NOT_BOUND_TO_NATIVE_OWNER_CYCLE：原行情及歷史回呼有走，未呼叫 OI 回呼。修正 UnifiedScheduler 在保護流程後送現有已驗榜單給 OI，摘要與其他歷史工作保持原有流程；原服務停止時，同步關閉 OI 回呼，不留 detached work。正式 factory 設定和實際策略消費仍未完成或部署。

原生 scheduler 回呼 9ca95c3 已通過封裝 46354325636。新增正式組成所需的 transport 及 owner store 測試：同一個 budget，風控當下不得新增行情請求，解除後可收行情，SQLite 只在原 owner 落庫，不觸發策略。

共享額度組成回歸 46355812136 已明確紅 C11_PUBLIC_OI_COMPILED_TRANSPORT_BINDING_MISSING。新增構造原生 owner 資料 lane 的組件：共享同一交易所計量，在實際送公用 GET 前檢查幣種租約與風控狀態，保留原收件時間，只由 owner SQL 落庫，關閉時不留工作。仍未透過 installed_site_factory 預設啟用、不改策略或執行服務。

20da196 已通過 exact Actions 46357383906。新增對預設正式啟動入口的封裝測試，核對真正 installed_site_factory 呼叫 compiled factory、接同一 owner store/共享 budget/候選核實，且尊重尚未釋放的啟動風控。此提交只補回歸。

首跑工廠基準 46359034496 因測試替身漏了既有 exchange._api，未執行到目標檢查；補替身與清理能力，原服務和待驗功能皆沒變。要等下一輪實際命中目標再提交程式修正。

修前 d8036c7 的 hosted ARM64 46360591771 確認 C11_PUBLIC_OI_DEFAULT_INSTALLED_FACTORY_DID_NOT_BIND（原本建立 0 條）。已在正式 compiled factory 接共享的原計量、同 owner 的獨立 observer store、原候選核實與保護狀態；啟動失敗或結束時清掉新取數資源。未更改策略入口或 Mac 正跑版本。

正式工廠修正版 46362264845：小範圍工廠驗收通過，但 30 項原生案例在既有執行環境失敗，第一確認原因為 C11_PUBLIC_OI_ORIGINAL_OBSERVER_STORE_REQUIRED。現役 worker 與 host 讀取端實際從不同模組匯入同名 ObserverStore；修正兩個實作共用同一附加 USD OI schema 與方法，保留各自原有來源和帳本，更新來源封存 SHA。回歸使用真 NativePositionObserver 與臨時帳本，驗可收／查回 OI 且不寫 trade ledger，不放寬既有測試。

90b6666 / hosted 46364136060：資料庫模組缺方法的錯誤不再出現，但原生重啟封裝案例第一段未完成。追到 warm replay 原公開 transport fixture 只認 K 線／exchangeInfo，新增的 USD OI endpoint 沒有離線回應。新增專屬合成 OI 回應與嚴格 URL、範圍和時間斷言；原 K 線長度、請求數及重啟驗收仍照舊。待 hosted 全驗，無現役變更。

5acb02a / 46365788970 已使原 warm family 和 package-entry 全數通過，但獨立的 JCT cold replay 與 OPG 使用各自的 mock transport。首個 cold 失敗停在 replay_jct_worker.py:393（未知測試路徑），未產生唯一原生策略回執。補各自模擬 OI endpoint，精確限制已知幣、時間、TLS、單筆 GET；仍不更改報價、K 線 fallback、進出場判斷或紅燈必驗。

- Based on `42baa59` (exact Actions run 46367701550, all 33 checks passed). Add a sealed candidate regression for the installed NW5 reader: archived LYN USD values at the original clock must work with a current signed rank and without historical publisher leases; no unknown/negative, later, conflicting, unsigned or already-used offer. Test-first, no strategy or runtime changed; USD OI read-path repair and sweep parity remain pending.

- Based on test-first `888fed3`; GitHub Actions 46368979695, ARM64 job 141681165039, reproduced `C11_NW5_INSTALLED_USD_OI_NOT_USED` with expected original signed LYN offer and actual None. The installed NW5 decision now reads the same append-only native USD OI tape as the data owner, scanning bounded SQLite ranges until the real negative onset or gap. Current signed market eligibility and consumed-spell ownership remain independent; original candle and RPD/Closed5 checks are unchanged. No replay counter is treated as a fill, no live orders or paper deployment, and sweep plus full historical parity remain pending.

- Based on `0d37674`, exact Actions run 46369783756 all 33 green. Test-first candidate now uses AKE archived sweep/reclaim clocks and rounded USD ratio values with independently authenticated current rank, original sweep detector, and controlled earlier bar/indicator evidence. Missing, late, conflicting and unsigned scenarios must not yield an offer. No strategy/runtime change in this commit; complete sweep and cross-window parity not done.

- Based on `ac6565b`; hosted 46370843692 job 141687046904 reproduced `C11_SWEEP_INSTALLED_USD_OI_NOT_USED` (expected AKE sweep, actual None). Read onset, sweep, and reclaim values from the same proven USD tape independently of the authenticated live rank. Keep original sweep, pricing, flat-only, precedence and evidence rules intact; holding weak exits unchanged. This does not resolve retained candle seeding or full archived and deployed equivalence.
