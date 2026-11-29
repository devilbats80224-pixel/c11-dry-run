"""Verify the exact public input grid for the isolated native LISTA replay."""
from argparse import ArgumentParser
import csv
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

MINUTE = 60_000
START, END = 1795086900000, 1795448700000
CONFLICT_OPEN, CONFLICT_END = 1795446900000, 1795447800000
PINS = {
    '2026-11-19': 'bfb839e9ce7ae7a8423e74231184d675f7cf002e8153bde100b91af7bb95fc23',
    '2026-11-20': '227343ccd5c54582a41bc2a2cca775815570dd653cc23e5f2e0478123b354d0d',
    '2026-11-21': '1ea3eec5a7dd085f06125131f0fe9dce49b66b411686755adf81de3f405fedda',
    '2026-11-22': 'bc94c725d0e198bf0d97b155c048f997f04ce72727bc1074147e42cb868c508f',
    '2026-11-23': '11ed55a785d0337d833d112c143fb55dd7959dfefb37338ac38b7169071f7105',
}


def read_grid(root):
    rows = {}
    for date, expected in PINS.items():
        name = f'LISTAUSDT-1m-{date}'
        path = root / (name + '.zip')
        assert sha256(path.read_bytes()).hexdigest() == expected, ('C11_LISTA_TAPE_DIGEST', date)
        with ZipFile(path) as archive:
            assert archive.namelist() == [name + '.csv']
            with TextIOWrapper(archive.open(name + '.csv'), encoding='ascii', newline='') as stream:
                data = csv.reader(stream)
                header = next(data)
                assert len(header) == 12 and header[0] == 'open_time'
                day = []
                for row in data:
                    assert len(row) == 12
                    t = int(row[0])
                    assert t % MINUTE == 0 and int(row[6]) == t + MINUTE - 1
                    day.append(t)
                    if START <= t < END:
                        assert t not in rows, ('C11_LISTA_TAPE_DUPLICATE', t)
                        rows[t] = row
                assert len(day) == 1440 and day == list(range(day[0], day[0] + 1440 * MINUTE, MINUTE))
    grid = list(range(START, END, MINUTE))
    assert set(rows) == set(grid), ('C11_LISTA_TAPE_INCOMPLETE', len(rows), len(grid))
    assert Decimal(rows[CONFLICT_END - MINUTE][4]) == Decimal('0.08689')
    assert CONFLICT_OPEN in rows
    return [rows[t] for t in grid]


def main():
    p = ArgumentParser()
    p.add_argument('archive_dir', type=Path)
    args = p.parse_args()
    rows = read_grid(args.archive_dir)
    print(json.dumps(dict(symbol='LISTAUSDT', start=START, end=END, rows=len(rows),
                          archived_observed_close='0.08686', verified_minute_close='0.08689',
                          evidence='public_input_only')))
    print('C11_LISTA_EXACT_6030_MINUTE_GRID_VERIFIED')


if __name__ == '__main__':
    main()
