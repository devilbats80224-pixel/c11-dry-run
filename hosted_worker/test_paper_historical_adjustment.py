"""Credential-free durable reconciliation of a non-executable paper correction."""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as N

from campaign_journal import CampaignJournal

E = 1795894200000
CLOSE = E + 30 * 60_000
PAIR = 'FIXTURE/USDT:USDT'
KEY = 'c11_paper_historical_adjustment_v1'
CAUSE = 'EARLY2_QUOTE_BREAK_NEXT_OPEN'
REF = 'dry_run_buy_fixture_exact_identity'
ATR_CAUSE = 'ORIGINAL_ARMED_TRAIL_INTRABAR'


def fixture(mode, cause=CAUSE):
    journal = CampaignJournal(':memory:')
    proof = dict(schema=KEY, trade_id=1, pair=PAIR, buy_ref=REF, entry_ms=E,
                 close_ms=CLOSE, quantity='1.5', open_rate='10', close_rate='9.5',
                 fee_open='0.0005',fee_close='0.0005', funding='0', net='-0.76462500',
                 cause=cause, archive_sha256='1'*64, funding_sha256='2'*64,
                 approval='synthetic isolated paper fixture', before={'is_open':1})
    if mode=='tamper':
        proof['buy_ref']='dry_run_buy_another'
    if mode=='wrong_profit':
        proof['net']='-0.10'
    order=N(order_id=REF,ft_order_side='buy',ft_pair=PAIR,ft_is_open=False,status='closed',safe_filled=1.5)
    trade=N(id=1,pair=PAIR,is_short=False,leverage=5,enter_tag='c11_primary',
            is_open=False,orders=[order],open_rate=10.,close_rate=9.5,fee_open=.0005,
            fee_close=.0005,funding_fees=0.,close_profit_abs=-.764625,realized_profit=-.764625,
            close_profit=float(Decimal('-.764625')/(Decimal('15')*Decimal('1.0005'))*5),
            exit_order_status='paper_history_adjusted',exit_reason=cause,close_rate_requested=None,
            close_date_utc=datetime.fromtimestamp(CLOSE/1000,timezone.utc),
            get_custom_data=lambda k: proof if k==KEY and mode!='absent' else None)
    with journal.db:
        journal.db.execute("INSERT INTO intents VALUES ('entry',?,?,?,?)", (PAIR,E,1.5,REF))
        journal.db.execute('INSERT INTO c11_slot_claim VALUES (?,?,?,?,NULL,NULL,NULL)',(PAIR,E,'FIXTUREUSDT',0))
        if mode=='unresolved':
            journal.db.execute("INSERT INTO intents VALUES ('trim',?,?,?,NULL)",(f'1:{PAIR}',E+60_000,.1))
    expected = mode == 'verified'
    assert journal.reconcile([trade]) is expected, ('C11_PAPER_CORRECTION_RECONCILE',mode,expected)
    claim=journal.db.execute('SELECT close_ms,close_reason FROM c11_slot_claim').fetchone()
    assert claim==((CLOSE+60_000,cause) if expected else (None,None)), ('C11_PAPER_CORRECTION_CLAIM',mode)
    assert len(trade.orders)==1 and not journal.exit_reserved(trade.id)
    if expected:
        assert journal.reconcile([trade]) and journal.ready and journal.active=={}
        assert journal.slots.tags==({0:('FIXTUREUSDT',E,CLOSE+60_000)} if cause==CAUSE else {})
    journal.db.close()


if __name__=='__main__':
    for mode in ('verified','absent','tamper','wrong_profit','unresolved'):
        fixture(mode)
        fixture(mode, ATR_CAUSE)
    print('C11_PACKAGED_AUTHORIZED_PAPER_ADJUSTMENT_WITHOUT_NATIVE_ORDER')
