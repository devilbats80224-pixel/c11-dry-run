"""Hosted Docker lifecycle proof for one new synthetic bind-backed volume."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def docker(*args):
    return subprocess.check_output(('docker',*args),text=True,timeout=45).strip()



def verify_stopped_mounts(cids,vol_name,slot,call=docker):
    # Docker CLI can print an abbreviated/container display name for stop.
    # The exact authenticated CID, PID and mount come from inspect, not text.
    call('stop','--time','2',cids[0])
    _assert_stopped_mounts(cids,vol_name,slot,json.loads(call('inspect',*cids)))


def _assert_stopped_mounts(cids,vol_name,slot,rows):
    assert type(rows) is list and len(rows)==2,'C11_VOLUME_LIFECYCLE_EXACT_CONTAINER_PAIR'
    for info,cid,expected in zip(rows,cids,('exited','created')):
        state=info['State']
        assert (info['Id'],state['Status'],state['Running'],state['Pid'])==(cid,expected,False,0),(
                'C11_VOLUME_LIFECYCLE_STOP_STATE',expected,state['Status'],state['Running'],state['Pid'])
        mount,=info['Mounts']
        assert (mount['Name'],mount['Source'],mount['Destination'],mount['RW'])==(vol_name,slot,'/c11-paper',True),(
                'C11_VOLUME_LIFECYCLE_STOP_MOUNT',expected,mount['Destination'],mount['RW'])


def check(image,scratch):
    if sys.platform!='linux' or not re.fullmatch(r'sha256:[a-f0-9]{64}',image):
        raise AssertionError('C11_VOLUME_LIFECYCLE_BAD_RUNTIME')
    with tempfile.TemporaryDirectory(prefix='selected-volume-',dir=scratch) as parent:
        root=Path(parent)
        root.chmod(0o755)
        source=root/'paper'
        source.mkdir(mode=0o755)
        witness=source/'synthetic-only'
        witness.write_text('sterile-paper-bind-fixture\n')
        name='c11-selected-bind-proof-'+root.name.rsplit('-',1)[-1]
        made=False
        containers=[]
        try:
            assert docker('volume','create','--driver','local','--opt','type=none',
                          '--opt','o=bind','--opt','device='+str(source),name)==name
            made=True
            row=json.loads(docker('volume','inspect',name))[0]
            slot=row['Mountpoint']
            assert row['Name']==name and row['Driver']=='local'
            assert row['Options']==dict(type='none',o='bind',device=str(source))
            assert slot.startswith('/') and '/volumes/'+name+'/_data' in slot
            fixed=('--pull','never','--network','none','--read-only','--cap-drop','ALL','--security-opt=no-new-privileges',
                   '--user','1000:2000')
            for _ in range(2):
                cid=docker('create',*fixed,'--mount',f'type=volume,src={name},dst=/c11-paper,volume-nocopy',
                           '--entrypoint','python',image,'-I','-B','-c','import time;time.sleep(120)')
                assert re.fullmatch(r'[a-f0-9]{64}',cid)
                containers.append(cid)
            def projection():
                child=r"""
from pathlib import Path
import json,os
a=Path('/proof-source');b=Path('/proof-docker-mountpoint')
x,y=a.stat(),b.stat()
print(json.dumps({'same_inode':os.path.samestat(x,y),'empty_stub':not any(b.iterdir()),'fixture_present':(b/'synthetic-only').is_file()}))
"""
                return json.loads(docker('run','--rm',*fixed,'--mount',f'type=bind,src={source},dst=/proof-source,readonly',
                    '--mount',f'type=bind,src={slot},dst=/proof-docker-mountpoint,readonly',
                    '--entrypoint','python',image,'-I','-B','-c',child))
            docker('start',containers[0])
            assert projection()==dict(same_inode=True,empty_stub=False,fixture_present=True)
            live_rows=json.loads(docker('inspect',*containers))
            try:
                _assert_stopped_mounts(containers,name,slot,live_rows)
            except AssertionError as exc:
                assert exc.args[0][0]=='C11_VOLUME_LIFECYCLE_STOP_STATE'
            else:
                raise AssertionError('C11_VOLUME_LIFECYCLE_RUNNING_WRITER_ACCEPTED_AS_STOPPED')
            verify_stopped_mounts(containers,name,slot)
            observed=projection()
            assert observed==dict(same_inode=False,empty_stub=True,fixture_present=False),(
                    'C11_VOLUME_LIFECYCLE_EXPECTED_EMPTY_UNMOUNTED_STUB',observed)
            assert witness.read_text()=='sterile-paper-bind-fixture\n'
            print('C11_OWNER_VOLUME_BACKING_LIFECYCLE',json.dumps({
                'running_named_volume_binds_canonical_inode':True,'stopped_source_is_empty_unmounted_stub':True,
                'fixed_local_device_remains_bound_to_canonical_source':True,'authorized_to_start':False},sort_keys=True))
        finally:
            if containers:docker('rm','-f',*containers)
            if made:docker('volume','rm',name)


if __name__=='__main__':
    check(*sys.argv[1:])
