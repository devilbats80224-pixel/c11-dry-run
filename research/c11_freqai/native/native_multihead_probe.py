"""Bounded host launcher; reuses the pinned official image and exact sources."""
import argparse,hashlib,json,shutil,subprocess,tempfile
from pathlib import Path
from native_public_multisymbol import base_command,readonly_mount,IMAGE,verify

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source-receipt',type=Path,required=True);p.add_argument('--sha',required=True)
    p.add_argument('--symbol',required=True);p.add_argument('--period',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    root=Path(__file__).resolve().parents[3]
    if not a.output.resolve().is_relative_to((root/'receipts').resolve()) or a.output.exists():raise ValueError('single owner receipt only')
    verify(a.source_receipt,a.sha)
    matches=[x for x in json.loads(a.source_receipt.read_text()) if x['symbol']==a.symbol and x['status']=='READY']
    if len(matches)!=1 or not a.symbol.endswith('USDT'):raise ValueError('exact source symbol')
    r=matches[0];native=Path(__file__).resolve().parent
    work=Path(tempfile.mkdtemp(prefix='native-multihead-',dir=root/'receipts'))
    try:
        for n in ('run_native_multihead.py','native_multihead_targets.py','run_native_causal.py','c11_freqai_strategy.py'):shutil.copy2(native/n,work/n)
        cmd=base_command(work,'.own-container-id');args=[]
        for tf,arg in zip(('1m','5m','15m'),('one','five','fifteen')):
            x=r['frames'][tf]
            cmd+=readonly_mount(Path(x['path']),x['sha256'],f'/input/{tf}.feather')
            args+=['--'+arg,f'/input/{tf}.feather','--'+arg+'-sha',x['sha256']]
        cmd+=['--entrypoint','python',IMAGE,'-B','/fixture/run_native_multihead.py','--pair',a.symbol[:-4]+'/USDT:USDT','--timerange',a.period,*args]
        run=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=100)
        if run.returncode:
            print('native error',run.returncode,run.stderr[-3500:]);raise SystemExit(run.returncode)
        fs=list(work.glob('c11-multihead-*-receipt.json'));assert len(fs)==1
        d=json.loads(fs[0].read_text());assert d['native_model']=='LightGBMRegressorMultiTarget' and d['windows']==2 and not d['actual_c11_wallet_evaluation']
        with a.output.open('x') as f:json.dump(d,f,indent=2,allow_nan=False)
        print('native receipt',hashlib.sha256(a.output.read_bytes()).hexdigest(),d['predicted_rows'],d['metrics'])
    finally:
        cid=work/'.own-container-id'
        if cid.exists():
            val=cid.read_text().strip()
            if len(val)==64 and all(c in '0123456789abcdef' for c in val):subprocess.run(['docker','rm','-f',val],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        shutil.rmtree(work)
if __name__=='__main__':main()
