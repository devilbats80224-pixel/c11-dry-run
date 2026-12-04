# November replay partition timing experiment

- Base: `472ac4c29ce1caab308bc9517599dad8093ce6ea`, draft #196 branch; the existing checks remain unchanged.
- Change: an isolated branch-only hosted ARM64 experiment. Compare the current hash split and an eight-bin weighted split of all symbols. Both run the full 16-day window against the same frozen replay image and exact input bytes. No day splits.
- Why: the archive is fixed; historically the slowest November partition held disproportionately many events. Balance the heaviest slice without trading away coverage or changing the runtime or deploy workflow.
- Validation: both paired variants run on the same machine, alternating run order by group; no network, writes only to separate scratch output/state, no retained ledger. Compare every full JSON row by (bar, symbol, route) with independently derived frozen fixture keys; duplicate, missing or changed rows fail. Take the slowest per-group compute time, not a purported wall-clock or production speedup. Required CI remains unchanged.
- Limits: The experiment image is from green prior run 47406362246, not this candidate's deployment artifact. Traffic, runner queue delays and any eventual production/CI adoption are separate.
