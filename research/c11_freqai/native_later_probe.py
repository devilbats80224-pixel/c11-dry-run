"""One exact OI offer symbol at a time; only compact owner score receipt persists."""
import argparse,json,shutil,subprocess,sys,tempfile
from pathlib import Path
from baseline_labels import sha
from native_later_feature_panel import prepare
ROOT=Path(__file__).resolve().parents[2]
NATIVE=Path(__file__).resolve().parent/'native'
sys.path.insert(0,str(NATIVE))
from native_public_multisymbol import base_command,IMAGE

def run(symbol,output):
    if not output.resolve().is_relative_to((ROOT/'receipts').resolve()) or output.exists():raise ValueError('owner output only')
    work=Path(tempfile.mkdtemp(prefix='native-later-panel-',dir=ROOT/'receipts'))
    try:
        proof=prepare(ROOT/'receipts',symbol,work)
        for n in ('run_native_later_panel.py','run_native_multihead.py','native_multihead_targets.py','run_native_causal.py','c11_freqai_strategy.py'):shutil.copy2(NATIVE/n,work/n)
        cmd=base_command(work,'.own-container-id')+['--entrypoint','python',IMAGE,'-B','/fixture/run_native_later_panel.py']
        run=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=150)
        if run.returncode:
            # No raw metrics or data dumped into public CI: only owner local.
            print('native error',run.returncode,run.stderr[-2000:])
            raise RuntimeError('native panel inference held')
        p=work/'native-oi-offer-receipt.json';d=json.loads(p.read_text())
        if d['exact_original_feature_matches']!=proof['exact_preoffer_matches'] or d['windows']!=3:raise ValueError('receipt mismatch')
        with output.open('x') as f:json.dump(d,f,indent=2,allow_nan=False)
        print('owner receipt',sha(output),run.stdout[-500:])
    finally:
        cid=work/'.own-container-id'
        if cid.exists():
            val=cid.read_text().strip()
            if len(val)==64 and all(c in '0123456789abcdef' for c in val):subprocess.run(['docker','rm','-f',val],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        shutil.rmtree(work)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--symbol',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();run(a.symbol,a.output)
