"""Regression for byte-identical, networkless fixture reuse on matrix and restart."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import os
import sys
import unittest

BASE=Path(__file__).resolve().parent
MERGE='e'*40
NAMES=('image.tar.gz','image.iid','runtime.sha','source.sha','input.tgz','warm-input.tgz','a1-fresh-boot.pyz','a1-fresh-supervise.pyz')
PAPER=b'reviewed paper'
WARM=b'reviewed warm'


class Envelope(unittest.TestCase):
    def setUp(self):
        self.root=TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path=Path(self.root.name)
        self.artifact=self.path/'artifact'
        self.artifact.mkdir()
        for name in NAMES:
            body={'source.sha':(MERGE+'\n').encode(),'input.tgz':PAPER,'warm-input.tgz':WARM}
            (self.artifact/name).write_bytes(body.get(name,b'different image internals'))
        self.seal()

    def seal(self):
        body=''.join(sha256((self.artifact/name).read_bytes()).hexdigest()+'  '+name+'\n' for name in NAMES)
        (self.artifact/'SHA256SUMS').write_text(body)

    def replay(self,dest,merge=MERGE):
        dest.mkdir()
        return run([sys.executable,'-I','-B',str(BASE/'replay_artifact_envelope.py'),
                    str(self.artifact),merge,sha256(PAPER).hexdigest(),sha256(WARM).hexdigest(),str(dest)],
                   capture_output=True,text=True,check=False)

    def test_exact_bytes_each_independent_workspace(self):
        for tag in ('matrix','clean-restart'):
            dest=self.path/tag
            result=self.replay(dest)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('C11_REVIEWED_FIXTURES_REUSED_OFFLINE',result.stdout)
            self.assertEqual((dest/'input.tgz').read_bytes(),PAPER)
            self.assertEqual((dest/'warm-input.tgz').read_bytes(),WARM)

    def test_missing_tampered_and_unreviewed_bytes(self):
        orig=self.artifact/'warm-input.tgz'
        orig.unlink()
        for trial,reason in [('missing','FILE_SET_INVALID'),('changed','BLOB_TAMPERED'),('resealed','REVIEWED_FIXTURE_PIN_MISMATCH')]:
            if trial!='missing':
                orig.write_bytes(b'alternate bytes')
            if trial=='resealed':
                self.seal()
            dest=self.path/trial
            result=self.replay(dest)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(reason,result.stderr)
            self.assertFalse(tuple(dest.iterdir()))

    def test_fresh_host_payload_is_required_and_digest_verified(self):
        boot=self.artifact/'a1-fresh-boot.pyz'
        boot.write_bytes(b'changed launcher')
        changed=self.replay(self.path/'changed-launcher')
        self.assertEqual(changed.returncode,1)
        self.assertIn('C11_ARTIFACT_BLOB_TAMPERED a1-fresh-boot.pyz',changed.stderr)
        boot.unlink()
        missing=self.replay(self.path/'missing-launcher')
        self.assertEqual(missing.returncode,1)
        self.assertIn('C11_ARTIFACT_FILE_SET_INVALID',missing.stderr)

    def test_wrong_merge_and_path_in_manifest(self):
        for tag,merge,expected in [('later','d'*40,'EFFECTIVE_MERGE_MISMATCH'),
                                   ('unsafe',MERGE,'MANIFEST_INVALID')]:
            if tag=='unsafe':
                path=self.artifact/'SHA256SUMS'
                path.write_text(path.read_text().replace('  input.tgz','  ../../input.tgz'))
            result=self.replay(self.path/tag,merge)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(expected,result.stderr)

    def test_shell_restart_refuses_before_network_and_extract(self):
        commands=self.path/'commands'
        commands.mkdir()
        for name in ('curl','tar','docker'):
            p=commands/name
            p.write_text('#!/bin/sh\necho UNEXPECTED_'+name+' >&2\nexit 99\n')
            p.chmod(0o700)
        env=dict(os.environ,PATH=f'{commands}:{os.environ["PATH"]}')
        for case in ('package-entry','warm','warm-clean-restart'):
            result=run(['sh',str(BASE/'run-github-replay.sh'),str(self.path/case),case,str(self.path/'missing')],
                       capture_output=True,text=True,check=False,env=env)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('C11_ARTIFACT_DIRECTORY_MISSING',result.stderr)
            self.assertNotIn('UNEXPECTED_',result.stderr)


if __name__=='__main__':
    unittest.main()
