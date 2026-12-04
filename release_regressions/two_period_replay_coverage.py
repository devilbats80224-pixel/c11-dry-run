"""Modeled historical coverage gate, not a replay engine or wallet proof.

Callers supply exact current image and independently reviewed input pins and
a verifier for durable receipts. No in-band pass flag grants authority.
"""
import re

# Closed decision-clock windows, end-exclusive, in Taipei time.
PERIODS = {
    'october': (1790784000000, 1793462400000),
    'november': (1793462400000, 1794844800000),
}
_FIELDS = {'period','start_ms','stop_ms','clocks','candidate_keys','image','inputs','outcomes',
           'mode','notes'}
_HEX = re.compile(r'[0-9a-f]{64}')
_IMAGE = re.compile(r'sha256:[0-9a-f]{64}')


def valid(pattern, value):
    return type(value) is str and bool(pattern.fullmatch(value))


def require_both(reports, *, expected_image, expected_inputs, expected_counts, verify_receipt):
    if (type(reports) is not list or len(reports) != len(PERIODS)
            or any(type(r) is not dict or set(r) != _FIELDS for r in reports)
            or any(type(r['period']) is not str for r in reports)
            or set(r['period'] for r in reports) != set(PERIODS)):
        raise ValueError('C11_REPLAY_PERIOD_INVENTORY')
    if (not valid(_IMAGE,expected_image) or type(expected_inputs) is not dict
            or set(expected_inputs)!=set(PERIODS)
            or not all(valid(_HEX,x) for x in expected_inputs.values())
            or type(expected_counts) is not dict or set(expected_counts)!=set(PERIODS)
            or any(type(n) is not int or n<=0 for n in expected_counts.values())):
        raise ValueError('C11_REPLAY_EXTERNAL_PINS_REQUIRED')
    if any(not valid(_IMAGE,r['image']) for r in reports):
        raise ValueError('C11_REPLAY_WRONG_CANDIDATE_IMAGE')
    if len({r['image'] for r in reports})!=1:
        raise ValueError('C11_REPLAY_DIFFERENT_IMAGES')

    for r in reports:
        name = r['period']
        clock_scope=tuple(r[k] for k in ('start_ms','stop_ms','clocks','candidate_keys'))
        begin,end=PERIODS[name]
        required=(begin,end,(end-begin)//300_000,expected_counts[name])
        if not all(type(x) is int for x in clock_scope) or clock_scope!=required:
            raise ValueError('C11_REPLAY_PERIOD_SCOPE '+name)
        if r['image']!=expected_image:
            raise ValueError('C11_REPLAY_WRONG_CANDIDATE_IMAGE '+name)
        if r['inputs']!=expected_inputs[name]:
            raise ValueError('C11_REPLAY_WRONG_INPUT_PIN '+name)
        if not valid(_HEX,r['outcomes']) or r['mode'] not in ('fresh','reused'):
            raise ValueError('C11_REPLAY_INVALID_RECEIPT '+name)
        if verify_receipt(r) is not True:
            raise ValueError('C11_REPLAY_RECEIPT_NOT_VERIFIED '+name)
    return 'BOTH_MODELED_REPLAY_WINDOWS_VERIFIED_NOT_WALLET'
