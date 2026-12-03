"""Paper ledger isolated rehearsal only. No connector and no order insertion."""
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import sys

KEY = 'c11_paper_historical_adjustment_v1'
CAUSE = 'EARLY2_QUOTE_BREAK_NEXT_OPEN'
HISTORICAL_ATR = 'ORIGINAL_ARMED_TRAIL_INTRABAR'
PLAN_KEYS = frozenset(('trade_id', 'pair', 'buy_ref', 'entry_ms', 'close_ms', 'quantity',
                       'open_rate', 'close_rate', 'fee_open', 'fee_close', 'funding', 'net',
                       'archive_sha256', 'funding_sha256', 'approval'))
FIELDS = ('is_open', 'close_rate', 'close_rate_requested', 'close_date', 'close_profit',
          'close_profit_abs', 'realized_profit', 'funding_fees', 'funding_fee_running',
          'exit_reason', 'exit_order_status')


def moment(stamp):
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).replace(tzinfo=None)


def rehearsal(root, request):
    """Write a protected temp clone only; the owner controls any future commit."""
    root = root.resolve(strict=True)
    if not root.is_relative_to(Path('/tmp').resolve()) or root == Path('/tmp').resolve():
        raise ValueError('C11_ADJUSTMENT_ONLY_ISOLATED_TMP')
    if root.stat().st_mode & 0o077:
        raise ValueError('C11_ADJUSTMENT_PRIVATE_CLONE_REQUIRED')
    f = root / 'trades.c11.paper.sqlite'
    j = root / 'intents.sqlite'
    if any(p.is_symlink() or not p.is_file() for p in (f, j)):
        raise ValueError('C11_ADJUSTMENT_CLONE_FILES_REQUIRED')
    keys = set(request)
    if keys not in (PLAN_KEYS, PLAN_KEYS | {'cause'}):
        raise ValueError('C11_ADJUSTMENT_AUTHORIZED_PLAN_REQUIRED')
    cause = request.get('cause', CAUSE)
    if (keys != PLAN_KEYS and cause != HISTORICAL_ATR) or request['close_ms'] <= request['entry_ms'] or request['close_ms'] % 60_000:
        raise ValueError('C11_ADJUSTMENT_AUTHORIZED_PLAN_REQUIRED')
    for k in ('archive_sha256', 'funding_sha256'):
        if not isinstance(request[k], str) or len(bytes.fromhex(request[k])) != 32:
            raise ValueError('C11_ADJUSTMENT_EVIDENCE_HASH_REQUIRED')
    if not request['approval'] or not request['buy_ref'].startswith('dry_run_buy_'):
        raise ValueError('C11_ADJUSTMENT_PAPER_APPROVAL_REQUIRED')
    identity = request['trade_id'], request['pair']
    with sqlite3.connect(j.as_uri()+'?mode=ro', uri=True) as journal:
        claim = journal.execute(
            'SELECT c.close_ms,i.qty,i.ref FROM c11_slot_claim c JOIN intents i '
            "ON i.kind='entry' AND i.pair=c.pair AND i.end_ms=c.entry_ms "
            'WHERE c.pair=? AND c.entry_ms=?', (request['pair'],request['entry_ms'])).fetchone()
        key=f"{request['trade_id']}:{request['pair']}"
        if (claim is None or claim[0] not in (None, request['close_ms']+60_000)
            or Decimal(str(claim[1])) != Decimal(request['quantity']) or claim[2] != request['buy_ref']
            or journal.execute('SELECT 1 FROM c11_route_exit WHERE trade_id=?', (request['trade_id'],)).fetchone()
            or journal.execute("SELECT 1 FROM intents WHERE kind<>'entry' AND (pair=? OR pair=?)",
                               (request['pair'],key)).fetchone()
            or journal.execute('SELECT 1 FROM c11_paper_buy_precommit').fetchone()):
            raise ValueError('C11_ADJUSTMENT_JOURNAL_DIVERGED')
    with sqlite3.connect(f.as_uri()+'?mode=rw', uri=True) as ledger:
        ledger.row_factory = sqlite3.Row
        ledger.execute('PRAGMA synchronous=FULL')
        ledger.execute('BEGIN IMMEDIATE')
        trade = ledger.execute('SELECT * FROM trades WHERE id=? AND pair=?', identity).fetchone()
        buys = ledger.execute('SELECT * FROM orders WHERE ft_trade_id=?', identity[:1]).fetchall()
        if (trade is None or len(buys)!=1 or buys[0]['order_id']!=request['buy_ref'] or
            buys[0]['ft_order_side']!='buy' or buys[0]['ft_pair']!=request['pair'] or
            buys[0]['status']!='closed' or buys[0]['ft_is_open'] or
            trade['is_short'] or trade['leverage']!=5 or str(trade['trading_mode']).lower()!='futures'):
            raise ValueError('C11_ADJUSTMENT_ORIGINAL_BUY_DIVERGED')
        q,op,cl,fee1,fee2,funding,approved_net = [Decimal(request[k]) for k in (
            'quantity','open_rate','close_rate','fee_open','fee_close','funding','net')]
        if (not all(v.is_finite() for v in (q,op,cl,fee1,fee2,funding,approved_net))
            or min(q,op,cl) <= 0 or min(fee1,fee2) < 0 or
            [q,q,op,op,fee1,fee2] != [Decimal(str(v)) for v in (
                trade['amount'],buys[0]['filled'],trade['open_rate'],buys[0]['average'],
                trade['fee_open'],trade['fee_close'])]):
            raise ValueError('C11_ADJUSTMENT_AMOUNT_OR_RATE_DIVERGED')
        actual = datetime.fromisoformat(buys[0]['order_filled_date'].replace('Z','+00:00')).replace(tzinfo=None)
        if not moment(request['entry_ms']) <= actual < moment(request['close_ms']):
            raise ValueError('C11_ADJUSTMENT_BUY_CLOCK_DIVERGED')
        opened = q*op*(1+fee1)
        net = (q*cl*(1-fee2)-opened+funding).quantize(Decimal('0.00000001'))
        if net != approved_net:
            raise ValueError('C11_ADJUSTMENT_TOTAL_DIVERGED')
        updated = (0,float(cl),None,moment(request['close_ms']).isoformat(' ',timespec='microseconds'),
                   float(net/opened*5),float(net),float(net),float(funding),0.,cause,'paper_history_adjusted')
        existing=ledger.execute(
            'SELECT cd_value FROM trade_custom_data WHERE ft_trade_id=? AND cd_key=?',
            (request['trade_id'],KEY)).fetchone()
        if existing:
            doc=json.loads(existing[0])
            doc.pop('before')
            if doc!=dict(request,schema=KEY,cause=cause) or tuple(trade[k] for k in FIELDS)!=updated:
                raise ValueError('C11_ADJUSTMENT_REQUEST_OR_STATE_CHANGED')
            return 'already-exact'
        if (trade['is_open']!=1 or trade['close_date'] is not None or trade['realized_profit']!=0 or
            claim[0] is not None):
            raise ValueError('C11_ADJUSTMENT_NOT_EXPECTED_OPEN_PREIMAGE')
        doc=dict(request,schema=KEY,cause=cause,before={k:trade[k] for k in FIELDS})
        ledger.execute(
            'INSERT INTO trade_custom_data(ft_trade_id,cd_key,cd_type,cd_value,created_at) VALUES(?,?,?,?,?)',
            (request['trade_id'],KEY,'dict',json.dumps(doc,allow_nan=False,sort_keys=True),
             datetime.now(timezone.utc).replace(tzinfo=None).isoformat(' ',timespec='microseconds')))
        if ledger.execute('UPDATE trades SET '+','.join(f'{c}=?' for c in FIELDS)+
                          ' WHERE id=? AND pair=? AND is_open=1', updated+identity).rowcount!=1:
            raise ValueError('C11_ADJUSTMENT_PREIMAGE_CHANGED')
        if ledger.execute('PRAGMA quick_check').fetchall()[0][0]!='ok':
            raise ValueError('C11_ADJUSTMENT_INTEGRITY_FAILURE')
        return 'adjusted-clone'


if __name__=='__main__':
    path,plan=sys.argv[1:]
    print(rehearsal(Path(path),json.loads(Path(plan).read_text())))
