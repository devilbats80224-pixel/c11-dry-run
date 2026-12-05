import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from full_history_snapshot import digest, stage


FIRST = "nov01-public/ALPHA-1m-2026-10-01.zip"
SECOND = "lista-public/BETA-1m-2026-10-02.zip"
CONTENTS = {FIRST: b"first", SECOND: b"second"}
ENTRIES = {name: {"sha256": digest(value), "url": name} for name, value in CONTENTS.items()}


def tape(path, contents):
    with tarfile.open(path, "w:gz") as bundle:
        for name, raw in contents.items():
            member = tarfile.TarInfo(name)
            member.size = len(raw)
            bundle.addfile(member, io.BytesIO(raw))


class HistorySnapshot(unittest.TestCase):
    def test_complete_verified_tape_contacts_no_venue(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "fixture.tar.gz"
            tape(bundle, CONTENTS)
            def unexpected(url):
                self.fail(f"expected no fresh history download; got {url}")
            actual = stage(ENTRIES, root / "out", bundle, unexpected)
            self.assertEqual(actual, (2, 0))
            self.assertEqual((root / "out" / FIRST).read_bytes(), CONTENTS[FIRST])
            self.assertEqual((root / "out" / (FIRST + ".CHECKSUM")).read_text().split(),
                             [ENTRIES[FIRST]["sha256"], Path(FIRST).name])

    def test_bad_snapshot_member_triggers_only_its_pinned_fallback(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "fixture.tar.gz"
            tape(bundle, {**CONTENTS, SECOND: b"corrupt"})
            requests = []
            def restore(url):
                requests.append(url)
                return CONTENTS[url]
            self.assertEqual(stage(ENTRIES, root / "out", bundle, restore), (1, 1))
            self.assertEqual(requests, [SECOND])

    def test_changed_public_history_is_rejected_without_materializing(self):
        with TemporaryDirectory() as temp:
            output = Path(temp) / "out"
            with self.assertRaisesRegex(ValueError, "C11_HISTORY_SNAPSHOT_PUBLISHED_DIGEST_MISMATCH"):
                stage(ENTRIES, output, download=lambda _: b"new bytes")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
