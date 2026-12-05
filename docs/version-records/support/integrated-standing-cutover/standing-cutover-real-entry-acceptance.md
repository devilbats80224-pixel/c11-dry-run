# C11：常設授權的正式換版驗收與無新金鑰方案

## 基於哪一版

9343a69f99fe3b2fdf4957e9cb740d9e7f2562f7

#194：GitHub 證據與本機實際映像的唯讀配對。#193 的短效授權／撤銷挑戰驗證器只作契約參考，不從該分支合併程式。

## 改了什麼

把遺漏的「相同常設政策連續換兩個不同版本」定為正式啟動的整鏈驗收。分開三類證據：GitHub 檢查與 artifact 來源、主機當前的使用者授權、Mac 正式入口到容器原生寫入者的執行證據。任何一類都不可代替另一類。

## 刪了什麼

未移除、放寬或改寫任何驗證、原生唯一寫入者、一次消耗記號、回退、儲存裝置護欄或現役流程；本次只有文件。

## 解決了什麼

明訂舊測試沒跑到的入口與證據。PR #193 的 test_standing_release_gate.py 已有同一張測試票反覆查驗及撤銷／重播負例，test_standing_release_receipt.py 已用隔離臨時簽章驗證兩種 wire formats。現行 hosted_worker/run-github-replay.sh 對無授權成品映像驗的是拒絕生效。兩者都沒有安裝或呼叫真正的主機授權端，也沒讓不同的兩個候選版本依同一份政策走正式 release_stage.activate() → run_locked → OneShot.consume → native Worker 路徑。

## 尚未解決或未驗證

沒有可用的正式主機政策端、正式主機至容器的可信交接，或兩版正式入口回放；沒有改帳本、啟動服務或接觸真實權限。GitHub 的綠燈和 ZIP 摘要均不能自行簽發使用者授權。若現有可信授權來源沒有可供主機驗證的接口，保持拒絕啟動；不可合成舊事件、重發舊票、延長舊有效期或從可由操作者修改的檔案或環境變數載入授權。

## 保留項目與驗證

### 候選方案：由 macOS 執行信任，不保存新的 C11 簽章金鑰

1. 優先使用已存在且獨立管控、可查詢撤銷狀態的合法主機授權服務。若確定不存在，才評估由使用者在 macOS 以系統介面一次性批准的 SMAppService helper；這是另一次明確、有範圍且可撤銷的安裝，並不是每一版重新同意。沒有核准前不安裝，不增加管理員帳戶、不重用無關 app 的憑證。
2. 一次性安裝以單獨的受保護角色保存不含秘密的本機政策；只允許對已確認的純模擬環境、原帳本、既有受核範圍及明確回退路徑辦理。授權來源和維護身份獨立於 PR 及普通呼叫端。正常執行不得接收可換成任意指令、任意路徑、測試／實盤模式、Docker 入口、策略、帳本、政策或新版信任根的呼叫端資料。信任依賴 OS 保護的配置與端點、核驗對端及關閉可替換的途徑，不依賴「同機執行」或「通道能連上」。
3. 若採用 Apple helper，XPC 的呼叫端和服務端身份都須核驗；核驗身份和獨立的政策控制不可由同一份待部署 artifact 自選。Apple 只提供註冊和程序身份的信任機制，不替 C11 核准部署。Linux 容器無法直接繼承 macOS 端點身份；要另實證 broker→Docker→容器驗證端的正式鏈路，限制 Docker 呼叫者不能自行把測試政策或收據套在原帳本上。若現有 Docker 部署無法建立等效隔離，不加例外、不部署。
4. 綠燈後，重新核對精確 PR／commit、CI run、artifact、合併樹及實際 OCI；以實際部署封裝隔離跑正式入口、同帳本唯讀接手、檢查獨立備份可還原與回退。預檢絕不可取得原帳本寫入權、啟動舊版或下單。不在預檢階段提早開會過期的短效票。
5. 正式換版時才新建每輪不可重播的啟動嘗試。保持在原生鎖內、真正寫入前再次核對授權可用且未撤銷；鎖不符、舊版仍寫入、未知意圖／未結委託、外接碟中斷、候選／回退／帳本身分不符均拒絕。只傳固定錯誤分類，不記錄授權文件、秘密或原帳本內容。

