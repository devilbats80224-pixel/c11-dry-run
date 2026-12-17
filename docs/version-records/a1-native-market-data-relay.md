# 公開 K 線、OI 與歷史檔案的原生 relay 接入候選

## 基於哪一版
42b4496d62a900b8890a98d1e3a5336adb9da7df

## 改了什麼
- 同步與非同步原生 CCXT 以明確傳入的 Unix relay 取得 K 線；沿用原本的來源、範圍、授權、K 線格點、列數與數值檢查。
- 接入當前及歷史 OI 與獨立的官方封存 relay；原封存及 OPG 路徑檔案位元不動。保留原始 bytes、核對狀態、原有 429 暫停與 503 處置；未啟用 relay 的直接運行路徑不切換。
- 把回歸加入實際候選 Worker 的 ARM64 既有封裝檢查，不執行帳本或下單。

## 解決了什麼
- 孤立執行時，同一個固定公開來源、local peer 與 SHA 回執能供這些原生資料客戶端使用；傳入 relay 後不因 429、503 或拒絕而降級直連。

## 尚未解決或未驗證
- 有候選接線和獨立 broker 入口，尚未配置正式主機 socket、服務身分及隔離出口；不代表 A1 已啟動。
- 非同步 relay 取消會取消本機等待，不代表上游已送出的公開 GET 撤回；正式接線須核對已在途請求的時間、限流與取消語意。
- 測試的 ZIP bytes 是傳輸回歸，不冒充正式下載；沒有連到交易所，也不驗證市場可用性。

## 保留項目與驗證
- 封裝首輪抓到舊 async child 的建構 ABI 退步：未啟用 relay 時必須走原本單參數建構。保留雙工不串行驗收；修正測試失敗訊息可直接指出建構階段。
- 修復前保護的歷史驗證指出原封存模組偏離既有 OPG 位元。修復後該模組回復原 SHA，專用封存 relay 另置；只接受精確的 opt-in 前後版本指紋，修改任一位元或進入任何歷史依賴仍拒絕，正式歷史回執要求未改。
- 策略決策、鍵值與模擬帳本不變。修前直接缺原生相容的非同步介面；修後合併回歸 13 項在已固定的 ARM64 Freqtrade/CCXT 依賴中隔離測試。
- 真 Unix peer、原生解析的 decimal 格式與時間順序、429/503、禁止 order 和 before-wire claim 及可執行的候選封裝回歸。

## 一次性主機接線（不隨模擬帳本重裝）
- Broker 唯一入口：封包內 `python -I -B -c 'import sys;sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker"];from paper_public_relay import listener_main;listener_main()'`。由既有主機管理者提供 systemd socket activation 的單一 fd 3；不由程式建立 listener、修改權限或建立任何憑證。
- Socket 單元：只提供 `ListenStream=<已獨立核對的私有 supervisor 控制目錄>/public-market.sock`，`Accept=no`、`SocketUser=root`、`SocketGroup=2000`、`SocketMode=0660`；程序使用已授權之非 root 服務 UID、不增任何 Linux capability，不開主機 TCP 埠。從 Worker 的原有控制掛載只能讀取到固定 `/run/c11-paper-supervisor/public-market.sock`。
- Broker TLS 僅原有兩個固定官方主機的公開 GET；Worker 專用 namespace 仍須和實際已批准的網路／OCI 裝設清單一致，未配置或未確認的環境不啟動。這份程式沒有更改 A1 網路、既有父掛載或 Docker daemon，也不為新模擬帳本新增權限或簽章。
