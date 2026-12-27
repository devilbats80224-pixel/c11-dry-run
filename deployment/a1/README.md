# C11 A1 Dry Run deployment

This repository owns the Oracle A1 Linux ARM64 deployment contract. The strategy and portable runtime stay in [c11-dry-run](https://github.com/devilbats80224-pixel/c11-dry-run). No trading credentials, host credentials, actual machine configuration, release authorization records, or ledgers belong in this repository. The complete copied paper ledger lives on A1.

## Deploy

1. Verify the selected C11 source commit and official image provenance and record the exact local ARM64 image ID on the host. No mutable image tag is accepted.
2. Verify the separate paper-ledger backup, expected holds and pending intents, OI20 publication and the single-writer condition. Stage an independently authorized, read-only handoff envelope on A1.
3. Render the stopped container plan with `python3 launch_plan.py --help`. Review the rendered parameters against the source release's exact guard constraints. This command neither talks to Docker nor starts a service.
4. Run the upstream candidate image's isolated replay and original-ledger read-only acceptance; then recheck the effective Docker configuration before any authorized start. Verify Dry Run, the first real same-close strategy decision coverage, and continuing risk checks of any existing positions. A container being present or running is not acceptance.

## Rollback

If startup fails, do not start a second writer or reuse a consumed authorization. Retain logs, the rejected image identity, the original ledger and the independent backup. Verify the last known-good approved artifact and issue a fresh handoff for the verified single writer. Do not use Git rollback to replace a paper ledger.

CI uses synthetic inputs only and does not deploy. The target is Oracle A1; no public service endpoint is provisioned in this repo.
