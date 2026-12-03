"""Real inherited pipes and independently signed replies; no actual service."""
import json
import os
from pathlib import Path
import runpy
from threading import Thread

from binding import Hold, canonical
from standing_launch_wire import PolicyWire
from standing_release_gate import StandingReleaseGate

f=runpy.run_path(str(Path(__file__).with_name('test_standing_release_receipt.py')))
sent=[]
req_r,req_w=os.pipe()
rep_r,rep_w=os.pipe()

def broker():
    with os.fdopen(req_r,'rb') as inp, os.fdopen(rep_w,'wb',buffering=0) as out:
        for state in ('active','active','revoked','truncated'):
            p=json.loads(inp.readline())
            assert set(p)=={'challenge','receipt_sha256','schema'} and p['schema']=='C11_POLICY_PROBE_V1'
            sent.append(p['challenge'])
            raw=f['raw'](dict(f['witness'],challenge=p['challenge'],
                                  receipt_sha256=p['receipt_sha256'],state=state))
            encoded=canonical({'schema':'C11_POLICY_REPLY_V1','status':raw.hex(),
                                  'signature':f['policy_authority'].sign(raw).hex()})
            out.write(encoded+(b'\n' if state!='truncated' else b''))

t=Thread(target=broker,daemon=True)
t.start()
try:
    gate=StandingReleaseGate(f['good'],f['sig'],f['public'],f['bind'],f['policy_key'],
                             PolicyWire(rep_r,req_w,timeout_s=1),lambda:f['now'])
    gate.assert_current();gate.assert_current()
    assert len(sent)==2 and sent[0]!=sent[1]
    for _ in range(2):
        try:
            gate.assert_current()
        except Hold as e:
            assert str(e)=='C11_STANDING_RELEASE_NOT_CURRENT'
        else:
            raise AssertionError('C11_LAUNCH_WIRE_INVALID_PROOF_ACCEPTED')
finally:
    os.close(req_w);os.close(rep_r)
    t.join(timeout=2)
assert len(set(sent))==4 and not t.is_alive()
print('C11_STANDING_LAUNCH_WIRE_AUTHENTIC_RECHECK_PASS')
