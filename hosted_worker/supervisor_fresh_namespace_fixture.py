"""Actual packaged native run_locked and strategy callback under a synthetic approved install."""
from contextlib import closing,contextmanager,nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import runpy
import sqlite3
import socket
import sys
import threading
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
mount_mode=Path("/run/c11-paper-supervisor").is_mount()
prepare_only="--prepare-only" in sys.argv
if not mount_mode:
    with PaperState() as state:
        state.check_locked()
        if ledger.exists():raise AssertionError("C11_SUPERVISOR_FIXTURE_NOT_EMPTY")
        init_db("sqlite:///"+str(ledger))
        Trade.session.remove()
        Trade.session.get_bind().dispose()
        # Match the real fresh-state recipe: a quiescent rollback-format DB
        # before the ownership proof needs immutable read-only inspection.
        with closing(sqlite3.connect(ledger)) as db:
            assert db.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",)
        CausalBars(root/"causal-candles.sqlite").db.close()
        NativePositionObserver(root,ledger).store.db.close()
if prepare_only:
    raise SystemExit(0)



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
if mount_mode:
    from supervisor_epoch import read_current
    permit=read_current()
else:
    permit=replace(checked,_provenance=HANDOFF_COOKIE)



@contextmanager
def intake(mount,floor,binding):
    assert (mount,floor,binding)==(permit.publication,permit.floor,permit.publication_binding)
    if mount_mode:
        from docker_c11_intake import open_intake
        import paper_public_relay as relay
        import public_market
        from supervisor_relay import supervisor_scope
        fixture=json.dumps({"symbols":[{"symbol":"SYNTHUSDT","underlyingSubType":["CRYPTO"],
                       "underlyingType":"COIN","contractType":"PERPETUAL","baseAsset":"SYNTH",
                       "status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT"}]}).encode()
        def provider(request):
            assert (request.origin,request.target)==("futures",public_market.PATH)
            return relay.Reply(200,(("Content-Type","application/json"),),fixture)
        def transport(origin,target):
            a,b=socket.socketpair()
            with a,b:
                thread=threading.Thread(target=relay.serve_one,args=(a,1000,2000,provider))
                thread.start()
                try:
                    return relay.exchange(b,origin,target)
                finally:
                    thread.join(2)
                    assert not thread.is_alive()
        with (patch("supervisor_relay.sync",side_effect=transport),
              patch.object(public_market.http.client,"HTTPSConnection",
                           side_effect=AssertionError("DIRECT_CLASSIFIER_NETWORK")),
              supervisor_scope(True),
              open_intake(mount,floor,binding,use_local_initial=True) as actual):
            # The Worker callback remains the existing deterministic fixture.
            # Opening and classifying the mounted publication is now native.
            yield actual
        return
    yield SimpleNamespace(read=lambda:[SimpleNamespace(pair="SYNTH/USDT:USDT")]),object()


class OfflineNative:
    def __init__(self,config,policy,feed,obs):
        assert type(StrategyResolver.load_strategy(config)).__name__=="C11ManagedPaper"
        if mount_mode:
            assert feed.latest_owner_observation[0].pair=="SYNTH/USDT:USDT"
            assert feed.owner_cycle_stamp()==1
            assert (root/"docker-observer.sqlite").is_file()
        assert config["dry_run"] is True and config["dry_run_wallet"]==1000
        assert not any(config["exchange"].get(k) for k in ("apiKey","secret","password"))
        # The native worker opens its own database only after the existing
        # immutable SQLite lineage checks and permit consumption.
        if mount_mode:
            init_db(config["db_url"])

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


host_authority=nullcontext() if mount_mode else patch("supervisor_epoch.read_current",return_value=permit)
with host_authority, patch(
         "fresh_epoch_receipt.inspect_signed_fresh_ticket",side_effect=AssertionError("C11_UNEXPECTED_SIGNATURE")):
    run()
assert len(events)==1 and not Trade.get_trades().all() and Order.session.query(Order).count()==0
raw=(root/MARKER).read_bytes()
validate_marker(permit,raw,process_start_ticks(),time.time_ns()//1_000_000)
if mount_mode:
    from supervisor_epoch import require_child_permit
    require_child_permit()
assert len(events)==1
print("C11_FRESH_NAMESPACE_NATIVE_DECISION "+json.dumps({
    "epoch":sys.argv[1],"wallet_usdt":1000,"callbacks":1,"state":events[0].state,"reason":events[0].reason,
    "market":"SYNTHETIC_PUBLIC_FIXTURE","inherited_ledger":False,"network":"none","signed_epoch":False,
    "unpatched_root_install_verification":mount_mode,"native_source_open":mount_mode,
    "installation_sha256":permit.install_sha,"grant_sha256":permit.grant_sha},
    sort_keys=True))
