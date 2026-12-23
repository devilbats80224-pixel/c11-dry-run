from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from runtime_support.paper.a1_rollback_artifact_build import ENTRY, raw_config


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
