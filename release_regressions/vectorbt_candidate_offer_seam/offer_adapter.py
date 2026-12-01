"""Test-only handoff between installed route evidence and frozen settlement.

All input and coverage pins must be verified out of band. Candidate output
is never inferred from the archive's expected offers or settled trades.
"""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

RUN = '72a26628a4365dc54a60ed441c1a3adfbe28b50a4d216afca0841660bcd7642e'
HOSTED_RUN={
    "OCT":"8f195482796733eadad2514d84ec7e41796e4ac17766e9f4a551c06d2198e181",
    "NOV":"b69ed718750a8b7a47cf5ef13adc92d851bb66d41d1311d83fe6835e04b5704a",
}
M,F,Q,H=60_000,300_000,900_000,3_600_000
WINDOW={'OCT':(1790784000000,1793462400000),'NOV':(1793462400000,1794844800000)}
ROUTES={'PRIMARY':Q,'NW5':F,'SWEEP':F}
INPUTS={'candles','hour','oi','funding','fees','tiers','slots'}
EVIDENCE={'candles','hour','oi'}
GEO={'episode_start','sweep','shelf','sweep_high','sweep_low','entry_close','oi'}
HEX=re.compile('[a-f0-9]{64}')


def require(value, reason):
    if not value: raise ValueError('C11_VECTORBT_'+reason)


def digest(raw):
    return sha256(raw).hexdigest()


def parse(raw):
    def pairs(items):
        out={}
        for key,value in items:
            require(key not in out,'DUPLICATE_JSON_KEY')
            out[key]=value
        return out
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: require(False,'NONFINITE_JSON'))


def price(value):
    require(type(value) in (float,int,str),'BAD_PRICE')
    try: x=Decimal(str(value))
    except InvalidOperation: raise ValueError('C11_VECTORBT_BAD_PRICE') from None
    require(x.is_finite() and x>0,'BAD_PRICE')
    return x


