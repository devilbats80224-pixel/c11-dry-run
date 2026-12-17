"""Construct only disposable, synthetic mount evidence for exact-image CI."""
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

root=Path('/bench')
assert root.is_mount() and set(p.name for p in root.iterdir())=={'control','publish','state','image'}
mode,=sys.argv[1:]
sys.path[:0]=['/opt/c11_owned_modules','/ci']
if mode=='directories':
    for label,uid,gid,perm in (('publish',501,2000,0o750),('state',1000,2000,0o700),
                                ('image',0,0,0o700),('control',0,2000,0o750)):
        directory=root/label
        assert not list(directory.iterdir())
        if label=='publish':
            child=directory/'published'
            child.mkdir()
            child.chmod(0o750)
            os.chown(child,501,2000)
        directory.chmod(perm)
        os.chown(directory,uid,gid)
    raise SystemExit(0)
assert mode=='permit'
from binding import canonical
from stage_pin import RUNTIME_SHA,CATALOG_SHA
from docker_publication import SCHEMA,SOURCE,ORIGIN,QUERY_SHA,linux_clock_identity
from runtime_support.paper.a1_supervisor_permit import create_epoch_permit
from runtime_support.paper.a1_supervisor_overlay import stage_reviewed_overlay

publish=root/'publish'
path=publish/'published'
a,b=publish.stat(),path.stat()
profile=dict(schema='C11_SUPERVISOR_INSTALL_V1',installation_id='a'*64,manifest=RUNTIME_SHA,
             catalog=CATALOG_SHA,public_mount=[a.st_dev,a.st_ino,b.st_dev,b.st_ino],paper_only=True)
raw=canonical(profile)
pin=sha256(raw).hexdigest()
imagefd=os.open(root/'image',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
disabled=Path('/opt/c11_owned_modules/stage_pin.py').read_bytes()
try:
    stage_reviewed_overlay(out_fd=imagefd,profile_bytes=raw,approved_profile_sha256=pin,
                          stage_pin_bytes=disabled,approved_stage_pin_sha256=sha256(disabled).hexdigest())
finally:
    os.close(imagefd)
def fmt(dt):
    return dt.isoformat(timespec='milliseconds').replace('+00:00','Z')
wall=time.time_ns()//1_000_000
published=datetime.fromtimestamp(wall/1000,tz=timezone.utc)
boot,domain=linux_clock_identity()
frame=dict(schema=SCHEMA,source=SOURCE,origin=ORIGIN,request_sha256=QUERY_SHA,
           source_as_of=None,observation_only=True,entry_authorized=False,orders_enabled=False,
           generation=8,clock_boot=boot,clock_namespace=domain,published_wall_ms=wall,
           published_monotonic_ns=time.monotonic_ns(),provider_ingestion=dict(
                status='FRESH_OBSERVATION',terminal=False,http_status=200,offset=0,page_size=60,
                raw_row_count=60,numeric_rows=60,invalid_rows=0,descending=True,
                units='PROVIDER_PUBLISHED_RAW_RATIO',received_at=fmt(published),
                lease_until=fmt(published+timedelta(seconds=60)),
                rows=[dict(symbol=f'TEST{i:02d}',native_oi_change_24h_raw=str(60-i)) for i in range(60)]))
latest=path/'latest.json'
latest.write_bytes(canonical(frame))
latest.chmod(0o440)
os.chown(latest,501,2000)
control=os.open(root/'control',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
state=os.open(root/'state',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:
    create_epoch_permit(authority_fd=control,fresh_state_fd=state,installed_profile=profile,installed_pin=pin,
                        generation_floor=8)
finally:
    os.close(state)
    os.close(control)
