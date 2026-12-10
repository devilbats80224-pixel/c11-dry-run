"""One-time current risk recovery for an authenticated, retained paper holding."""
from dataclasses import replace
from hashlib import sha256
import json
import math
import re

from causal_bars import MINUTE
from causal_exit_basis import Holding


def prepare_current_risk_state(proved, *, missed_close, activation_minute,
                               active, observed_ms, dry_run):
    if not isinstance(proved, Holding) or dry_run is not True:
        return None
    clocks=(missed_close,activation_minute,active,observed_ms)
    if any(type(x) is not int or x<=0 for x in clocks):
        return None
    if (missed_close%MINUTE or active%MINUTE
            or not missed_close<activation_minute==active
            or not active<=observed_ms<active+MINUTE
            or not proved.old.entry_E<missed_close
            or proved.old.last_E!=missed_close-MINUTE
            or proved.atr.last_E!=missed_close-MINUTE):
        return None
    if (not proved.old.held or proved.blocked or proved.queue()
            or proved.old.pending or proved.atr.pending
            or not proved.atr.guard.loss.author_armed
            or not 0<proved.old.hard_stop<proved.atr.published
            or proved.floor()!=proved.atr.published):
        return None
    return replace(proved,old=replace(proved.old,last_E=active),
                   atr=replace(proved.atr,last_E=active))


class ReviewedHeldResume:
    """Parsed only from the root-owned detached envelope and bound by one-shot.

    No entry points, order authority, settings or venue requests are added.
    In particular, a missed close is an audit event, not a simulated fill.
    """
    _FIELDS={'schema','trade_id','binding','incumbent_hash','missed_close',
             'missed_low','proved_state','not_before','expires_ms'}

    def __init__(self,doc):
        if (type(doc) is not dict or set(doc)!=self._FIELDS
                or doc['schema']!='C11_REVIEWED_HELD_RESUME_V1'
                or any(type(doc[k]) is not int or doc[k]<=0 for k in
                       ('trade_id','missed_close','not_before','expires_ms'))
                or any(type(doc[k]) is not str or not re.fullmatch(r'[0-9a-f]{64}',doc[k])
                       for k in ('binding','incumbent_hash'))
                or type(doc['proved_state']) is not str or len(doc['proved_state'])>4096
                or type(doc['missed_low']) not in (int,float)
                or not math.isfinite(doc['missed_low']) or doc['missed_low']<=0
                or not 0<doc['expires_ms']-doc['not_before']<=2*MINUTE
                or doc['not_before']%MINUTE or doc['missed_close']%MINUTE
                or doc['missed_close']>=doc['not_before']):
            raise ValueError('C11_REVIEWED_HELD_RESUME_RECORD_REFUSED')
        self._doc=dict(doc)
        self._proved=Holding.restore(doc['proved_state'])
        if self._proved.pack()!=doc['proved_state']:
            raise ValueError('C11_REVIEWED_HELD_RESUME_RECORD_REFUSED')
        self.trade_id=doc['trade_id']

    def apply(self,bot,trade,symbol,binding,saved_payload,active,now):
        d=self._doc
        if (bot.config.get('dry_run') is not True or not bot.native_paper_exchange()
                or trade.id!=self.trade_id or not trade.is_open
                or trade.is_short or trade.has_open_orders
                or not d['not_before']<=active<=now<d['expires_ms']
                or not active<=now<active+MINUTE
                or binding!=d['binding']
                or sha256(saved_payload.encode()).hexdigest()!=d['incumbent_hash']):
            return None
        incumbent=Holding.restore(saved_payload)
        proved=self._proved
        if (incumbent.old.entry_E!=proved.old.entry_E
                or trade.initial_stop_loss!=incumbent.old.hard_stop
                or proved.old.hard_stop!=incumbent.old.hard_stop
                or proved.old.entry!=trade.open_rate
                or proved.floor()<incumbent.floor() or proved.atr.peak<incumbent.atr.peak
                or incumbent.old.last_E>proved.old.last_E
                or not incumbent.old.held or incumbent.blocked or incumbent.queue()
                or incumbent.old.pending or incumbent.atr.pending
                or not incumbent.old.hard_stop<d['missed_low']<=proved.floor()):
            return None
        store=bot.policy.bars
        old=store.range(symbol,MINUTE,d['missed_close']-MINUTE,d['missed_close'],now)
        current=store.range(symbol,MINUTE,active-MINUTE,active,now)
        if (len(old)!=1 or not old[0].valid(MINUTE) or old[0].low!=d['missed_low']
                or not d['missed_close']<=old[0].received_ms<d['missed_close']+MINUTE
                or not proved.floor()<old[0].op
                or len(current)!=1 or not current[0].valid(MINUTE)
                or not active<=current[0].received_ms<=now):
            return None
        candidate=prepare_current_risk_state(proved,missed_close=d['missed_close'],
            activation_minute=active,active=active,observed_ms=now,dry_run=True)
        if candidate is None or store.db.in_transaction:
            return None
        # CAS on the exact native risk checkpoint; audit and risk state commit
        # together. No fills, prices, order rows or historical verdicts written.
        db=store.db
        event=json.dumps(dict(schema='c11-missed-paper-trail-no-fill-v1',
            missed_close=d['missed_close'],missed_low=d['missed_low'],
            carried_floor=proved.floor(),active=active,observed_ms=now,
            incumbent_hash=d['incumbent_hash']),sort_keys=True,allow_nan=False)
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS c11_paper_risk_resume_audit ('
                       'trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
            consumed=db.execute('INSERT OR IGNORE INTO c11_paper_risk_resume_audit VALUES (?,?,?)',
                                (trade.id,binding,event))
            if consumed.rowcount!=1:
                return None
            updated=db.execute('UPDATE c11_holding SET payload=? '
                               'WHERE trade_id=? AND binding=? AND payload=?',
                               (candidate.pack(),trade.id,binding,saved_payload))
            if updated.rowcount!=1:
                raise ValueError('C11_REVIEWED_HELD_RESUME_CHECKPOINT_CHANGED')
        return candidate
