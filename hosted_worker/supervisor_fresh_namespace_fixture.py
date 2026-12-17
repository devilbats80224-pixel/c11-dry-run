"""Actual packaged native run_locked and strategy callback under a synthetic approved install."""
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import runpy
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from binding import canonical, Hold
from causal_bars import CausalBars
from freqtrade.persistence import Order,Trade,init_db
from freqtrade.resolvers import StrategyResolver
from history_factory_admission import FactoryAdmission
from native_position_observer import NativePositionObserver
from one_shot import SupervisorPaperOneShot
from outer_seed_lock import ScopedSeedFactory
from paper_runtime import PaperState, verify_state_file
from paper_standalone_entry import startup_config
from startup_status import ARCHIVE,LEDGER
from supervisor_epoch import HANDOFF_COOKIE, MARKER, process_start_ticks, validate_marker, verify_permit
from v4_entry import run_locked
import stage_pin

root=Path("/c11-paper")
ledger=root/LEDGER
events=[]
with PaperState() as state:
    state.check_locked()
    if ledger.exists():raise AssertionError("C11_SUPERVISOR_FIXTURE_NOT_EMPTY")
    init_db("sqlite:///"+str(ledger))
    Trade.session.remove()
    Trade.session.get_bind().dispose()
    CausalBars(root/"causal-candles.sqlite").db.close()
    NativePositionObserver(root,ledger).store.db.close()


def inode(path):
    info=path.stat()
    return [info.st_dev,info.st_ino]


profile=dict(schema="C11_SUPERVISOR_INSTALL_V1", installation_id="a"*64,
             manifest=stage_pin.RUNTIME_SHA,catalog=stage_pin.CATALOG_SHA,public_mount=[1,2,3,4],paper_only=True)
install=sha256(canonical(profile)).hexdigest()
now=time.time_ns()//1_000_000
grant=dict(schema="C11_SUPERVISOR_PURE_EPOCH_V1",install_sha=install,
           epoch=sha256(sys.argv[1].encode()).hexdigest(),issued_ms=now-1000,expires_ms=now+59000,
           state_volume=inode(root),ledger=inode(ledger),archive=inode(root/ARCHIVE),
           writer=inode(root/"c11-paper.writer.lock"),generation_floor=8,
           mode="FRESH_PAPER_EPOCH_V1",dry_run=True,wallet_usdt=1000)
checked=verify_permit(profile,canonical(profile),install,grant,canonical(grant),
                     manifest=stage_pin.RUNTIME_SHA,catalog=stage_pin.CATALOG_SHA,now=now)
# Only test seam: replace the enrolled root read-only mount with a validated
# disposable public fixture. No actual A1 profile, authorization, or signer.
permit=replace(checked,_provenance=HANDOFF_COOKIE)


@contextmanager
def intake(mount,floor,binding):
    assert (mount,floor,binding)==(permit.publication,permit.floor,permit.publication_binding)
    yield SimpleNamespace(read=lambda:[SimpleNamespace(pair="SYNTH/USDT:USDT")]),object()


class OfflineNative:
    def __init__(self,config,policy,feed,obs):
        assert type(StrategyResolver.load_strategy(config)).__name__=="C11ManagedPaper"
        assert config["dry_run"] is True and config["dry_run_wallet"]==1000
        assert not any(config["exchange"].get(k) for k in ("apiKey","secret","password"))

    def run(self):
        result=runpy.run_path("/ci/direct_terminal_fixture.py")
        assert len(result["seen"])==1
        events.extend(result["seen"])

    def exit(self):
        pass


def run():
    seed=ScopedSeedFactory(review_catalog=Path("/opt/c11-reviewed-seeds"),review_pin=stage_pin.CATALOG_SHA,
         runtime_manifest_sha=stage_pin.RUNTIME_SHA,expected_manifest_sha=stage_pin.RUNTIME_SHA,isolated_test=True)
    proof=SupervisorPaperOneShot(seed,permit)
    native_scope=dict(wallet_usdt=1000,ledger=str(ledger),generation_floor=permit.floor,
                      publication_binding=permit.publication_binding)
    run_locked(native_scope,permit.publication,lambda:PaperState(require_existing=True),verify_state_file,
        intake,startup_config,lambda _root:object(),OfflineNative,seed_scope=seed,one_shot=proof,
        history_startup=FactoryAdmission(stage_pin.RUNTIME_SHA))


with patch("supervisor_epoch.read_current",return_value=permit), patch(
         "fresh_epoch_receipt.inspect_signed_fresh_ticket",side_effect=AssertionError("C11_UNEXPECTED_SIGNATURE")):
    run()
assert len(events)==1 and not Trade.get_trades().all() and Order.session.query(Order).count()==0
raw=(root/MARKER).read_bytes()
validate_marker(permit,raw,process_start_ticks(),time.time_ns()//1_000_000)
assert len(events)==1
print("C11_FRESH_NAMESPACE_NATIVE_DECISION "+json.dumps({
    "epoch":sys.argv[1],"wallet_usdt":1000,"callbacks":1,"state":events[0].state,"reason":events[0].reason,
    "market":"SYNTHETIC_PUBLIC_FIXTURE","inherited_ledger":False,"network":"none","signed_epoch":False},
    sort_keys=True))
