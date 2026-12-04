"""Read exact NOV archived modeled inputs with native-callback adapter hooks.

A consumer is constructed once and reused across all shards. No trading output,
historical venue arrival, provider rank, or holdings state is implied.
"""
from collections import Counter
from decimal import Decimal
import gzip
from functools import lru_cache
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

PIN='56caa290cfeaacf1cebe60580ee8e24b32c31020d033bc4c9bf788b5184af54f'
SOURCE_PIN='71b5643143698888d471d476f531f328809f87507b9acfd7ade13b455f8748b6'
START=1793462400000
MIN=60000
FIVE=5*MIN
DAY=288*FIVE
STOP=START+16*DAY


def need(p,code):
    if not p: raise ValueError('C11_NOV16_'+code)


def manifest(root):
    p=root/'manifest.json'; raw=p.read_bytes()
    need(sha256(raw).hexdigest()==PIN,'MANIFEST_DIGEST')
    doc=json.loads(raw)
    need(doc['schema']=='c11-nov-source-only-window-artifacts-v1'
         and doc['source_manifest_sha256']==SOURCE_PIN and len(doc['days'])==16
         and doc['candidate_eligibility']=='ORIGINAL_FROZEN_MODELED_PLAN'
         and doc['historical_publisher_rank_receipt']=='NOT_ATTESTED'
         and doc['wallet_and_strategy_execution_ran'] is False,'MANIFEST_SCOPE')
    return doc


def partition_owner(symbol,total):
    need(type(total) is int and 1<=total<=64,'PARTITION_COUNT')
    return int.from_bytes(sha256(symbol.encode('utf-8')).digest()[:8],'big')%total


@lru_cache(maxsize=4096)
def partition_owner_cached(symbol,total):
    return partition_owner(symbol,total)


def partition_filter(index,total):
    need(type(index) is int and type(total) is int and 1<=total<=64 and 0<=index<total,
         'PARTITION_SCOPE')
    return lambda symbol: partition_owner_cached(symbol,total)==index


def stage(root,entry,day,db,*,include=lambda _s:True):
    """Fully verify this shard before delivering its contents to the caller."""
    lo=START+day*DAY; hi=lo+DAY
    rel=f'day{day+1:02d}/prototype.jsonl.gz'
    need(entry['relative_path']==rel and entry['range']==[lo,hi] and entry['clock_count']==288,
         'SHARD_SCOPE')
    p=root/rel
    need(p.is_file() and not p.is_symlink() and p.stat().st_size==entry['bytes'],'SHARD_SIZE')
    with p.open('rb') as f: need(file_digest(f,'sha256').hexdigest()==entry['gzip_sha256'],'SHARD_GZIP_DIGEST')
    digest=sha256(); timeline=[]; counts=Counter(); n=0; old={}
    with gzip.open(p,'rb') as source,db:
        header=source.readline()
        digest.update(header)
        obj=json.loads(header)
        need(obj['schema']=='c11-nov-original-input-shard-v1' and obj['range']==[lo,hi]
             and obj['roster']=='MODELED_PLAN_ONLY' and obj['metadata']=='NOT_ATTESTED'
             and obj['clock_domain']=='OFFICIAL_OPEN_AND_NEXT_MINUTE_CLOSE_NOT_RUNTIME_RECEIPT','INPUT_SCOPE')
        for line in source:
            digest.update(line)
            raw=json.loads(line)
            if 'close_clock' in raw:
                e,r=raw['close_clock'],raw['modeled_oi']
                need(not n and e==lo+len(timeline)*FIVE and e<hi,'ROSTER_ORDER')
                for points in r.values():
                    need(len(points)==4,'OI_SHAPE')
                    t,v,anchor,prior=points
                    need(t==e-FIVE and anchor==t-DAY and
                         type(v) is str and type(prior) is str and
                         Decimal(v).is_finite() and Decimal(prior).is_finite() and
                         Decimal(prior)>0 and Decimal(v)>=Decimal(prior)*Decimal('1.20'),'OI_CAUSAL')
                timeline.append((e,r))
            else:
                need(set(raw)=={'symbol','bar','source_day','source_kind'} and len(timeline)==288,
                     'BAR_SHAPE')
                s=raw['symbol']; bar=raw['bar']; t,end=bar[:2]
                need(type(s) is str and len(bar)==8 and type(t) is int and t%MIN==0
                     and end==t+MIN and end<=hi and (s not in old or old[s]+MIN==t),'BAR_SEQUENCE')
                old[s]=t
                n+=1;counts[raw['source_kind']]+=1
                if include(s):
                    db.execute('INSERT INTO staged VALUES(?,?,?,?)',(end,s,t,line))
    need(digest.hexdigest()==entry['raw_sha256'] and n==entry['rows'] and
         counts==entry['source_kind_rows'] and len(timeline)==288 and
         sum(len(r) for _,r in timeline)==entry['modeled_candidate_keys'] and
         len({s for _,r in timeline for s in r})==entry['modeled_candidate_symbols'],'RAW_OR_COUNTS')
    return timeline


