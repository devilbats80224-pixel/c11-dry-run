"""Real installed startup authorization rejects a different predecessor."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

sys.path[:0] = ["/opt/c11_owned_modules", "/opt/c11_worker", "/opt/c11_worker/ports"]
import stage_pin
from authorization_boundary import denial_reason,validate_baked

ROOT = Path("/c11-ci-tools/pin_postmerge_parent.py")
helper = runpy.run_path(str(ROOT))["bind_scope"]
A = "sha256:" + "a" * 64
B = "sha256:" + "b" * 64
R, C = "c" * 64, "d" * 64
SCOPE = dict(schema="C11_COMPATIBLE_SEVEN_PAPER_OPG_PRIOR_ROLL_FORWARD_V1",
             verified_owner_event="Sentinel_" + "1" * 32, parent_image=A,
             candidate_release_manifest=R, seed_catalog_sha=C,
             paper_ledger="/c11-paper/trades.c11.paper.sqlite",
             causal_store="/c11-paper/causal-candles.sqlite",
             accepted_cohort=["BABYUSDT","CYSUSDT","MMTUSDT","OPGUSDT","PHAROSUSDT","RPLUSDT","SAHARAUSDT"],
             quarantined=["AIOTUSDT","LISTAUSDT"], nonce="9" * 64,
             reviewed_from_ms=1_245_000, reviewed_until_ms=1_300_000,
             no_real_orders=True, no_oi_change=True, redacted_log_mode="bounded_docker_local_v1")
def raw(**updates):
    return json.dumps({**SCOPE, **updates}, separators=(",", ":")).encode()
def sha(data):
    return sha256(data).hexdigest()
def check(data, at=1_250_000):
    return validate_baked(data, sha(data), R, C, at)
data = raw()
with patch.object(stage_pin,"RELEASE_PARENT_IMAGE",A,create=True):
    reason=denial_reason(data,sha(data),R,C,1_250_000)
    assert reason is None, "C11_REVIEWED_CURRENT_PREDECESSOR_REFUSED:"+str(reason)
    assert not check(raw(parent_image=B))
    typo = raw(accepted_cohort=[*SCOPE["accepted_cohort"][:5], "RPLUSUSDT", "SAHARAUSDT"])
    assert denial_reason(typo, sha(typo), R, C, 1_250_000) == "ACCEPTED_SCOPE_LIST_MISMATCH"
    assert not check(raw(no_real_orders=False))
    assert not check(data, 1_300_000)
    assert not validate_baked(data, "8"*64,R,C,1_250_000)
with patch.object(stage_pin,"RELEASE_PARENT_IMAGE",None,create=True):
    assert not check(data)
with patch.object(stage_pin,"RELEASE_PARENT_IMAGE",B,create=True):
    assert check(raw(parent_image=B))
    assert not check(data)
stage = f"AUTH_SHA={sha(data)!r}\nRUNTIME_SHA={R!r}\nCATALOG_SHA={C!r}\n"
assert f"RELEASE_PARENT_IMAGE={A!r}" in helper(stage,data,A)
for supplied_stage, supplied_parent in ((stage,B),(stage+f"RELEASE_PARENT_IMAGE={B!r}\n",A)):
    try:
        helper(supplied_stage,data,supplied_parent)
    except ValueError:
        pass
    else:
        raise AssertionError("C11_POSTMERGE_SCOPE_PINNED_WRONG_IMAGE")
print("C11_REVIEWED_CURRENT_PREDECESSOR_AND_WRONG_PARENT_CONTROL_PASS")

# LISTA's contemporaneous 0.08686 differs from the independently reviewed
# 0.08689 close. The latter may allow prospective LISTA-only recovery; a price
# difference must not force reviewed LISTA back into the old quarantine.
review = "e" * 64
lista = raw(schema="C11_PAPER_LISTA_REVIEWED_HISTORY_V1",
            quarantined=["AIOTUSDT"], lista_review_sha=review)
with patch.object(stage_pin,"RELEASE_PARENT_IMAGE",A,create=True):
    with patch.object(stage_pin,"LISTA_HISTORY_REVIEW_SHA",review,create=True):
        reason=denial_reason(lista,sha(lista),R,C,1_250_000)
        assert reason is None, (
            "C11_LISTA_VERIFIED_HISTORY_STILL_EXCLUDED: "
            "stage=baked_scope expected=LISTA prospectively eligible, AIOT remains isolated; "
            "actual="+str(reason))
        assert not check(raw(schema="C11_PAPER_LISTA_REVIEWED_HISTORY_V1",
                             quarantined=[],lista_review_sha=review))
        assert not check(raw(schema="C11_PAPER_LISTA_REVIEWED_HISTORY_V1",
                             quarantined=["AIOTUSDT"],lista_review_sha="f"*64))
        assert not check(raw(quarantined=["AIOTUSDT"]))
    assert not check(lista), "C11_LISTA_UNPINNED_HISTORY_REVIEW_ACCEPTED"
print("C11_LISTA_EXACT_REVIEW_PERMITS_PROSPECTIVE_INTAKE_ONLY")

from lista_history_review import (ARCHIVE_PIN, END, ROOT as LISTA_ROOT, START, TRADE_PIN,
                                 reviewed_history_quarantine)
lista_scope = json.loads(lista)
observed = END + 5
receipt = dict(schema='C11_LISTA_OFFICIAL_TRADE_HISTORY_REVIEW_V1', symbol='LISTAUSDT',
               start_ms=START, end_ms=END, trade_archive_sha=TRADE_PIN, quarter_archive_sha=ARCHIVE_PIN,
               observed_close='0.08686', trade_close='0.08689', archive_close='0.0868900',
               last_trade_ms=1795447799960, trade_count=8728, reviewed_at_ms=observed,
               runtime_sha=R, owner_event=SCOPE['verified_owner_event'])

def check_receipt(fields, *, retag=False, should_accept=False):
    raw_receipt = json.dumps(fields, sort_keys=True).encode()
    reference = sha(raw_receipt if retag else json.dumps(receipt, sort_keys=True).encode())
    payload = raw(schema=lista_scope['schema'], quarantined=['AIOTUSDT'], lista_review_sha=reference)
    with patch('lista_history_review.read_bounded', return_value=raw_receipt) as read:
        try:
            result = reviewed_history_quarantine(payload, observed)
        except ValueError:
            assert not should_accept, 'C11_EXACT_LISTA_HISTORY_EVIDENCE_REFUSED'
        else:
            assert should_accept and result==('AIOTUSDT',), 'C11_WRONG_LISTA_EVIDENCE_ACCEPTED'
        read.assert_called_once_with(LISTA_ROOT/'lista-review.json', 8192, immutable=True)

check_receipt(receipt, should_accept=True)
check_receipt({**receipt, 'trade_close': '0.08686'})
check_receipt({**receipt, 'symbol':'AIOTUSDT'}, retag=True)
check_receipt({**receipt, 'runtime_sha':'f'*64}, retag=True)
check_receipt({**receipt, 'reviewed_at_ms':observed+1}, retag=True)
with patch('lista_history_review.read_bounded', side_effect=FileNotFoundError) as read:
    assert reviewed_history_quarantine(data, observed)==('AIOTUSDT','LISTAUSDT')
    read.assert_not_called()
    try:
        reviewed_history_quarantine(lista, observed)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError('C11_MISSING_LISTA_REVIEW_ACCEPTED')
print('C11_LISTA_EXACT_OFFICIAL_PROOF_BEFORE_STATE_ACCESS')

# Pass the exact startup-derived quarantine to the actual history intake.
# The same roster must admit LISTA with the reviewed artifact, not AIOT, and
# may never admit below-threshold rows via the history proof.
from decimal import Decimal
from types import SimpleNamespace
from current_history import CurrentHistory
from entry_feed import EntryFeed, Ranked
from native_candles import NativeCandles

generation=7300
close=END+900_000
monotonic=2_000_000_000
ranked=[
    Ranked('LISTA/USDT:USDT','LISTAUSDT',1,Decimal('.22'),generation,'fixture',monotonic+30_000_000),
    Ranked('AIOT/USDT:USDT','AIOTUSDT',2,Decimal('.21'),generation,'fixture',monotonic+30_000_000),
    Ranked('LOW/USDT:USDT','LOWUSDT',3,Decimal('.19'),generation,'fixture',monotonic+30_000_000),
]
tape=json.dumps(receipt,sort_keys=True).encode()
candidate=raw(schema=lista_scope['schema'],quarantined=['AIOTUSDT'],lista_review_sha=sha(tape))
with patch('lista_history_review.read_bounded', return_value=tape):
    quarantine=reviewed_history_quarantine(candidate, observed)

def markets(_bot,_pair,symbol):
    return {'info':dict(symbol=symbol,status='TRADING',contractType='PERPETUAL',
        quoteAsset='USDT',marginAsset='USDT',onboardDate=600_000)}

with patch.object(EntryFeed,'warmup_observation_since',return_value=ranked), \
     patch.object(NativeCandles,'market',side_effect=markets):
    for excluded, expected in [(('AIOTUSDT','LISTAUSDT'),[]),(quarantine,['LISTAUSDT'])]:
        bot=SimpleNamespace(feed=EntryFeed(None,generation))
        intake=CurrentHistory(bot,lambda:close+1_000,lambda:monotonic,excluded)
        intake.cycle_stamp=1
        actual=[f.symbol for f in intake.facts()]
        assert actual==expected, ('C11_LISTA_HISTORY_INTAKE_WRONG_ROSTER',actual,expected)
print('C11_REVIEWED_LISTA_ONLY_REACHES_INSTALLED_HISTORY_INTAKE')

stage_lista = runpy.run_path(str(ROOT.with_name('stage_lista_review.py')))['stage_candidate']
at = END + 1
prior_scope = raw(reviewed_from_ms=at,reviewed_until_ms=at+60000)
stage_for_lista = f'AUTH_SHA={sha(prior_scope)!r}\nRUNTIME_SHA={R!r}\nCATALOG_SHA={C!r}\nHISTORY_PREP_ENABLED=True\n'
official = dict(raw_trade_sha256=TRADE_PIN,archive_15m_sha256=ARCHIVE_PIN,cases=[
    dict(open_ms=START,end_ms=END,last_trade_ms=1795447799960,rows=8728,
         original_observed_close='0.08686',trade_close='0.08689',archive_close='0.0868900',matches=True)])
changed, scoped, immutable = stage_lista(stage_for_lista,prior_scope,json.dumps(official).encode(),checked_at=at)
from lista_history_review import verify_receipt
new_scope = json.loads(scoped)
assert helper(changed,scoped,A)
assert verify_receipt(immutable,sha(immutable),new_scope,at)['trade_close']=='0.08689'
assert json.loads(prior_scope)['quarantined']==['AIOTUSDT','LISTAUSDT']
with patch.object(stage_pin,'RELEASE_PARENT_IMAGE',A,create=True), \
     patch.object(stage_pin,'LISTA_HISTORY_REVIEW_SHA',sha(immutable),create=True):
    assert check(scoped,at) and check(prior_scope,at)
for wrong in ({**official,'archive_15m_sha256':'1'*64}, {**official,'cases':[]}):
    try:
        stage_lista(stage_for_lista,prior_scope,json.dumps(wrong).encode(),checked_at=at)
    except ValueError:
        pass
    else:
        raise AssertionError('C11_STAGE_LISTA_ACCEPTED_UNVERIFIED_ARCHIVE')
print('C11_LISTA_CANDIDATE_STAGE_BINDS_REVIEW_WITH_LEGACY_ROLLBACK')
recipe_fn = runpy.run_path(str(ROOT.with_name('stage_lista_review.py')))['candidate_recipe']
recipe = (f'FROM {A}\nUSER 0:0\n'
          'COPY --chown=0:0 fresh_owner_scope.json stage_pin.py /opt/c11_owned_modules/\n'
          'RUN chmod 0444 /opt/c11_owned_modules/fresh_owner_scope.json /opt/c11_owned_modules/stage_pin.py\n'
          'USER 1000:2000\n')
augmented = recipe_fn(recipe)
assert recipe.endswith('USER 1000:2000\n') and augmented.endswith('USER 1000:2000\n')
assert augmented.count('COPY --chown=0:0 lista-review.json /opt/c11-owned-revision/lista-review.json')==1
assert augmented.count('RUN chmod 0444 /opt/c11-owned-revision/lista-review.json')==1
assert augmented.count(f'FROM {A}')==1 and 'lista-review.json' not in recipe
for bad in (augmented,recipe.replace(A,'stub:latest'),recipe.replace('COPY','ADD')):
    try:
        recipe_fn(bad)
    except ValueError:
        pass
    else:
        raise AssertionError('C11_LISTA_STAGE_BAD_RECIPE_ACCEPTED')
print('C11_LISTA_IMMUTABLE_CONTEXT_INHERITS_EXISTING_DOCKER_ENTRY')
