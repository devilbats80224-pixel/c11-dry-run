"""A dry-run-only Binance adapter with an atomic local cancel observation."""
from contextlib import contextmanager
from copy import deepcopy
import time

from freqtrade.exceptions import OperationalException
from freqtrade.exchange.binance import Binance
from freqtrade.persistence import Order


class PaperEntryQuoteRefused(OperationalException):
    """This adapter did not enter native order creation."""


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
        return original_bootstrap_client(client,sync)

    @contextmanager
    def observed_paper_buy(self, pair, quantity, quote):
        from native_protection import PaperAsk
        if (self._config.get('dry_run') is not True or type(quote) is not PaperAsk
                or getattr(self, '_observed_paper_buy', None) is not None):
            raise PaperEntryQuoteRefused('C11_PAPER_BUY_SCOPE_UNAVAILABLE')
        state = dict(pair=pair, quantity=quantity, quote=quote, started=False, filling=False)
        self._observed_paper_buy = state
        try:
            yield state
        finally:
            self._observed_paper_buy = None

    def create_order(self, *, pair, ordertype, side, amount, rate, leverage,
                     time_in_force='GTC', reduceOnly=False, initial_order=True):
        state = getattr(self, '_observed_paper_buy', None)
        if state is not None:
            quote = state['quote']
            now = time.time_ns() // 1_000_000
            if (self._config.get('dry_run') is not True or state['started']
                    or pair != state['pair'] or side != 'buy' or ordertype != 'market'
                    or reduceOnly or not initial_order or leverage != 5
                    or not quote.received_ms <= now < quote.expires_ms
                    or self.amount_to_contract_precision(pair, amount) != state['quantity']
                    or not 0 < state['quantity'] <= quote.quantity
                    or rate != quote.price or self.price_to_precision(pair, rate) != quote.price):
                raise PaperEntryQuoteRefused('C11_PAPER_BUY_SNAPSHOT_EXPIRED_OR_INVALID')
            amount = state['quantity']
            state['started'] = state['filling'] = True
        try:
            return super().create_order(pair=pair, ordertype=ordertype, side=side, amount=amount,
                                        rate=rate, leverage=leverage, time_in_force=time_in_force,
                                        reduceOnly=reduceOnly, initial_order=initial_order)
        finally:
            if state is not None:
                state['filling'] = False

    def fetch_l2_order_book(self, pair, limit):
        state = getattr(self, '_observed_paper_buy', None)
        if state is not None and state['filling'] and pair == state['pair']:
            # Native Freqtrade simulates the confirmed available size from
            # this observed ask only. It cannot interpolate unobserved levels.
            quote = state['quote']
            return {'asks': [[quote.price, quote.quantity]], 'bids': []}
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
