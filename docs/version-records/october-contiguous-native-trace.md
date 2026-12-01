# October continuous modeled C11 clock slice

Base: 6486c4ea57f7ccaf1a1b61f4fe35b04157d19001.

Test-only. No application/runtime, strategy, portfolio, order, workflow definition,
production or other existing files changed. Nothing deleted. Guarded simulated
quotes and existing wallet continuity are not part of this validation.

Adds a reusable, continuous source and candidate probe for Oct 1 Taipei
00:00 inclusive to 08:00 exclusive, exactly 96 successive 5m clocks. The original
archive clock map provides 1,379 candidate keys, 28 public contracts, 459 due NW15
callbacks, and 920 NW15 not-due keys. Its reconstructed Binance USD OI uses only
E−5m and E−5m−24h. The presence of the 17 opening candidates is not used as a
substitute for later clock rosters.

The tape binds 28 independently checksum-verified September 30 UTC minute
archives. All 13,832 projected source minutes retain true public quote volume,
with OHLCV compared against the pinned V3 archive or independently pinned
official coverage supplements (22 V3 / 6 additional). All symbols have 400
5m and 260 15m closed pre-roll bars. No expected decisions, wallet state,
order book or position size are input. Public tape 2,286,491 bytes SHA-256
43a546003119173adca68a360ce484108ffb92de8dbaea6c841d016fe9502384.
Transport gzip -nc 767,047 bytes SHA-256
9f75ba11cb58b5ce41121856b02799c68f63011bb757db4085daebab322c1f20.
Provide the already pinned full October roster separately for exact equality.

Packaged runner uses one ephemeral native candle store and one strategy
instance through the entire slice. It advances native RPD recurrence and
official minute-derived 5m/15m cadence even for symbols temporarily ineligible.
The initial analytical RPD source is not a claim of a historical live state
receipt. The modeled close-release clock is not network arrival evidence.

Each row uses symbol, bar_E, route, terminal, reason, analytical_callbacks,
actual_callbacks, source_basis, frame_bound_signal. Here actual_callbacks
counts invocations of the installed Freqtrade strategy callback, not historic
network callbacks; the same invocation is analytical because it uses modeled
authority. These counters are intentionally not additive. NW5 and supplement
rows are unavailable at the first exact original rank/episode boundary rather
than falsely rejecting. NW15 at off-quarter clocks is explicitly not due.

Output JSONL contains one summary and an ordered row for every candidate /
route combination. Independent schema validator checks ordering, count, duplicate
and false-terminal conditions without reading strategy expected values. Hosted
native execution, callable outcomes, complete day/month, actual OpenMarket
generations/leases, NW5/supplement and trade lifecycle remain unverified here.
