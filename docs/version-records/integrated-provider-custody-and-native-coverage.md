# C11 行情修正統一驗收

## 基於哪一版
a5954ca6682778c6066ac02913cc2827b652ca31

GitHub main，含 #79。
- #123 7c85f990ed12be0a3a803d651762639c32f3cef2：承接 #120；真實提供端額度計量、移除固定行情報價配額及接收上限；保留已驗行情跨榜單世代的原生接續；BLESS 和 MANTRA 冷暖機回歸。
- #121 85fd96d20c93bbd7afa7e0598bfe8dd7925f344f：原生保護流程預先有另一幣持倉時的測試，以有效舊租約測行情保留及新世代接續；舊授權已過期的負例不停用。
- #124 0ebc58f4dca6bc9212315aa18d6718ab63d72b5a：同幣、同世代、同收盤的 1m 資料已合法取得並落庫時，原生策略沿用它，不再多送一筆；舊資料或舊授權不替代當輪。修前 CI 46542738312 看到重覆實際請求，修後 CI 46543801605 一次取數、一次原策略判斷、零多送，原有策略否決不變。

## 改了什麼
整套合併原生行情保留、續建、持倉保護、冷暖機與去重測試，不刪分支所加回歸。移除 C11 自設的固定 96 請求、144 權重與 1200 預留及逐次接收上限；保留官方實際限制與回覆及共用計量。不修改策略訊號、倉位計算、帳本、交易模式或部署。

## 解決了什麼
在各自分支重現並修正固定額度、行情交接、BLESS／MANTRA 冷暖機與 JCT 重複取數；各分支的結果只證明各自的範圍。

## 尚未解決或未驗證
整合提交必須重新跑 GitHub Actions；各分支的綠燈不視為整體通過。10 月與 11/1–16 連續全期原回測逐筆對帳另未完成，實際 Mac 映像切換／承接與首輪完整驗收亦未執行。

## 保留項目與驗證
原測試和全部九份分支版本紀錄均保留；分支紀錄收納在 [支援紀錄](support/c11-provider-custody-integration/)，由本檔作為唯一交付版紀錄。第一輪 GitHub Actions 46546546705 因根層有十份紀錄，依原規則擋住封裝。此修正不放寬閘門，下一輪以最新整合提交重跑完整 GitHub Actions。

整合 CI 46547251972 已封裝，單一持倉接續案例在下一輪原生保護拋出 TypeError，停在策略收據之前。離線額滿測試替身沿用舊三參數簽名，而新版共用計量會送出 own_receipt；更新測試替身傳遞該欄並維持原額滿／零多送斷言。不改執行程式或略過任何案例。

現役 #77 於 12/01 09:00 同輪多次回報共用行情計量未知，無原策略回呼；未證為交易所限流。加入離線回歸測試，隔離重建已計費請求收不到回應、同一分鐘後續收到可信官方計量，但其他候選仍被整輪封鎖的分支；另保留真未知及 429 反例。不把此重建當成現役具體傳輸原因的定論。

修復範圍限定在共用行情連線的同步／非同步 timeout：只在已核對 TLS 設定且真正先扣了該次請求重量時，保留未核銷重量，但不把該場合誤設為整輪計量未知；不以別的回應替它核銷。真正未知重量、不可信的連線、官方額滿或 418／429 仍走原保護。本修正不新增額度、不變更策略，也不宣稱已辨出現役確切觸發路徑。

依使用者 12/01 並行回測及「交易所判定，不能自設額度」的最新補充，納入 #126 5aa0a11948711a1d581b778b4ce01c3a5eff352c。GitHub 46557768969 先重現缺用量欄位會在送出前擋候選，46558417977 在 #125 基底上 33/33 通過。共享行情保留送出用量與身份防重；本機估算、用量不齊、預留、OI 本地次數不再當額度閘門。原本換榜／授權流程和真正交易所 429／418 暫停條件留存。各子請求目前還有收到真實回覆時的舊退避秒數格式，沒有把未驗行為標成已修好。整合提交須重新跑完整 GitHub CI。

