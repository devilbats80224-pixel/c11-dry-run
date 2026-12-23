# A1 selected policy owner custody

This is a commissioning contract, not an installation command, launch permit,
or proof that any principal is enrolled.

1. The separate custodian must first establish a persistent, independently
   authenticated *operational selected release role* by presenting a public
   pin, proof of possession and its approved role purpose for the same A1
   installation. Retain the immutable receipt in the root-owned authority
   namespace; no secret or bearer may be sent to the worker. A prior
   `C11_SUPERVISOR_PURE_EPOCH_V1` local permit or hosted build attestation is not
   that receipt. The existing reviewer registration in
   `a1_owner_reviewer_registration.py` commissions only the older unopened
   bootstrap purpose; do not reuse that purpose or its reviewer key.
2. Validate proof of approved provider binary, exact official digest, pinned
   TLS/owner-only loopback, Raft storage identity and independent supported
   recovery custody *before* any service startup or initialization. The old
   pre-init installer creates an unopened root-isolated provider only.
   Its network namespace cannot be assumed reachable from the host or worker.
   Health/metadata output alone is neither custody nor enrollment.
3. After independent release trust and provider custody are verified, enroll
   only one nonexportable policy key on the authorized provider, retaining the
   prior release pin separately. Seal the authenticated owner enrollment and
   nonexportability/version proof in the fixed review registry; unsealed or
   unknown facts refuse. No direct signing endpoint is available to the worker
   or caller. Vault signing-path ACL is not message-purpose enforcement.
4. The existing root controller is the sole caller of a purpose-specific
   broker. It derives the exact enrollment body from the reviewed grant, role
   scope, independent release proof and current install/ledger; it derives boot
   from the reviewed immutable OCI pair and actual restore receipt. The live
   instance input is only a bounded one-shot challenge from the inert selected
   PID 1. Under the exact account reservation, the owner appraiser obtains
   daemon peer, pinned CID/image, pidfd/start ticks/namespaces, cgroup and
   mount+writer identity itself. It does not accept an arbitrary wire or a
   caller-provided expected identity. Sign only the canonical typed owner
   domain, after exclusive durable challenge claim, and re-open the exact
   receipt/lease and same process evidence before returning the locally
   verified signature. Failed/uncertain claims remain consumed. Maximum
   instance lifetime is 30 seconds and never outlives its signed release grant.
5. Exact native package must consume and validate the challenged witness
   before opening PaperState; it must still retain one-writer locking, native
   ACK, independent restore and exact same-account rollback evidence.
   No proof or signature is sufficient by itself. Ordinary compatible
   subsequent upgrades reuse the same policy role and obtain new short
   grants and fresh evidence; credentials are not recreated per version.

A missing independent release enrollment is a hold, including for an
"inactive role" if creating it requires an unreviewed provider or new authority.
No inference from root SSH access, an image cache, sandbox-generated keys,
or a similarly named Mac role. The selected instance verifier is exercised in
hosted fixtures; the current protected native launch does not yet wire it.

## Fixed review files and independent issuer

The existing selected consumer opens `verified-standing-public-trust.json`
and `verified-operational-role.json` in the exact per-epoch root review directory.
Its standing trust schema is `C11_STANDING_ENTRY_TRUST_V1`. The standing trust
hash is pinned in the selected image; both signed enrollment purposes must
authenticate the same canonical role bytes, which are separately pinned. The
release owner must prove independent control of both the release enrollment
and selected grant domain, not just possession of a reviewer public key.
The policy role must never authorize or sign either release domain.

If no previously authorized operational release custodian exists, the one-time
choice is which independently controlled owner principal can assume that
specific release authority (not another annual or per-version approval).
That principal enrolls a nonexportable key in its separately authenticated
custody and delivers only signed challenge and public pin. The existing host
policy custodian enrolls the approved separate policy role independently,
and neither principal can mint the other's trust. Future exact verified CI
artifacts can feed their enrolled controllers' bounded policy gates; the
automated path is gated on exact artifact/rollback provenance, stable scope,
the same audited paper account, and live transition evidence, not arbitrary
release output or raw bytes. The current GitHub provenance signer is not a
stand-in for this separate operational responsibility.

## One-time commissioning candidate: distinct user-owned hardware custody

The existing owner Mac is ARM64 with Swift available. It is a candidate for a
NEW dedicated A1 release signing app/key using
[Apple Secure Enclave P-256](https://developer.apple.com/documentation/security/protecting-keys-with-the-secure-enclave),
not the present Mac C11 key, service, or permission. The A1 root policy service
and laptop release app have separate OS principals and devices; no principal
may export or supply the other key. Reviewed native signatures accept P-256
SEC1 public points and canonical DER. The one user-only action, if this route
is chosen and separately authorized, is to authenticate on their Mac once to
install/authorize the exact dedicated signed app and approve its persistent
public pin using a fresh signed host-and-purpose custody challenge. No private
key or Keychain/Transit secret leaves either device. Actual Secure Enclave
verification, entitlement and ACL test (including wrong app and locked
device) precede any enrollment. Device lock/offline holds a proposed upgrade
without stopping the Oracle incumbent; normal OS unlock is not a per-version
release approval. Do not disable screen lock, Touch ID or existing permissions.

The release app pulls the exact protected main candidate and approved
rollback attestation, validates the immutable protected workflow identity,
same reviewed tree, required green checks and archive/OCI hashes using the
existing protected provenance verifier. Its bounded owner channel must
independently meter exact reviewed scope and same-epoch typed inputs, never
consume a caller-provided signing payload. It issues only selected native
release-domain receipts; A1 policy independently appraises the actual
protected process/lease, signs only the policy domains and releases no key.
Registration and a sterile two-rollout/candidate+rollback proof happen with
no production account access first. Disable the dedicated app/revoke only
its trust receipt if the trial faults, leave prior evidence and incumbent
untouched. This route is a new limited commissioning choice, not an approved
use of current Mac authority. If continuity while the Mac is locked/offline
is mandatory, this is not suitable; a distinct HSM-backed independently
managed service would require a separately approved provider/custodian.