def stream(root,consumer,*,partition_index=0,partition_count=1,partition_symbols=None):
    """In-order close+minute delivery; distinguish a late attached symbol's seed.

    consumer.minute(symbol, bar, *, preroll) carries raw decimal strings.
    consumer.close(end, modeled_oi) receives exact original OI strings.
    Every delivered minute has causal close <= next close callback clock.
    For a newly introduced symbol, warm seed bars may precede the current
    shard's clock; they are marked preroll and never live market callbacks.
    """
    include=partition_filter(partition_index,partition_count)
    if partition_symbols is not None:
        need(isinstance(partition_symbols,frozenset) and partition_symbols
             and partition_count>1 and all(type(s) is str and s for s in partition_symbols),
             'BENCH_PARTITION_SYMBOLS')
        include=partition_symbols.__contains__
    m=manifest(root)
    last={}; n=seams=seen=key_count=nw15_due=0
    selected_digest=sha256()
    for day,entry in enumerate(m['days']):
        lo=START+day*DAY;hi=lo+DAY
        with TemporaryDirectory(prefix='nov-shard-stage-') as spool:
            db=sqlite3.connect(Path(spool)/'stage.sqlite')
            try:
                db.execute('CREATE TABLE staged(end INTEGER,sym TEXT,opened INTEGER,raw BLOB,'
                           'PRIMARY KEY(end,sym)) WITHOUT ROWID')
                timeline=stage(root,entry,day,db,include=include)
                rows=iter(db.execute('SELECT end,sym,opened,raw FROM staged ORDER BY end,sym'))
                row=next(rows,None)
                shard_seams=0
                def until(limit):
                    nonlocal row,n,seams,shard_seams
                    while row is not None and row[0]<=limit:
                        end,s,t,line=row
                        payload=json.loads(line)['bar']
                        prior=last.get(s)
                        if prior is not None and t==prior[0]:
                            need(t==lo-MIN and line==prior[1],'DUPLICATE_SEAM')
                            seams+=1;shard_seams+=1
                        else:
                            need(prior is None or t==prior[0]+MIN,'CROSS_SHARD_GAP_OR_BACKDATE')
                            consumer.minute(s,payload,preroll=end<lo)
                            last[s]=(t,line)
                            n+=1
                        row=next(rows,None)
                for close,oi in timeline:
                    until(close)
                    selected={s:p for s,p in oi.items() if include(s)}
                    for s,p in sorted(selected.items()):
                        selected_digest.update((json.dumps([close,s,p],ensure_ascii=False,
                                                separators=(',',':'))+'\n').encode())
                    key_count+=len(selected)
                    nw15_due+=len(selected) if close%(15*MIN)==0 else 0
                    consumer.close(close,selected)
                    seen+=1
                # Preserve off-roster bars right through shard end, but never
                # emit an extra eligible close. Next shard owns that close.
                until(hi)
                need(row is None and (partition_count>1 or shard_seams==entry['Seam_overlap_verified'])
                     and shard_seams<=entry['Seam_overlap_verified'],'SHARD_END_OR_SEAMS')
                if callable(report:=getattr(consumer,'source_progress',None)):
                    report(day+1,seen,key_count,n)
            finally:
                db.close()
    need(seen==m['unique_total_clocks'] and (partition_count>1 or
         (n,seams,key_count)==(m['unique_rows'],m['duplicate_seam_rows'],m['modeled_candidate_keys'])),
         'FULL_WINDOW_COUNTS')
    return dict(minutes=n,seams=seams,clocks=seen,symbols=len(last),modeled_keys=key_count,
                nw15_due=nw15_due,partition_index=partition_index,partition_count=partition_count,
                modeled_partition_sha256=selected_digest.hexdigest())


class Coverage:
    """Structural consumer, deliberately not a strategy."""
    def __init__(self):
        self.observed={}
        self.keys=0; self.due=0; self.preroll=0; self.first=None
    def minute(self,s,bar,*,preroll):
        self.observed[s]=bar[1]
        self.preroll+=int(preroll)
    def close(self,e,roster):
        need(all(t<=e for t in self.observed.values()),'LOOKAHEAD')
        for s in roster: need(self.observed.get(s)==e,'CANDIDATE_TERMINAL_MISSING')
        self.keys+=len(roster); self.due+=len(roster) if not e%(15*MIN) else 0
        if self.first is None:self.first=e


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('--partition-index',type=int,default=0)
    p.add_argument('--partition-count',type=int,default=1)
    a=p.parse_args()
    c=Coverage()
    out=stream(a.source,c,partition_index=a.partition_index,partition_count=a.partition_count)
    need(c.keys==out['modeled_keys'] and c.due==out['nw15_due'],'OBSERVER_COVERAGE')
    print(json.dumps(dict(out,preroll_minutes=c.preroll,
          first_close=c.first,engine_strategy_callbacks=0),sort_keys=True))
