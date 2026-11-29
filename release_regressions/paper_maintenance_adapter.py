"""Use the canonical C11 paper runtime writer lock for one stopped adjustment."""
from contextlib import contextmanager
from hashlib import file_digest
import os
from pathlib import Path

from paper_runtime import LOCK, ROOT, PaperState, verify_state_file
from stopped_paper_adjustment import JOURNAL, LEDGER, apply_stopped, fingerprint, identity


def file_sha(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


@contextmanager
def canonical_lease():
    # The observer and runtime use this same existing lock file. Never create
    # an alternate lock or rely solely on container listing for exclusion.
    lock_id = identity(LOCK)
    with PaperState() as state:
        def held():
            state.check_locked()
            return identity(LOCK) == lock_id
        yield held


def post_with_verified_backup(raw_plan, plan_sha, expected_pair, backup_root, backup_hashes):
    """Operator seam; never starts/stops Docker, reads keys, or executes orders."""
    backup_root = Path(backup_root)
    if (not backup_root.is_absolute() or backup_root.resolve(strict=True) != backup_root
            or not os.statvfs(backup_root).f_flag & os.ST_RDONLY):
        raise ValueError('C11_STOPPED_PAPER_UNSEALED_BACKUP')
    names=(LEDGER, JOURNAL)
    reference=[]
    for name in names:
        path=backup_root/name
        ident=identity(path)
        if ident[0] == ROOT.stat().st_dev or file_sha(path)!=backup_hashes[name]:
            raise ValueError('C11_STOPPED_PAPER_UNVERIFIED_BACKUP')
        reference.append(fingerprint(path))

    @contextmanager
    def checked_lease():
        with canonical_lease() as locked:
            def held():
                for name in names:
                    verify_state_file(ROOT/name)
                return locked() and tuple(identity(ROOT/name) for name in names)==expected_pair
            yield held

    return apply_stopped(ROOT, raw_plan, plan_sha, checked_lease, reference=tuple(reference))
