from hashlib import sha256
import json
import pytest
from clock_trace import (CallbackReceipt, FIVE, LO, MISSING_PUBLISHER, UNKNOWN_NATIVE,
                   candidate_trace, roster, summarize)


def packed(doc):
    raw = json.dumps(doc).encode()
    return raw, sha256(raw).hexdigest()


def clocks(doc=None):
    return roster(*packed({str(LO): ['币安人生USDT', 'AGTUSDT'], str(LO + FIVE): []}
                          if doc is None else doc), LO, LO + 2 * FIVE)


def test_stream_preserves_empty_clock_and_unknown_distinction():
    a = clocks()
    rows = list(candidate_trace(a))
    assert [r['symbol'] for r in rows] == ['AGTUSDT', '币安人生USDT']
    assert all(r['native_terminal'] == UNKNOWN_NATIVE and r['publisher'] == MISSING_PUBLISHER
               and r['modeled_oi_sample'] == LO - FIVE for r in rows)
    summary = summarize(a, rows)
    assert summary['coverage'] == {UNKNOWN_NATIVE: 2}
    assert (summary['clocks'], summary['empty_clock_count'], summary['candidate_keys']) == (2, 1, 2)


@pytest.mark.parametrize('raw,error', [
    (('{"%s":[],"%s":[]}' % (LO, LO)).encode(), 'DUPLICATE_OBJECT_FIELD'),
    (json.dumps({str(LO): ['AGTUSDT', 'AGTUSDT'], str(LO + FIVE): []}).encode(),
     'INVALID_OR_DUPLICATE_CANDIDATE'),
    (json.dumps({str(LO): [], str(LO + FIVE * 2): []}).encode(), 'MISSING_OR_UNEXPECTED_CLOCK'),
    (json.dumps({str(LO): ['../AGTUSDT'], str(LO + FIVE): []}).encode(),
     'INVALID_OR_DUPLICATE_CANDIDATE'),
])
def test_corrupt_clock_inputs_refused(raw, error):
    with pytest.raises(ValueError, match=error):
        roster(raw, sha256(raw).hexdigest(), LO, LO + 2 * FIVE)


def test_native_receipts_stay_distinct_from_absent_and_cannot_overwrite_scope():
    a = clocks()
    def native(x):
        if x.symbol == 'AGTUSDT':
            return CallbackReceipt(x.clock, x.symbol, 'STRATEGY_VETO', 'CONTROL_VETO', None,
                                   'f' * 64, 'synthetic unit-test stub; not historical')
        return None
    rows = list(candidate_trace(a, native))
    assert rows[0]['native_terminal']['verdict'] == 'STRATEGY_VETO'
    assert rows[1]['native_terminal'] == UNKNOWN_NATIVE
    assert all(r['publisher'] == MISSING_PUBLISHER for r in rows)
    assert summarize(a, rows)['coverage'] == {'STRATEGY_VETO': 1, UNKNOWN_NATIVE: 1}
    with pytest.raises(ValueError, match='NATIVE_RECEIPT_FOREIGN_CLOCK_OR_SYMBOL'):
        list(candidate_trace(a, lambda x: CallbackReceipt(x.clock + FIVE, x.symbol, 'NO_SIGNAL',
                             'CONTROL', None, 'f' * 64, 'synthetic unit-test stub')))
    with pytest.raises(ValueError, match='TRACE_KEY_MISSING_OR_REORDERED'):
        summarize(a, rows[::-1])
