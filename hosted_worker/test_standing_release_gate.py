"""Fail-closed bridge to an independently enrolled policy authority."""
import runpy
from pathlib import Path
from standing_release_gate import StandingReleaseGate
from binding import Hold

f=runpy.run_path(str(Path(__file__).with_name('test_standing_release_receipt.py')))
challenge_log=[]
state='active'
replay=False

def get_current(challenge, ticket_digest):
    replay_challenge=challenge_log[0] if replay else challenge
    challenge_log.append(challenge)
    p=f['raw'](dict(f['witness'],challenge=replay_challenge,
                    receipt_sha256=ticket_digest,state=state))
    return p,f['policy_authority'].sign(p)

gate=StandingReleaseGate(f['good'],f['sig'],f['public'],f['bind'],f['policy_key'],
                         get_current,lambda:f['now'])
gate.assert_current()
gate.assert_current()
assert len(challenge_log)==2 and len(set(challenge_log))==2
replay=True
try: gate.assert_current()
except Hold as e: assert str(e)=='C11_STANDING_RELEASE_NOT_CURRENT'
else: raise AssertionError('C11_STALE_PREFLIGHT_STATUS_REUSED_AT_LOCK')
replay=False
state='revoked'
try: gate.assert_current()
except Hold as e: assert str(e)=='C11_STANDING_RELEASE_NOT_CURRENT'
else: raise AssertionError('C11_REVOKED_AFTER_PREFLIGHT_ACCEPTED_AT_LOCK')
print('C11_STANDING_POLICY_REPROVED_WITH_FRESH_CHALLENGE_AT_CONSUME')
