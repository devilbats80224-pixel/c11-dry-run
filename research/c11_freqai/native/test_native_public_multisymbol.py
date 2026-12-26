import hashlib,json,tempfile,unittest,os
from pathlib import Path
from native_public_multisymbol import prepare,command,validate_result,IMAGE

class TestNativePublicMultisymbol(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=os.environ.get('C11_TEST_TMP'));self.root=Path(self.tmp.name)
        self.symbols=('AAAUSDT','BBBUSDT','CCCUSDT'); self.records=[]
        for s in self.symbols:
            frames={}
            for tf in ('1m','5m','15m','funding'):
                p=self.root/f'{s}-{tf}';p.write_bytes(f'{s}:{tf}'.encode());frames[tf]={'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
            funding=frames.pop('funding');self.records.append({'symbol':s,'status':'READY','frames':frames,'funding':funding})
        self.path=self.root/'source.json';self.write()
    def write(self):
        self.path.write_text(json.dumps(self.records));self.sha=hashlib.sha256(self.path.read_bytes()).hexdigest()
    def tearDown(self):self.tmp.cleanup()
    def plan(self):return prepare(self.path,self.sha,self.symbols,'20261103-20261105')
    def test_exact_plan_and_no_network(self):
        plan=self.plan();p=plan['pairs'][0];cmd=command(p,plan['period'],self.root)
        self.assertEqual(len(plan['pairs']),3);self.assertIn(IMAGE,cmd);self.assertIn('--pull=never',cmd);self.assertEqual(cmd[cmd.index('--network')+1],'none');self.assertEqual(cmd[cmd.index('--memory')+1],'1g')
        self.assertEqual(sum(x.endswith(',readonly') for x in cmd),3);self.assertNotIn('funding',','.join(cmd));self.assertFalse(plan['actual_c11_wallet_evaluation'])
    def test_refuse_duplicate_and_nonready(self):
        with self.assertRaises(ValueError):prepare(self.path,self.sha,('AAAUSDT',)*3,'20261103-20261105')
        self.records[0]['status']='HELD';self.write()
        with self.assertRaises(ValueError):self.plan()
    def test_refuse_changed_source(self):
        plan=self.plan();item=plan['pairs'][0];Path(item['frames']['1m']['path']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):command(item,plan['period'],self.root)
    def test_window_scope(self):
        with self.assertRaises(ValueError):prepare(self.path,self.sha,self.symbols,'20261103-20261106')
    def test_result_exact(self):
        p=self.plan()['pairs'][0];r={'schema':'c11-native-freqai-causal-proof-v1','synthetic':False,'pair':p['pair'],'period':'20261103-20261105','source_sha':{k:v['sha256'] for k,v in p['frames'].items()},'native_model':'LightGBMRegressor','native_walk_forward_windows':2,'out_of_sample_rows':2880,'valid_predictions':2880,'feature_suffix_mutation_pass':True,'label_gap_and_risk_pass':True,'panel_late_observation_held':True,'actual_c11_wallet_evaluation':False,'net_return_claim':False}
        validate_result(r,p,r['period']);r['synthetic']=True
        with self.assertRaises(ValueError):validate_result(r,p,r['period'])
        r['synthetic']=False;r['actual_c11_wallet_evaluation']=True
        with self.assertRaises(ValueError):validate_result(r,p,r['period'])
    def test_decimal_volume_exact_no_tolerance(self):
        import ast
        from decimal import Decimal
        src=Path(__file__).with_name('run_native_causal.py');node=next(n for n in ast.parse(src.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='decimal_volume_sum')
        env={'Decimal':Decimal};exec(compile(ast.Module(body=[node],type_ignores=[]),str(src),'exec'),env)
        f=env['decimal_volume_sum'];self.assertNotEqual(sum([.1,.2]),.3);self.assertEqual(f([.1,.2]),.3);self.assertNotEqual(f([.1,.20000001]),.3)
if __name__=='__main__':unittest.main()
