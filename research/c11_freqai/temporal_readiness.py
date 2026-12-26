"""Research-only temporal contract. No order, model training, or account authority."""
from dataclasses import dataclass
from enum import Enum
MINUTE = 60_000
DAY = 1440 * MINUTE
OI_GRID = 5 * MINUTE
MODELED_OI_DELAY = 10 * MINUTE
HORIZON = 240

class Readiness(str, Enum):
    READY_ACTUAL = "ready-actual"
    READY_HISTORICAL = "ready-historical-only"
    MISSING_OI = "missing-oi"
    SOURCE_LATE = "source-late"
    MODEL_UNREADY = "model-unready"
    MODEL_EXPIRED = "model-expired"
    DO_PREDICT = "do-predict-held"
    LABEL_LATE = "label-late"
    MODEL_TRAINING_TEMPORAL_HELD = "model-training-temporal-held"
    FOREIGN_OR_STALE = "foreign-or-stale"

@dataclass(frozen=True)
class Candidate:
    symbol: str
    generation: str
    clock_kind: str
    decision_ms: int
    price_cutoff_ms: int
    price_visible_ms: int
    oi_label_ms: int | None
    oi_visible_ms: int | None
    roster_visible_ms: int
    roster_expires_ms: int
    spell_start_ms: int
    spell_number: int
    missing_oi: bool

@dataclass(frozen=True)
class Model:
    symbol: str
    identity: str
    clock_kind: str
    train_start_ms: int
    train_end_ms: int
    latest_label_maturity_ms: int
    training_features_visible_proved: bool
    training_complete_ms: int | None
    model_visible_ms: int | None
    expires_ms: int | None

@dataclass(frozen=True)
class Prediction:
    symbol: str
    generation: str
    model_identity: str
    feature_cutoff_ms: int
    decision_ms: int
    observed_ms: int | None
    do_predict: int | None
    finite: bool

@dataclass(frozen=True)
class Result:
    status: Readiness
    fallback: str

def held(reason):
    return Result(reason, "original-policy-once")

def model_label_maturity(price_cutoff_ms, horizon=HORIZON):
    """Target entry next-minute open, final horizon candle close."""
    if type(horizon) is not int or not 1 <= horizon <= HORIZON:
        raise ValueError("horizon")
    return price_cutoff_ms + (horizon+1)*MINUTE

def legacy_oi_label(price_cutoff_ms):
    return (price_cutoff_ms-OI_GRID)//OI_GRID*OI_GRID

def modeled_available_oi_label(decision_ms):
    return (decision_ms-MODELED_OI_DELAY)//OI_GRID*OI_GRID

def modeled_dense_alignment(price_cutoff_ms):
    return legacy_oi_label(price_cutoff_ms)+MODELED_OI_DELAY <= price_cutoff_ms+MINUTE

def modeled_window(first_open_ms, feature_cutoff_ms):
    i=(feature_cutoff_ms-MINUTE-first_open_ms)//DAY
    if i < 0:
        raise ValueError("prediction outside period")
    end=first_open_ms+i*DAY
    return end-2*DAY,end,end+DAY

def evaluate(c: Candidate, m: Model | None, p: Prediction | None):
    if (c.clock_kind not in ("actual","modeled") or c.spell_number < 1
        or not c.spell_start_ms <= c.decision_ms
        or not c.roster_visible_ms <= c.decision_ms < c.roster_expires_ms):
        return held(Readiness.FOREIGN_OR_STALE)
    if c.missing_oi or c.oi_label_ms is None or c.oi_visible_ms is None:
        return held(Readiness.MISSING_OI)
    if not c.price_cutoff_ms <= c.price_visible_ms <= c.decision_ms or not c.oi_label_ms <= c.oi_visible_ms <= c.decision_ms:
        return held(Readiness.SOURCE_LATE)
    if m is None or p is None:
        return held(Readiness.MODEL_UNREADY)
    if (m.symbol!=c.symbol or p.symbol!=c.symbol or p.generation!=c.generation
        or p.model_identity!=m.identity or p.feature_cutoff_ms!=c.price_cutoff_ms
        or p.decision_ms!=c.decision_ms or m.clock_kind!=c.clock_kind):
        return held(Readiness.FOREIGN_OR_STALE)
    if not m.train_start_ms < m.train_end_ms <= c.price_cutoff_ms or not m.train_start_ms <= m.latest_label_maturity_ms <= m.train_end_ms:
        return held(Readiness.LABEL_LATE)
    if type(p.do_predict) is not int or p.do_predict!=1 or p.finite is not True:
        return held(Readiness.DO_PREDICT)
    if m.training_features_visible_proved is not True:
        return held(Readiness.MODEL_TRAINING_TEMPORAL_HELD)
    if c.clock_kind=="modeled":
        if any(x is not None for x in (m.training_complete_ms,m.model_visible_ms,m.expires_ms,p.observed_ms)):
            return held(Readiness.FOREIGN_OR_STALE)
        return Result(Readiness.READY_HISTORICAL,"none")
    if any(x is None for x in (m.training_complete_ms,m.model_visible_ms,m.expires_ms,p.observed_ms)):
        return held(Readiness.MODEL_UNREADY)
    if not m.train_end_ms <= m.training_complete_ms <= m.model_visible_ms <= p.observed_ms <= c.decision_ms:
        return held(Readiness.MODEL_UNREADY)
    if m.expires_ms <= c.decision_ms:
        return held(Readiness.MODEL_EXPIRED)
    return Result(Readiness.READY_ACTUAL,"none")
