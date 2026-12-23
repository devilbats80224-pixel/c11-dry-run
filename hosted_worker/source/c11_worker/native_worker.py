"""C11 worker using Freqtrade's normal bot constructor and loop."""
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, localcontext
from importlib.metadata import version
import math
import sqlite3
from pathlib import Path
import time

import freqtrade.exchange as exchanges
from freqtrade.enums import ExitType, MarginMode, RunMode, TradingMode
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.worker import Worker

from bridge_protocol import need
from entry_verdict_receipt import ADMISSION, mark_primary, publish, unavailable_order_fact, mark_native_order_detail
from owner_wrapper import install_if_present
from sealed_owned_scheduler import OWNED_SCHEDULER_EXPECTED_SEAL, OWNED_SCHEDULER_FACTORY
from feature_warmup import FeatureWarmup
from c11_native_rules import archived_buffered_liquidation
from c11_paper_evidence import PaperEvidence
from c11_paper_exchange import C11PaperExchange
from c11_paper_recovery_runner import C11PaperRecoveryRunner
from c11_pending_gate_v1 import Guard
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from route_worker import ArchivedRoutes, ordered_entry_pairs
from runtime_facts import PaperSizingRouteEvidence
from nw5_entry import Nw5Evidence, Nw5Offer
from native_position_observer import NativePositionObserver
from freqtrade.persistence import PairLocks, Trade
from standalone_policy import INPUT_ERRORS, log_evidence_error
from causal_bars import MINUTE
from paper_context import current
from standalone_policy import build_policy

ROOT = Path('/c11-paper')
LEDGER = ROOT / 'trades.c11.paper.sqlite'
STRATEGY_PATH = '/opt/c11_worker/strategy'
NATIVE_THROTTLE_SECS = 5
OWNED_OPTIONAL_CYCLE_NS = NATIVE_THROTTLE_SECS * 1_000_000_000


@dataclass(frozen=True)
class RuntimeGrant:
    wallet_usdt: float
    generation_floor: int
    consume_before_ns: int
    observation_binding: str


def config_for(wallet, seed_pairs):
    return {
        'dry_run': True, 'dry_run_wallet': wallet, 'runmode': RunMode.DRY_RUN,
        'trading_mode': TradingMode.FUTURES, 'margin_mode': MarginMode.ISOLATED,
        'strategy': 'C11ManagedPaper', 'strategy_path': STRATEGY_PATH,
        'user_data_dir': ROOT, 'db_url': 'sqlite:///' + str(LEDGER),
        'timeframe': '15m', 'max_open_trades': 3, 'stake_currency': 'USDT',
        'stake_amount': 'unlimited', 'tradable_balance_ratio': 1.0,
        'initial_state': 'running', 'cancel_open_orders_on_exit': False,
        'exchange': {'name': 'binance', 'enable_ws': False, 'pair_whitelist': list(seed_pairs),
                     'pair_blacklist': [], 'ccxt_config': {'options': {'fetchMarkets': {'types': ['linear']}}}},
        'entry_pricing': {'price_side': 'other', 'use_order_book': True, 'order_book_top': 1},
        'exit_pricing': {'price_side': 'other', 'use_order_book': True, 'order_book_top': 1},
        'pairlists': [{'method': 'StaticPairList'}],
        'internals': {'sd_notify': False},
    }


