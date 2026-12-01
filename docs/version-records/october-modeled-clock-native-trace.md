# October modeled continuous clock and native opening decision trace

Base: integration candidate d2dbf7a8b04b1967f230728fc3c7ab2556c36602.
Test-only; no production, workflow definition, policy, main, wallet, or live
changes. No files were deleted.

Adds a single full-window source iterator over 8,928 Taipei October 5m
clocks, tracking all 129,814 exact modeled symbol/clocks (376 contracts).
The reader sorts identifiers only for reproducible diagnostics. Sorting is
not a rank or a simulated live collector lease. Unknown native outcomes are
never counted as a strategy veto or ordinary no-signal. Unicode market
identifiers are not changed, removed, or mapped to ASCII aliases.

The exact benchmark proxy uses Binance USD OI T=E−5m and T−24h, with
modeled availability at E. The source explicitly has no original historical
OpenMarket response, generation, signed/kernel-bound publisher receipt,
or lease. October 1 00:00 Taipei is the first unmatched publication clock.
The opening modeled roster has 17 symbols. Five are not in the original
V3 bundle (KSM, PHAROS, SOMI, SOON, and XVS) but all 17 are now backed by
15/15 checksum-verified closed official minutes (255 distinct rows) and
exact pinned normalized OHLCV, with quote volume read directly from the ZIP.
The additional 5m source may use the recorded hash-checked original
September 29 delta projection where that original ZIP is no longer
present. Its manifest distinguishes the bytes rehashed here from the
original archival checksum. No raw signed/secret sources are used.

Opening primary callback inputs compile to 400 5m and 260 15m pre-roll
bars for all 17 symbols. The candidate receives no expected decision.
The test invokes actual packaged Freqtrade/C11 entry callback; 400 and
260 5m seed tests expose RPD-origin dependence. The modeled E clock and
analytical seed are test boundaries, not an actual saved historical owner
checkpoint. Native callback route c11_primary only. Exact publisher or
worker receipt, NW5/sweep/exit/lifecycle, historic order book and full-month
native coverage all remain unproven by these probes.

ASSET_SPEC.json lists minimal transport inputs, separate from Git code.
They are reproducible gzip -nc assets. No upload occurred. verify_archive.py
rechecks the original roster and all opening minutes without running the
strategy. build_opening_tape.py projects known official bars and original
pinned sources; hosted_worker/october_opening_primary.py is the packaged
decision probe. hosted_worker/october_candidate_callback_trace.py separately
accounts for exact keyed callback evidence and refuses foreign receipts.
No new hosted run is claimed until that harness runs on this commit's package.
