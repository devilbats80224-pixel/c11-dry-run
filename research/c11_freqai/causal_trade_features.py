"""Causal features and held-bar excursion labels from existing pinned C11 panels.
Only one symbol is loaded at a time. Outcomes are never model input fields.
"""
import argparse
import ast
import csv
from datetime import datetime,timezone
from decimal import Decimal
from io import TextIOWrapper
from zipfile import ZipFile
import hashlib
import json
import os
import stat
import struct
from pathlib import Path
from collections import defaultdict,Counter
import numpy as np
from baseline_labels import sha

MIN=60_000
OCT_START=1790784000000
NOV_START=1793462400000
PIN_PATH='p6411_first10_partial_standalone_native_stage_v1/oct_pack_file_pin_2310Z_v1/VERIFIED_FILES.json'
PIN_SHA='724da6d2812ed7f1bb61332a3dbe3049593857f8aecf078a616ffa52d688c39d'
PACK_RECEIPT='p6411_first10_partial_standalone_native_stage_v1/oct_stream_pass6/RECEIPT.json'
PACK_RECEIPT_SHA='4bfc9430a6d0852b170ce528d30f3a0eefa1ecebd54f27f0d8a7282f809d752b'
NOV_PATH='november_same_model/SOURCE_RECEIPTS.json'
NOV_SHA='a90b133b521a653ddf5c762edbc82b6d715763be87ff88e82e4066867af0f738'
SUP_PATH='nw15_ladder_d60_common88_nw5early_oct_v1/SUPPLEMENT_MARKET_PREFLIGHT.json'
SUP_SHA='5eecc9349d85f6b3e83b20f687b00ab5eb9f64d2bb2a911ad215230c350cee35'
MARKET_PATH='nw15_ladder_d60_common88_oct_v1/MARKET_PREFLIGHT.json'
MARKET_SHA='486f669c1b5620cdfb801c9f83f9ad460312bab9e28aa30eb9a059ee087798fa'
WEAK_PATH='c11_packed_source_0225Z_v1/WEAK_REPORT.json'
WEAK_SHA='a39266f5e797e3b005bfb62b43c7d3bf017b817db3e45ab8bb3ca3a0c445f090'


def aligned_slice(clock, start, end, step=MIN):
    if start>end:return None
    a=int(np.searchsorted(clock,start));b=int(np.searchsorted(clock,end,side='right'))
    expected=np.arange(start,end+step,step,dtype=np.int64)
    if b-a!=len(expected) or not np.array_equal(clock[a:b],expected):return None
    return slice(a,b)


