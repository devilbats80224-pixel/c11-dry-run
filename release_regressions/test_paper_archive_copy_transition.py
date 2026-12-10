from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from paper_archive_copy_transition import stage_archive_binding

NAME = 'observer-native-owned-v1.sqlite'
SOURCE = 'native-freqtrade-paper'
OLD = '{"ledger":"' + 'a'*64 + '"}'
NEW = '{"ledger":"' + 'b'*64 + '"}'

class ArchiveCopyTransitionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.src = self.root/'archive'/NAME
        self.dst = self.root/'stage'/NAME
        self.src.parent.mkdir()
        self.dst.parent.mkdir(mode=0o700)
        with sqlite3.connect(self.src) as c:
            c.executescript('CREATE TABLE source_bucket (source TEXT PRIMARY KEY, binding TEXT NOT NULL);'
                            'CREATE TABLE native_position_sample (ledger TEXT, seen_ms INTEGER, digest TEXT, raw TEXT);')
            c.execute('INSERT INTO source_bucket VALUES (?,?)',(SOURCE,OLD))
            c.execute('INSERT INTO native_position_sample VALUES (?,?,?,?)',('a'*64,101,'d'*64,'old evidence'))
        self.pin=sha256(self.src.read_bytes()).hexdigest()

    def call(self, **changes):
        return stage_archive_binding(**(dict(source=self.src,destination=self.dst,source_sha=self.pin,
                                             expected_binding=OLD,destination_binding=NEW) | changes))

    def test_stage_updates_only_source_metadata_in_new_copy(self):
        receipt = self.call()
        with sqlite3.connect(self.dst) as c:
            self.assertEqual(c.execute('select binding from source_bucket').fetchone(),(NEW,))
            self.assertEqual(c.execute('select * from native_position_sample').fetchone(),('a'*64,101,'d'*64,'old evidence'))
        self.assertEqual(sha256(self.src.read_bytes()).hexdigest(),self.pin)
        self.assertEqual(receipt['destination_sha'],sha256(self.dst.read_bytes()).hexdigest())

    def test_cannot_reuse_destination_or_unsafe_owner_binding(self):
        for delta in (dict(source_sha='c'*64),dict(expected_binding=NEW,destination_binding=OLD),
                      dict(destination_binding='{"other":7}'),dict(destination=self.src)):
            with self.subTest(delta=delta),self.assertRaises(ValueError): self.call(**delta)
        self.assertFalse(self.dst.exists())
        self.call()
        with self.assertRaises(ValueError): self.call()

    def test_wal_sidecar_refused(self):
        self.src.with_name(NAME+'-wal').write_bytes(b'synthetic unexpected sidecar')
        with self.assertRaises(ValueError): self.call()

if __name__ == '__main__':
    unittest.main()
