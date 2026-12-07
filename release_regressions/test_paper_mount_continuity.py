from copy import deepcopy
import unittest

from host_release_readiness import ReadinessError
from paper_mount_continuity import verified_mount_continuity

KEEPER, OLD, NEW = 'a'*64, 'b'*64, 'c'*64
IMAGE = 'sha256:'+'f'*64
VOLUME = 'synthetic-native-paper-book'


def inspect(cid, writable):
    return {'Id': cid, 'Image': IMAGE, 'State': {'Running': True},
            'Mounts': [{'Name': VOLUME, 'Type': 'volume', 'Destination': '/c11-paper', 'RW': writable}],
            'HostConfig': {'NetworkMode': 'none', 'ReadonlyRootfs': True,
                           'Privileged': False, 'CapDrop': ['ALL']}}


class MountContinuity(unittest.TestCase):
    def check(self, group, writer):
        return verified_mount_continuity(group, volume=VOLUME, keeper=KEEPER,
                                         keeper_image=IMAGE, writer=writer)

    def test_keeper_survives_old_stop_and_new_or_rollback_writer(self):
        keep = inspect(KEEPER, False)
        for writer in (OLD, None, NEW, None, OLD):
            group = [keep] + ([inspect(writer, True)] if writer else [])
            self.assertEqual(self.check(group, writer), writer)

    def test_rejects_missing_wrong_writable_or_networked_keeper(self):
        old, keep = inspect(OLD, True), inspect(KEEPER, False)
        with self.assertRaisesRegex(ReadinessError, 'MISSING_CONSUMER'):
            self.check([old], OLD)
        for change, reason in [
            (lambda k: k['Mounts'][0].update(RW=True), 'BAD_LEDGER_MODE'),
            (lambda k: k['Mounts'][0].update(Name='other'), 'BAD_LEDGER_MODE'),
            (lambda k: k['HostConfig'].update(NetworkMode='public'), 'UNSAFE_KEEPER'),
            (lambda k: k.update(Image='sha256:'+'d'*64), 'UNSAFE_KEEPER'),
        ]:
            unlike = deepcopy(keep)
            change(unlike)
            with self.assertRaisesRegex(ReadinessError, reason):
                self.check([old, unlike], OLD)
        with self.assertRaisesRegex(ReadinessError, 'UNEXPECTED_CONSUMER'):
            self.check([old, keep, inspect(NEW, True)], OLD)


if __name__ == '__main__':
    unittest.main()
