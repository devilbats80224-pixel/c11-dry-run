# C11 isolated research (not deployment)
This research code reads explicitly fingerprinted owner-provided historical
public market snapshots and archived simulated outcomes. No live exchange,
A1 service, production strategy, ledger modification or deployment is part
of the research. All owner-side receipts, raw source paths and models stay
outside version control; never publish the data or credentials.

- `baseline_labels.py`: terminal lifecycle labels, partial fills and
  deterministic realized total reconciliation.
- `causal_trade_features.py`: prior closed minute, conservative historical
  OI availability. Keep positive endpoint ratio and zero-interior quality
  separately; no imputation or mixing clocks.
- `candidate_panel.py`: four exact known-event source pins, prior market
  features, separately held delayed post-signal proxy targets and actual
  outcome match. Unexecuted events are **not** losses. Costs are scenario
  assumptions, not observed fills.
- `candidate_model_pilot.py`: small LightGBM proxy; purged chronological
  training/validation, frozen threshold on November. A proxy is not a
  shared-wallet replay and not the native FreqAI training route.
- `multihead_candidate_model.py` and `frozen_tail_size.py`: separate predeclared magnitude, downside and tail probability diagnostics, train-only frozen score scale, later candidate scoring without outcomes; native wallet must preserve original capital and match the fixed-risk comparator. No model promotion from the diagnostic.
- `native/`: pinned native FreqAI image, causal data and bounded
  single-symbol/multi-symbol offline probes, including native multi-target
  rolling downside and tail prediction with strictly complete forward labels. Synthetic Spot and real public
  futures probes are explicitly distinct; neither is a C11 wallet result.
  Keep one approved artifact, remove only this run's temporary caches.

Required next stage is native wallet replay of baseline and candidates
under equivalent historical availability, position/capital limits,
fees/funding, measured timing and slippage stress, followed by a genuinely
unseen later period. Compare net equity, drawdown, losing days, risk and
retention of large moves. Do not tune on that later test. Do not use these
research checks as approval to change or start a deployed service.

Regression tests do not need owner data. The CI workflow is separate from
the existing deployment gates and must not relax those gates.
