from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from audit_route_oi_seam import RAW_DAY, compare_day, get_ratio, left_boundary
from build_route_oi_tape import DAY, FIVE, prune

E = 1790784000000


def test_proven_episode_keeps_negative_and_never_manufactures_gap():
    a = E - FIVE - DAY
    b = E - FIVE
    data = {a: '100', b: '120', a - FIVE: '100', b - FIVE: '119'}
    rows = [dict(timestamp=k, sumOpenInterestValue=v) for k, v in data.items()]
    assert dict(prune(rows, [E])) == data
    result = {k: Decimal(v) for k, v in data.items()}
    assert get_ratio(result, E) == Decimal('.20')
    assert left_boundary(result, E) == (E, [])
    del result[a - FIVE]
    assert left_boundary(result, E) == (None, [a - FIVE])


def test_full_overlap_clock_proof_rejects_direct_or_ambiguous_same_key_merge(tmp_path):
    symbol = 'TESTUSDT'
    raw_t = int(datetime(2026, 9, 29, tzinfo=timezone.utc).timestamp()) * 1000
    raw = {raw_t + x * FIVE: Decimal(1000 + x) for x in range(288)}
    name = f'{symbol}-metrics-{RAW_DAY}'
    rows = ['create_time,symbol,sum_open_interest_value']
    for t, v in raw.items():
        stamp = datetime.fromtimestamp(t / 1000, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        rows.append(f'{stamp},{symbol},{v}')
    buf = BytesIO()
    with ZipFile(buf, 'w') as z:
        z.writestr(name + '.csv', '\n'.join(rows))
    zip_path = tmp_path / (name + '.zip')
    zip_path.write_bytes(buf.getvalue())
    zip_path.with_suffix('.zip.CHECKSUM').write_text(sha256(buf.getvalue()).hexdigest() + '  ' + zip_path.name)
    cut = dict((raw_t + (i + 1) * FIVE, raw[raw_t + i * FIVE]) for i in range(190, 287))
    aligned, diag = compare_day(symbol, cut, zip_path)
    assert diag['comparisons'][FIVE] == [97, 97] and diag['comparisons'][0][0] == 0
    assert all(aligned[t] == v for t, v in cut.items())
    assert raw_t not in aligned and aligned[raw_t + FIVE] == raw[raw_t]
    with pytest.raises(ValueError, match='OA_NO_EXACT_CLOCK_MAPPING_PROOF'):
        compare_day(symbol, raw, zip_path)
