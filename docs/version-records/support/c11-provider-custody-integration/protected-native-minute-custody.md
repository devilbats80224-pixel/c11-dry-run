# Preserve verified native terminal minutes before ownership rollover

## 基於哪一版
49624d3515f7d9f322d7f334a65317856819588b
Exact #82 candidate. Separate from #110 warm protected read-only callback proofs, and from BLESS/MANTRA state rebuilds.

## 改了什麼
After the existing owner drain and reconciled protection, preserve only the validated closing 1m quarter in a separate data-only SQLite table. Requires age, native source digest, exact locally registered and accepted receipt, original identity, current publisher authority, and existing no-wait protection headroom. Store actual receive time and later owner exposure separately. No canonical candle, RPD, ATR, readable/lease state, callback, or rate-budget changes.

## 解決了什麼
Reproduces the shape of old-scope owner-visible receipt at +26.428s before +26.715s expiry, followed by rollover at +31.462s, using deterministic synthetic market inputs and no copied private snapshot. The installed old module fails the custody assertion; corrected isolated replay preserves verified bytes, keeps canonical strategy data and authority unavailable, and denies expired, unverified, wrong-scope, changed payload, unreconciled/protection-unready, fenced and no-headroom variants.

## 尚未解決或未驗證
This repair preserves source data prospectively. It does not recover already missing historical incident candles, consume the custody record for a fresh scope, claim a callback, or touch any active service. Future adoption must derive original new-scope state from this data after its observed time using explicit current rank and protection; it cannot rebind the old receipt or its lease as entry authority.

## 保留項目與驗證
Existing tariff and acquisition gates, owner resets, route input provenance, application logic and required hosted checks are unchanged. Keep known candle/staging data distinct, exposing only the archived test SQL proof. Test inputs contain no active logs, trades, credentials, or user data.
