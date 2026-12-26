"""Read-only archived C11 lifecycle labeling for the FreqAI research branch.

Never loads an active account or creates market/strategy inputs from settlement.
Labels are outcomes, not features. Input evidence is independently hash pinned.
"""
import argparse
import hashlib
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

WINDOWS=('OCT_IDEAL','NOV_IDEAL','OCT_STRESS','NOV_STRESS')
FILES=frozenset(('FIELDS.json','FILLS.json','PARTIAL_AUDIT.json','SLOTS.json','SOURCE_GATE.json','TRACE.npy'))

def decimal(value):
    try:
        n=Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('invalid numeric evidence') from None
    if not n.is_finite():raise ValueError('non-finite evidence')
    return n


def amount_string(value):
    return str(value.normalize()) if value else '0'


def close_key(c):
    return (c['entry_E'],c['exit_bar_E'],decimal(c['entry']),decimal(c['exit']),decimal(c['qty']))


def reconstruct(fills,closed):
    """Match one BUY to all SELL legs; exclude open positions from outcome labels."""
    lookup={}
    for c in closed:
        key=close_key(c)
        if key in lookup:raise ValueError('ambiguous close identity')
        lookup[key]=c
    book={};result=[];seen=set();last=-1
    for r in fills:
        e=r['E'];col=r['col'];side=r['side'];q=decimal(r['qty']);price=decimal(r['price'])
        if not isinstance(e,int) or not isinstance(col,int) or e<last or q<=0 or price<=0:
            raise ValueError('invalid chronological fill')
        last=e
        signature=(e,col,side,q,price,r['reason'],r['execution_clock'])
        if signature in seen:raise ValueError('duplicate fill')
        seen.add(signature)
        if side=='BUY':
            if col in book or r['net'] is not None:raise ValueError('duplicate entry or invalid entry outcome')
            book[col]=[r,q,[]]
            continue
        if side!='SELL' or col not in book:raise ValueError('sell without entry')
        b=book[col];b[1]-=q;b[2].append(r)
        if b[1]<0:raise ValueError('overclose')
        if b[1]:continue
        entry,left,sells=b;final=sells[-1]
        match=(entry['E'],e,decimal(entry['price']),price,q)
        c=lookup.pop(match,None)
        if c is None or c['reason']!=final['reason']:raise ValueError('close does not match independent record')
        if not c['symbol'] or not isinstance(c['symbol'],str):raise ValueError('unknown symbol')
        total=sum((decimal(s['net']) for s in sells),Decimal(0))
        result.append(dict(symbol=c['symbol'],entry_E=entry['E'],exit_E=e,
                           entry_execution_clock=entry['execution_clock'],exit_execution_clock=final['execution_clock'],
                           entry_price=amount_string(decimal(entry['price'])),
                           entry_qty=amount_string(decimal(entry['qty'])),
                           label_net_u=amount_string(total),label_positive=total>0,
                           label_net_bps_notional=amount_string(total*Decimal(10000)/(decimal(entry['qty'])*decimal(entry['price']))),
                           partial_count=len(sells)-1,exit_reason=final['reason']))
        del book[col]
    if lookup:raise ValueError('unmatched closed evidence')
    return result,len(book)


def chronology_partition(rows,boundary):
    """Never train on an outcome whose position remained open at the test boundary."""
    result=[]
    for r in rows:
        e,x=r['entry_E'],r['exit_E']
        if e>x:raise ValueError('outcome predates entry')
        result.append('HOLDOUT' if e>=boundary else ('TRAIN' if x<boundary else 'BOUNDARY_HELD'))
    return result


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for piece in iter(lambda:f.read(1<<20),b''):h.update(piece)
    return h.hexdigest()


def read_snapshot(folder,pins):
    if set(pins)!=FILES:raise ValueError('unexpected snapshot members')
    for name,expected in pins.items():
        path=folder/name
        if not path.is_file() or sha(path)!=expected:raise ValueError('snapshot hash mismatch: '+name)
    return json.loads((folder/'FILLS.json').read_text()),json.loads((folder/'FIELDS.json').read_text())['closed']


def summarize(trades,terminal,reported):
    vals=[decimal(r['label_net_u']) for r in trades]
    pnl=sum(vals,Decimal(0));expected=decimal(reported['realized_U'])
    if len(vals)!=reported['fully_closed'] or abs(pnl-expected)>Decimal('0.000001'):
        raise ValueError('independent archived realized result mismatch')
    wins=[x for x in vals if x>0];losses=[x for x in vals if x<0]
    groups=defaultdict(list)
    for r,v in zip(trades,vals):groups[r['exit_reason']].append(v)
    return {'closed':len(vals),'terminal_open_excluded':terminal,'wins':len(wins),'losses':len(losses),'flat':len(vals)-len(wins)-len(losses),
            'realized_u':amount_string(pnl),'win_u':amount_string(sum(wins,Decimal(0))),'loss_u':amount_string(sum(losses,Decimal(0))),
            'largest_five_u':amount_string(sum(sorted(vals,reverse=True)[:5],Decimal(0))),
            'exit_reason':{k:{'count':len(v),'net_u':amount_string(sum(v,Decimal(0)))}for k,v in sorted(groups.items())}}


def run(receipt,ideal,stress):
    manifest=json.loads(receipt.read_text());windows=manifest['windows'];outputs={}
    if manifest['format']!='C11_LOCAL_CONTINUOUS_WALLET_QUICK_V1' or set(windows)!=set(WINDOWS):
        raise ValueError('wrong original receipt')
    for w in WINDOWS:
        base=ideal if w.endswith('IDEAL') else stress
        folder=base/(w+'_HALF_EARLY_HALF_BOOK_CAP')
        f,c=read_snapshot(folder,windows[w]['snapshot_pins']);trades,terminal=reconstruct(f,c)
        outputs[w]={'diagnostic':summarize(trades,terminal,windows[w]),'outcome_labels_not_features':trades}
    # Distinct, verified continuous accounts; October-to-November is an initial
    # diagnostic split, not an untouched future validation set (already known).
    return {'schema':'C11_ARCHIVED_LIFECYCLE_LABELS_V2','original_receipt_sha':sha(receipt),
            'authority':'archived VectorBT reference only; not current worker or prediction inputs',
            'chronology':'October and November 1-16 already inspected; obtain later independent holdout',
            'windows':outputs}


def main():
    p=argparse.ArgumentParser();p.add_argument('--receipt',type=Path,required=True);p.add_argument('--ideal',type=Path,required=True);p.add_argument('--stress',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    out=a.output.resolve();expected=Path(__file__).resolve().parents[2]/'receipts'
    if not out.is_relative_to(expected.resolve()):raise ValueError('owner output must remain in ignored research receipts directory')
    out.parent.mkdir(parents=True,exist_ok=True)
    data=run(a.receipt,a.ideal,a.stress)
    with out.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v['diagnostic'] for k,v in data['windows'].items()},ensure_ascii=False))

if __name__=='__main__':main()
