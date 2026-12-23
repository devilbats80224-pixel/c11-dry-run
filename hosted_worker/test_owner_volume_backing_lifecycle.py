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
            assert docker('stop','--time','2',containers[0])==containers[0]
            stopped,created=json.loads(docker('inspect',*containers))
            for info,expected in ((stopped,'exited'),(created,'created')):
                assert info['State']['Status']==expected and info['State']['Pid']==0
                mount,=info['Mounts']
                assert (mount['Name'],mount['Source'],mount['Destination'],mount['RW'])==(name,slot,'/c11-paper',True)
            assert projection()==dict(same_inode=False,empty_stub=True,fixture_present=False)
            assert witness.read_text()=='sterile-paper-bind-fixture\n'
            print('C11_OWNER_VOLUME_BACKING_LIFECYCLE',json.dumps({
                'running_named_volume_binds_canonical_inode':True,'stopped_source_is_empty_unmounted_stub':True,
                'fixed_local_device_remains_bound_to_canonical_source':True,'authorized_to_start':False},sort_keys=True))
        finally:
            if containers:docker('rm','-f',*containers)
            if made:docker('volume','rm',name)


if __name__=='__main__':
    check(*sys.argv[1:])
