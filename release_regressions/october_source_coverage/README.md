# October source scope and staged native controls

Based on C11 #125 at `d966bc3c6a21483ec49f0309a3501a667656f680`. This is a
read-only evidence addendum. No packages, workflow, services, strategy logic,
wallets, account data, fixtures or frozen #127 inputs are changed or included.

With Python 3.12, NumPy and PyArrow installed, pass the original research roots
explicitly. Original embedded path references must resolve inside these roots.
The checker prints aggregate evidence only; it does not write or fetch data.

```sh
python3 -B release_regressions/october_source_coverage/check.py \
  --assembly <original-market-assembly-root> \
  --archive <original-minute-and-September-15m-root> \
  --warm5 <original-September-5m-receipts-root> \
  --frozen <original-C11-results-root>
python3 -B -m unittest discover -s release_regressions/october_source_coverage
```

Expected for Taipei October 1 00:00 to November 1 00:00 (exclusive): 376
OI-eligible proxy symbols vs 335 in frozen four-timeframe market assembly,
with 5,283 unscored symbol/clocks across the 41 omitted markets. The 5m OI
eligibility is an archived proxy, not a receipt from the running selector.
Of those 5,283 keys, every one has complete latest closed 1m/5m/15m/1h
geometry from pinned public minutes, plus continuous 260-bar NW15 and RPD5
warm-up geometry when pinned older raw 15m/5m archives supply the prefix.
Sources overlap only on paper: where complete minute-derived bars are
available, they own the overlap. Do not silently close newer lower-source
gaps, count future bars, backfill prices, or project missing decisions onto
the original archive. This does not assert direct official H1 warm history
or expanded-universe strategy returns. The source records establish coverage,
not the first moment the running system actually received these bars.

Named original simulated controls (outside the 41, no injected decisions):

- AGT, Taipei 10/1 00:50: first frozen buy, original sweep source READY,
  65,812 units at 0.024109, margin 317.3323016. Preserve initial flat 1,000 U
  simulated wallet and exact receipt/source pins. The recorded subsequent
  ORIGINAL_ARMED_TRAIL_INTRABAR exit uses a historical threshold proxy.
- NIGHT, 10/1 04:25: earliest archived KEEP (NW5 supplement), 42,159 units at 0.03764, margin
  317.372952. In the original continuous wallet AGT was still held. This is
  not the NW15 counterpart used by the packaged case.
- NIGHT, 10/3 17:45: same-symbol primary VETO with no active positions:
  last completed 5m high 0.05031 overtook prior 0.05028, but its close 0.05021
  fell below. Verify the real callback emits a veto and no new trade or order.
  The chronologically earlier NOM veto occurred while already holding NOM,
  so no new trade there does not independently prove a veto reached execution.

The packaged positive counterpart is NIGHT, 10/3 18:45 (flat, a genuine
quarter primary KEEP; the archived same-day offer saw 65,970 units at 0.051,
672.894 simulated margin). The archive callback fixture does not import that
trade, position, size, or a verdict. It submits causal market evidence to the
installed strategy and tests native Freqtrade signal and receipt creation,
not exchange execution or native trade persistence. Archived OI samples
are real and bound to the original historical availability proxy, not a
fabricated historical collector response. RPD is recomputed from the two
retained analytical prefixes, not from an asserted listing genesis. The
portable fixture only includes projected close slices verified against pinned
foundation files. The terminal 1m additionally matches the local frozen
original OHLCV and the original Binance daily ZIP checksum (including its
actual quote volume); these are not received-time claims.
