# Independent C11 modules: deployment contract and market-data research

This branch carries the original public source snapshots into the existing C11 repository without changing Worker, runtime, release, ledger, deployment or native evidence gates. The module directories are independently usable; neither is a runtime import, automated deployment, strategy change, order path or authorization to operate A1.

| Module | Location | Exact upstream snapshot | Status |
|---|---|---|---|
| A1 stopped-plan contract | `deployment/a1/` | `c11-a1-deploy@415702b611e25e6bf28dfb0c6ea6b924ea67a44c` | merged upstream; historical contract, not current host approval |
| Nautilus public paired-feed lab | `research/nautilus-marketdata/` | `c11-nautilus-marketdata-lab@49647be7ae82f15dddf11cf382660631ecf0d7b6` | open upstream PR #4; research only, no production acceptance |

All upstream tree files remain byte-identical at their nested paths. Their nested `.github/workflows/` files are historical provenance, not GitHub workflows at repository root. The new root independent-module workflow runs only synthetic deployment-plan tests and the existing offline public tape tests. Its research dependency versions follow the original pins. It never calls the optional live/public network probes, Docker launch/probe scripts or A1. Those manual historical research recipes remain in the module and have no activation through consolidation.

The existing required C11 PR checks, including native evidence for any unclassified path, remain unchanged. The independent tests are additional evidence, not a substitute for any canonical required check. No CD target is added, changed or invoked. No remote or runtime migration occurs on merge.

The imported source snapshots lacked declared license files; this consolidation preserves their existing source and attribution without asserting a new license. The original Git commit history is retained in the preexisting local source repositories, not imported into public canonical ancestry. Exact source/current digests and upstream paths are recorded in `independent-module-provenance.json`. Future reviewed module changes must retain original `sourceSha256` and `sourceBlob`, update `currentSha256`, and document the reason with `changeNote`; do not rewrite historical provenance.

Only after all current PR checks and independent dependency review are complete should old repositories be considered for retirement. Do not remove the old public URLs, open PR history or external dependencies merely because source was copied. Active A1 and all actual ledgers remain unchanged.