Apple 的官方說明：[SMAppService.register()](https://developer.apple.com/documentation/servicemanagement/smappservice/register%28%29)、[XPC](https://developer.apple.com/documentation/xpc)。正式元件的包裝、權限、可驗信任與容器交接均尚未實測。

### 合併前補跑：兩個正式候選，單一隔離帳本

以下是實作完成後 CI 的必要驗收設計，不是已執行結果。測試永遠使用獨立的零真錢隔離帳本、禁止外網和交易入口；測試信任素材不能在任何正式入口接受。

| 案例 | 應得到的可查證結果 |
|---|---|
| 初始失敗（修前） | 正式入口在沒正式可用的授權交接時先拒絕，沒有連 intake、沒有消耗記號、沒有新寫入者。 |
| 版本 A 然後版本 B | 同一當前政策的 revision／scope hash，兩個各自完整且不同的 release binds，隔離帳本身分不變；各自在原生鎖內只消耗一次；交接全程同一時刻至多一名寫入者，且原生 Worker 入口和受測的實際映像一致。 |
| 政策不可用、偽造、預檢後撤銷 | 去除端點、未認證端點、假權限與 active→revoked 都拒絕；無假票補償，原樣保留備份和原帳，不啟動。 |
| 交叉版本、錯映像、錯帳本 | 版本 A 的成功答覆不能用在版本 B，B 的答覆也不能套回 A。即使指定正確 PR 但換掉真正 OCI、啟動命令或帳本，仍不可開始。 |
| 同一挑戰與 nonce 重播 | 版本相同時也不能重用；已消耗／結果不確定不會把 marker 退回再用。 |
| 寫入者競爭、未確認意圖、實盤注入 | 正式入口無法授權此類操作；沒有第二名寫入者，沒有帳本外變動。 |
| 啟動後故障 | 可用同一隔離帳本執行已核對的回退流程，獨立備份可恢復；不能用 Git 當帳本回滾。 |

既有 check_effective_launch.py 可重用 sanitization 和映像／命令／掛載比較；builder 的 config digest 並非 Docker Desktop 的 manifest digest。覆蓋原生 OneShot.consume 才算正式入口測試，不得以直接呼叫驗證器或手輸成功代替。每項紅燈留下「階段／案例、預期對實際、第一個已確認原因」，不用真實資料作測試。實際換版後另於真實收盤逐幣核對原策略判斷；不把測試或容器啟動當成正常驗收。

### 本輪已實測的無管理員權限傳輸原型

- macOS 真實父子程序在子程序 exec 後以 AF_UNIX 新連線，讀取 kernel 回報的 peer PID 與 UID；CI 在 Linux 使用 SO_PEERCRED。彼此不同的兩個案例來源／映像和 nonce 在同一份模擬政策下可完成，各自留下不同程序與嘗試證據。同 UID 但非預期 PID 的程序在收到挑戰前就被拒絕。舊版本答覆換到新版、跨嘗試、換映像、重播、實盤／未知意圖、政策不可用／撤銷／過期等都拒絕。
- 這段只是程序與通道測試。其父子程序都不是正式授權來源；同 UID 可自行建立另一個程序或檔案，不能因此認定有使用者同意。測試資料無正式帳本、憑證、金鑰及真正的啟動器呼叫。
- Mac 上另用 #191 已載入的實際 Linux/ARM64 映像做兩次隔離反證：不同標準輸入確實得到不同摘要，但兩個容器內都是 PID 1，且 stdin 不是可查核主機 AF_UNIX 對端的 socket。兩次均為無網路、唯讀、無掛載／已核對映像沒有宣告 volume，只執行探針程式、不進正式入口。這不能用來證明 Docker stdin 攜帶主機身分或政策授權。
- 結論：主機內的實際子程序可與嘗試配對，但 Docker stdio 無法把 kernel 證明原樣帶進容器。正式主機政策端和容器可獨立核驗的信任交接仍不成立。不讓測試成功、程式內的 nonce、Docker PID 或任何普通檔案取得正式授權。

### 發布交接格式實測（基於 e80c30e）

新增沒有寫入權限的發布準備函式：只有已簽且符合獨立提供的映像、帳本、範圍等綁定的短效純模擬發布證明，才能組成 Mac 服務讀取的格式。輸出只是待交接資料，不簽發證明、不註冊服務，也不寫入受保護目錄。Mac 服務仍須在運行時獨立核對最新授權。既有 macOS Actions 工作以真正的 CryptoKit 驗測試簽章、交接格式讀回，以及錯範圍、錯簽署者、過期及實盤要求的拒絕。正式發布證明的簽發者與 Mac 服務安裝尚未完成，沒有啟動原帳本。

### macOS 常設政策簽章端（基於 86b6cda）

新增實際呼叫 macOS Security.framework 的 P-256 政策簽章執行檔；只接受短效、結構與時間正確的純模擬政策證明，查找已獨立登錄的專用系統金鑰，公鑰須與安裝時釘選的值相同。它不建立或匯出私鑰、不改系統設定、不重新取得使用者同意，也不簽發新版發布證明。缺正式設定、找不到專用金鑰或公鑰不符時拒絕。使用無持久化的原生測試金鑰校驗簽章與錯誤公鑰拒絕；正式端未安裝，系統金鑰查找及正式發布簽發尚未實地驗成。

The unsigned Mac staging bundle now includes the current-policy signer itself. The packaged-candidate regression first failed with `C11_MAC_PACKAGED_SIGNER_MISSING`; it then executes the actual bundled binary's ephemeral self-test and confirms an unenrolled invocation cannot sign. This does not provision a system key, enroll an app, issue a production release, or start Docker.

Mac preflight now validates independently enrolled signer and logic payload hashes before accepting staged artifacts. Regression first reproduced acceptance of a wrong signer, then verified wrong signer, signer symlink, post-check payload substitution, and valid pinned contents. This is offline package verification, not deployment permission.

The native registrar now calls Apple's ServiceManagement for a fixed daemon label and reports already-enabled or system-approval states without registering again. An unsigned temporary package produced an expected red when the registrar was missing; after implementation it refuses both operations without reaching ServiceManagement. The actual Mac's /Applications directory is group writable, incompatible with the existing protected-ancestor runtime rule, so both native entry points now use the fixed protected Application Support location. No system directory was changed, no publisher was enrolled, no registration was performed, and the original Dry Run remains stopped.

A separate protected-main Actions workflow now prepares GitHub's short-lived provenance for the exact already-replayed artifact: current merged main, exact green PR, original ZIP digest, and matching synthetic/merged trees. It does not run candidate contents, sign owner policy, include the paper ledger, or deploy. Only the isolated publishing job receives GitHub's OIDC/attestation permissions, without checking out the repository. On the Mac side an optional verifier checks the independent workflow revision, current source revision and original sealed artifact bytes, refusing changed or unsigned input. Local red-to-green cases covered wrong/stale PR evidence, malformed archive records and attestation failures. A hosted proof from a genuinely merged release remains a separate gate.

The real Mac responder previously signed a line terminator into the inner policy witness, while the worker intentionally accepts only canonical JSON bytes. Native CryptoKit signatures verified independently, but those exact signed bytes were rejected by the worker's shared verifier. The native round-trip regression now checks the worker's actual parser and verifier after receiving each signed reply. The transport keeps its outer line delimiter; the inner signed document no longer includes it. Both bound fixture releases pass the unchanged authorization rules; revoked or misbound policy still refuses. A fresh, release-bound Mac endpoint probe is available before attaching Docker and never starts a worker on its own.

Release provenance now uses a reusable signer pinned to a complete reviewed commit SHA; the signer independently checks the release using a separate pinned validator commit. Each protected-main release has its own checked source SHA, while the enrolled signer revision is fixed. Do not squash away the signer and validator commits when merging this PR. The Mac can now probe the actually installed daemon using only protected enrollment pins and the staged release. A successful probe is not a running container. Both real independently hosted attestation bundles and service registration remain to be verified.

The previously green macOS check deleted the only copy of its staged application at exit; the pre-fix handoff test returned C11_TESTED_MAC_STAGING_ARTIFACT_MISSING. The macOS job now exports the exact unsigned archive and tests a fresh extraction (including malformed enrollment refusal and a deliberately altered disposable copy). CI publishes that unmodified archive with its checked source SHA and file digests as an explicitly unsigned staging artifact. This exports reviewable inputs without installing a privileged helper, provisioning credentials, publishing an operational receipt, or touching the original ledger.

The Mac staging ZIP now has a separately validated GitHub provenance subject. Its producer requires the same protected-main, exact green PR, native Mac and ARM64 checks as the Worker, and verifies this artifact's exact run/head, archive bytes, tested source tree and unsigned ARM64 package contents. Its recipient refuses the Worker signer and predicate for this different subject. No macOS publisher certificate, account, credential, enrollment, permission grant or startup action is produced by this path.
