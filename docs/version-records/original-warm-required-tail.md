# Original warm required contiguous minute tail prototype

Base: #169 at `1f50be25a408445f49576cbef6f2fae523d5c359`. This independent
prototype is not merged into #169 and does not authorize deployment.

The entry warm route's inherited `DEFAULT=30` came from transport sizing
commit f5512949, not the native entry signal. The original projected terminal
quarter consumes fifteen true minutes when no previous five-minute interval
is missing. Its final strategy material uses the last ten minutes. An earlier
missing 5m interval moves the start of the authenticated contiguous native
receipt to that interval only. The exit contour's genuine preceding
30-minute horizon and its leading-minute recovery are untouched.

Regression RED: a ready prefix requested 30 rather than the 15 needed
(`C11_INHERITED_WARM_FETCH_EXCEEDS_ORIGINAL_REQUIRED_SPAN`). GREEN: the
cases request 15/20/25/55/170 under different missing prefix intervals and
match the old original strategy inputs and computed 5m/15m bars. Existing
optional sparse ranges, short reply retention and no extra reciprocal wire
tests still apply. No strategy size, amount, price, or decision changes.

Unresolved acceptance: a single original native transport receipt is still
contiguous from its oldest necessary timestamp to the close. Complete sparse
recovery would require authenticated disjoint receipt composition and durable
per-row source attribution, beyond reducing the inherited floor. Existing
unattached/forensic triad transport and the no-RPD observation shortcut are
untouched. Full installed managed-position exit/entry and latest exact
GitHub verification have not yet run for this diagnostic branch.
