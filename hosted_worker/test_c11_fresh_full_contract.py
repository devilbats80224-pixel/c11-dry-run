"""Synthetic proof-gate tests, never execution or authorization evidence."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import c11_fresh_full_contract as m

BASE=m.A1_DIAGNOSTIC_BASE
EXACT='9a3f6f4a9f6f733f3d965ad220fbf0f732abd104'


class FreshFullContract(unittest.TestCase):
    def binding(self):
        return m.BuildBinding('a'*40,'b'*40,BASE,1001,2,'sha256:'+'c'*64,'d'*64,'e'*64)

    def sample(self):
        logs={m.OCT_CASE:m.OCT_MARKER+"{'NOT_DUE': 3024, 'NO_SIGNAL': 1503} 1503"}
        for part,case in enumerate(m.PARTS):
            a={'partition':part,'partitions':8,'expected_keys':9,'expected_due':3,
               'counts':{'NOT_DUE':6,'actual_callbacks':3},'trace_sha256':'d'*64}
            b={'partition':part,'keys':9,'rows':18,'trace_sha256':'e'*64}
            logs[case]='\n'.join((m.PRIMARY_MARKER+json.dumps(a),m.MODELED_MARKER+json.dumps(b)))
        return logs,[m.run_receipt(log,case,self.binding()) for case,log in logs.items()]

    def test_fixed_sealed_three_asset_set_never_fetches_unsafe_or_wrong_bytes(self):
        name=next(iter(m.INPUT_PINS))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root=Path(tmp).resolve(); p=root/name
            with self.assertRaises(FileNotFoundError):m.verified_frozen_input(root,name)
            p.write_bytes(b'local fixture')
            with self.assertRaisesRegex(ValueError,'DIGEST_MISMATCH'):m.verified_frozen_input(root,name)
            with patch.dict(m.INPUT_PINS,{name:sha256(b'local fixture').hexdigest()}):
                self.assertEqual(m.verified_frozen_input(root,name),p)
                alias=root/'alias';p.rename(alias);p.symlink_to(alias)
                with self.assertRaises(OSError):m.verified_frozen_input(root,name)
            with self.assertRaisesRegex(ValueError,'UNKNOWN_FIXTURE'):m.verified_frozen_input(root,'../other')

    def test_exact_build_and_authentic_marker_inventory_no_partial_or_cross_run(self):
        logs,rows=self.sample();binding=self.binding()
        self.assertRegex(m.verify_complete(binding,logs,rows),m.SHA64)
        for bad in (rows[:-1],rows[:-1]+[rows[0]],
                    [rows[0] | {'build': rows[0]['build'] | {'attempt':1}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'image':'sha256:'+'f'*64}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'run':1002}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'tree':'f'*40}}]+rows[1:],
                    [rows[0] | {'october':rows[0]['october']|{'rows':100}}]+rows[1:]):
            with self.assertRaises(ValueError):m.verify_complete(binding,logs,bad)
        for case in (m.OCT_CASE,m.PARTS[0]):
            with self.assertRaises(ValueError):m.verify_complete(binding,logs|{case:''},rows)
            with self.assertRaises(ValueError):m.verify_complete(binding,logs|{case:logs[case]+'\n'+logs[case]},rows)
        case=m.PARTS[0]; swaped=logs[m.PARTS[1]]
        with self.assertRaisesRegex(ValueError,'PARTITION'):m.verify_complete(binding,logs|{case:swaped},rows)

    def test_exact_real_lexical_graph_and_changed_scope_are_distinct_from_reuse(self):
        self.assertRegex(m.approved_a1_graph(BASE,EXACT),m.SHA64)
        with self.assertRaisesRegex(ValueError,'PROTECTED_BASE'):
            m.approved_a1_graph('a'*40,EXACT)
        with self.assertRaisesRegex(ValueError,'LEAF_SET'):
            m.approved_a1_graph(BASE,BASE)
        with patch.dict(m.A1_DIAGNOSTIC_SCOPE,{next(iter(m.A1_DIAGNOSTIC_SCOPE)):('1'*64,'2'*64)}):
            with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                m.approved_a1_graph(BASE,EXACT)


if __name__ == '__main__':
    unittest.main()
