"""Cheap contract tests, not a simulated winning portfolio or source attestation."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,main
import json
import os
from offer_adapter import F,H,INPUTS,M,Q,RUN,WINDOW,build_variant,digest,verified,require_sweeps

def encode(x):
    return json.dumps(x,separators=(',',':')).encode()

def fixture(window='NOV'):
    lo,_=WINDOW[window]
    end=lo+Q*4
    pins={name:sha256(name.encode()).hexdigest() for name in INPUTS}
    source={key:dict(pin=pins[key],closed_ms=e,readable_ms=e)
            for key,e in [('candles',end),('hour',end//H*H),('oi',end//F*F)]}
    sample=dict(end=end,observed_ms=end+300,source=source,price=1.1,sweep=None)
    events=[dict(sample,symbol='FIRSTUSDT',route='PRIMARY',decision='KEEP'),
            dict(sample,symbol='SECONDUSDT',route='NW5',decision='NO_OFFER',price=None),
            dict(sample,symbol='THIRDUSDT',route='SWEEP',decision='KEEP',
                 sweep=dict(episode_start=end-3*Q,sweep=end-Q,shelf=.9,sweep_high=1.,
                            sweep_low=.8,entry_close=1.1,oi=[24,28,30]))]
    scope=[[r['symbol'],r['end'],r['route']] for r in events]
    return events,scope,pins

def read(events,scope,pins,*,window='NOV',**changes):
    body=b'\n'.join(map(encode,events))
    fields=dict(schema='c11-installed-route-evaluation-v1',window=window,package='a'*64,
                input_pins=pins,scope=scope,events_sha256=digest(body))
    packet=encode(fields)
    args=dict(package_pin='a'*64,manifest_pin=digest(packet),scope_pin=digest(encode(scope)),input_pins=pins)
    args.update(changes)
    return verified(packet,body,**args)

class Tests(TestCase):
    def test_candidate_cli_loads_only_complete_pinned_packet(self):
        from run_candidate import load_offers
        events,scope,pins=fixture()
        body=b'\n'.join(map(encode,events))
        fields=dict(schema='c11-installed-route-evaluation-v1',window='NOV',package='a'*64,
                    input_pins=pins,scope=scope,events_sha256=digest(body))
        raw=encode(fields)
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/'manifest.json').write_bytes(raw)
            (p/'events.jsonl').write_bytes(body)
            args=('a'*64,digest(raw),digest(encode(scope)),encode(pins),p)
            self.assertEqual(load_offers('NOV',*args).window,'NOV')
            with self.assertRaisesRegex(ValueError,'WRONG_PACKET_WINDOW'):
                load_offers('OCT',*args)
            (p/'events.jsonl').write_bytes(body.splitlines()[0])
            with self.assertRaisesRegex(ValueError,'FROZEN_SOURCE_PIN'):
                load_offers('NOV',*args)

    def test_both_continuous_windows_check_exact_independent_scope(self):
        for window in WINDOW:
            events,scope,pins=fixture(window)
            with self.subTest(window=window):
                actual=read(events,scope,pins,window=window)
                self.assertEqual(actual.window,window)
                with self.assertRaisesRegex(ValueError,'INDEPENDENT_SCOPE_PIN'):
                    read(events,scope,pins,window=window,scope_pin='f'*64)
                with self.assertRaisesRegex(ValueError,'PARTIAL'):
                    read(events[:-1],scope,pins,window=window)

    def test_only_candidate_output_enters_offer_books(self):
        events,scope,pins=fixture()
        offers=read(events,scope,pins)
        self.assertEqual(offers.original,{('FIRSTUSDT',events[0]['end']):'KEEP'})
        self.assertFalse(offers.channels['NW5'])
        require_sweeps({('THIRDUSDT',events[0]['end']):1},offers.sweeps)
        with self.assertRaisesRegex(ValueError,'ENVELOPE_MISSES'):
            require_sweeps({},offers.sweeps)

    def test_missing_duplicate_mismatched_sources_fail(self):
        events,scope,pins=fixture()
        for bad,marker in ((events[:-1],'PARTIAL'),(events+[events[0]],'DUPLICATE_EVENT')):
            with self.assertRaisesRegex(ValueError,marker):
                read(bad,scope,pins)
        for name,field,value,marker in [('hour','closed_ms',1,'AS_OF_HOUR'),
                    ('oi','pin','z'*64,'AS_OF_OI'),
                    ('candles','readable_ms',events[0]['end']+M,'AS_OF_CANDLES')]:
            newer=deepcopy(events)
            newer[0]['source'][name][field]=value
            with self.assertRaisesRegex(ValueError,marker):
                read(newer,scope,pins)
        with self.assertRaisesRegex(ValueError,'WRONG_PACKAGE'):
            read(events,scope,pins,package_pin='c'*64)

    def test_scope_includes_start_and_excludes_terminal_mark(self):
        events,scope,pins=fixture()
        lo,hi=WINDOW['NOV']
        row=events[0]
        row.update(end=lo, observed_ms=lo, source={
            k:dict(pin=pins[k],closed_ms=lo,readable_ms=lo)
            for k in ('candles','hour','oi')})
        scope[0][1]=lo
        self.assertIn((row['symbol'],lo),read(events,scope,pins).original)
        row.update(end=hi,observed_ms=hi)
        scope[0][1]=hi
        with self.assertRaisesRegex(ValueError,'SCOPE_IDENTITY'):
            read(events,scope,pins)

    def test_unexpected_clock_or_route(self):
        events,scope,pins=fixture()
        events[0]['observed_ms']=events[0]['end']+M
        with self.assertRaisesRegex(ValueError,'EVENT_CLOCK'):
            read(events,scope,pins)
        with self.assertRaisesRegex(ValueError,'UNMET_ORIGINAL_ROUTE'):
            read(events[:2],scope[:2],pins)

    def test_loader_retains_frozen_economics_and_does_not_inject_old_offers(self):
        events,scope,pins=fixture()
        offers=read(events,scope,pins)
        lo,hi=WINDOW['NOV']
        clock=range(lo,hi+M,M)
        end=events[0]['end']
        class Panel:
            def __getitem__(self, i):
                if i!=(end-lo)//M:
                    raise AssertionError(i)
                return (1.1,1.1,1.1,1.1)
        class Slots:
            quote={('FIRSTUSDT',end):None}
            def allow(self): pass
        frozen=dict(CLOCK=clock, data={s:dict(px=Panel(),fees=.0005,funding=(1,))
               for s in ('FIRSTUSDT','THIRDUSDT')}, feature_map={'FIRSTUSDT':1,'THIRDUSDT':1},
               signals={end:['EXPECTED_ONLY']},EXTRA={},helpers={'SLOT_ALLOW':Slots().allow})
        candidate=offers.bind_loader(lambda _:frozen)('NOV')
        self.assertIs(candidate['data'],frozen['data'])
        self.assertIs(candidate['helpers'],frozen['helpers'])
        self.assertEqual(candidate['signals'],{end:['FIRSTUSDT']})
        self.assertEqual(candidate['EXTRA'],{})
        Slots.quote={}
        with self.assertRaisesRegex(ValueError,'SLOT_QUOTE_SCOPE_MISSING'):
            offers.bind_loader(lambda _:frozen)('NOV')

    def test_real_frozen_code_compiles_does_not_run(self):
        path=os.environ.get('C11_FROZEN_RUN_SOURCE')
        if not path:
            with self.assertRaisesRegex(ValueError,'FROZEN_RUN_SHA'):
                build_variant(b'non-pinned file','fixture.py',window='NOV')
            return
        source=Path(path).read_bytes()
        window=os.environ.get("C11_FROZEN_RUN_WINDOW")
        build_variant(source,path,window=window)
        with self.assertRaisesRegex(ValueError,'FROZEN_RUN_SHA'):
            build_variant(source+b'\n',path,window=window)
        wrong='OCT' if window!='OCT' else 'NOV'
        with self.assertRaisesRegex(ValueError,'FROZEN_RUN_SHA'):
            build_variant(source,path,window=wrong)

if __name__=='__main__':
    main()