class PaperBot(C11PaperRecoveryRunner):
    def __init__(self, config, policy, feed, observer):
        self.policy, self.feed = policy, feed
        self.observer = observer
        self.archived_routes = ArchivedRoutes(PaperSizingRouteEvidence(observer))
        self._sweep_offer = None
        self.nw5_evidence = Nw5Evidence()
        self.feature_warmup = FeatureWarmup()
        self.hard_guard = Guard(ROOT / 'hard-stop.sqlite', paper=True)
        self.entry_journal = policy.slots
        self.slots = policy.slots
        self.buffered_liquidation = archived_buffered_liquidation
        self.started_strategy = None
        token = current.set(self)
        original = exchanges.Binance
        try:
            # The pinned ExchangeResolver resolves Binance by its module export.
            # Scoped to this worker's standard constructor in a dedicated process.
            exchanges.Binance = C11PaperExchange
            FreqtradeBot.__init__(self, config)
        finally:
            exchanges.Binance = original
            current.reset(token)
        need(self.started_strategy is self.strategy and type(self.exchange) is C11PaperExchange,
             'C11_NATIVE_RESOLUTION')
        self.paper_evidence = PaperEvidence(self.exchange, ROOT / 'paper-evidence.sqlite')
        self.position_observer = NativePositionObserver(ROOT,LEDGER)
        self.policy.reconcile_restart(self)
        self.observe_native_positions()

    def _owned_exit_projection(self):
        # Called only *after* original protection and native warmup. Ambiguous
        # or nonempty historical exit records conservatively disable this
        # convenience optimization, without delaying original protection.
        from sqlite3 import Error
        from no_sqlite_busy import optional_observation
        hard=self.hard_guard.db
        journal=self.entry_journal.db
        def check():
            if (hard.execute('SELECT 1 FROM hard LIMIT 1').fetchone() is not None
                    or journal.execute('SELECT 1 FROM c11_route_exit LIMIT 1').fetchone() is not None
                    or journal.execute("SELECT 1 FROM intents WHERE kind IS NULL OR kind!='entry' LIMIT 1").fetchone() is not None):
                return None
            return hard,hard.total_changes,journal,journal.total_changes
        try:
            token=optional_observation(check,(hard,journal))
            return token if type(token) is tuple else None
        except (Error,RuntimeError):
            return None

    def _owned_exit_projection_unchanged(self):
        # These attributes are read without executing SQLite statements.
        # Under the existing sole-writer guard all intents are created
        # through these original Worker connections.
        token=getattr(self,'_owned_exit_projection_cache',None)
        if type(token) is not tuple:return False
        hard=self.hard_guard.db
        journal=self.entry_journal.db
        return (hard is token[0] and hard.total_changes==token[1]
                and journal is token[2] and journal.total_changes==token[3])

    def _refresh_active_whitelist(self, trades=None):
        # Exact installed Freqtrade passes its in-cycle open-trade list.
        # Unknown positions fail closed. Protection still owns every held pair.
        self._owned_protection_pairs=(frozenset(t.pair for t in trades)
            if type(trades) is list and all(type(getattr(t,'pair',None)) is str and t.pair for t in trades)
            else None)
        # Unknown and any open/pending simulated position disable early advice.
        self._owned_revisit_no_positions=(type(trades) is list and not trades
            and getattr(self,'_owned_revisit_reconciled',False) is True
            and self._owned_exit_projection_unchanged())
        self.feed.ranked()  # Unavailable is not an authoritative empty list.
        watching = self.feed.tracking_pairs()
        exchange = self.config['exchange']
        if tuple(exchange['pair_whitelist']) != watching:
            exchange['pair_whitelist'] = list(watching)
        if not watching:
            return list(dict.fromkeys(trade.pair for trade in trades or ()))
        return super()._refresh_active_whitelist(trades)

    def observe_native_positions(self):
        return self.position_observer.observe(Trade.get_open_trades(),self.entry_journal)

    def _flush_sizing_after_protection(self):
        route=getattr(getattr(self,'archived_routes',None),'evidence',None)
        if type(route) is PaperSizingRouteEvidence:
            route.flush_entry_sizing_after_protection(self)
            route.holding.flush_after_protection(self)

    def process(self):
        self._owned_protection_pairs=None
        self._owned_revisit_no_positions=False
        self._owned_revisit_reconciled=False
        self._owned_revisit_protection_completed=False
        self._owned_inside_original_process=False
        self._owned_managed_entry_prepared=False
        owned=getattr(self,'_c11_owned_data_lane',None)
        if owned is None:
            self.policy.reconcile_restart(self)
            super().process()
            self.policy.reconcile_restart(self)
            self.observe_native_positions()
            self.feature_warmup.after_protection(self)
            self._flush_sizing_after_protection()
            return
        # The Worker keeps its existing throttle. This optional time
        # budget never grants authority beyond the independent original lease.
        # Close the protected phase before changing its optional cutoff.
        observed_before=self.feed.owner_cycle_stamp()
        owned.before_protection()
        self._owned_original_cycle_deadline_ns = time.monotonic_ns() + OWNED_OPTIONAL_CYCLE_NS
        try:
            self._owned_revisit_reconciled=self.policy.reconcile_restart(self) is True
            from native_refresh_cycle import flat_native_refresh
            with flat_native_refresh(self) as (due_terminal,due_backup):
                self._owned_inside_original_process=True
                try:
                    super().process()
                finally:
                    self._owned_inside_original_process=False
            post_reconciled=self.policy.reconcile_restart(self) is True
            self.observe_native_positions()
            if not self._owned_managed_entry_prepared:
                self._offer_owned_after_protection(owned,post_reconciled)
            # Read the just-authenticated native roster, not the provider
            # again while dispatched detached sends recheck owner authority.
            observed_now=self.feed.warmup_observation_since(observed_before)
            self.feature_warmup.after_protection(
                self,verified_cycle_rows=observed_now,due_terminal=due_terminal,due_backup=due_backup)
            self._owned_exit_projection_cache=self._owned_exit_projection()
            self._flush_sizing_after_protection()
        except BaseException:
            self._owned_exit_projection_cache=None
            self._owned_original_cycle_deadline_ns = None
            owned.before_protection()
            raise
    def create_trade(self, pair):
        # Do not repeat any native protection/position/signal call. In the
        # normal native call stack the original methods fill this trace.
        if self.config.get('dry_run') is not True:
            return super().create_trade(pair)
        trace = {'pair': pair, 'end': None, 'reason': None, 'attempted': False}
        token = ADMISSION.set(trace)
        try:
            result = super().create_trade(pair)
            if not result and trace['end'] is not None and not trace['attempted']:
                publish(pair, trace['end'], 'admission',
                        trace['reason'] or 'NATIVE_ENTRY_NOT_REQUESTED')
            return result
        finally:
            ADMISSION.reset(token)

    def _check_depth_of_market(self, *args, **kwargs):
        result = super()._check_depth_of_market(*args, **kwargs)
        trace = ADMISSION.get()
        if trace is not None and not result:
            trace['reason'] = 'NATIVE_ENTRY_DEPTH_REJECTED'
        return result

    def _offer_owned_after_protection(self,owned,reconciled):
        # Scope only the authenticated advice path to the completed native
        # protection phase; entry and capacity checks remain upstream.
        self._owned_revisit_protection_completed=reconciled is True
        try:
            owned.after_protection()
        finally:
            self._owned_revisit_protection_completed=False

    def enter_positions(self, free_trade_slots):
        owned=getattr(self,'_c11_owned_data_lane',None)
        if (owned is not None and free_trade_slots>0
                and getattr(self,'_owned_inside_original_process',False) is True
                and getattr(self,'_owned_managed_entry_prepared',False) is not True
                and getattr(self,'_owned_revisit_no_positions',False) is not True
                and getattr(self,'_owned_revisit_reconciled',False) is True
                and self.config.get('dry_run') is True and self.native_paper_exchange()
                and self.policy.reconcile_restart(self) is True):
            # Upstream calls this only after position exits/adjustments. Make
            # already-ready advice visible before its one normal entry pass.
            self.observe_native_positions()
            self._offer_owned_after_protection(owned,True)
            self._owned_managed_entry_prepared=True
        # Freqtrade's entry hooks are unchanged. Give its primary pass a
        # private sorted view and restore the collector-ranked watch list.
        ranked = self.active_pair_whitelist
        pairs = ordered_entry_pairs(self)
        self.active_pair_whitelist = pairs
        try:
            primary = super().enter_positions(free_trade_slots)
        finally:
            self.active_pair_whitelist = ranked
        left = max(0,free_trade_slots-primary)
        nw5 = self.enter_nw5(pairs,left)
        left -= nw5
        if left<=0:
            return primary+nw5
        try:
            return primary+nw5+self.archived_routes.supplement(self,left)
        except INPUT_ERRORS:
            return primary+nw5

    def enter_nw5(self,pairs,free_trade_slots):
        if not self.native_paper_exchange() or not self.entry_journal.ready:
            return 0
        entered = 0
        for pair in pairs:
            with self._exit_lock:
                try:
                    offer = self.nw5_evidence.read(self,pair,time.time_ns()//1_000_000)
                    if type(offer) is not Nw5Offer or not self.entry_journal.record_nw5_proposal(offer):
                        continue
                    trades = Trade.get_open_trades()
                    if (not offer.keep or entered>=free_trade_slots or len(trades)>=2
                            or PairLocks.is_global_lock(side='*') or self.strategy.is_pair_locked(pair,side='long')
                            or any(t.pair==pair for t in trades)):
                        continue
                    self.entry_journal.pending_nw5 = offer
                    try:
                        amount=self.wallets.get_trade_stake_amount(pair,self.config['max_open_trades'])
                        if self.execute_entry(pair,amount,enter_tag='c11_nw5'):
                            entered += 1
                    finally:
                        self.entry_journal.pending_nw5 = None
                except INPUT_ERRORS+(sqlite3.Error,):
                    continue
        return entered

    def nw5_inputs(self,pair):
        self._entry_open_clock = None
        offer = self.entry_journal.pending_nw5
        candidate = self.feed.candidate(pair)
        now = time.time_ns()//1_000_000
        if (type(offer) is not Nw5Offer or not offer.keep or candidate is None or candidate.symbol!=offer.symbol
                or candidate.expires_ns<=time.monotonic_ns() or not offer.end<=now<offer.end+MINUTE
                or not self.observed_ranked(candidate)):
            return None,None
        self._entry_generation=(pair,candidate.generation)
        try:
            self.policy.candles.update_entry_hour(self,offer.symbol,offer.end)
        except INPUT_ERRORS + (sqlite3.Error,) as error:
            log_evidence_error('C11_NW5_ENTRY_HOUR_CONTEXT_ERROR',pair,offer.end,error)
        features=dict(scope=Scope(offer.symbol,offer.end),valid_until_ms=offer.end+MINUTE)
        facts=self.policy.entry_facts(self,pair,features)
        clock = self._entry_open_clock
        return (facts,features) if facts is not None and clock is not None and clock.signal_close==offer.close else (None,None)

    def supplement_inputs(self,pair):
        self._entry_open_clock = None
        offer = self._sweep_offer
        candidate = self.feed.candidate(pair)
        now = time.time_ns()//1_000_000
        if (offer is None or candidate is None or candidate.symbol!=offer.symbol
                or candidate.expires_ns <= time.monotonic_ns() or not offer.end<=now<offer.end+MINUTE
                or not self.observed_ranked(candidate)):
            return None,None
        self._entry_generation = (pair,candidate.generation)
        try:
            self.policy.candles.update_entry_hour(self,offer.symbol,offer.end)
        except INPUT_ERRORS+(sqlite3.Error,) as error:
            # Optional quote-volume diagnostics do not affect sizing.
            log_evidence_error('C11_SWEEP_ENTRY_HOUR_CONTEXT_ERROR',pair,offer.end,error)
        features = {'scope': Scope(offer.symbol,offer.end),'valid_until_ms':offer.end+MINUTE}
        facts = self.policy.entry_facts(self,pair,features)
        clock = self._entry_open_clock
        if facts is None or clock is None or clock.signal_close!=offer.close or facts.incumbent:
            return None,None
        return facts,features

    def handle_trade(self,trade):
        if super().handle_trade(trade):
            return True
        try:
            return self.archived_routes.after_native_protection(self,trade)
        except INPUT_ERRORS:
            return False

    def execute_trade_exit(self, trade, limit, exit_check, *, exit_tag=None, **kwargs):
        if not self.entry_journal.owns(trade):
            return False
        if exit_check.exit_type == ExitType.PARTIAL_EXIT:
            pending = getattr(self.strategy, 'pending_trim', None)
            now = time.time_ns()//1_000_000
            if (not self.native_paper_exchange() or not math.isfinite(limit) or limit <= 0
                    or trade.has_open_orders or pending is None or pending[0] != trade.id
                    or pending[1] != self.campaign(trade) or exit_tag != self.trim_order_tag
                    or kwargs.get('sub_trade_amt') != pending[3]
                    or not pending[2] <= now < pending[2]+MINUTE
                    or not self.hard_guard.trim_can_resume(pending[1])):
                return False
        if (exit_check.exit_type == ExitType.STOP_LOSS and self.native_paper_exchange()
                and exit_tag is None and not trade.has_open_orders and self.hard_guard.trim_can_resume(self.campaign(trade))
                and kwargs.get('ordertype') is None and kwargs.get('sub_trade_amt') is None
                and math.isfinite(limit) and limit > 0):
            return FreqtradeBot.execute_trade_exit(self, trade, limit, exit_check, **kwargs)
        return super().execute_trade_exit(trade, limit, exit_check, exit_tag=exit_tag, **kwargs)

    def observed_ranked(self,candidate):
        try:
            proof = self.observer.current_point(candidate.symbol,time.time_ns()//1_000_000)
            return proof==(candidate.generation,candidate.rank,candidate.ratio)
        except INPUT_ERRORS:
            return False

    def primary_inputs(self, pair):
        candidate = self.feed.candidate(pair)
        if candidate is None or not self.observed_ranked(candidate):
            mark_primary('NATIVE_RANK_AUTHORITY_UNAVAILABLE')
            return None
        features = self.policy.primary_inputs(self, pair, candidate)
        if not features:
            return None
        scope = features['scope']
        need(scope.symbol == candidate.symbol, 'C11_PRIMARY_SYMBOL_BINDING')
        wall_now = time.time_ns() // 1_000_000
        received_ms = int(datetime.fromisoformat(candidate.received_at).timestamp() * 1000)
        remaining = (candidate.expires_ns - time.monotonic_ns()) // 1_000_000
        if not received_ms <= wall_now or remaining <= 0:
            mark_primary('NATIVE_RANK_LEASE_EXPIRED')
            return None
        with localcontext() as ctx:
            ctx.prec = 40
            percent = candidate.ratio.scaleb(2)
        bound = BoundOI(scope, percent, received_ms, wall_now + remaining)
        self._entry_generation = (pair, candidate.generation)
        return {**features, 'bound_oi': bound, 'as_of_ms': wall_now,
                'valid_until_ms': min(wall_now + remaining, features['valid_until_ms'])}

    def capture_primary_clock(self, pair, inputs):
        from primary_coverage_gate import NativePrimaryHandoff
        view = getattr(self, '_c11_native_primary_handoff', None)
        if type(view) is not NativePrimaryHandoff or (view.scoped_warm is None and view.scoped_atr is None):
            return None
        clock = self.policy.facts.entry_clock(self, pair, inputs['scope'].end_ms,
                                              inputs['valid_until_ms'])
        # False means a specific authenticated ATR selection was required
        # but absent; never replace it with a different history revision.
        return clock if clock is not None else False

    def entry_inputs(self, pair):
        self._entry_open_clock = None
        trace = ADMISSION.get()
        if trace is None or 'primary_receipt' not in trace:
            # The synthetic direct runner does not use a strategy analyzed frame.
            inputs = self.primary_inputs(pair)
            if inputs is None:
                unavailable_order_fact('ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE', 'PRIMARY_DIRECT_INPUT_UNAVAILABLE')
                return None, None
            return self.policy.entry_facts(self, pair, inputs), inputs

        from C11NativePaperCandidate import PrimaryExecutionReceipt
        saved = trace['primary_receipt']
        now = time.time_ns()//1_000_000
        reject = None
        if (type(saved) is not PrimaryExecutionReceipt or trace['pair'] != pair
                or (saved.pair,saved.end)!=(pair,trace['end'])):
            reject = 'PRIMARY_RECEIPT_BINDING_MISMATCH'
        elif (not saved.end <= now < saved.inputs['valid_until_ms']
                or now // 900_000 * 900_000 != saved.end):
            reject = 'PRIMARY_RECEIPT_NOT_CURRENT'
        if reject is not None:
            unavailable_order_fact('ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE', reject)
            return None, None
        candidate = self.feed.candidate(pair)
        if candidate is None:
            reject = 'PRIMARY_CANDIDATE_MISSING'
        elif not self.observed_ranked(candidate):
            reject = 'PRIMARY_RANK_UNVERIFIED'
        elif (candidate.pair,candidate.symbol)!=(pair,saved.inputs['scope'].symbol):
            reject = 'PRIMARY_CANDIDATE_BINDING_MISMATCH'
        elif (type(candidate.ratio) is not Decimal or not candidate.ratio.is_finite()
                or candidate.ratio < Decimal('.20')):
            reject = 'PRIMARY_RATIO_INVALID_OR_BELOW_THRESHOLD'
        if reject is not None:
            unavailable_order_fact('ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE', reject)
            return None, None
        available = (candidate.expires_ns - time.monotonic_ns())//1_000_000
        # Use the original decision input unmodified; never reopen its window
        # on renewal or rerank, and never reacquire this already-seen frame.
        if available <= 0:
            unavailable_order_fact('ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE', 'PRIMARY_CANDIDATE_LEASE_EXPIRED')
            return None, None
        inputs = dict(saved.inputs)
        inputs['valid_until_ms'] = min(inputs['valid_until_ms'], now+available)
        self._entry_generation = (pair,candidate.generation)
        if saved.clock is False:
            unavailable_order_fact('ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE')
            return None, None
        if saved.clock is not None:
            clock = replace(saved.clock, valid_until_ms=min(saved.clock.valid_until_ms,inputs['valid_until_ms']))
            facts = self.policy.entry_facts(self,pair,inputs,entry_clock=clock)
        else:
            facts = self.policy.entry_facts(self,pair,inputs)
        if facts is not None:
            trace['primary_receipt_accepted'] = True
        return facts, inputs

    def get_valid_enter_price_and_stake(self, pair, *args, **kwargs):
        rate, stake, leverage = super().get_valid_enter_price_and_stake(pair, *args, **kwargs)
        candidate = self.feed.candidate(pair) if stake else None
        clock = getattr(self, '_entry_open_clock', None)
        plan = getattr(self.strategy, 'entry_plan', None)
        held = getattr(self.exchange,'_observed_paper_buy',None)
        trace = ADMISSION.get()
        bound = self._entry_generation
        valid_generation = candidate is not None and bound == (pair, candidate.generation)
        if (candidate is not None and trace is not None and trace['pair'] == pair
                and trace.get('primary_receipt_accepted') is True
                and type(bound) is tuple and bound[0] == pair and type(candidate.generation) is int
                and candidate.generation >= bound[1]):
            scope = trace['primary_receipt'].inputs['scope']
            valid_generation = ((candidate.pair,candidate.symbol) == (pair,scope.symbol)
                                and type(candidate.ratio) is Decimal and candidate.ratio.is_finite()
                                and candidate.ratio >= Decimal('.20')
                                and time.monotonic_ns() < candidate.expires_ns)
        if candidate is None:
            detail = 'NATIVE_DISPATCH_CANDIDATE_MISSING'
        elif not self.observed_ranked(candidate):
            detail = 'NATIVE_DISPATCH_RANK_UNVERIFIED'
        elif not valid_generation:
            detail = 'NATIVE_DISPATCH_GENERATION_MISMATCH'
        elif clock is None:
            detail = 'NATIVE_DISPATCH_CLOCK_MISSING'
        elif plan is None:
            detail = 'NATIVE_DISPATCH_PLAN_MISSING'
        elif (clock.pair,clock.end_ms) != (pair,plan.decision_ms):
            detail = 'NATIVE_DISPATCH_CLOCK_PLAN_MISMATCH'
        elif held is None:
            detail = 'NATIVE_DISPATCH_OBSERVATION_MISSING'
        elif held['pair'] != pair:
            detail = 'NATIVE_DISPATCH_OBSERVATION_PAIR'
        elif held['rate'] != rate:
            detail = 'NATIVE_DISPATCH_OBSERVATION_RATE'
        elif time.time_ns()//1_000_000 >= held['expires_ms']:
            detail = 'NATIVE_DISPATCH_OBSERVATION_EXPIRED'
        else:
            return rate, stake, leverage
        mark_native_order_detail(detail)
        return rate, 0., leverage


class PaperWorker(Worker):
    def __init__(self, config, policy, feed, observer):
        self.policy, self.feed = policy, feed
        self.observer = observer
        super().__init__({}, config=config)

    def _init(self, reconfig):
        need(not reconfig, 'C11_RUNTIME_CONFIG_RELOAD_REFUSED')
        self._c11_bootstrap_rate=None
        if callable(OWNED_SCHEDULER_FACTORY):
            from public_only import check_request,CCXT_KEYS
            from installed_build_inputs import BINANCE_WEIGHT_LIMIT
            from startup_public_meter import OriginalStartupMeter
            self._c11_bootstrap_rate=OriginalStartupMeter(lambda:time.time_ns()//1_000_000,
                      check_request,lambda:BINANCE_WEIGHT_LIMIT,keys=CCXT_KEYS)
            with self._c11_bootstrap_rate.claim_original_constructor():
                self.freqtrade = PaperBot(self._config,self.policy,self.feed,self.observer)
        else:
            self.freqtrade = PaperBot(self._config,self.policy,self.feed,self.observer)
        self._throttle_secs = NATIVE_THROTTLE_SECS
        self._heartbeat_interval = 60
        self._sd_notify = None
        self._c11_owned_scheduler = install_if_present(self,OWNED_SCHEDULER_FACTORY,OWNED_SCHEDULER_EXPECTED_SEAL)

    def exit(self):
        try:
            if getattr(self,'_c11_owned_scheduler',None) is not None:
                self._c11_owned_scheduler.close()
        finally:
            try:
                tap=getattr(self,'_c11_bootstrap_rate',None)
                if tap is not None:tap.close()
            finally:super().exit()


def create_worker(grant, feed, observer):
    need(type(grant) is RuntimeGrant and grant.observation_binding==observer.binding and type(grant.wallet_usdt) in (int, float)
         and math.isfinite(grant.wallet_usdt) and grant.wallet_usdt > 0
         and 0 < grant.consume_before_ns - time.monotonic_ns() <= 30_000_000_000,
         'C11_RUNTIME_GRANT_SCOPE')
    need(version('freqtrade') == '2026.10' and version('ccxt') == '4.5.90', 'C11_RUNTIME_VERSION')
    first = feed.read()
    need(bool(first), 'C11_NO_FRESH_CLASSIFIED_OBSERVATION')
    policy = build_policy(ROOT)
    need(time.monotonic_ns() < grant.consume_before_ns, 'C11_RUNTIME_GRANT_EXPIRED')
    return PaperWorker(config_for(grant.wallet_usdt, [row.pair for row in first]), policy, feed, observer)
