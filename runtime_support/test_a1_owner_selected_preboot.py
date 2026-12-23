from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from release_regressions.package_a1_fresh_boot import build


class PrebootPackage(unittest.TestCase):
    def test_exact_zipapp_has_fixed_owner_entry_and_rejects_unscoped_epoch(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'a1-fresh-supervise.pyz'
            build(path,supervisor=True)
            with ZipFile(path) as bundle:
                names=bundle.namelist()
                for name in ('selected_preboot','public_signature','selected_capsule','daemon_inventory'):
                    self.assertEqual(names.count('runtime_support/paper/a1_owner_'+name+'.py'),1)
                self.assertIn(b'--prepare-native-epoch',bundle.read('__main__.py'))
            checked=subprocess.run([sys.executable,'-I','-B','-c',
                'import sys;sys.path.insert(0,sys.argv[1]);'
                'from runtime_support.paper import a1_owner_backup_exchange as b,a1_external_recovery_receiver as r;'
                'from runtime_support.paper import a1_owner_selected_preboot as p,a1_owner_selected_capsule as c;'
                'assert b.FRAME_END==r.FRAME_END and callable(p.verify_running_preboot) and callable(c.publish_selected_capsule)',
                str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
            self.assertEqual(checked.returncode,0,checked.stderr)
            result=subprocess.run([sys.executable,'-I','-B',str(path),'--prepare-native-epoch',
                                   '--verify-operational-selected-preboot','../other'],
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
            self.assertEqual(result.returncode,2)
            self.assertIn(b'C11_A1_INSTALL_BRIDGE_REFUSED',result.stderr)
            self.assertEqual(result.stdout,b'')


    def test_installed_continuation_refuses_unscoped_epoch(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'supervisor.pyz'
            build(path,supervisor=True)
            result=subprocess.run([sys.executable,'-I','-B',str(path),'--prepare-native-epoch',
                                   '--continue-operational-selected','../foreign'],
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8)
            self.assertEqual(result.returncode,2)
            self.assertIn(b'C11_A1_INSTALL_BRIDGE_REFUSED',result.stderr)
            self.assertEqual(result.stdout,b'')


class OriginalNamedPaperNetwork(unittest.TestCase):
    def test_before_and_after_start_exact_internal_id_only(self):
        from copy import deepcopy
        from runtime_support.paper.a1_oci_scope import verify_selected_named_network
        name='owner-paper-fixture'
        identity='a'*64
        setup={'HostConfig':{'NetworkMode':name},'NetworkSettings':{'Networks':{name:{'NetworkID':''}}}}
        network=dict(Name=name,Id=identity,Internal=True)
        def checked(row,info=network,running=False):
            return verify_selected_named_network(row,info,installed_name=name,expected_id=identity,running=running)
        self.assertEqual(checked(setup),identity)
        live=deepcopy(setup)
        live['NetworkSettings']['Networks'][name]['NetworkID']=identity
        self.assertEqual(checked(live,running=True),identity)
        extra=deepcopy(live)
        extra['NetworkSettings']['Networks']['arbitrary-internal']={'NetworkID':'b'*64}
        foreign=deepcopy(live)
        foreign['HostConfig']['NetworkMode']='none'
        for row,info,running in ((extra,network,True),(foreign,network,True),(setup,network,True),
                                (live,network|{'Id':'b'*64},True),(live,network|{'Internal':False},True),
                                (live,network|{'Name':'arbitrary-internal'},True)):
            with self.assertRaisesRegex(ValueError,'PAPER_A1_SELECTED_NAMED_NETWORK_REFUSED'):
                checked(row,info,running)


    def test_selected_mounts_keep_exact_original_public_and_private_scope(self):
        from runtime_support.paper.a1_oci_scope import verify_selected_mount_declaration
        from runtime_support.paper.oi20_publication_gate import VOLUME
        private="fresh-state"
        mounts=[dict(Destination="/c11-paper",Type="volume",Name=private,RW=True),
                dict(Destination="/oi20-docker-publication",Type="volume",Name=VOLUME,RW=False),
                dict(Destination="/run/c11-paper-supervisor",Type="volume",Name="exact-control",RW=False)]
        def check(rows):
            verify_selected_mount_declaration({"Mounts":rows},state_volume=private,publisher_volume=VOLUME)
        check(mounts)
        for bad in (mounts+[dict(Destination="/synthetic-extra",Type="bind",Name="foreign",RW=False)],
                    [mounts[0],mounts[1]|{"RW":True},mounts[2]],
                    [mounts[0],mounts[1],mounts[2]|{"Name":private}]):
            with self.assertRaisesRegex(ValueError,"PAPER_A1_SELECTED_MOUNTS_REFUSED"):
                check(bad)
