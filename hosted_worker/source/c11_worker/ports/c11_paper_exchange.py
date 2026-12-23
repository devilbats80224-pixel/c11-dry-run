"""A dry-run-only Binance adapter with an atomic local cancel observation."""
from contextlib import contextmanager
from copy import deepcopy
from math import isfinite
import time

from freqtrade.exceptions import DDosProtection, OperationalException, TemporaryError
from freqtrade.exchange.binance import Binance
from freqtrade.persistence import Order
from entry_verdict_receipt import observe_native_order_response


class PaperEntryQuoteRefused(OperationalException):
    """This adapter did not enter native order creation."""


class PaperExecutionUnavailable(OperationalException):
    """The original local executor never obtained a book or produced an order."""


class C11PaperExchange(Binance):
    def __init__(self, config, *, validate=True, exchange_config=None, load_leverage_tiers=False):
        from bridge_protocol import need
        need(config.get('dry_run') is True and config['exchange']['name'] == 'binance'
             and config['exchange'].get('enable_ws') is False, 'C11_NATIVE_PAPER_EXCHANGE_CONFIG')
        self._confirmed_cancel_input = None
        super().__init__(config, validate=validate, exchange_config=exchange_config,
                         load_leverage_tiers=load_leverage_tiers)

    def _init_ccxt(self, exchange_config, sync, ccxt_kwargs):
        from public_only import guard_client
        from startup_public_meter import original_bootstrap_client
        client=guard_client(super()._init_ccxt(exchange_config,sync,ccxt_kwargs))
        from supervisor_relay import SCOPED, wire_client
        if SCOPED.get():
            client=wire_client(client,sync)
        return original_bootstrap_client(client,sync)

    @contextmanager
    def observed_paper_buy(self, pair, quantity, rate, depth, *, witness=None):
        from native_protection import PaperBuyDepth
        if (self._config.get('dry_run') is not True or type(depth) is not PaperBuyDepth or depth.pair != pair
                or getattr(self, '_observed_paper_buy', None) is not None):
            raise PaperEntryQuoteRefused('C11_PAPER_BUY_SCOPE_UNAVAILABLE')
        state = dict(pair=pair, quantity=quantity, rate=rate, depth=depth,
                     expires_ms=depth.expires_ms, started=False, filling=False, witness=witness)
        self._observed_paper_buy = state
        try:
            yield state
        finally:
            self._observed_paper_buy = None

    @contextmanager
    def native_paper_buy(self, pair, quantity, rate, decision_ms, expires_ms, *, witness):
        if (self._config.get('dry_run') is not True or decision_ms >= expires_ms
                or getattr(self, '_observed_paper_buy', None) is not None):
            raise PaperEntryQuoteRefused('C11_PAPER_BUY_SCOPE_UNAVAILABLE')
        state = dict(pair=pair, quantity=quantity, rate=rate, depth=None,
                     decision_ms=decision_ms, expires_ms=expires_ms, observed_ask=0.,
                     started=False, filling=False, completed=False, witness=witness)
        self._observed_paper_buy = state
        try:
            yield state
        finally:
            self._observed_paper_buy = None

    def create_order(self, *, pair, ordertype, side, amount, rate, leverage,
                     time_in_force='GTC', reduceOnly=False, initial_order=True):
        state = getattr(self, '_observed_paper_buy', None)
        if state is not None:
            depth = state['depth']
            now = time.time_ns() // 1_000_000
            valid_clock = (state['decision_ms'] <= now < state['expires_ms'] if depth is None else
                           depth.received_ms <= now < depth.expires_ms)
            if (self._config.get('dry_run') is not True or state['started']
                    or pair != state['pair'] or side != 'buy' or ordertype != 'market'
                    or reduceOnly or not initial_order or leverage != 5
                    or not valid_clock
                    or self.amount_to_contract_precision(pair, amount) != state['quantity']
                    or (depth is not None and depth.market_cost(state['quantity']) is None)
                    or rate != state['rate'] or self.price_to_precision(pair, rate) != state['rate']):
                raise PaperEntryQuoteRefused('C11_PAPER_BUY_SNAPSHOT_EXPIRED_OR_INVALID')
            amount = state['quantity']
            state['started'] = state['filling'] = True
        try:
            order=super().create_order(pair=pair, ordertype=ordertype, side=side, amount=amount,
                                       rate=rate, leverage=leverage, time_in_force=time_in_force,
                                       reduceOnly=reduceOnly, initial_order=initial_order)
            if state is not None:
                observe_native_order_response(order)
            if state is not None and state['witness'] is not None:
                state['completed'] = True
                # Freqtrade has not yet persisted the Trade/Order. Save the
                # exact native ID, never search by a coincident timestamp.
                state['witness'](order)
            return order
        finally:
            if state is not None:
                state['filling'] = False

    def fetch_paper_venue_time(self):
        from ccxt import BaseError
        # This client already enforces public GET only, and this route is
        # metered by the same shared Binance USD-M transport as depth.
        try:
            response = self._api.fapiPublicGetTime()
        except BaseError:
            return None
        return response.get('serverTime') if type(response) is dict else None

    def fetch_l2_order_book(self, pair, limit):
        state = getattr(self, '_observed_paper_buy', None)
        if state is not None and state['filling'] and pair == state['pair']:
            # Pin all available offers from the actual observed market depth.
            # Native Freqtrade walks multiple levels and persists its average.
            depth = state['depth']
            if depth is not None:
                return {'asks': [list(level) for level in depth.asks], 'bids': []}
            try:
                observed = super().fetch_l2_order_book(pair, limit)
            except (DDosProtection, TemporaryError) as exc:
                raise PaperExecutionUnavailable('C11_NATIVE_PAPER_DEPTH_TRANSPORT') from exc
            # Remove no rows and impose no local clock, spread or quantity
            # threshold. Validate the native response shape and record only
            # the first actual quote, not a price used to make the decision.
            if (not isinstance(observed, dict) or observed.get('symbol') != pair
                    or not isinstance(observed.get('asks'), (list, tuple)) or not observed['asks']
                    or any(not isinstance(row, (list, tuple)) or len(row) < 2
                           or any(type(v) not in (int, float) or not isfinite(v) or v <= 0
                                  for v in row[:2]) for row in observed['asks'])):
                raise PaperExecutionUnavailable('C11_NATIVE_PAPER_DEPTH_RESPONSE')
            state['observed_ask'] = observed['asks'][0][0]
            return observed
        return super().fetch_l2_order_book(pair, limit)

    def fetch_dry_run_order(self, order_id):
        pinned = self._confirmed_cancel_input
        if pinned is not None:
            if order_id != pinned['id']:
                raise OperationalException('C11_PAPER_CANCEL_ORDER_CHANGED')
            return deepcopy(pinned)
        # Native limit matching tests status != "closed", so an already
        # canceled limit must never be passed back to that matcher.
        cached = self._dry_run_open_orders.get(order_id)
        if cached is not None and cached['status'] in ('canceled', 'closed', 'expired'):
            return deepcopy(cached)
        if cached is None:
            persisted = Order.order_by_id(order_id)
            if (persisted is not None and not persisted.ft_is_open
                    and persisted.status in ('canceled', 'closed', 'expired')):
                return persisted.to_ccxt_object(self._ft_has['stop_price_prop'])
        return super().fetch_dry_run_order(order_id)

    def cancel_confirmed_open(self, observed):
        """Apply native dry-run cancel to the same observed zero-fill order.

        Native cancel refetches and returns zero filled. Pinning the prior native
        response inside this serialized operation prevents a second fill test
        from reaching a different market observation and losing such a fill.
        """
        if (self._config.get('dry_run') is not True or self._confirmed_cancel_input is not None
                or observed['status'] != 'open' or observed['filled'] != 0
                or observed['remaining'] != observed['amount']):
            raise OperationalException('C11_PAPER_CANCEL_UNRESOLVED')
        self._confirmed_cancel_input = deepcopy(observed)
        try:
            final = super().cancel_order(observed['id'], observed['symbol'])
        finally:
            self._confirmed_cancel_input = None
        if (final.get('status') != 'canceled' or final.get('filled') != 0
                or final.get('id') != observed['id'] or final.get('symbol') != observed['symbol']
                or final.get('amount') != observed['amount']):
            raise OperationalException('C11_PAPER_CANCEL_RECEIPT_INVALID')
        self._dry_run_open_orders[observed['id']] = deepcopy(final)
        return final
