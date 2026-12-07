"""Verify the Docker mount stays resident throughout an authorized paper switch.

No Docker calls and no authorization. Input is a fresh, complete inspect set
for all running containers with the exact paper volume. This helper requires a
separate, read-only keeper and refuses every additional consumer.
"""
import re

from host_release_readiness import require


def verified_mount_continuity(containers, *, volume, keeper, keeper_image, writer):
    """Require the exact keeper, and exactly the specified writer or none."""
    require(re.fullmatch(r'[0-9a-f]{64}', keeper) is not None
            and re.fullmatch(r'sha256:[0-9a-f]{64}', keeper_image) is not None
            and (writer is None or (writer != keeper and re.fullmatch(r'[0-9a-f]{64}', writer))),
            'C11_MOUNT_CONTINUITY_BAD_ID')
    expected = {keeper} if writer is None else {keeper, writer}
    found = set()
    for info in containers:
        cid = info.get('Id')
        require(cid in expected and cid not in found, 'C11_MOUNT_CONTINUITY_UNEXPECTED_CONSUMER')
        found.add(cid)
        mounts = info.get('Mounts', ())
        ledger = [m for m in mounts if m.get('Name') == volume or m.get('Destination') == '/c11-paper']
        require(info.get('State', {}).get('Running') is True and len(ledger) == 1
                and ledger[0].get('Type') == 'volume' and ledger[0].get('Name') == volume
                and ledger[0].get('Destination') == '/c11-paper'
                and ledger[0].get('RW') is (cid == writer), 'C11_MOUNT_CONTINUITY_BAD_LEDGER_MODE')
        if cid == keeper:
            host = info.get('HostConfig', {})
            require(len(mounts) == 1 and info.get('Image') == keeper_image
                    and host.get('NetworkMode') == 'none' and host.get('ReadonlyRootfs') is True
                    and host.get('Privileged') is False and host.get('CapDrop') == ['ALL'],
                    'C11_MOUNT_CONTINUITY_UNSAFE_KEEPER')
    require(found == expected, 'C11_MOUNT_CONTINUITY_MISSING_CONSUMER')
    return writer
