# Frozen VectorBT candidate-offer source seam

## 基於哪一版
90ea7540578bb2a554b07b9df392fd533aa2462e

Exact candidate integration base; this commit is test-only.

## 改了什麼
Adds a pinned-source A/B input seam in an isolated runner. It verifies installed package, independently derived required pair/close/route scope and immutable source pins, then feeds explicit PRIMARY, NW5, SWEEP output into the exact frozen sizing, order and portfolio settlement code. New files only; original archive and runtime unchanged.

## 解決了什麼
A simple invocation of the old portable loader was not a candidate test: it used frozen expected offers and SWEEP rows as inputs. This adapter refuses absent or partial independent candidate events, incompatible H1/OI observations, missing market/slot envelope, different close, malformed timestamps or unexpected route precedence.

## 尚未解決或未驗證
No independent installed candidate event export or complete historical run was supplied. This adapter alone cannot assert provenance from a manifest digest nor prove selected scope exhaustiveness. No candidate P&L, live parity, archive edit or deployment.

## 保留項目與驗證
Pinned original file compilation and five lightweight contract cases. Old market arrays, fee and funding calculation, leverage tiers, risk sizing, account continuity and original mode flags remain. No reconstructed expected trade or offer fallback.

實際 GitHub 基準檔的 run.py 與本機版因公開封存資料的三個依賴 SHA
不同，不能混用。本支釘住兩段在 #127 通過的獨立封存 SHA；已實跑
兩版的原始檔編譯正例、錯版和更動一個位元的負例。這不代表已執行候選回測。

Added an isolated candidate-arm CLI using the pinned portable archive and
original verified comparator context. It validates complete input before
loading the original VectorBT engine and emits original vs candidate net
realized P&L, equity net, close count, drawdown and output hashes. Its new
unit case proves a missing/modified packet and mislabelled window cannot
enter the runner. No existing tests were removed. This is not yet a full
candidate portfolio run or a deployment.

Candidate input day ranges use the same half-open Taipei interval as the
continuous input shards: opening midnight included, terminal NAV mark excluded
from entry scope. The before-fix test failed with `C11_VECTORBT_SCOPE_IDENTITY`
for the first genuine clock and now also rejects terminal marks as new offers.

Added the hosted shell entrypoint with a read-only archive, launcher and
candidate input, a new result directory, no network, exact image identity
and sanitized first-failure diagnostics. Selected the same tested per-window
runtime limits as the original hosted control (October 2304 MiB, November
840 MiB). The existing Worker build check verifies syntax and runs the
packet and boundary regressions; complete independent inputs are still
required before the standalone portfolio job can run.
