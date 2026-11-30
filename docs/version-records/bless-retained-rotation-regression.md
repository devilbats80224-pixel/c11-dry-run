# C11：BLESS 舊暖機資料跨同輪候選更新

## 基於哪一版
49624d3515f7d9f322d7f334a65317856819588b

## 改了什麼
新增 ARM64 封裝回歸，以模擬 K 線重建 BLESS 現場兩代候選、過舊但曾運算的 RPD、可用近期基底和另一幣 COAI 持倉。沒有修改執行路徑。

## 解決了什麼
檢查過期候選不可寫入，且相同幣別、收盤和市場起點的新有效候選能接續同一份已驗的暖機資料。測試檢查舊 RPD 封存、兩種 ATR 斷點和終端原 K 不變。Mac 現役 #77 隔離映像確實在第一個可安裝新候選後沒有產生新契約，對照 #82 中既有的單幣持倉核驗修法；沒有修改現役。

## 尚未解決或未驗證
此案例驗的是資料安裝，不是 BLESS 原策略訊號、下單或同時間全部候選；不做換版或發行。真實現場收盤須於最終映像部署後另驗。

## 保留項目與驗證
隔離 #77 應重現無保留契約；只換既有 #82 暖機模組應通過相同檢查。GitHub Actions 另以實際候選 ARM64 映像重跑。保留候選時限、同幣持倉、待委託及未對帳阻擋，不增添策略或行情來源。

### Original offer witness

The packaged installed cursor refuses the old RPD gap before install. At the same incident-relative clock, the refreshed generation with the rebuilt durable prefix offers exactly one BLESS current native minute task, not a three-lane fallback or an expired wire. This is still a deterministic market/roster fixture, not proof of a completed wire, native strategy decision, allowance, or fill.

### Original strategy callback boundary

The incident-shape fixture now continues through the original plan, receipt sanitizer/adapter and warm owner to a committed 260-quarter analyzed frame. The original packaged C11 entry-trend method and policy observe one defined `NO_SIGNAL` (not `UNKNOWN` or a missing callback), confirm exact RPD availability and leave entry clear. The duplicate callback is refused. The preserved timing and pair are based on the observed incident; candle prices, network response and ranked OI are deterministic fixtures and cannot establish the historical BLESS buy/no-buy outcome or public connectivity. The outer Worker loop and actual paper fills are not part of this regression.
