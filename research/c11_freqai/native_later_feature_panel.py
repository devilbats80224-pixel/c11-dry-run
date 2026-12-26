"""Single-symbol native FreqAI causal input preparation from exact owner receipts.
Raw official ZIPs remain untouched. Each generated table is disposable and
can be rebuilt; only the owner-side exact model/offer receipt is retained.
"""
import ast,csv,io,json,math,zipfile,hashlib
from decimal import Decimal
from pathlib import Path
import numpy as np,pandas as pd
from baseline_labels import sha
from causal_trade_features import market_features,causal_oi_quality
M=60000;F=5*M;Q=15*M;H=60*M
PRICE_SHA='4733bffa030f8f384d0ae4922650c9462fcfc0632e3b43c249fa91de8f44fdcc'
OI_SHA='1fc85ed88e232b1619f33148bfee898dfcc5fd6680a2085401d8f15c10ee1a0d'
OLD_OI_SHA='f3ad74543847ae9a5f66b493f1865bc24d148372ffbbfbd4d12f48db2af5c947'
OFFER_SHA='af4a1a08564cae51b9d25adb43a43b1e1b669fa39d4f05d338636829cdf3fe09'
FEATURE_SHA='f7d889b5a146d029bb1cec00b8981c8a6cfff29a6969f41e32571e0b44dde17a'
# Actual verified owner receipt is authoritative; do not guess a path.
def read_checked(p,h):
    if sha(p)!=h:raise ValueError('source receipt mismatch')
    return json.loads(p.read_text())
def csv_rows(p,record):
    p=p.resolve()
    if not p.name==record['zip'] or sha(p)!=record['sha256'] or sha(p.with_name(p.name+'.CHECKSUM'))!=record['checksum_sha256']:raise ValueError('source ZIP pin')
    if p.with_name(p.name+'.CHECKSUM').read_text().split()!=[record['sha256'],p.name]:raise ValueError('official checksum binding')
    with zipfile.ZipFile(p) as z:
        files=z.infolist()
        if len(files)!=1 or files[0].file_size>5_000_000 or not files[0].filename.endswith('.csv'):raise ValueError('source ZIP membership')
        with z.open(files[0]) as f:yield from csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig'))

def read_price(root,records):
    vals={}
    for r in records:
        p=Path(r['stored_in'])/r['zip']
        if not p.resolve().is_relative_to(root.resolve()):raise ValueError('owner path scope')
        n=0
        for x in csv_rows(p,r):
            t=int(x['open_time'])
            if t in vals or t%M:raise ValueError('duplicate or misaligned price')
            vals[t]=[float(x[k]) for k in ('open','high','low','close','volume','quote_volume','taker_buy_quote_volume')]
            n+=1
        if n!=r['rows']:raise ValueError('daily price row count')
    clock=np.asarray(sorted(vals),dtype=np.int64)
    if len(clock)!=12960 or np.diff(clock).min()!=M or np.diff(clock).max()!=M:raise ValueError('whole nine-day price grid')
    X=np.asarray([vals[t] for t in clock])
    if not np.isfinite(X).all() or (X[:,:4]<=0).any() or (X[:,4:]<0).any():raise ValueError('price values')
    return clock,X

def read_oi(root,records):
    vals={}
    for r in records:
        p=root/'official-oi-gap'/r['zip']
        n=0
        for x in csv_rows(p,r):
            t=int(pd.Timestamp(x['create_time'],tz='UTC').timestamp()*1000);v=Decimal(x['sum_open_interest'])
            if t in vals or t%F or not v.is_finite() or v<0:raise ValueError('invalid OI')
            vals[t]=v;n+=1
        if n!=r['rows']:raise ValueError('daily OI count')
    keys=np.asarray(sorted(vals),dtype=np.int64)
    return keys,np.asarray([float(vals[t]) for t in keys])

def original_features(path,expected):
    if sha(path)!=expected:raise ValueError('original feature source mismatch')
    n=next(a for a in ast.parse(path.read_text()).body if isinstance(a,ast.FunctionDef) and a.name=='indicator_rows')
    scope={'math':math};exec(compile(ast.Module(body=[n],type_ignores=[]),str(path),'exec'),scope)
    return scope['indicator_rows']

def align(X,clock,w):
    t=X.reshape(-1,w,X.shape[1])
    return np.column_stack((t[:,0,0],t[:,:,1].max(axis=1),t[:,:,2].min(axis=1),t[:,-1,3],t[:,:,5].sum(axis=1))),clock[w-1::w]+M

