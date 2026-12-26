"""Exact prior historical offer temporal audit, no model/network/ledger calls."""
import collections
import hashlib
import json
import os
from pathlib import Path
import sys
from temporal_readiness import (
    DAY, MINUTE, MODELED_OI_DELAY, HORIZON, modeled_dense_alignment,
    modeled_available_oi_label, modeled_window,
)
SCORES="77e87c887d7317a53abad72bebb50fe17a34a335248ec019de5431a2094db84b"
PANEL="af4a1a08564cae51b9d25adb43a43b1e1b669fa39d4f05d338636829cdf3fe09"
ROSTER="1fc85ed88e232b1619f33148bfee898dfcc5fd6680a2085401d8f15c10ee1a0d"
START=1797695880000

def checked(path,digest):
    b=path.read_bytes()
    if hashlib.sha256(b).hexdigest()!=digest: raise ValueError("source hash mismatch")
    return json.loads(b)

def roster_spells(clocks):
    spell={};last={};start={};number=collections.Counter();initial=set()
    previous=None
    for j,r in enumerate(clocks):
        E=r["decision_E"];T=r["source_T"]
        if E-T!=MODELED_OI_DELAY:raise ValueError("modeled roster clock")
        present={v["symbol"] for v in r["candidates"]}
        if len(present)!=len(r["candidates"]):raise ValueError("duplicate roster")
        if j==0:initial=present.copy()
        elif previous is None or E-previous!=5*MINUTE:raise ValueError("noncontiguous roster")
        previous=E
        for sym in present:
            if sym not in last or last[sym]!=j-1:
                start[sym]=E;number[sym]+=1
            spell[sym,E]=(start[sym],number[sym],T)
            last[sym]=j
    return spell,number,initial

def audit(root):
    scores=checked(root/"dec20-22-native-freqai-tail-size-scores.owner.json",SCORES)
    panel=checked(root/"dec20-22-causal-preoffer-panel.owner.json",PANEL)
    roster=checked(root/"dec20-22-modeled-full-dated-scope.owner.json",ROSTER)
    if scores["panel_sha256"]!=PANEL or panel["source_pins"]["OI_receipt"]!=ROSTER:
        raise ValueError("source linkage")
    pmap={(r["symbol"],r["candidate_E"]):r for r in panel["rows"]}
    if len(pmap)!=len(panel["rows"]): raise ValueError("duplicate feature identity")
    native={}
    for name,digest in scores["native_receipts"].items():
        proof=checked(root/name,digest)
        if proof["identity"]["offer_receipt"]!=PANEL or proof["windows"]!=3:
            raise ValueError("native offer provenance")
        for r in proof["offers"]:
            k=(r["symbol"],r["candidate_E"])
            if k in native or proof["identity"]["symbol"]!=r["symbol"]:
                raise ValueError("native duplicate/foreign")
            native[k]=(r,digest)
    spell,number,initial=roster_spells(roster["clocks"])
    output=[];seen=set()
    for r in scores["rows"]:
        sym,E=r["symbol"],r["candidate_E"];k=sym,E
        if k in seen or k not in spell or k not in native or k not in pmap:raise ValueError("offer identity")
        seen.add(k)
        p=pmap[k];n,sha=native[k];cutoff=p["feature_cutoff_E"]
        st,num,T=spell[k]
        if cutoff!=E-MINUTE or r["feature_cutoff_E"]!=cutoff or n["feature_cutoff_E"]!=cutoff:
            raise ValueError("feature time binding")
        if p["latest_oi_archive_time"]!=T or T!=modeled_available_oi_label(E):
            raise ValueError("OI time binding")
        status=r["status"]
        if status=="ready":
            if n["status"]!="ready" or r["missing_source_features"]:raise ValueError("native readiness contradiction")
            audit_status="model-training-temporal-held"
        elif status=="held-original-policy-fallback":
            if not r["missing_source_features"]:raise ValueError("unexpected held provenance")
            audit_status="missing-oi"
        else: raise ValueError("unexpected historical readiness")
        a,b,c=modeled_window(START,cutoff)
        if not b<=cutoff-MINUTE<c:raise ValueError("prediction window")
        output.append(dict(symbol=sym,decision_E=E,price_cutoff_E=cutoff,oi_label_T=T,
            oi_modeled_visible_E=T+MODELED_OI_DELAY,oi_actual_visible_ms=None,
            roster_spell_start_E=st,roster_spell_number=num,roster_actual_generation=None,
            roster_actual_expiry_ms=None,train_start_ms=a,train_end_ms=b,backtest_end_ms=c,
            max_possible_mature_label_feature_E=b-(HORIZON+1)*MINUTE,
            actual_latest_training_label_maturity_ms=None,actual_training_complete_ms=None,
            actual_model_visible_ms=None,actual_model_expiry_ms=None,actual_prediction_observed_ms=None,
            model_data_cutoff_age_ms=E-b,native_receipt_sha=sha,
            historical_do_predict=1 if n["status"]=="ready" else None,historical_native_status=n["status"],historical_status=status,
            audit_status=audit_status,fallback="original-policy-once"))
    if set(native)!=seen or set(pmap)!=seen:raise ValueError("incomplete offer coverage")
    return dict(schema="C11_OI20_MODEL_TEMPORAL_AUDIT_V1",source_pins=dict(scores=SCORES,panel=PANEL,roster=ROSTER),
        scope="Historical modeled clocks only; not live readiness or profitability; no expiry policy chosen",
        summary=dict(roster_clocks=len(roster["clocks"]),distinct_symbols=len(number),initial_symbols=len(initial),
            new_later_symbols=len(number)-len(initial),eligibility_spells=sum(number.values()),
            return_spells=sum(number.values())-len(number),models_symbols=len(scores["native_receipts"]),
            offers=len(output),historical_native_ready=sum(x["historical_native_status"]=="ready" for x in output),
            historical_source_qualified_ready=sum(x["historical_status"]=="ready" for x in output),
            first_spell_offers=sum(x["roster_spell_number"]==1 for x in output),
            return_spell_offers=sum(x["roster_spell_number"]>1 for x in output),
            actual_live_ready=0,actual_live_readiness_unknown=len(output),
            audit_status=dict(collections.Counter(x["audit_status"] for x in output))),
        dense_legacy_phase_visibility=[modeled_dense_alignment(i*MINUTE) for i in range(5)],
        modeled_age_sensitivity_not_expiry={str(h):sum(x["model_data_cutoff_age_ms"]>h*3600000 for x in output) for h in (.5,2,4,8,12)},
        rows=output)

if __name__=="__main__":
    root=Path(sys.argv[1]);out=Path(sys.argv[2]);result=audit(root)
    fd=os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:json.dump(result,f,sort_keys=True,separators=(",",":"));f.write("\n")
    print(hashlib.sha256(out.read_bytes()).hexdigest(),out.stat().st_size,result["summary"])
