"""Construct only disposable, synthetic mount evidence for exact-image CI."""
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

root=Path('/bench')
overlay=root/'image'
assert root.is_mount()
mode,*args=sys.argv[1:]
sys.path[:0]=['/opt/c11_owned_modules','/ci']
if mode=='directories':
    assert not list(root.iterdir())
    for label,uid,gid,perm in (('publish',501,2000,0o750),('state-one',1000,2000,0o700),
                                ('state-two',1000,2000,0o700),('image',0,0,0o700),
                                ('control-one',0,2000,0o750),
                                ('control-two',0,2000,0o750)):
        directory=root/label
        directory.mkdir()
        if label=='publish':
            child=directory/'published'
            child.mkdir()
            child.chmod(0o750)
            os.chown(child,501,2000)
        directory.chmod(perm)
        os.chown(directory,uid,gid)
    raise SystemExit(0)
assert mode=='permit' and args in (['one'],['two'])
epoch,=args
from binding import canonical
from stage_pin import RUNTIME_SHA,CATALOG_SHA
from docker_publication import SCHEMA,SOURCE,ORIGIN,QUERY_SHA,linux_clock_identity,linux_offsets
from runtime_support.paper.a1_supervisor_permit import create_epoch_permit
from runtime_support.paper.a1_supervisor_overlay import stage_reviewed_overlay

publish=root/'publish'
path=publish/'published'
a,b=publish.stat(),path.stat()
profile=dict(schema='C11_SUPERVISOR_INSTALL_V1',installation_id='a'*64,manifest=RUNTIME_SHA,
             catalog=CATALOG_SHA,public_mount=[a.st_dev,a.st_ino,b.st_dev,b.st_ino],paper_only=True)
raw=canonical(profile)
pin=sha256(raw).hexdigest()
if epoch=='one':
    imagefd=os.open(overlay,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    disabled=Path('/opt/c11_owned_modules/stage_pin.py').read_bytes()
    try:
        stage_reviewed_overlay(out_fd=imagefd,profile_bytes=raw,approved_profile_sha256=pin,
                              stage_pin_bytes=disabled,approved_stage_pin_sha256=sha256(disabled).hexdigest())
    finally:
        os.close(imagefd)
else:
    assert (overlay/'paper_supervisor_install.json').read_bytes()==raw
def fmt(dt):
    return dt.isoformat(timespec='milliseconds').replace('+00:00','Z')
wall=time.time_ns()//1_000_000
published=datetime.fromtimestamp(wall/1000,tz=timezone.utc)
boot,domain=linux_clock_identity()
mono_offset,boot_offset=linux_offsets()
frame=dict(schema=SCHEMA,source=SOURCE,origin=ORIGIN,request_sha256=QUERY_SHA,
           source_as_of=None,observation_only=True,entry_authorized=False,orders_enabled=False,
           generation=8 if epoch=='one' else 9,clock_boot=boot,clock_namespace=domain,published_wall_ms=wall,
           published_monotonic_ns=time.monotonic_ns(),
           published_boottime_ns=time.clock_gettime_ns(time.CLOCK_BOOTTIME),
           clock_monotonic_offset_ns=mono_offset,clock_boottime_offset_ns=boot_offset,provider_ingestion=dict(
                status='FRESH_OBSERVATION',terminal=False,http_status=200,offset=0,page_size=60,
                raw_row_count=60,numeric_rows=60,invalid_rows=0,descending=True,
                units='PROVIDER_PUBLISHED_RAW_RATIO',received_at=fmt(published),
                lease_until=fmt(published+timedelta(seconds=60)),
                rows=[dict(symbol='SYNTHUSDT' if i==0 else f'TEST{i:02d}',
                           native_oi_change_24h_raw=str(60-i)) for i in range(60)]))
latest=path/'latest.json'
pending=path/'next.json'
with pending.open('xb') as f:
    f.write(canonical(frame))
pending.chmod(0o440)
os.chown(pending,501,2000)
pending.replace(latest)
control=os.open(root/('control-'+epoch),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
state=os.open(root/('state-'+epoch),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:
    create_epoch_permit(authority_fd=control,fresh_state_fd=state,installed_profile=profile,installed_pin=pin,
                        generation_floor=frame['generation'])
finally:
    os.close(state)
    os.close(control)