def oi_visible_at_dense_close(oi,close_E):
    # Dense training row closes C; intended decision is D=C+1 minute.
    # Roster archive labels are modeled visible at T+10 minutes, exactly as
    # the dynamic OI replay, not at T+5 on arbitrary minute phases.
    decision=int(close_E)+M
    latest=(decision-2*F)//F*F
    # Original quality function subtracts one five-minute interval itself.
    # Give only the OI lookup its adjusted cutoff; price/ATR stay at C.
    adjusted=decision-F
    out={}
    for name,n in [('5m',1),('15m',3),('1h',12),('24h',288)]:
        q=causal_oi_quality(*oi,adjusted,n)
        out[f'oi_change_{name}_pct']=q['endpoint_change_pct'] if q['interior_zero_count']==0 else None
        out[f'oi_endpoint_change_{name}_pct']=q['endpoint_change_pct']
        out[f'oi_interior_zero_count_{name}']=q['interior_zero_count']
    return latest,out

def make_features(X,clock,oi,indicator):
    ends=clock+M
    b5,e5=align(X,clock,5);b15,e15=align(X,clock,15);bh,eh=align(X,clock,60)
    def calc(raw,end,width):return indicator(((int(t)-width,*map(float,row[:4])) for row,t in zip(raw,end)),width)
    s5=calc(b5,e5,F);s15=calc(b15,e15,Q)
    v=np.full((len(ends),5),np.nan);known=np.zeros(len(ends),bool)
    for i,E in enumerate(ends):
        u=int(E//F*F);w=int(E//Q*Q);z0,z1,z2=s5.get(u),s15.get(w),s15.get(w-Q)
        if z0 and z1 and z2 and z0['known'] and z1['known'] and z2['known']:
            v[i]=(z1['atr'],z0['atr'],z1['multiplier'],z1['signed'],z2['signed']);known[i]=True
    quotes=[(b[:,4],np.r_[np.nan,b[:-1,4]],e) for b,e in ((b5,e5),(bh,eh))]
    data=(ends,X[:,:4],ends,known,v,quotes)
    rows=[]
    for E in ends:
        E=int(E)
        f=market_features(data,None,E)
        if f is not None:
            latest,q=oi_visible_at_dense_close(oi,E)
            if latest+2*F>E+M:raise ValueError('future OI availability')
            f.update(q)
        rows.append((E,f))
    return rows

def prepare(root,symbol,scratch):
    pr=read_checked(root/'dec20-22-modeled-price-full.owner.json',PRICE_SHA)
    oi=read_checked(root/'dec20-22-modeled-full-dated-scope.owner.json',OI_SHA)
    old=read_checked(root/'dec16-modeled-full-dated-scope.owner.json',OLD_OI_SHA)
    offer=read_checked(root/'dec20-22-causal-preoffer-panel.owner.json',OFFER_SHA)
    rows=[r for r in offer['rows'] if r['symbol']==symbol]
    if not rows:raise ValueError('symbol not in frozen actual offer scope')
    feature_sha=offer['source_pins']['original_feature_source']
    if feature_sha!=FEATURE_SHA:raise ValueError('original feature pin changed')
    indi=original_features(Path.home()/'nadaraya_reconstructed_baseline_v1/month_atr_close/source/confirmed_features_v1.py',feature_sha)
    clock,X=read_price(root,[r for r in pr['files'] if r['symbol']==symbol])
    o=read_oi(root,[r for r in old['files']+oi['files'] if r['symbol']==symbol])
    result=make_features(X,clock,o,indi);by_E=dict(result)
    for r in rows:
        if by_E[r['feature_cutoff_E']]!=r['causal_features_only']:raise ValueError('exact pre-offer causal feature drift')
    keys=sorted(rows[0]['causal_features_only'])
    data=[{k:(f[k] if f is not None else None) for k in keys} for E,f in result]
    f=pd.DataFrame(data);f.insert(0,'date',pd.to_datetime(clock,unit='ms',utc=True))
    f.to_parquet(scratch/'panel.parquet',index=False)
    raw=pd.DataFrame(X[:,:5],columns=['open','high','low','close','volume'])
    raw.insert(0,'date',pd.to_datetime(clock,unit='ms',utc=True));raw.to_feather(scratch/'1m.feather')
    # Match the exact original native decimal aggregation; derived transient only.
    for w in (5,15):
        a=raw.set_index('date').resample(f'{w}min',label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last','volume':lambda v:float(sum((Decimal(str(x)) for x in v),Decimal(0)))}).reset_index()
        a.to_feather(scratch/f'{w}m.feather')
    proof={'symbol':symbol,'offer_scope':[{'candidate_E':r['candidate_E'],'feature_cutoff_E':r['feature_cutoff_E']} for r in rows],'owner_feature_receipt':OFFER_SHA,'original_feature_source':feature_sha,'price_receipt':PRICE_SHA,'oi_receipts':[OLD_OI_SHA,OI_SHA],'raw_files':{n:sha(scratch/n) for n in ('panel.parquet','1m.feather','5m.feather','15m.feather')},'feature_keys':keys,'exact_preoffer_matches':len(rows),'dense_clock_contract':'C price close; D=C+1m; modeled OI T+10m<=D','dense_panel_rows':len(result),'actual_live_model_readiness_proven':False}
    (scratch/'inputs.json').write_text(json.dumps(proof,sort_keys=True))
    return proof
