# C11：常設授權與短期啟動憑證分開
## 基於哪一版
cbe830efc9a31845d7347d47de1ede4fe2a36d97

## 改了什麼
加入尚未接到正式入口的驗證器：由獨立受信簽發端在驗收完成後簽發；驗證憑證內政策版本、候選、回退、原帳本、CI 和備份證據綁定，以及簽章和期限。驗證器不簽發、不取得寫入權、不啟動交易。
## 刪了什麼
沒有移除目前的單次核准、消耗收據、唯一寫入者、帳本回退或純模擬限制。
## 解決了什麼
測試驗證即使事前政策確認距離 CI 完成超過 15 分鐘，驗收後簽發的短期憑證仍可獨立驗證；拒絕錯帳本、錯用途、撤銷後版本、錯簽章、提前簽發或過期。
## 尚未解決或未驗證
現有 Dot 授權來源只提供政策文字與版本，不提供受啟動器信任的簽章。須另有獨立簽發端與可驗撤銷狀態，其信任根不能由發布工作或憑證自己宣告。此 PR 尚不能換版；不建立正式金鑰，不修改正式入口或權限。正式整合必須另以實際候選映像驗證啟動、消耗防重、備份、回退及停機前後唯一寫入者。
## 保留項目與驗證
隔離映像的測試只產生程序內臨時金鑰。測試資料、來源 SHA、流程摘要皆不授權現役操作。現有 launch 路徑不變，沒有放寬期限或簽章要求。

## Independent current-policy proof
A release signature alone must not activate a worker. The draft additionally
checks a fresh challenge response signed by a separately enrolled policy key,
bound to the exact release receipt digest and current policy revision. Missing,
revoked, expired, replayed, wrong-release or wrong-key responses fail closed.
Tests use disposable keys; no issuer, owner enrollment, transport, activation
route or production key is added. Before activation, wire an authenticated
status source and re-check using a fresh challenge under the canonical writer
lock; the existing one-use marker must remain authoritative.

## Mac hardware key compatibility
The trust-pin wire format selects Ed25519 or an uncompressed NIST P-256
point. The latter verifies canonical DER ECDSA/SHA-256 signatures from
Secure Enclave. The verifier still rejects role collisions, tampered
payloads, unsupported points and trailing signature data. The offline
fixture does not save a key or exercise a production Keychain.
