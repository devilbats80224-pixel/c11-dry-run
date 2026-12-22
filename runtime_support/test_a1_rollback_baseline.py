import json
import unittest
from runtime_support.paper.a1_rollback_baseline import check_pair, digest

STRATEGY="/opt/c11_worker/strategy/C11NativePaperCandidate.py"
CONFIG="/opt/c11_worker/native_worker.py"
WRITER="/opt/c11/paper_runtime.py"
ADMISSION="/opt/c11_owned_modules/operational_writer_reservation.py"

def raw(files):
    return json.dumps({"release_enabled":False,"files":{p:digest(b) for p,b in files.items()}},
                      sort_keys=True).encode()


class RollbackBaseline(unittest.TestCase):
    def test_manifest_and_real_bytes_preserve_old_strategy_and_config(self):
        old={STRATEGY:b"old strategy", CONFIG:b"old native config", WRITER:b"old lock"}
        nxt=old|{WRITER:b"new inactive lock check",ADMISSION:b"new admission check"}
        pins={p:digest(nxt[p]) for p in (WRITER,ADMISSION)}
        def check(*,manifest=nxt,export=nxt,delta=pins,source=old):
            return check_pair(raw(old),raw(manifest),allowed_delta=delta,source_files=source,
                              read_old=old.__getitem__,read_proposed=export.__getitem__)
        result=check()
        self.assertEqual(result["unchanged_runtime_objects"],2)
        self.assertIs(result["activation_authorized"],False)
        for override in (
            {"manifest":nxt|{STRATEGY:b"different strategy"}},
            {"manifest":nxt|{CONFIG:b"new config"}, "delta":pins|{CONFIG:digest(b"new config")}},
            {"export":nxt|{CONFIG:b"misstaged config"}},
            {"delta":{WRITER:pins[WRITER]}},
            {"delta":pins|{WRITER:"a"*64}},
            {"source":old|{STRATEGY:b"unproven Git source"}},
        ):
            with self.subTest(override=override),self.assertRaisesRegex(ValueError,"C11_OLD_PAPER_BASELINE_MISMATCH"):
                check(**override)
