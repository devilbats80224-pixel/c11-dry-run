"""Only executed in a disposable Docker tmpfs by the hosted CI build lane."""
import os

from paper_maintenance_adapter import canonical_lease
from paper_runtime import LOCK, ROOT, PaperState

mount = [r for r in open('/proc/self/mountinfo', encoding='utf-8')
         if r.split()[4] == str(ROOT)]
assert len(mount) == 1 and mount[0].split(' - ')[1].startswith('tmpfs ')
assert os.getuid() == 1000 and os.getgid() == 2000, 'C11_CI_OWNER_IDS'
LOCK.touch(mode=0o600, exist_ok=False)

with PaperState():
    try:
        with canonical_lease():
            raise AssertionError('MAINTENANCE_ENTERED_WHILE_RUNTIME_WAS_WRITER')
    except BlockingIOError:
        pass
with canonical_lease() as held:
    assert held()
    try:
        with PaperState():
            raise AssertionError('RUNTIME_ENTERED_DURING_PAPER_MAINTENANCE')
    except BlockingIOError:
        pass
with PaperState():
    pass
print('C11_PACKAGED_LOCK_EXCLUDES_MAINTENANCE_AND_NATIVE_RUNTIME_IN_BOTH_DIRECTIONS')
