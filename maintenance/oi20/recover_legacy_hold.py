"""Explicit local maintenance command for the single reviewed legacy hold."""
import argparse, hashlib,json,os,stat,sys
from pathlib import Path
sys.path.insert(0,'/opt/oi20/docker_paper_feed_staging_v1')
import linux_docker_publisher_only as pub
from durable_stage_loops import lock
from expired_observation import recover_confirmed_legacy_hold
p=argparse.ArgumentParser()
p.add_argument('state_sha')
p.add_argument('pub_sha')
p.add_argument('attempt',type=int)
p.add_argument('generation',type=int)
a=p.parse_args()
os.umask(0o027)
sha=lambda data:hashlib.sha256(data).hexdigest()
def read_exact(path,expected,**mode):
    with open(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,**mode),'rb') as f:
        prior=os.fstat(f.fileno())
        assert stat.S_ISREG(prior.st_mode) and prior.st_nlink==1 and prior.st_uid==os.getuid()
        raw=f.read(128*1024+1)
        after=os.fstat(f.fileno())
        assert len(raw)==prior.st_size and len(raw)<=128*1024
        assert prior.st_mtime_ns==after.st_mtime_ns and sha(raw)==expected
    return json.loads(raw)
s=pub.STATE_ROOT/'state.json'
with lock(pub.STATE_ROOT/'parent-supervision'):
    w=pub.SharedWriter(os.open(pub.PUBLISH_ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC))
    try:
        w._check()
        old=read_exact(s,a.state_sha)
        assert old==pub.read_envelope(s) and w.generation==a.generation
        observed=read_exact(pub.original.VIEW,a.pub_sha,dir_fd=w.read)
        assert observed['source']==pub.original.SOURCE and observed['schema']==pub.original.SCHEMA
        new=recover_confirmed_legacy_hold(old,observed,expected_attempt=a.attempt,expected_generation=a.generation)
        pub.atomic(pub.STATE_ROOT,'state.json',new)
        assert pub.read_envelope(s)==new and w._previous()==a.generation
    finally:w.close()
print(json.dumps(dict(status='LEGACY_HOLD_TRANSITION_VERIFIED',attempt=a.attempt,generation=a.generation)))
