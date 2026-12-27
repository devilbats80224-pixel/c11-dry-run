# C11 × NautilusTrader market-data lab
獨立公開的行情 A/B 實驗。沒有帳本、C11 策略程式、金鑰、下單路徑或自動部署。現役 C11 不受影響。

## 基準與範圍
- 公開 Binance USD-M 日檔：BTCUSDT、ETHUSDT，2026-10-01 00:00–01:00 UTC；120 根 1m、8 根 15m。原始四個 ZIP 的公開 SHA-256 已比對，來源及雜湊見 `fixtures/binance-public.json`。
- A 使用 CCXT Binance USD-M 真實 OHLCV parser；額外的報價成交額和成交筆數從原始 Binance 欄位保留。B 使用 NautilusTrader 1.231.0 的真實 `BinanceKline → BinanceBar`，不是自己取名的假 adapter。統一為 Binance 開盤和收盤時間，保留 quote volume 與 trade count。
- 同一份行情、同一個測試交接層、同樣注入 1 / 4 / 11 根缺口、一次候選換批、倒序補齊、重複到達，以及 1m 缺一根時改用 15m。備援價差僅在測試內故意產生；公開原始 K 線未改。
- 每次應交付 8 個幣種×收盤組合（每幣 4），不得重複；真實 1m 合成和交易所 15m 必須吻合。交付指測試接收點，**不是原 C11 策略已判斷**。
- 兩邊相同不表示 NautilusTrader 效能更好。這個階段不證明 live WebSocket、真實斷線恢復、REST 限流，或 C11 落庫後原生策略承接。下一階段須在同一 Mac 同時跑 Binance 公開流，製造同樣斷線，核對找回的 K 線與耗時，再用專案內原本的 #188/#189 原生案例做整鏈。不要公開原策略或模擬帳本。
- 未指定 CD；此實驗沒有運行交易服務。

## 重現
Requires Python 3.12 and a compatible wheel. The online `latest` Nautilus docs currently describe 2.x; use the pinned 1.x APIs in this repository.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B replay.py
# Optional independent reacquisition (only official public endpoints)
.venv/bin/python -B fixtures/fetch_public.py > /tmp/binance-public.json
cmp fixtures/binance-public.json /tmp/binance-public.json
```

## 版本紀錄
初版建於 GitHub 自動產生的空白 README。加入兩個官方庫解碼、公開已核對測資、缺口與備援的離線測試和 GitHub Actions；無刪除前版行為。未驗實際斷線和原策略輸出，不可拿這版換現役。

GitHub Actions 設定尚待具有 workflow 寫入權限的方式提交；這份草稿不可先合併。本機測試不當成 Actions。

## 公開連線實測（不納入離線 CI）
`.venv/bin/python -B public_ws_probe.py` 讓 NautilusTrader WebSocket 客戶端與 CCXT Pro 各開一條 Binance 公開連線、等 BTCUSDT 下一個 1m 收盤後清理連線。前者直接讀取 Binance 收盤旗標，後者以收到下一分鐘 K 線判斷前一根已結束。兩個觀測不是延遲跑分；本步不驗斷線補齊。有地區限制、外部網路問題或收不到下一根時，回報實際錯誤。

`.venv/bin/python -B public_rest_probe.py` 另以兩套原生 HTTP 客戶端各自發送公開 USD-M K 線請求，統一以 Binance 伺服器時間切出最近四根已收盤的 1m／15m K 線。比較幣種、開收盤時間、OHLCV、報價成交額及成交筆數；單次請求耗時只是收據，不是吞吐量或穩定性排名。

`.venv/bin/python -B public_disconnect_probe.py` 是可重現的受控斷線：先等兩個 SDK 確認同一根 BTC 收盤，主動關閉兩條連線，跨過下一根收盤後再重連。共同的公開 REST 補回斷線區間；兩個 parser 核對補回值，兩條真實 WebSocket 再各自收到同一個新收盤。這是應用層控制的重連與補數，不是 SDK 會自動補歷史，也不是 C11 整體切換驗證。

2026-12-03 18:58 台北開盤的 BTC 1m K 線為實際留空區間。共同 REST 用約 0.09 秒補回，重連後下一根兩邊一致；另外用各 SDK 的 REST 客戶端重新取得該根，回傳一致。一次實驗不能用來判定誰比較穩或比較快。

## Original C11 strategy (separate offline acceptance)

The historical NIGHT fixture and unchanged reference driver are pinned to C11
merge `cbe830efc9a31845d7347d47de1ede4fe2a36d97` (#191). Use the matching
locally loaded C11 OCI image and its matching archive:

```bash
PYTHON=.venv/bin/python bash run_c11_native_probe.sh \
  /absolute/c11/hosted_worker /absolute/isolated-image.tar.gz
