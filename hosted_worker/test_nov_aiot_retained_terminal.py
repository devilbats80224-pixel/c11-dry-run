"""AIOT public-only fixture: reconstruct native retained RPD/ATR, no rank or orders."""
from datetime import date
import gzip
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace as N

from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day

SYMBOL='AIOTUSDT'
LISTING=1746016200000
END=1793462400000
CUTOFF=END-QUARTER
ORIGIN=CUTOFF-401*QUARTER
ZIP_PIN='7aed000356c4a01475333c817876d2fc4b574fc7ead9b078100696980a86a8cb'
TAPE_PIN='677f2ce71bf27c9332b375e44472b8ecc6ef3ee5c24ae6f1067e51bd56d90206'
RAW_PIN='3122b356b1c33f919d5b327f267f355081eeb84d42fcf4547dff525241169c0c'

def need(ok, code):
    if not ok:
        raise ValueError('C11_NOV_AIOT_'+code)

def inputs(tape, listing, sidecar):
    expected=SYMBOL+'-1m-2025-04-30.zip'
    pin,name=sidecar.read_text().split()
    need(pin==ZIP_PIN and name.lstrip('*')==expected,'LISTING_CHECKSUM')
    launch=tuple(kline_day(listing.read_bytes(),pin,SYMBOL,'1m',date(2025,4,30)))
    need(len(launch)==690 and tuple(r[0] for r in launch)==tuple(
        range(LISTING,LISTING+690*MINUTE,MINUTE)),'LISTING_GRID')
    package=tape.read_bytes()
    need(len(package)==132805 and sha256(package).hexdigest()==TAPE_PIN,'TAPE_DIGEST')
    raw=gzip.decompress(package)
    need(len(raw)==479794 and sha256(raw).hexdigest()==RAW_PIN,'RAW_DIGEST')
    obj=json.loads(raw)
    need((obj['symbol'],obj['source'],obj['model_cuts'],obj['prefix_count'],obj['terminal_count'])
         ==(SYMBOL,'OFFICIAL_CANDLE_ARCHIVE_ONLY',[ORIGIN,CUTOFF,END],6015,15)
         and all(obj[k]=='NOT_ATTESTED' for k in ('historical_rank','historical_listing','venue_received')),
         'TAPE_FIELDS')
    rows=tuple(ClosedBar(*r) for r in obj['rows'])
    need(tuple(r.open_ms for r in rows)==tuple(range(ORIGIN,END,MINUTE))
         and all(r.valid(MINUTE) and r.received_ms==r.open_ms+MINUTE for r in rows),'TAPE_GRID')
    return rows

def exercise(rows):
    store=CausalBars(':memory:')
    atr=AtrErCheckpoint(store)
    as_of=[END-1]
    fact=N(symbol=SYMBOL,pair='AIOT/USDT:USDT',origin=LISTING,boundary=END,generation=1)
    def no_network(*_):
        raise AssertionError('C11_NOV_AIOT_UNEXPECTED_NETWORK')
    owner=N(store=store,check_store=lambda:None,tap=N(current=lambda f:f is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda f:f is fact)
    lane=AutoColdAdmission(lambda:as_of[0],no_network)
    try:
        gap=rows[3012]
        store.record(SYMBOL,MINUTE,tuple(r for r in rows if r is not gap))
        need(lane.offer_retained(owner,fact) is None and store.segment(SYMBOL) is None,'GAP_PREFIX_ACCEPTED')
        need(not store.range(SYMBOL,MINUTE,END-MINUTE,END,END-1),'FUTURE_MINUTE_VISIBLE')
        need(not project_closed_minutes(store,SYMBOL,QUARTER,CUTOFF,END,END-1),'FUTURE_QUARTER_VISIBLE')
        store.record(SYMBOL,MINUTE,(gap,))
        need(store.contract_segment(SYMBOL,LISTING,END-1) is None,'UNINSTALLED_SEGMENT_VISIBLE')
        as_of[0]=END+1000
        need(lane.offer_retained(owner,fact)=='AUTO_RETAINED_MINUTES_QUEUED','QUEUE_REFUSED')
        lane.tick(owner,prepare_only=True)
        source,prefix=lane.active[2].result(timeout=25)
        need((source.origin,prefix.rpd.next_open)==(ORIGIN,CUTOFF),'PREPARED_BOUNDARY')
        lane.tick(owner,ready_only=True)
        proof=store.contract_segment(SYMBOL,LISTING,as_of[0])
        need(proof is not None and proof.open_ms==ORIGIN,'INSTALL_REFUSED')
        need(store.contract_segment(SYMBOL,LISTING,END-1) is None,'PREMATURE_LINEAGE_VISIBLE')
        need(store.contract_segment(SYMBOL,LISTING-QUARTER,as_of[0]) is None,'WRONG_LISTING_ACCEPTED')
        f=project_closed_minutes(store,SYMBOL,FIVE,CUTOFF,END,as_of[0])
        q=project_closed_minutes(store,SYMBOL,QUARTER,CUTOFF,END,as_of[0])
        need(len(f)==3 and len(q)==1 and f[-1].received_ms==q[-1].received_ms==END,'TERMINAL_PROJECTION')
        store.record(SYMBOL,FIVE,f)
        store.record(SYMBOL,QUARTER,q)
        rpd=store.rpd_progress(SYMBOL,END,as_of[0])
        need(rpd is not None and rpd.next_open==END,'RPD_TERMINAL')
        need(atr.apply_selected_quarter(SYMBOL,proof,END,as_of[0],((FIVE,f),(QUARTER,q))) is not None,'ATR_TERMINAL')
        for width in (FIVE,QUARTER):
            sample=atr.sample(SYMBOL,width,proof,END,as_of[0])
            need(sample and sample['known'] and atr.cursor(SYMBOL,width,proof)==END,'ATR_SAMPLE_UNKNOWN')
        print('C11_NOV_AIOT_NATIVE_RETAINED_RPD_ATR_TERMINAL_NO_RANK',END,6015,15,flush=True)
    finally:
        lane.close()
        store.db.close()

if __name__=='__main__':
    import sys
    exercise(inputs(*map(Path,sys.argv[1:])))
