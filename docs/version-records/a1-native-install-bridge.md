# 一次安裝的 A1 純模擬建立接線

## 基於哪一版
3fadf9ca9768940be49a202c75a3920cc61e05d0

## 改了什麼
- 既有 supervisor 封裝新增 `--prepare-native-epoch` 和 `--bind-public-broker`。分別負責原生空帳本／停止狀態容器，以及單一私有 Unix listener；不改既有啟動許可、策略、清單或公開行情內容。
- 新增一次性的專用 engine 啟動腳本，只在獨立 mount/net namespace 擁有自己的 Docker socket、資料根及內部網路。既有真實公開 OI20 以唯讀來源接入。
- 程式未授予權限；由已核可的 A1 operator 啟動。Broker 不開 TCP listener，驗固定 root 私有套件及 socket 後永久降權，既有公開 GET 路由不放寬。

## 解決了什麼
- 原受保護發布物只有停止→啟動的 supervisor，沒有實際產生剛建立的新資料庫、公開行情 socket 及停止容器。新補的橋接器把這些步驟明確拆開，不需替每個純模擬帳簽名。

## 尚未解決或未驗證
- 仍須由受保護成品建立只加兩個 root-owned 文件的精確衍生映像，並以映像 ID 回填已驗安裝設定；不能拿 disabled 基礎映像直接宣稱已安裝。
- 本案程式碼不代表已寫入 A1、正式啟動或取得第一筆真實原生收盤決策。若任何目錄／網路／掛載或來源證據不符，停止在原階段；不改用共用引擎或原帳本。

## 保留項目與驗證
- 舊 supervisor 執行入口和歷史 OPG bytes 保留。封裝驗證新增確切 scope、錯誤輸入不走 Docker，以及新舊三掛載與 seed 無網路。
- 本機 ARM64 原生 seed 建立空 schema、拒絕重用已初始化狀態，公開行情、帳戶與金鑰不存在於 seed；測試 tmpfs 不能通過正式持久種子入口。

### 順序（只給已授權 operator）
1. 受保護 ZIP 同樹及成品位元核對完成後，一次性在專用引擎的私有路徑建立 root supervisor 安裝、定住映像與公開來源。現有根或意外重名先保全，不覆蓋。
2. 已確認原發佈磁碟身分後，透過 `a1-private-paper-engine.sh --enter <實際已核 OI20 發佈根>` 在專用 transient systemd service 啟動一次。其私人 socket 和資料根不能重用主機 Docker 的同名路徑。
3. 用已安裝的 `a1-fresh-supervise.pyz --prepare-native-epoch --allocate-empty-dirs` 產生一次性新 epoch，外層用 `--bind-public-broker <epoch> <已核 broker manifest SHA> <既有專用無特權 UID>` 建 Unix socket。此步無下單權、不新增任何憑證。
4. 進入同一專用引擎的 mount/net namespace 後用 `--prepare-native-epoch <epoch>` 建唯一明確的 stopped CID。再由同個原主管執行 `--native-supervisor-start <CID>`，最後驗原生狀態；錯誤只可停已知新 CID，保留新舊資料，不自動重試、不停出版者或舊服務。