10 月 NIGHT 原生歷史驗收：納入 #128（決策）、#129（先驗原生缺可信暖機拒絕與保留盈虧記帳的下游案例）、#130（用官方固定 6030 根已收盤 1m 重建 ATR 後走原生模擬執行）。三個子分支各 33/33。#130 46563007389 驗出 65970 單位、672.894 USDT 保證金、成交 .051、停損 .04794、5x 與原策略回執／SQLite 落庫；歷史模擬價格代理取官方 1m 模擬時點開盤，非歷史 L2 證據。另一筆原策略拒絕及未來資料／資料缺失反例保留。只新增測試與公開固定行情投影，並不改執行策略或宣稱整月一致。整合提交須重驗同一映像。

11/1 原生同帳本接續：納入 #131 e7d4f855ad2049e9ad5f82f353e603ef16d45b95。GitHub 46567439296 的原生封裝跑出 RED 原策略訊號後，證實漏接原本所需的已收盤成交額讀取。補回 #113 既有接線，勿改策略條件或行情額度；46569339898 重驗 33/33。保留未來／過期／錯幣資料反例，這是 11/1 有界歷史樣本，非兩個全期或未封存的 OpenMarket 即時排名證明。整合後重跑最新候選封裝。

進一步的驗收工具：#132 46574714929 33/33，把原始 VectorBT 的交易生命週期保留為獨立對帳基準，不以預期成交作策略輸入。#133 46575499139 先重現舊比較器拒絕非 ASCII 案例，46577046531 修正 33/33，保留原樣 Unicode 幣代號並拒絕格式錯誤。#134 46577007339 33/33，十月首窗 17/17 候選在純離線實際封裝的 NW15 主路均為 NO_PRIMARY_SIGNAL。行情已補入原套件外的五幣，候選來自 Binance OI 推導；兩個分析起點、未有原 OpenMarket 收件證據、無實際 Worker 傳輸回呼，不是整期決策、其他路線或成交證明。三份詳細紀錄保留在支援紀錄。整合後重跑 exact GitHub CI，不部署。

11/1 原生買單匯出 #135 8261574d45245848a8aaec476002ade1777a6086，GitHub 46580506400 33/33。從 ARM64 142413554767 讀回 AKE、Q、RSR、RED、POWR、LA 六筆隔離模擬成交；以原始 11 月回測獨立對照，幣種、進場訊號時點、數量、成交價、保證金及以費率算出的費用均對上。這是 11/1 有界進場樣本，不代表全部 78 筆、出場或全期候選都已一致，模擬填單時間與回測欄位的代理時間分列。最新整合版仍重跑 GitHub CI。

11/1 原生單筆完整平倉匯出 #136 6945e49cb1213dbac6d66fbb60bd31ea4cd2c760，GitHub 46582422492 33/33。ARM64 142420008681 的 AKE、Q、RSR、POWR、LA 五筆與獨立原回測對照，數量、成交價、費用、資金費、入帳損益皆一致。四筆原因與比較用收盤鐘一致；Q 原生 stop_loss 是模擬分鐘內按實際模擬出場釋放，原回測用 OLD_STOP_INTRABAR 及該分鐘收盤，時鐘與原因格式須保留區別，不能宣稱完全重合。仍不包括部分平倉或整期本身。待此整合版重跑全部 GitHub Actions。

十月首八小時連續原生策略探查 #137，0ce71996456e4584455bc1a4fff6add76e36e8c6 在 GitHub 46584626572 全部 33 項成功。ARM64 142427384040 從公開 1m 和建模 OI 實跑 96 個五分鐘時點、1,379 個候選鍵、28 幣；到點 459 個 NW15 原生判斷為 452 無訊號、5 有訊號、2 策略否決，另外 920 未到 NW15 判斷時點。獨立驗證 4,137 紀錄；NW5 和補充路線各 1,379 標未知，首宗為 AGT 00:00 原始排行與連續區段未綁定。無原 OpenMarket 發布原始回執或實際模擬下單，不宣稱原始全期等價，整合提交須另驗。