def held_excursions(clock,px,entry_E,exit_E,entry_price):
    # Strictly after entry clock and strictly before exit clock. No boundary
    # candle is assumed to have been held in full, especially intrabar stops.
    start=(entry_E//MIN+1)*MIN;end=((exit_E-1)//MIN)*MIN
    if start>end or entry_price<=0:return None
    sl=aligned_slice(clock,start,end)
    if sl is None:return None
    rows=px[sl]
    if not np.isfinite(rows).all() or (rows<=0).any():return None
    return {'held_full_bars':len(rows),'mfe_pct_lower_bound':max(0.,float(np.max(rows[:,1])/entry_price-1)*100),
            'mae_pct_lower_bound':max(0.,float(1-np.min(rows[:,2])/entry_price)*100)}


def closed_return(clock,close,E,steps):
    s=aligned_slice(clock,E-steps*MIN,E)
    if s is None:return None
    x=close[s]
    if not np.isfinite(x).all() or (x<=0).any():return None
    return float((x[-1]/x[0]-1)*100)


def causal_oi_quality(clock,values,cutoff,steps):
    # Conservative one full 5m interval before using the historical sample.
    # Preserve original zeros as an explicit quality signal; do not fill.
    E=(cutoff-300000)//300000*300000
    s=aligned_slice(clock,E-steps*300000,E,300000)
    out={'endpoint_change_pct':None,'interior_zero_count':None}
    if s is None:return out
    x=np.asarray(values[s],dtype=float)
    if not np.isfinite(x).all() or (x<0).any():return out
    out['interior_zero_count']=int(np.count_nonzero(x[1:-1]==0))
    if x[0]>0 and x[-1]>0:out['endpoint_change_pct']=float((x[-1]/x[0]-1)*100)
    return out


def causal_oi(clock,values,cutoff,steps):
    # Strict complete-series feature. Endpoint-only change is separately
    # available with explicit quality flags rather than silently imputed.
    q=causal_oi_quality(clock,values,cutoff,steps)
    return q['endpoint_change_pct'] if q['interior_zero_count']==0 else None


def merge_oi_rows(*feeds):
    # Never arbitrarily select an exact timestamp for which two authenticated
    # historical sources disagree. No duplicate observation or forward fill.
    result={};conflict=set()
    for feed in feeds:
        for t,v in feed:
            t=int(t);value=Decimal(str(v))
            if t%300000 or not value.is_finite() or value<0:raise ValueError('invalid OI row')
            if t in result and result[t]!=value:conflict.add(t)
            elif t not in conflict:result[t]=value
    return [(t,str(result[t])) for t in sorted(result) if t not in conflict]


def read_verified_oi_zip(record,allowed_roots):
    symbol,date=record['symbol'],record['date'];p=Path(record['path']).resolve()
    if record['status'] not in ('acquired','reused') or p.name!=f'{symbol}-metrics-{date}.zip' or not any(p.is_relative_to(r) for r in allowed_roots):
        raise ValueError('unexpected OI archive identity')
    check=p.with_name(p.name+'.CHECKSUM')
    if sha(p)!=record['zip_sha256'] or sha(check)!=record['checksum_sha256'] or check.read_text().split()!=[record['zip_sha256'],p.name]:raise ValueError('OI archive checksum mismatch')
    rows=[];seen=set()
    with ZipFile(p) as z:
        files=z.infolist()
        if len(files)!=1 or not files[0].filename.endswith('.csv') or files[0].file_size>5_000_000:raise ValueError('OI archive membership')
        with TextIOWrapper(z.open(files[0]),encoding='utf-8') as f:
            for r in csv.DictReader(f):
                dt=datetime.fromisoformat(r['create_time'])
                if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
                E=int(dt.timestamp()*1000);value=Decimal(r['sum_open_interest'])
                if r['symbol']!=symbol or dt.date().isoformat()!=date or E%300000 or E in seen or not value.is_finite() or value<0:raise ValueError('invalid OI daily evidence')
                seen.add(E);rows.append((E,str(value)))
    if len(rows)!=record['rows'] or not rows or min(seen)!=record['first_create_ms'] or max(seen)!=record['last_create_ms']:raise ValueError('OI daily coverage changed')
    return sorted(rows)


class SourceReader:
    def __init__(self,root,inventory=None,inventory_sha=None,official_existing=None):
        self.root=root.resolve()
        self.oct={r[0]:r for r in self.read(PIN_PATH,PIN_SHA)}
        self.pack_headers={r[0]:r for r in self.read(PACK_RECEIPT,PACK_RECEIPT_SHA)['arrays']}
        if self.oct.keys()!=self.pack_headers.keys():raise ValueError('packed manifest mismatch')
        self.nov={r['symbol']:r for r in self.read(NOV_PATH,NOV_SHA) if r['status']=='READY'}
        self.supp=self.read(SUP_PATH,SUP_SHA)['new_market'];self.market=self.read(MARKET_PATH,MARKET_SHA)['new_market']
        self.weak=self.read(WEAK_PATH,WEAK_SHA)['windows']
        self.pins_used={};self.oi_records=defaultdict(list);self.oi_roots=[]
        if inventory is not None:
            if not inventory_sha or sha(inventory)!=inventory_sha or official_existing is None:raise ValueError('unverified OI acquisition receipt')
            self.oi_roots=[inventory.resolve().parent,official_existing.resolve()]
            records=json.loads(inventory.read_text())['results'];seen=set()
            for row in records:
                key=(row['symbol'],row['date'])
                if key in seen:raise ValueError('duplicate acquisition receipt')
                seen.add(key)
                if row.get('status') in ('acquired','reused'):self.oi_records[row['symbol']].append(row)
            self.pins_used['oi_acquisition_receipt']=inventory_sha
    def checked(self,path,digest):
        p=(self.root/path).resolve()
        if not p.is_relative_to(self.root) or sha(p)!=digest:raise ValueError('source pin mismatch: '+p.name)
        return p
    def read(self,path,digest):return json.loads(self.checked(path,digest).read_text())
    def resolve_file(self,path,digest):
        q=self.checked(Path(path),digest);self.pins_used[str(q.relative_to(self.root))]=digest;return q
    def packed_array(self,path,name):
        # This archive's exact digest covers NPY payload bytes, not the file
        # header; reproduce the verified original header/stat/payload contract.
        p=Path(path).resolve();pin=self.oct[name];n,shape,dtype,digest,size=self.pack_headers[name]
        if not p.is_relative_to(self.root) or p.name!=n or digest!=pin[-1] or size!=pin[3]:raise ValueError('packed identity mismatch')
        def stamp(s):return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as f:
            s=os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or stamp(s)!=pin[1:6] or f.read(8)!=b'\x93NUMPY\x01\x00':raise ValueError('packed stat/header mismatch')
            width=struct.unpack('<H',f.read(2))[0]
            if not 0<width<4096:raise ValueError('packed header length')
            actual=ast.literal_eval(f.read(width).decode('ascii'))
            if actual!={'descr':dtype,'fortran_order':False,'shape':tuple(shape)} or hashlib.file_digest(f,'sha256').hexdigest()!=digest or stamp(os.fstat(f.fileno()))!=stamp(s):raise ValueError('packed payload/header mismatch')
        a=np.load(p,mmap_mode='r',allow_pickle=False)
        if stamp(p.stat())!=pin[1:6] or a.shape!=tuple(shape) or a.dtype.str!=dtype:raise ValueError('packed source drift')
        self.pins_used[str(p.relative_to(self.root))]='npy_payload_sha256:'+digest
        return a
    def symbol(self,month,symbol):
        if month=='OCT':
            folder=self.root/'p6411_first10_partial_standalone_native_stage_v1/oct_stream_pass6/STORE'
            keys=('px','feature_clock_ms','feature_known','feature_values','quote_5m_0','quote_5m_1','quote_5m_2','quote_1h_0','quote_1h_1','quote_1h_2')
            names=[f'{symbol}_{x}.npy' for x in keys]
            if any(n not in self.oct for n in names):return None
            a={k:self.packed_array(folder/n,n) for k,n in zip(keys,names)}
            return a['feature_clock_ms'],a['px'],a['feature_clock_ms'],a['feature_known'],a['feature_values'],[(a['quote_5m_0'],a['quote_5m_1'],a['quote_5m_2']), (a['quote_1h_0'],a['quote_1h_1'],a['quote_1h_2'])]
        if symbol in self.nov:
            import pyarrow.feather as feather
            r=self.nov[symbol]
            def frame(n):
                f=r['frames'][n];return feather.read_table(self.resolve_file(f['path'],f['sha256']),memory_map=True).to_pandas()
            raw=frame('1m');clock=raw['date'].astype('int64').to_numpy()//(10**6)+MIN
            # Pandas may preserve a microsecond unit; use explicit ns cast.
            clock=raw['date'].astype('datetime64[ns, UTC]').astype('int64').to_numpy()//(10**6)+MIN
            px=raw[['open','high','low','close']].to_numpy()
            f=r['feature'];z=np.load(self.resolve_file(f['path'],f['sha256']),allow_pickle=False)
            q=[]
            for n,delta in [('5m',300000),('1h',3600000)]:
                t=frame(n);end=t['date'].astype('datetime64[ns, UTC]').astype('int64').to_numpy()//(10**6)+delta
                vals=t['quote_volume'].to_numpy(); q.append((vals,np.r_[np.nan,vals[:-1]],end))
            return clock,px,z['clock_ms'],z['known'],z['values'],q
        for m in (self.supp,self.market):
            if symbol not in m:continue
            source=next(((k,v) for k,v in m[symbol].items() if k.endswith('/NATIVE.npz')),None)
            if source is None:continue
            z=np.load(self.resolve_file(*source),allow_pickle=False); clock=z['clock_ms']
            return clock,z['px'],clock,z['known'],z['values'],[(z['q5_last'],z['q5_prev'],z['q5_end']),(z['q1_last'],z['q1_prev'],z['q1_end'])]
        return None
    def oi(self,month,symbol):
        p=self.weak[month]['files_sha'].get(symbol);base=[]
        if p:
            path=self.root/'c11_packed_source_0225Z_v1'/('WEAK_'+month)/(symbol+'.json')
            base=json.loads(self.resolve_file(path,p[1]).read_text())
        extra=[]
        for record in self.oi_records.get(symbol,[]):
            if (month=='OCT' and record['date']<'2026-11-01') or (month=='NOV' and record['date']>='2026-10-30'):
                extra.extend(read_verified_oi_zip(record,self.oi_roots));self.pins_used['official_oi/'+Path(record['path']).name]=record['zip_sha256']
        # Actual archived raw metrics and old C11-derived weak quantity
        # series may use different timestamps. Never combine the streams to
        # manufacture a full horizon. The new model only uses official raw.
        def series(rows):
            rows=merge_oi_rows(rows);clock=np.asarray([x[0] for x in rows],dtype=np.int64);vals=np.asarray([float(x[1]) for x in rows])
            return (clock,vals) if len(clock) and not np.any(np.diff(clock)<=0) else None
        return series(extra),series(base)


def market_features(data,oi,cutoff):
    clock,px,fc,known,features,quotes=data
    i=int(np.searchsorted(fc,cutoff))
    if i==len(fc) or fc[i]!=cutoff or not known[i] or not np.isfinite(features[i]).all():return None
    a15,a5,mult,er,prev=map(float,features[i]);out={'pct_atr15':None,'pct_atr5':None,'atr_multiplier':mult,'efficiency_ratio':er,'previous_efficiency_ratio':prev}
    j=int(np.searchsorted(clock,cutoff))
    if j==len(clock) or clock[j]!=cutoff or not np.isfinite(px[j]).all() or (px[j]<=0).any():return None
    out['pct_atr15']=100*a15/float(px[j,3]);out['pct_atr5']=100*a5/float(px[j,3])
    for m in (1,5,15,60):out[f'return_{m}m_pct']=closed_return(clock,px[:,3],cutoff,m)
    for name,delta,seq in zip(('5m','1h'),(300000,3600000),quotes):
        now,past,ends=seq;expected=cutoff//delta*delta
        if len(ends)==len(fc) and i<len(ends) and ends[i]==expected:k=i
        else:k=int(np.searchsorted(ends,expected))
        out['quote_change_'+name]=None
        if k<len(ends) and ends[k]==expected and np.isfinite(now[k]) and np.isfinite(past[k]) and past[k]>0:out['quote_change_'+name]=float(now[k]/past[k]-1)
    for name,n in [('5m',1),('15m',3),('1h',12),('24h',288)]:
        q=causal_oi_quality(*oi[0],cutoff,n) if oi is not None and oi[0] is not None else {'endpoint_change_pct':None,'interior_zero_count':None}
        out[f'oi_change_{name}_pct']=q['endpoint_change_pct'] if q['interior_zero_count']==0 else None
        out[f'oi_endpoint_change_{name}_pct']=q['endpoint_change_pct']
        out[f'oi_interior_zero_count_{name}']=q['interior_zero_count']
    return out


def run(source,labels,inventory=None,inventory_sha=None,official_existing=None):
    r=SourceReader(source,inventory,inventory_sha,official_existing);obj=json.loads(labels.read_text());assert obj['schema']=='C11_ARCHIVED_LIFECYCLE_LABELS_V2'
    out={};summary={}
    for month in ('OCT','NOV'):
        rows=obj['windows'][month+'_IDEAL']['outcome_labels_not_features'];groups=defaultdict(list)
        for t in rows:groups[t['symbol']].append(t)
        result=[];status=Counter()
        for symbol,ts in groups.items():
            try:d=r.symbol(month,symbol);oi=r.oi(month,symbol)
            except (ValueError,FileNotFoundError,KeyError) as e:d=None;oi=None;status['source_exception']+=1;status['source_hold:'+type(e).__name__]+=1
            for t in ts:
                # Conservative prior fully closed minute. Exact same cutoff
                # is fed to all features, never the final trade P&L/MAE/MFE.
                cutoff=(t['entry_E']//MIN-1)*MIN
                f=market_features(d,oi,cutoff) if d else None
                held=held_excursions(d[0],d[1],t['entry_execution_clock'],t['exit_execution_clock'],float(t['entry_price'])) if d else None
                status['known_entry' if f else 'held_entry']+=1;status['known_excursion' if held else 'held_excursion']+=1
                if f and any(f[k] is not None for k in f if k.startswith('oi_change_')):status['known_oi']+=1
                if f and all(f[k] is not None for k in f if k.startswith('oi_change_')):status['all_oi_known']+=1
                legacy={name:causal_oi(*oi[1],cutoff,n) if oi is not None and oi[1] is not None else None for name,n in [('5m',1),('15m',3),('1h',12),('24h',288)]}
                result.append({'symbol':symbol,'entry_E':t['entry_E'],'feature_cutoff_E':cutoff,'causal_features_only':f,'legacy_oi_diagnostic_not_model_input':legacy,'outcomes_only':dict(t,excursions=held)})
            del d,oi
        out[month]=result;summary[month]=dict(status,closed=len(rows))
    return {'schema':'C11_CAUSAL_TRADE_DIAGNOSTIC_V2','baseline_labels_sha':sha(labels),'source_pins':r.pins_used,'summary':summary,'windows':out}


def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--labels',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--oi-inventory',type=Path);p.add_argument('--oi-inventory-sha');p.add_argument('--official-existing',type=Path);a=p.parse_args()
    out=a.output.resolve();expected=Path(__file__).resolve().parents[2]/'receipts'
    if not out.is_relative_to(expected.resolve()):raise ValueError('owner output must remain ignored')
    data=run(a.source,a.labels,a.oi_inventory,a.oi_inventory_sha,a.official_existing)
    with out.open('x') as f:json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(data['summary']))

if __name__=='__main__':main()
