"""Run the exact package-entry shell function against a synthetic daemon."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'hosted_worker/run-github-replay.sh'
CID = '1' * 64
FOREIGN = '2' * 64
FAKE = r'''
import json,os,pathlib,signal,sys
p=pathlib.Path(os.environ['FAKE_STATE']); s=json.loads(p.read_text()); a=sys.argv[1:]
mode=os.environ['FAKE_MODE']; own='1'*64
if a[0]=='create':
 name=a[a.index('--name')+1] if '--name' in a else 'legacy'
 label=a[a.index('--label')+1].split('=',1)[1] if '--label' in a else 'legacy'
 s['containers'][own]={'name':name,'label':label,'status':'created','image':a[-1]}
 p.write_text(json.dumps(s))
 if mode=='create_failure':sys.exit(43)
 if mode=='foreign_preempt':sys.exit(46)
 if mode=='create_failure_emits':
  print(own);sys.exit(43)
 if mode=='create_interrupted':os.kill(os.getppid(),signal.SIGTERM)
 if mode=='duplicate_label':
  s['containers']['3'*64]={'name':'other','label':label,'status':'created','image':a[-1]};p.write_text(json.dumps(s))
 if mode=='renamed':
  s['containers'][own]['name']='renamed';p.write_text(json.dumps(s))
 print('2'*64 if mode=='foreign_cid' else own)
elif a[0]=='inspect':
 assert a[1]==own
 if mode=='inspect_failure':sys.exit(44)
 if mode=='inspect_interrupted':os.kill(os.getppid(),signal.SIGTERM)
 if mode=='late_rename':
  s['containers'][own]['name']='renamed';p.write_text(json.dumps(s))
 if mode=='late_running':
  s['containers'][own]['status']='running';p.write_text(json.dumps(s))
 print('[{"Id":"'+own+'"}]')
elif a[:4]==['container','ls','-a','-q']:
 name=a[-1].removeprefix('name=^/').removesuffix('$')
 print('\n'.join(cid for cid,r in s['containers'].items() if (cid==a[-1].removeprefix('id=') if a[-1].startswith('id=') else (r['label']==a[-1].split('=',2)[-1] if a[-1].startswith('label=') else r['name']==name))))
elif a[:3]==['container','inspect','--format']:
 r=s['containers'][a[-1]]
 label='foreign' if mode=='foreign_label' else r['label']
 status='running' if mode=='running' else r['status']
 print('|'.join([a[-1],'/'+r['name'],label,status,('sha256:'+'e'*64 if mode=='wrong_image' else r['image'])]))
elif a[0]=='rm':
 assert a==['rm',own],a
 if mode=='rm_conflict':sys.exit(45)
 del s['containers'][own];s['removed'].append(own);p.write_text(json.dumps(s))
else:raise SystemExit('unexpected fake docker command')
'''

class TestDisposablePackageEntryContainer(unittest.TestCase):
    def test_actual_inspect_launch(self):
        match = re.search(r'(?ms)^    inspect_launch\(\) \{\n(.*?)^    \}',SOURCE.read_text())
        self.assertIsNotNone(match)
        for mode, expected_status, should_remove in (
            ('success',0,True), ('entrypoint',0,True), ('code_shadow',0,True), ('inspect_failure',44,True), ('create_failure',43,False), ('create_failure_emits',43,False), ('foreign_preempt',46,False),
            ('inspect_interrupted',143,True), ('create_interrupted',143,False),
            ('foreign_label',1,False), ('running',1,False), ('rm_conflict',1,False),
            ('foreign_cid',1,False), ('renamed',1,False), ('wrong_image',1,False),
            ('duplicate_label',1,False), ('late_rename',1,False), ('late_running',1,False),
        ):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(dir=ROOT) as raw:
                root=Path(raw); fake=root/'docker'; sandbox=root/'sandbox'; sandbox.mkdir()
                fake.write_text('#!'+sys.executable+'\n'+FAKE); fake.chmod(0o700)
                state=root/'state.json'; foreign={'name':'untouched','label':'foreign','status':'exited'}
                state.write_text(json.dumps({'containers':{FOREIGN:foreign},'removed':[]}))
                env=dict(os.environ, PATH=str(root)+os.pathsep+os.environ['PATH'], FAKE_STATE=str(state), FAKE_MODE=mode)
                script='set -eu\nd=$1; image=$2; out=$3; sandbox=$4\ninspect_launch() {\n'+match.group(1)+'}\ninspect_launch' + (' --entrypoint /bin/sh' if mode=='entrypoint' else (' --mount "type=bind,src=$sandbox,dst=/opt/c11_worker,readonly"' if mode=='code_shadow' else '')) + '\n'
                result=subprocess.run(['sh','-c',script,'fixture',str(ROOT/'hosted_worker'),'sha256:'+'f'*64,str(root),str(sandbox)],env=env,capture_output=True,text=True,timeout=30)
                actual=json.loads(state.read_text())
                self.assertEqual(actual['containers'][FOREIGN],foreign)
                self.assertEqual(CID not in actual['containers'],should_remove,'container residue: '+mode)
                self.assertEqual(actual['removed'],[CID] if should_remove else [])
                self.assertEqual(result.returncode,expected_status,result.stdout+result.stderr)
                if mode=='success':
                    self.assertEqual(json.loads((root/'launch.json').read_text()),[{'Id':CID}])

if __name__=='__main__': unittest.main()