11 月開場候選 #138 bf1922c95429a228084ee40ee7cd76ff0478ca0b，GitHub Actions 46587919735 exact 33/33，ARM64 142438255461。用封裝的 NW15 與釘選已收盤公開行情驗 16 個建模候選，兩個因果起點均無主訊號。早一輪 46587266375 先發現測試讀取器誤用十月的時間鐘；只修測試，策略和資料授權不變。沒有歷史 publisher 原收件憑據或完整期間的逐筆結果；本整合版重新跑 GitHub CI。

#139 2fe5fdc45c4874d079071c00d2beb1f54d1d5031 的 11 月首 8 小時封裝樣本跑 524 次 NW15、獨立驗證 4,749 筆路徑記錄。46588100565 第一次在已有的持倉續算案例出現額外一筆 STBL 行情請求，保留該紅燈與必測斷言；同一提交重跑 33/33，未證實第一次根因，合併候選仍全測。NW5 與補充路線缺原排行／連續狀態，未驗全期，不部署。

#140 208cda5f2437c12ac7576eee9f1004a91b5e1b32，GitHub Actions 46589878061 exact 33/33，實際封裝另跑十月首 8 小時的 NW5／補充路線 2,758 次讀取並區分原始缺洞，未冒充歷史收件或成交。先前 46588850420 在 CI 下載驗證因未登記精確檔名而擋下，已登記唯一公開檔名並保留雜湊。三個封裝探查與原回歸全部保留；僅推候選重驗，未合併 main 或部署。

#141 f948c041a48fa55b60275b5eb167ca32facabf4a，46594825542 exact 33/33，ARM64 142461240885。14 個標的以每幣 6,015 根公開 1m 安裝原生暖機，在首八小時留存 1,344 個 5m RPD 狀態，07:55 最後、08:00 排除。另保留缺洞、未到時點及正確上市關聯的負例。未主張有早期原始發布資料、整期策略判斷、下單或帳本驗收。

#142 5f9636c493f2edfb4ce1c23274369323c7d7776f，46595836923 exact 33/33，ARM64 142464599330。11/1 00:00 AIOT 用官方上市日、6,015 根暖機及末 15 根公開 1m，原生 RPD 和 ATR/ER 皆到收盤；缺分鐘、早讀、未收盤及錯誤上市時間的負例保留。兩支正式驗收案例都留在候選整合 CI，未改原始策略、帳本、主幹或 Mac。

#144 73d07dc63149e1a2e96ddf3925260ba60ddacb01，GitHub 46600020214 exact 33/33。ARM64 142481297028 用原模式候選與核對過的公開成交 K 線，十月首日 288 時點、4,527 組、50 幣：1,503/1,503 到期有實際原生 NW15 回呼，其中 1,469 無訊號、20 訊號、14 原策略否決、0 未知；3,024 未到期。沒有原歷史發榜、原生下單或全月錢包主張。保留全部既有案例，最新整合版重跑驗收。

### Continuous original-archive comparison and acceptance scope (2026-12-01)

The delivered candidate entry proof ran the existing original Mac C11 VectorBT
1.2.0 archive directly. Candidate NW15, NW5, Sweep pulse and rejected-break
were separately recalculated on original historical inputs; the original
wallet, position sizes, exits, fees and funding settlement were unchanged.
Both windows produced seven byte-identical outputs including ordered fills,
slot transitions and the equity trace. October: 191 exits, realized
21970.48619802 USDT; November 1–16: 78 exits, realized 6630.835377689999 USDT.
The direct run did not replace unavailable evidence or expand original input
eligibility. Record fingerprints: October
`bbf487264db058211fbb55f1720b235130e0b28e44ee537513b124bd772d72b2`, November
`5c941cf62065fe595f3cee6b36129028f5d453e0d1a842836db0757ea88cdb91`.
These are comparison receipts, not approval to switch the Mac or certification
of the newest exact package's held/exit/order/account handoff.

Integrated test-only #143/#147 NW15 plus NW5/Sweep modeled historical evidence
(no real historical publisher rank or fills), #145 continuous ledger comparison
guards, and #148 failure-only archived extra-request diagnostics. Child runs
46603929863, 46611062881, 46604948168 and 46610813540 were all 33/33 on their
exact child heads. The combined PR still requires its own full fresh Actions.
An older sibling run 46608617728 had an occupied-custody extra-wire failure;
a green sibling alone does not diagnose that intermittent observation.
