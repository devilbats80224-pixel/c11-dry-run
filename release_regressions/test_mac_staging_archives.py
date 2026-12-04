"""Regression for first-step Mac package review; never runs the package."""
from hashlib import sha256
from io import BytesIO
import gzip
import tarfile
import unittest
import zipfile

from mac_staging_archives import BINARIES, DIRECTORIES, FILES, MARKER, PAYLOAD_FILES, TAR
from mac_staging_archives import validate_staging_zip


SOURCE = '1' * 40


def fixture(*, marker=MARKER, source=SOURCE, cpu=None, excluded=None):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as pack:
        for name in sorted(DIRECTORIES):
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            pack.addfile(member)
        for name in sorted(FILES - {excluded}):
            member = tarfile.TarInfo(name)
            member.mode = 0o755 if name in BINARIES else 0o644
            data = (cpu if cpu is not None else b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01'
                    ) if name in BINARIES else b'local fixture'
            member.size = len(data)
            pack.addfile(member, BytesIO(data))
    payload = {TAR: gzip.compress(stream.getvalue()), 'source.sha': (source + '\n').encode(),
               'STAGING_ONLY': marker}
    payload['SHA256SUMS'] = ''.join(sha256(payload[name]).hexdigest() + '  ' + name + '\n'
                                    for name in PAYLOAD_FILES)
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, data in payload.items():
            archive.writestr(name, data)
    return out.getvalue()


def digest(raw):
    return 'sha256:' + sha256(raw).hexdigest()


class StagingArchiveTests(unittest.TestCase):
    def test_correct_package_is_never_approval(self):
        raw = fixture()
        self.assertEqual(validate_staging_zip(raw, digest(raw), SOURCE),
                         'C11_MAC_STAGING_BYTES_VERIFIED_NOT_AUTHORIZED')

    def test_refuse_wrong_package_without_executing_it(self):
        for raw, reason in (
                (fixture(source='2' * 40), 'WRONG_TESTED_SOURCE'),
                (fixture(marker=b'Deployed\n'), 'STAGING_MARKER'),
                (fixture(cpu=b'ARM64 is not an actual header'), 'WRONG_CPU'),
                (fixture(excluded=next(iter(BINARIES))), 'TAR_INVENTORY')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                validate_staging_zip(raw, digest(raw), SOURCE)
        raw = fixture()
        with self.assertRaisesRegex(ValueError, 'ZIP_DIGEST'):
            validate_staging_zip(raw, 'sha256:' + '0' * 64, SOURCE)


if __name__ == '__main__':
    unittest.main()
