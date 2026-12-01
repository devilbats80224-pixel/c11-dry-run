"""Verify minimal NIGHT published-market projection; no fetch, write, account, or strategy."""
import argparse
import csv
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

SOURCE_SHA = '579e40942cc49386a61fe1ebcdbd85b6d0fe01de7e78cf5b5b2c904a956dcb99'
M, Q = 60000, 900000


def open_projection(manifest, payload):
    raw = manifest.read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_SHA, 'C11_NIGHT_MINUTE_MANIFEST_PIN'
    doc = json.loads(raw)
    assert doc['symbol'] == 'NIGHTUSDT' and doc['schema'] == 'binance-official-um-closed-minute-projection-v1'
    assert doc['end_exclusive'] == 1791024300000 and doc['cutoff'] == doc['end_exclusive'] - Q
    assert doc['columns'] == ['open_ms', 'open', 'high', 'low', 'close', 'volume', 'quote_volume']
    assert doc['cutoff'] - doc['origin'] == 401 * Q and doc['rows'] == 6030
    raw = payload.read_bytes()
    assert sha256(raw).hexdigest() == doc['payload_sha256'], 'C11_NIGHT_MINUTE_PAYLOAD_PIN'
    rows = json.loads(raw)
    assert [r[0] for r in rows] == list(range(doc['origin'], doc['end_exclusive'], M))
    assert all(len(r) == 7 for r in rows) and len(rows) == doc['rows']
    return doc, rows


def check_original_archives(manifest, payload, archives):
    doc, rows = open_projection(manifest, payload)
    out = []
    for name, expected, size in doc['sources']:
        source = archives / name
        checksum = archives / (name + '.CHECKSUM')
        assert not source.is_symlink() and not checksum.is_symlink()
        raw = source.read_bytes()
        assert len(raw) == size and sha256(raw).hexdigest() == expected
        assert checksum.read_text().split() == [expected, name], 'C11_NIGHT_ORIGINAL_OFFICIAL_CHECKSUM'
        with ZipFile(source) as packed:
            member = name.removesuffix('.zip') + '.csv'
            assert packed.namelist() == [member]
            with packed.open(member) as f:
                for row in csv.reader(TextIOWrapper(f, encoding='utf-8', newline='')):
                    if not row or not row[0].isdigit():
                        continue
                    t = int(row[0])
                    if doc['origin'] <= t < doc['end_exclusive']:
                        assert int(row[6]) + 1 == t + M, 'C11_NIGHT_SOURCE_CLOSE_CLOCK'
                        out.append([t, *map(float, row[1:6]), float(row[7])])
    assert out == rows, 'C11_NIGHT_RECONSTRUCTED_FROM_DAILIES_DIFFERS'
    print('C11_NIGHT_OFFICIAL_DAILY_SOURCE_PROJECTION_MATCHED', len(doc['sources']), len(out))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('payload', type=Path)
    parser.add_argument('official_archives', type=Path)
    args = parser.parse_args()
    check_original_archives(args.manifest, args.payload, args.official_archives)
