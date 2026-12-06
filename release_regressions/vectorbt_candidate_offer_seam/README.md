# Test-only candidate offer seam

Requires a fresh disconnected runner per arm. Do not execute the archive
in the worktree or treat adapter component tests as portfolio acceptance.

1. Independently pin exact installed candidate package and exhaustive
   candidate/pair×close×route scope derived from archived raw eligibility,
   not expected fills. Emit an explicit result at every scoped PRIMARY,
   NW5 and SWEEP event. Digests verify identity, not producer authenticity
   or completeness of a scope invented from outcome data.
2. Execute installed route methods on identical raw candles, independent
   causal RPD and OI20 roster, prior closed H1 and USD OI. Keep causal
   observation timestamps and supply verified input pins. No expected
   decisions or settled trades can be used as inputs to the candidate arm.
3. Use unchanged pinned frozen loader, original prices, fees, tiers,
   funding and slot policies. install_once uses the unchanged 1000-USDT
   continuous portfolio and same IDEAL or STRESS options, including
   trial/half/book risk. Prepare its original independent direct-mode
   parity comparator in scratch, as in the original portable runner.
4. An independently generated offer outside the archived market panel,
   missing slot quote binding, or rejected by the frozen execution
   envelope stops the run. Acquire and pin the missing raw input first.
   No fake trade is produced just to complete the comparison.
5. Compare independent control and candidate outputs. This adapter does
   not claim candidate producer coverage, original-bound P&L or any
   installed live/Docker behavior.

Run the helper's small tests with C11_FROZEN_RUN_SOURCE set to the original
verified run.py; this only compiles its transformed body, never VectorBT.

`run_candidate.py OCT|NOV IDEAL|STRESS` is the candidate arm entrypoint.
Use the original hosted Python 3.12 / VectorBT 1.2.0 image, network off,
an independently hash-verified portable archive read-only at
`/opt/c11-frozen`, the candidate packet read-only at `/opt/c11-candidate`,
and an empty scratch-only output mount at `/out`. Pass package, manifest,
independent expected scope and all raw source digests explicitly. The
runner refuses incomplete or edited input before importing VectorBT.
Its `comparison.json` captures both aggregate results and rail-level output
hashes for review; it never designates an aggregate match as Dry Run parity.

The default required CI runs only the small packet contract tests for both windows. It does not load VectorBT, fetch history, or claim candidate parity. The historical comparison still needs independent native candidate receipts for both windows. Never use previously settled fills as the missing packet.

The v1 archive schema only accepts observations in the first minute after the close. It is not a reader for every current runtime receipt. Do not round late observations into this window or turn them into NO_OFFER. Full parity needs an independently verified eligibility/readiness contract for late observations with their original clocks.