def verified(manifest_raw,event_raw,*,package_pin,manifest_pin,scope_pin,input_pins):
    require(type(input_pins) is dict and set(input_pins)==INPUTS and
            all(type(x) is str and HEX.fullmatch(x) for x in input_pins.values()),'NO_INPUT_PINS')
    require(digest(manifest_raw)==manifest_pin,'MANIFEST_PIN')
    doc=parse(manifest_raw)
    require(type(doc) is dict and set(doc)=={'schema','window','package','input_pins','scope','events_sha256'} and
            doc['schema']=='c11-installed-route-evaluation-v1' and doc['window'] in WINDOW,'MANIFEST_SHAPE')
    require(type(package_pin) is str and HEX.fullmatch(package_pin) and doc['package']==package_pin,'WRONG_PACKAGE')
    require(doc['input_pins']==input_pins and digest(event_raw)==doc['events_sha256'],'FROZEN_SOURCE_PIN')
    scope=doc['scope']
    require(type(scope) is list and scope and digest(json.dumps(scope,ensure_ascii=False,
                    separators=(',',':')).encode())==scope_pin,'INDEPENDENT_SCOPE_PIN')
    lo,hi=WINDOW[doc['window']]
    expected=set()
    for item in scope:
        require(type(item) is list and len(item)==3,'SCOPE_SHAPE')
        symbol,end,route=item
        require(type(symbol) is str and re.fullmatch(r'[^\s/\\]{1,22}USDT',symbol)
                and type(route) is str and route in ROUTES and type(end) is int
                and lo<=end<hi and end%ROUTES[route]==0,'SCOPE_IDENTITY')
        require(tuple(item) not in expected,'DUPLICATE_SCOPE')
        expected.add(tuple(item))
    require({x[2] for x in expected}==set(ROUTES),'UNMET_ORIGINAL_ROUTE')
    observed=set()
    primary={}
    channels={r:defaultdict(list) for r in ('PRIMARY','NW5')}
    reference={}
    sweeps=[]
    for raw in event_raw.splitlines():
        event=parse(raw)
        require(type(event) is dict and set(event)=={'symbol','end','route','decision','observed_ms',
                'source','price','sweep'},'EVENT_SHAPE')
        symbol,end,route=(event[k] for k in ('symbol','end','route'))
        require(type(symbol) is str and type(end) is int and type(route) is str,'EVENT_IDENTITY')
        key=(symbol,end,route)
        choice=event['decision']
        require(key in expected and key not in observed and choice in ('KEEP','VETO','NO_OFFER'),
                'UNEXPECTED_OR_DUPLICATE_EVENT')
        observed.add(key)
        now=event['observed_ms']
        require(type(now) is int and end<=now<end+M,'EVENT_CLOCK')
        evidence=event['source']
        require(type(evidence) is dict and set(evidence)==EVIDENCE,'SOURCE_EVIDENCE')
        for name,cutoff in (('candles',end),('hour',end//H*H),('oi',end//F*F)):
            fact=evidence[name]
            require(type(fact) is dict and set(fact)=={'pin','closed_ms','readable_ms'} and
                    fact['pin']==input_pins[name] and fact['closed_ms']==cutoff and
                    type(fact['readable_ms']) is int and cutoff<=fact['readable_ms']<=now,
                    'AS_OF_'+name.upper())
        geo=event['sweep']
        if route=='SWEEP' and choice=='KEEP':
            require(type(geo) is dict and set(geo)==GEO and
                    price(geo['entry_close'])==price(event['price']),'SWEEP_GEOMETRY')
            a,w=geo['episode_start'],geo['sweep']
            require(type(a) is int and type(w) is int and 0<a<=w<end<=w+30*M and a%F==w%Q==0,
                    'SWEEP_CAUSAL_CLOCK')
            require(type(geo['oi']) is list and len(geo['oi'])==3 and all(price(v)>=20 for v in geo['oi']),
                    'SWEEP_HISTORICAL_OI')
            require(price(geo['entry_close'])>price(geo['sweep_high'])>price(geo['sweep_low'])
                    and price(geo['sweep_low'])<price(geo['shelf']),'SWEEP_GEOMETRY')
            iso=lambda t:datetime.fromtimestamp(t/1000,timezone.utc).isoformat()
            sweeps.append({**geo,'symbol':symbol,'E':end,'episode_start':iso(a),'sweep':iso(w),
                           **{k:float(price(geo[k])) for k in GEO-{'oi','episode_start','sweep'}},
                           'oi':[float(price(x)) for x in geo['oi']]})
        else:
            require(geo is None,'UNEXPECTED_SWEEP_GEOMETRY')
        if choice=='NO_OFFER':
            require(event['price'] is None,'UNEXPECTED_NON_OFFER_PRICE')
        elif route!='SWEEP' or choice=='KEEP':
            short=(symbol,end)
            value=price(event['price'])
            require(reference.get(short,value)==value,'CONFLICTED_OFFER_PRICE')
            reference[short]=value
            if route!='SWEEP':
                require(short not in primary,'ROUTE_PRECEDENCE_AMBIGUOUS')
                primary[short]=choice
                channels[route][end].append(symbol)
    require(observed==expected,'PARTIAL_CANDIDATE_EVALUATION')
    require(not ({(x['symbol'],x['E']) for x in sweeps}&primary.keys()),'ROUTE_PRECEDENCE_AMBIGUOUS')
    require(len({(x['symbol'],x['episode_start']) for x in sweeps})==len(sweeps),'DUPLICATE_SWEEP_EPISODE')
    return CandidateOffers(doc['window'],primary,channels,reference,sweeps,manifest_pin)


class CandidateOffers:
    def __init__(self,window,original,channels,reference,sweeps,manifest_pin):
        self.window,self.original,self.channels,self.reference,self.sweeps=(window,original,channels,reference,sweeps)
        self.manifest_pin=manifest_pin

    def bind_loader(self, archived_load):
        def load(window):
            require(window==self.window,'WRONG_WINDOW')
            frozen=archived_load(window)
            clock=frozen['CLOCK']
            lo,hi=WINDOW[window]
            require(len(clock)==(hi-lo)//M+1 and all(int(t)==lo+k*M for k,t in enumerate(clock)),
                    'CLOCK_ENVELOPE')
            for (symbol,end),reference in self.reference.items():
                require(symbol in frozen['data'] and symbol in frozen['feature_map'],'OFFER_OUTSIDE_FROZEN_PANEL')
                require(price(frozen['data'][symbol]['px'][(end-lo)//M][3])==reference,
                        'OFFER_REFERENCE_DIFFERS')
            slots=frozen['helpers']['SLOT_ALLOW'].__self__
            require(all(k in slots.quote for k in self.original),'FROZEN_SLOT_QUOTE_SCOPE_MISSING')
            groups=lambda r:{e:sorted(s) for e,s in self.channels[r].items()}
            return dict(frozen,signals=groups('PRIMARY'),EXTRA=groups('NW5'))
        return load


def build_variant(source,filename,*,window=None):
    """Return code using original sizing/settlement with only the offer seam replaced."""
    require(digest(source)==(RUN if window is None else HOSTED_RUN.get(window)),'FROZEN_RUN_SHA')
    lines=source.decode().splitlines(keepends=True)
    require(lines[27].strip().startswith("original_rows=rd(BASE/m/") and
            lines[36].strip().startswith('primary={k for t') and
            lines[47].strip().startswith('assert len({') and
            lines[79].strip().startswith('assert usable'),'FROZEN_RUN_LAYOUT')
    require('source_receipt_sha=sha(SWEEP)' in lines[80],'FROZEN_SOURCE_REPORT_LAYOUT')
    lines[80]=lines[80].replace('source_receipt_sha=sha(SWEEP)','candidate_manifest_sha=candidate_offers.manifest_pin')
    lines[79:80]=[" require_sweeps(usable, candidate_offers.sweeps)\n"]
    lines[36:48]=[
        " primary={k for t in ('signals','EXTRA') for e,lst in d[t].items() for s in lst if (k:=(s,e))}\n",
        " assert offers==len(orig) and set(orig)==primary\n",
        " rs=candidate_offers.sweeps\n",
        " assert len({(x['symbol'],x['episode_start'])for x in rs})==len(rs)\n",
    ]
    lines[27:29]=[" orig=candidate_offers.original\n"]
    return compile(''.join(lines),filename,'exec')


def require_sweeps(usable, sweeps):
    require(set(usable)=={(x['symbol'],x['E']) for x in sweeps},'FROZEN_EXECUTION_ENVELOPE_MISSES_SWEEP')


def install_once(code, archive_loader, offers, *, output, mode):
    """Call only inside the existing disconnected, fresh-process replay guard.

    Proven archive imports, economics and FS policy are the caller's job.
    """
    require(mode in ('IDEAL','STRESS'),'WRONG_STRESS_MODE')
    namespace={'__name__':'frozen_vectorbt_candidate_arm','__file__':code.co_filename,
               'candidate_offers':offers,'require_sweeps':require_sweeps}
    exec(code,namespace)
    fast=namespace['fast']
    previous=fast.load
    fast.load=offers.bind_loader(archive_loader)
    namespace['P']=output
    try:
        return namespace['run'](offers.window,mode,True,halve=True,risk=True)
    finally:
        fast.load=previous
