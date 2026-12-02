"""Build-only entry boundary. Requires genuine original scheduler owner contract."""
from threading import get_ident
from analyzed_frame import exact_analyzed_ohlcv
from entry_verdict_receipt import ACTIVE, PRIMARY_READ_ATTEMPT, publish

PROVISIONAL=frozenset(('HOLD_NO_OWNED_SCOPE','HOLD_NOT_READY','HOLD_NO_UNUSED_RECONFIRM_CHAIN',
    'HOLD_NATIVE_MINUTE_NOT_COMMITTED','HOLD_UNPROVEN_ANALYZED_FRAME',
    # Claimed corrected history is never judged via ordinary inputs. This
    # initial refusal keeps exactly one existing same-scope revisit, not a
    # canonical fallback or new permission.
    'HOLD_OPG_REVISION_SCOPED_ANALYZER_REQUIRED'))
QUARTER=900_000
MISSING=object()

def exact_frame_end(frame):
    expected=exact_analyzed_ohlcv(frame)
    end=int(expected.iloc[-1]['date'].value//1_000_000)+QUARTER
    if not 0<end or end%QUARTER:raise ValueError('NATIVE_FRAME_QUARTER_ALIGNMENT')
    return end

class NativeEntryAdviceMixin:
    def analyze_pair(self,pair):
        original=super().analyze_pair
        lane=getattr(self,'_c11_native_entry_owner',None)
        if lane is None or self.process_only_new_candles is not True:
            return original(pair)
        lane.remember_missing_analysis(self,pair)
        if not lane.one_public_revisit(self,pair):
            return original(pair)
        prior=vars(self).get('process_only_new_candles',MISSING)
        self.process_only_new_candles=False
        try:return original(pair)
        finally:
            if prior is MISSING:del self.process_only_new_candles
            else:self.process_only_new_candles=prior
            lane.reset_revisit_frame()

    def _analyze_ticker_internal(self,dataframe,metadata):
        lane=getattr(self,'_c11_native_entry_owner',None)
        if lane is not None:
            exact=lane.take_revisit_frame(dataframe,metadata)
            if exact is not None:
                # Give the original validator the same authenticated frame as
                # original advice. A stale direct 15m close is not the
                # baseline for this isolated, committed 1m-derived revisit.
                # DataProvider's raw frame and the original validator are
                # unchanged. Losing authority preserves the no-primary path.
                lane.fallback_frame=(dataframe.copy(deep=True),super().advise_indicators)
                dataframe=exact
        return super()._analyze_ticker_internal(dataframe,metadata)

    def advise_entry(self,dataframe,metadata):
        lane=getattr(self,'_c11_native_entry_owner',None)
        original=super().advise_entry
        if lane is None:return original(dataframe,metadata)
        return lane.advise(self,original,dataframe,metadata)

class NativeEntryOwner:
    def __init__(self, *, trusted_owner_input, record, provisional=None, revisit_ready=None,revisit_diagnostic=None,revisit_frame=None,revisit_frame_current=None,discard_revisit_frame=None,requires_staged_revisit_frame=None,analysis_diagnostic=None,visible_warm_minute=None,renewal_ready=None):
        self.thread=get_ident()
        self.trusted_owner_input=trusted_owner_input
        self.record=record
        self.provisional=provisional
        self.revisit_ready=revisit_ready
        self.revisit_diagnostic=revisit_diagnostic
        self.analysis_diagnostic=analysis_diagnostic
        self.visible_warm_minute=visible_warm_minute
        self.revisit_frame=revisit_frame
        self.revisit_frame_current=revisit_frame_current
        self.staged_frame=None
        self.revisit_attempt=None
        self.fallback_frame=None
        self.discard_revisit_frame=discard_revisit_frame
        self.requires_staged_revisit_frame=requires_staged_revisit_frame
        self.holds={}
        self.spent=set()
        self.renewal_ready=renewal_ready
        self.renewal_pending={}
        self.renewal_spent=set()

    def _analysis_trace(self,pair,end,label):
        if self.analysis_diagnostic is None:return
        try:self.analysis_diagnostic(pair,end,label)
        except Exception:pass # Diagnostic failure cannot change strategy execution.

    def remember_missing_analysis(self,strategy,pair):
        # Missing or older analysis cannot stand in for the validated raw
        # frame of this same close. This only keeps the original revisit
        # eligible; publisher, current scope and protection still own it.
        if (get_ident()!=self.thread or type(pair) is not str
                or not callable(self.provisional) or strategy.timeframe!='15m'
                or strategy.config.get('dry_run') is not True):
            return
        end=None
        try:
            frame=strategy.dp.ohlcv(pair,strategy.timeframe,copy=False,candle_type=strategy.config['candle_type_def'])
            end=exact_frame_end(frame)
            old_hold=self.holds.get(pair)
            if old_hold is not None and old_hold.end>=end:
                self._analysis_trace(pair,end,'ANALYSIS_PROOF_HELD')
                return
            if (pair,end) in self.spent:
                self._analysis_trace(pair,end,'ANALYSIS_ALREADY_CONSUMED')
                return
            cached=strategy.dp.get_analyzed_dataframe(pair,strategy.timeframe)[0]
            if not cached.empty:
                cached_end=exact_frame_end(cached)
                if (cached_end>=end and
                        not (cached_end==end and callable(self.visible_warm_minute)
                             and self.visible_warm_minute(pair,end) is True)):
                    self._analysis_trace(pair,end,'ANALYSIS_ALREADY_CACHED')
                    return
                if cached_end==end:
                    self._analysis_trace(pair,end,'ANALYSIS_CURRENT_CACHE_HAS_OWNED_MINUTE')
        except (KeyError,AttributeError,ValueError,TypeError,IndexError):
            self._analysis_trace(pair,end,'ANALYSIS_FRAME_UNAVAILABLE')
            return
        self._record_provisional(pair,end,'HOLD_UNPROVEN_ANALYZED_FRAME')
        self._analysis_trace(pair,end,'ANALYSIS_PROVISIONAL_RECORDED' if pair in self.holds else 'ANALYSIS_PROVISIONAL_UNAVAILABLE')

    def one_public_revisit(self,strategy,pair):
        if (get_ident()!=self.thread or type(pair) is not str or not callable(self.revisit_ready)
                or pair not in self.holds or strategy.timeframe!='15m' or strategy.config.get('dry_run') is not True):
            return False
        proof=self.holds[pair]
        key=(pair,proof.end)
        renewal=self.renewal_pending.get(key)
        if key in self.spent:return False
        try:
            # This is the public Freqtrade OHLCV cache read used by its own
            # analyze_pair; no network or historical cache-marker edits.
            frame=strategy.dp.ohlcv(pair,strategy.timeframe,copy=False,candle_type=strategy.config['candle_type_def'])
            if exact_frame_end(frame)!=proof.end:
                if self.revisit_diagnostic is not None:self.revisit_diagnostic(proof,'REVISIT_FT_FRAME_END_MISMATCH')
                return False
            if renewal is not None:
                if not callable(self.renewal_ready) or not self.renewal_ready(proof,pair,proof.end,renewal):return False
            elif not self.revisit_ready(proof,pair,proof.end):return False
        except (KeyError,AttributeError,ValueError,TypeError,IndexError):
            if self.revisit_diagnostic is not None:self.revisit_diagnostic(proof,'REVISIT_FT_FRAME_UNAVAILABLE')
            return False
        if callable(self.revisit_frame) and callable(self.revisit_frame_current):
            staged_required=(callable(self.requires_staged_revisit_frame)
                             and self.requires_staged_revisit_frame(proof))
            rows=self.revisit_frame(proof,frame)
            if staged_required and (not rows or not self.revisit_frame_current(proof)):
                # A warm isolated frame rejected by durability is still only
                # a pending attempt. Keep the original immutable proof.
                self.reset_revisit_frame()
                if self.revisit_diagnostic is not None:
                    self.revisit_diagnostic(proof,'REVISIT_STAGED_FRAME_PENDING')
                return False
            if rows is not None:self.staged_frame=(proof,rows)
        self.spent={v for v in self.spent if v[1]>=proof.end}
        self.spent.add(key)
        self.holds.pop(pair,None)
        self.revisit_attempt=proof
        if renewal is not None:
            self.renewal_pending.pop(key,None)
            self.renewal_spent.add(key)
        return True

    def reset_revisit_frame(self):
        self.staged_frame=None
        self.revisit_attempt=None
        self.fallback_frame=None
        if callable(self.discard_revisit_frame):self.discard_revisit_frame()

    def take_revisit_frame(self,frame,metadata):
        if get_ident()!=self.thread or self.staged_frame is None:return None
        proof,rows=self.staged_frame
        if metadata.get('pair')!=proof.pair:return None
        self.staged_frame=None
        try:
            if exact_frame_end(frame)!=proof.end or not self.revisit_frame_current(proof):return None
            from pandas import DataFrame,to_datetime
            native=DataFrame(((b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in rows),
                              columns=('date','open','high','low','close','volume'))
            native['date']=to_datetime(native['date'],unit='ms',utc=True)
            assert exact_frame_end(native)==proof.end
            return native if self.revisit_frame_current(proof) else None
        except (ValueError,TypeError,KeyError,IndexError,OverflowError):return None

    def _record_provisional(self,pair,end,status):
        # Do not erase an earlier original-generation witness on repeated
        # provisional analyses or transfer its one opportunity into a new g.
        self.holds={p:v for p,v in self.holds.items() if v.end>=end}
        self.spent={v for v in self.spent if v[1]>=end}
        self.renewal_pending={k:v for k,v in self.renewal_pending.items() if k[1]>=end}
        self.renewal_spent={k for k in self.renewal_spent if k[1]>=end}
        if (pair,end) in self.renewal_pending and status in PROVISIONAL:return
        self.renewal_pending.pop((pair,end),None)
        if status not in PROVISIONAL:
            self.holds.pop(pair,None)
            self.spent.add((pair,end))
            return
        if (pair,end) in self.spent or pair in self.holds or not callable(self.provisional):return
        proof=self.provisional(pair,end)
        if proof is not None:self.holds[pair]=proof

    def advise(self,strategy,original,dataframe,metadata):
        if get_ident()!=self.thread:raise RuntimeError('ORIGINAL_OWNER_THREAD_REQUIRED')
        pair=metadata.get('pair')
        def no_primary():
            # Only disable extra PRIMARY input for this one entry callback;
            # inherit all normal signals and exit handling. No blind fallback.
            old=strategy.primary_inputs
            strategy.primary_inputs=lambda _pair:None
            try:return original(dataframe,metadata)
            finally:strategy.primary_inputs=old
        try:
            end=exact_frame_end(dataframe)
        except (ValueError,TypeError,AttributeError,IndexError):
            self.record(pair,'HOLD_UNPROVEN_ANALYZED_FRAME')
            self.remember_missing_analysis(strategy,pair)
            return no_primary()
        # Scheduler contract currently intentionally unbound in deployment.
        # It must route to stable original owner receipts, not send/fetch here.
        invoked=False
        original_output=None
        verdict=[None]
        attempt=[]
        def native_callback():
            nonlocal invoked,original_output
            if invoked:raise RuntimeError('NATIVE_PRIMARY_CALLBACK_ALREADY_INVOKED')
            invoked=True
            token=ACTIVE.set(verdict)
            reading=PRIMARY_READ_ATTEMPT.set(attempt)
            try:
                original_output=original(dataframe,metadata)
                if (callable(self.renewal_ready) and strategy.config.get('dry_run') is True
                        and (pair,end) not in self.renewal_spent
                        and verdict[0]=='NATIVE_HANDOFF_GENERATION_CHANGED'
                        and len(attempt)==1 and attempt[0] is not None):
                    event,scope,_=attempt[0]
                    try:
                        # A known neutral original result is required. Never
                        # retry an output with a signal or unknown ownership.
                        last=original_output.iloc[-1]
                        neutral=bool(last['enter_long']==0 and last['enter_short']==0)
                    except (TypeError,ValueError,AttributeError,IndexError,KeyError):
                        neutral=False
                    if neutral and (scope.pair,scope.end)==(pair,end):
                        native_callback.renewal_event=event
                return original_output
            finally:
                PRIMARY_READ_ATTEMPT.reset(reading)
                ACTIVE.reset(token)
        self._analysis_trace(pair,end,'ANALYSIS_ADVICE_ENTERED')
        status,result=self.trusted_owner_input(pair,end,lambda:exact_analyzed_ohlcv(dataframe),native_callback)
        self.record(pair,status)
        self._analysis_trace(pair,end,status)
        if invoked:
            if status!='ORIGINAL_NATIVE_CALLBACK' or result is not original_output:
                raise RuntimeError('NATIVE_PRIMARY_RESULT_OWNERSHIP')
            if getattr(native_callback,'renewal_event',None) is not None:
                _,scope,minimum_generation=attempt[0]
                self._record_provisional(pair,end,status)
                self.spent.discard((pair,end))
                self.holds[pair]=scope
                self.renewal_pending[(pair,end)]=minimum_generation
            elif type(pair) is str and callable(self.provisional):
                self._record_provisional(pair,end,status)
            publish(pair,end,'primary',verdict[0] or 'NATIVE_UNRECORDED_PRIMARY')
            return original_output
        original_proof=self.revisit_attempt
        if (status=='HOLD_NATIVE_RPD_LINEAGE'
                and getattr(native_callback,'typed_rpd_pending',None)==(pair,end)
                and original_proof is not None
                and (original_proof.pair,original_proof.end)==(pair,end)
                and (pair,end) not in self.renewal_spent):
            # Uninvoked optional input did not decide the candidate. Keep
            # the original proof/clock, not a new or extended opportunity.
            self.revisit_attempt=None
            self.spent.discard((pair,end))
            self.holds[pair]=original_proof
        elif type(pair) is str and callable(self.provisional):
            self._record_provisional(pair,end,status)
        if status=='ORIGINAL_NATIVE_CALLBACK':raise RuntimeError('NATIVE_PRIMARY_CALLBACK_SKIPPED')
        if self.fallback_frame is not None:
            saved,indicators=self.fallback_frame
            self.fallback_frame=None
            # Route-neutral fallback recomputes original indicators from the
            # original *unmodified* provider material, never stale substitutes.
            dataframe=indicators(saved,metadata)
        return no_primary()