```

The lab converts the archived OHLCV and quote volume through each backend,
rebuilds exact 1m ranges for 1, 4, 11, and 15 missing minutes, and feeds the
packaged C11/Freqtrade strategy's actual entry callback with the same OI inputs.
One original rejection and one native allow receipt must match. Missing or
future closing minutes must remain unavailable, not be called a strategy reject.
A duplicate recovery delivery is injected once per recovered window. The image
uses no network or account mounts and no orders are created. The archived 15m
and 5m history is intentionally identical for this A/B. This is not the entire
live scheduler/fallback, not a return backtest, and not a stability verdict.
Hosted lab CI tests the adapter and recovery. The pinned native-image check
runs separately using the original isolated release artifact.

## Paired public feed acceptance

Run `python -B live_pair.py > paired.jsonl` inside the pinned environment.
Both adapters accept the exchange's final candle flag, rather than comparing a
final event from one adapter to the next-minute event from the other. The
short pilot uses BTC and ETH, five predetermined closes, and two shared
disconnects. Each adapter independently queries the exact missing bar and
records received bars, discrepancies, duplicate deliveries and recovery timing.
The offline CI covers the common close rule and duplicate/conflict accounting.
A production comparison also needs repeated simultaneous 15m windows, a
changing candidate set, the real original-strategy callbacks and an
authoritative eligible-candidate denominator. An isolated missing strategy
receipt is not classified as an original strategy veto.

## Read an existing OI20 publisher without changing it

Use the original C11 #191 image described above and the verified existing
**public output** volume of the publisher (not private state or credentials).

```bash
PYTHON=.venv/bin/python bash run_oi20_lab.sh VERIFIED_PUBLICATION_VOLUME 105
```

The isolated reader uses the packaged C11 publication protocol and exact
contract classifier, which fetches public Binance exchangeInfo. It passes
fresh eligible candidates and their expiry directly to Nautilus via a local
pipe. The Nautilus process changes subscriptions when the roster changes.
No fixed list or count, no manual transfer, no secrets, no orders, no live
or simulated account/ledger mount, and no publication writes. Output logs
only counts and generations. This bounded test verifies delivery of the live
candidate roster and reception of public final 1m bars, not yet coverage of
every candidate or C11 live-strategy acceptance.


### OI20 candle timing evidence

The live lab reports public candles separately from strategy outcomes. A close is
associated with the generation this consumer had adopted **at the candle close**,
not the generation active at receipt. A retained symbol whose new roster arrives
after an uncovered close is recorded as a late observation, not counted against
the old generation. A candle delayed until after its original lease expires can
still be attributed to its original close; that does not authorize a strategy
decision or an order. The per-candle record separates source receipt, local roster
adoption, close and candle receipt. An unobserved pre-capture window is not
filled in from hindsight.

The table is a lab observation, not the production C11 eligibility denominator.
The live command is still a subscription smoke test, not a strategy or SDK
reliability verdict. A paired OI20 comparison must give both adapters the same
verified roster history and account for recovery and original strategy receipts
per symbol/close. The fixed-symbol paired pilot above remains a transport test.
