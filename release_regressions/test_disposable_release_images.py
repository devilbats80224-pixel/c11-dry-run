"""Exact release regression test image cleanup: fake Docker, no daemon."""
import json
import pathlib
import subprocess
import tempfile
import unittest
import os
import shutil
import sys
import importlib.util
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER = ROOT / 'hosted_worker' / 'cleanup_disposable_release_images.py'
GATE = ROOT / 'hosted_worker' / 'check_packaged_release_facts.sh'

class TestDisposableReleaseImages(unittest.TestCase):
    def test_gate_owns_all_exit_paths(self):
        gate = GATE.read_text()
        self.assertIn('cleanup_disposable_release_images.py', gate)
        self.assertIn("trap 'finish $?' 0", gate)
        self.assertIn('--label "com.pokadot.c11.test-run=$run"', gate)
        self.assertIn('docker image ls -a -q --no-trunc', gate)
        self.assertLess(gate.index('trap '), gate.index('docker build --pull=false'))

    def test_exact_fake_docker_cases(self):
        spec = importlib.util.spec_from_file_location('cleanup_test_images', HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        run = 'a' * 32
        for mode, expected_removed, expected_result in (
            ('success', 4, 0), ('interrupted', 2, 1), ('foreign', 3, 1),
            ('tagged', 3, 1), ('published', 3, 1), ('referenced', 3, 1),
            ('preexisting', 3, 1), ('conflict', 3, 1), ('malformed', 3, 1),
        ):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(dir=ROOT) as raw:
                out = pathlib.Path(raw)
                ids = ['sha256:' + str(i) * 64 for i in range(1, 5)]
                base = 'sha256:' + 'f' * 64
                preexisting = {base}
                if mode == 'preexisting': preexisting.add(ids[0])
                (out / 'preexisting-image-ids').write_text('\n'.join(preexisting) + '\n')
                current = {base, *ids}
                removed = []
                for case, iid in zip(module.CASES, ids):
                    d = out / case
                    d.mkdir()
                    if mode == 'interrupted' and iid == ids[3]:
                        continue
                    (d / 'image-build-started').touch()
                    if mode == 'interrupted' and iid == ids[2]:
                        continue  # failed build without final receipt, hold unknown.
                    (d / 'image.iid').write_text('bad' if mode == 'malformed' and iid == ids[0] else iid)
                def fake(*args):
                    if args == ('image', 'ls', '-a', '-q', '--no-trunc'):
                        return '\n'.join(sorted(current))
                    if args[:3] == ('image', 'inspect', '--format'):
                        iid = args[-1]
                        return ' '.join(json.dumps(field) for field in (
                            iid, 'foreign' if mode == 'foreign' and iid == ids[0] else run,
                            ['tag'] if mode == 'tagged' and iid == ids[0] else [],
                            ['digest'] if mode == 'published' and iid == ids[0] else []))
                    if args[:5] == ('container','ls','-a','-q','--filter'):
                        return 'ref' if mode == 'referenced' and args[-1] == f'ancestor={ids[0]}' else ''
                    if args[:3] == ('image','rm','--no-prune'):
                        iid = args[-1]
                        if mode == 'conflict' and iid == ids[0]:
                            raise subprocess.CalledProcessError(1, args)
                        self.assertNotIn(iid, preexisting)
                        current.remove(iid)
                        removed.append(iid)
                        return ''
                    self.fail(f'unexpected Docker command: {args}')
                with patch.object(module, 'docker', side_effect=fake):
                    self.assertEqual(module.cleanup(out, run), expected_result)
                self.assertEqual(len(removed), expected_removed)
                self.assertTrue(preexisting <= current)
                if mode not in ('success','interrupted'):
                    self.assertIn(ids[0], current)

    def test_real_shell_exit_and_failed_probe(self):
        # Run actual shell and actual cleanup helper. Staging and Docker are
        # synthetic to avoid accessing any daemon or creating real images.
        for fail_at, expected_rc, built in (('none', 0, 4), ('probe2', 42, 2), ('build2', 43, 1)):
            with self.subTest(fail_at=fail_at), tempfile.TemporaryDirectory(dir=ROOT) as raw:
                root = pathlib.Path(raw)
                h = root / 'hosted_worker'; h.mkdir()
                r = root / 'release_regressions'; r.mkdir()
                b = root / 'bin'; b.mkdir()
                shutil.copyfile(GATE, h / GATE.name)
                shutil.copyfile(HELPER, h / HELPER.name)
                (h / 'test_packaged_release_facts.py').write_text(
                    'import pathlib,sys\n'
                    'p=pathlib.Path(sys.argv[2]); (p/"receipts").mkdir(parents=True)\n'
                    'pathlib.Path(sys.argv[3]).touch()\n')
                (r / 'create_release_facts_layer_context.sh').write_text('mkdir "$4"\n')
                (r / 'stage_inherited_release_facts.py').write_text('raise SystemExit(1)\n')
                (r / 'install_release_facts.Dockerfile').touch()
                state = root / 'state.json'
                base = 'sha256:' + 'f' * 64
                state.write_text(json.dumps({'images':{base:'base'},'builds':0,'removed':[]}))
                fake = b / 'docker'
                fake.write_text('#!' + sys.executable + '\n' + """
import json,os,pathlib,sys
p=pathlib.Path(os.environ['FAKE_STATE']); s=json.loads(p.read_text()); a=sys.argv[1:]
mode=os.environ['FAKE_FAIL']; base='sha256:'+'f'*64
if a==['image','ls','-a','-q','--no-trunc']:
 print('\\n'.join(s['images']))
elif a[0]=='build':
 s['builds']+=1; number=s['builds']; p.write_text(json.dumps(s))
 if mode=='build2' and number==2:sys.exit(43)
 iid='sha256:'+str(number)*64
 s['images'][iid]=a[a.index('--label')+1].split('=',1)[1] if '--label' in a else 'legacy'
 pathlib.Path(a[a.index('--iidfile')+1]).write_text(iid+'\\n')
 p.write_text(json.dumps(s))
elif a[0]=='run':
 iid=a[a.index('--entrypoint')+2]
 if mode=='probe2' and iid=='sha256:'+'2'*64:sys.exit(42)
elif a[:3]==['image','inspect','--format']:
 iid=a[-1];print(' '.join(json.dumps(x) for x in (iid,s['images'][iid],[],[])))
elif a[:5]==['container','ls','-a','-q','--filter']:pass
elif a[:3]==['image','rm','--no-prune']:
 iid=a[-1]; assert iid!=base; del s['images'][iid];s['removed'].append(iid);p.write_text(json.dumps(s))
else:raise SystemExit('unexpected fake docker invocation')
""")
                fake.chmod(0o700)
                env = dict(os.environ, PATH=str(b) + os.pathsep + os.environ['PATH'],
                           FAKE_STATE=str(state), FAKE_FAIL=fail_at)
                result = subprocess.run(['sh', str(h / GATE.name), base, str(root/'proof')],
                                        env=env, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, expected_rc, result.stdout+result.stderr)
                after = json.loads(state.read_text())
                self.assertEqual(after['images'], {base:'base'})
                self.assertEqual(len(after['removed']), built)
                self.assertTrue((root/'proof'/'test-run-id').is_file())

if __name__ == '__main__':
    unittest.main()
