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
