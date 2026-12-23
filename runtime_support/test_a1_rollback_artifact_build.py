from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
import subprocess
from zipfile import ZipFile
import tempfile
import unittest

from runtime_support.paper.a1_rollback_artifact_build import ENTRY, OLD_SOURCE, _git, old_stage_argv, raw_config
from runtime_support.paper.a1_rollback_source_build import build


class RollbackOCI(unittest.TestCase):
    def test_classic_oci_config_exact_and_architecture_no_alias(self):
        def encode(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
        cfg=dict(os='linux',architecture='arm64',config=dict(User='1000:2000',Entrypoint=ENTRY))
        def test_raw(root,config,duplicate=False):
            raw=encode(config)
            digest=sha256(raw).hexdigest()
            path='blobs/sha256/'+digest
            output=root/'synthetic-oci.tar'
            with tarfile.open(output,'w:') as tar:
                def member(name,data):
                    info=tarfile.TarInfo(name);info.size=len(data)
                    tar.addfile(info,io.BytesIO(data))
                member('manifest.json',encode([dict(Config=path,Layers=[],RepoTags=[])]))
                member(path,raw)
                if duplicate:member(path,raw)
            return output,path,'sha256:'+digest
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            path,member,digest=test_raw(root,cfg)
            self.assertEqual(raw_config(path,digest),member)
            with self.assertRaises(ValueError):raw_config(path,'sha256:'+'b'*64)
            for candidate,duplicate in ((cfg|{'architecture':'amd64'},False),
                                        (cfg|{'config':dict(User='0:0',Entrypoint=ENTRY)},False),
                                        (cfg,True)):
                with self.subTest(candidate=candidate,duplicate=duplicate),self.assertRaises(ValueError):
                    path,_,digest=test_raw(root,candidate,duplicate)
                    raw_config(path,digest)

    def test_real_protected_stage_seed_cold_slots_and_swapped_negative(self):
        checkout=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); tree=root/'protected-source'
            build(checkout,'HEAD',tree,original=True)
            stage=tree/'hosted_worker'
            for name in ('stage.py','stage_archive_cache.py'):
                (stage/name).write_bytes(_git(checkout,'show',OLD_SOURCE+':hosted_worker/'+name))
            seeds=root/'seed-catalog';seeds.mkdir()
            (seeds/'review.json').write_text('{}')
            for i in 'ABCDEFGHIJKLMN':
                (seeds/(i+'USDT.seed.json')).write_text('{}')
            cold=root/'cold-archives';cold.mkdir()
            archives=cold/'jct_official_archives';archives.mkdir()
            origin,cutoff,now=900000,1800000,2700000
            (cold/'contract.json').write_text(json.dumps(dict(source='https://fapi.binance.com/fapi/v1/exchangeInfo',
                actual_received_ms=now,payload=dict(symbol='JCTUSDT',onboardDate=origin))))
            (cold/'jct-after-archive.native.json').write_text(json.dumps([dict(start=cutoff)]))
            name='JCTUSDT-1m-2026-01-01.zip'
            with ZipFile(archives/name,'w') as f:f.writestr('isolated-fixture.txt','not market data')
            sample=(archives/name).read_bytes()
            manifest=archives/'manifest.json'
            manifest.write_text(json.dumps([dict(name=name,bytes=len(sample),sha256=sha256(sample).hexdigest(),actual_received_ms=now)]))
            checkpoint=root/'isolated-reviewed-checkpoint.json'
            checkpoint.write_text(json.dumps(dict(schema='c11-reviewed-prepared-prefix-v1',
                archive_manifest_sha=sha256(manifest.read_bytes()).hexdigest(),rpd=dict(state=dict(
                    symbol='JCTUSDT',origin=origin,next_open=cutoff,observed=cutoff)))))
            def command(out,seed,cold_path):
                argv=old_stage_argv(stage=stage,output=out,seed_catalog=seed,cold_archives=cold_path,prepared=checkpoint)
                # Test fixture replaces only the pinned prepared payload with
                # an internally consistent synthetic archive; actual script and
                # argument positions are unchanged, and no Docker is involved.
                argv[-1]=sha256(checkpoint.read_bytes()).hexdigest()
                return argv
            good=subprocess.run(command(root/'ok',seeds,cold),capture_output=True,text=True,timeout=30)
            self.assertEqual(good.returncode,0,good.stderr)
            self.assertTrue((root/'ok/opt/c11-reviewed-seeds/review.json').exists())
            self.assertTrue((root/'ok/opt/c11-reviewed-cold-prefix/JCTUSDT/manifest.json').exists())
            swapped=subprocess.run(command(root/'swapped',cold,seeds),capture_output=True,text=True,timeout=30)
            self.assertNotEqual(swapped.returncode,0)
            self.assertIn("FileNotFoundError",swapped.stderr)
            self.assertIn(str(seeds/'contract.json'),swapped.stderr)
