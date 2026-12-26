"""Offline bounded native FreqAI on already verified public candles (not C11 returns)."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
from typing import Any

IMAGE = 'freqtradeorg/freqtrade@sha256:6a055c850e90738427eacac8697e102c39509542280cbba31fb65017f59a5162'
DEFAULT_SYMBOLS = ('AKEUSDT', 'BATUSDT', 'EVAAUSDT', 'INITUSDT', 'LAUSDT')
TIMEFRAMES = ('1m', '5m', '15m')
THRESHOLD_PIN = 'a14dc496b376f9eac475c7d4d644199c85fa16d4b3c30878f064aeb7ea4d2cf4'
CODE_PINS = {'run_native_causal.py':'3092af0115df091c485a63b242524fff64df2feccff447b418b54157e89c1429',
             'c11_freqai_strategy.py':'bfa2359d58f2f7298d57c2d8d6a5ccc463110b1f6691a6f4c2a7b985c7e5865e'}


def digest(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(path: Path, expected: str) -> Path:
    if not re.fullmatch('[0-9a-f]{64}', expected) or not path.is_file() or digest(path) != expected:
        raise ValueError('exact source SHA mismatch')
    return path.resolve(strict=True)


def prepare(source_receipt: Path, receipt_sha: str, symbols: tuple[str, ...], period: str) -> dict[str, Any]:
    verify(source_receipt, receipt_sha)
    if not 3 <= len(symbols) <= 5 or len(set(symbols)) != len(symbols) or any(not re.fullmatch('[A-Z0-9]+USDT', s) for s in symbols):
        raise ValueError('predeclared bounded unique symbols required')
    if not re.fullmatch(r'\d{8}-\d{8}', period):
        raise ValueError('exact chronological window required')
    from datetime import datetime, timedelta
    start, stop = (datetime.strptime(x, '%Y%m%d') for x in period.split('-'))
    if stop - start != timedelta(days=2):
        raise ValueError('exact two walk-forward days required')
    records = json.loads(source_receipt.read_bytes())
    plans = []
    used_paths = set()
    for symbol in symbols:
        matches = [r for r in records if r.get('symbol') == symbol]
        if len(matches) != 1 or matches[0].get('status') != 'READY':
            raise ValueError('source not uniquely READY')
        r = matches[0]
        frames = {}
        for tf in TIMEFRAMES:
            x = r['frames'][tf]
            path = verify(Path(x['path']), x['sha256'])
            if path in used_paths:
                raise ValueError('duplicate source path')
            used_paths.add(path)
            frames[tf] = {'path': str(path), 'sha256': x['sha256']}
        funding = r['funding']
        funding_path = verify(Path(funding['path']), funding['sha256'])
        plans.append({'symbol': symbol, 'pair': symbol[:-4] + '/USDT:USDT', 'frames': frames,
                      'funding': {'path':str(funding_path), 'sha256':funding['sha256']}})
    return {'schema':'native-public-multisymbol-plan-v1', 'source_receipt_sha':receipt_sha,
            'period':period, 'image':IMAGE, 'pairs':plans, 'actual_c11_wallet_evaluation':False}


def base_command(fixture: Path, cid_name: str) -> list[str]:
    if ',' in str(fixture):raise ValueError('mount path cannot contain delimiter')
    return ['docker','run','--rm','--cidfile',str(fixture/cid_name),'--pull=never','--network','none','--read-only','--tmpfs','/tmp:rw,nosuid,nodev,size=64m',
            '--cpus','1','--memory','1g','--pids-limit','128','--cap-drop','ALL','--security-opt','no-new-privileges',
            '--env','OMP_NUM_THREADS=1','--env','OPENBLAS_NUM_THREADS=1','--env','MKL_NUM_THREADS=1',
            '--env','PYTHONDONTWRITEBYTECODE=1','--mount',f'type=bind,source={fixture},target=/fixture']


def readonly_mount(path:Path,sha:str,target:str)->list[str]:
    path=verify(path,sha)
    if ',' in str(path):raise ValueError('mount path cannot contain delimiter')
    return ['--mount',f'type=bind,source={path},target={target},readonly']


def command(item: dict[str, Any], period: str, fixture: Path) -> list[str]:
    cmd=base_command(fixture,'.own-container-id')
    for tf in TIMEFRAMES:
        x=item['frames'][tf];cmd+=readonly_mount(Path(x['path']),x['sha256'],f'/input/{tf}.feather')
    return cmd+['--entrypoint','python',IMAGE,'-B','/fixture/run_native_causal.py','--pair',item['pair'],
                '--timerange',period,'--one','/input/1m.feather','--five','/input/5m.feather','--fifteen','/input/15m.feather']


def threshold_command(item,fixture,proof_name,metadata,tiers):
    from native_futures_threshold_probe import META_SHA,TIER_SHA
    if not re.fullmatch(r'c11-causal-raw-[0-9a-f]{20}-receipt\.json',proof_name):raise ValueError('invalid native receipt name')
    cmd=base_command(fixture,'.hyperopt-container-id');one=item['frames']['1m'];fund=item['funding']
    for path,sha,target in ((Path(one['path']),one['sha256'],'/input/1m.feather'),(Path(fund['path']),fund['sha256'],'/input/funding.json'),
                            (metadata,META_SHA,'/input/metadata.json'),(tiers,TIER_SHA,'/input/tiers.json')):cmd+=readonly_mount(path,sha,target)
    return cmd+['--entrypoint','python',IMAGE,'-B','/fixture/native_futures_threshold_probe.py','--receipt','/fixture/'+proof_name,
                '--one','/input/1m.feather','--funding','/input/funding.json','--funding-sha',fund['sha256'],'--metadata','/input/metadata.json','--tiers','/input/tiers.json']


def run_container(cmd,fixture,cid_name):
    try:proc=subprocess.run(cmd,capture_output=True,timeout=120,check=False)
    finally:
        cidfile=fixture/cid_name
        if cidfile.is_file():
            cid=cidfile.read_text().strip()
            if not re.fullmatch('[0-9a-f]{64}',cid):raise ValueError('invalid own container id')
            if subprocess.run(['docker','inspect',cid],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False).returncode==0:
                subprocess.run(['docker','stop','--time','5',cid],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if subprocess.run(['docker','inspect',cid],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False).returncode==0:
                    raise RuntimeError('own test container remained after stop')
    if proc.returncode:raise RuntimeError('native execution failed: return code '+str(proc.returncode))

def validate_result(result: dict[str, Any], item: dict[str, Any], period: str) -> None:
    if (result.get('schema') != 'c11-native-freqai-causal-proof-v1' or result.get('synthetic') is not False
        or result.get('pair') != item['pair'] or result.get('period') != period
        or result.get('source_sha') != {tf:item['frames'][tf]['sha256'] for tf in TIMEFRAMES}
        or result.get('native_model') != 'LightGBMRegressor' or result.get('native_walk_forward_windows') != 2
        or result.get('out_of_sample_rows') != 2880 or not 2736 <= result.get('valid_predictions', -1) <= 2880
        or any(result.get(k) is not True for k in ('feature_suffix_mutation_pass','label_gap_and_risk_pass','panel_late_observation_held'))
        or result.get('actual_c11_wallet_evaluation') is not False or result.get('net_return_claim') is not False):
        raise ValueError('native result custody mismatch')


def execute(plan: dict[str, Any], output: Path, scratch: Path, metadata:Path|None=None, tiers:Path|None=None) -> None:
    # Never runs unless called explicitly. Only private compact receipt retained.
    if output.exists() or not scratch.is_dir() or not output.parent.is_dir():
        raise ValueError('existing output or absent assigned external scratch')
    source_dir = Path(__file__).resolve().parent
    if (metadata is None)!=(tiers is None):raise ValueError('both exact futures metadata inputs required')
    threshold=metadata is not None
    if threshold:
        from native_futures_threshold_probe import META_SHA,TIER_SHA
        verify(metadata,META_SHA);verify(tiers,TIER_SHA);verify(source_dir/'native_futures_threshold_probe.py',THRESHOLD_PIN)
    for name, sha in CODE_PINS.items():
        verify(source_dir/name, sha)
    if subprocess.run(['docker','image','inspect',IMAGE],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False).returncode:
        raise ValueError('exact local image unavailable; no pull')
    results = []
    for item in plan['pairs']:
        with tempfile.TemporaryDirectory(prefix='native-freqai-',dir=scratch) as raw:
            fixture = Path(raw)
            if ',' in raw:
                raise ValueError('mount delimiter')
            for name, sha in CODE_PINS.items():
                shutil.copyfile(verify(source_dir/name,sha),fixture/name)
            run_container(command(item,plan['period'],fixture),fixture,'.own-container-id')
            receipts = list(fixture.glob('c11-causal-raw-*-receipt.json'))
            if len(receipts)!=1:
                raise ValueError('expected unique native proof')
            result = json.loads(receipts[0].read_bytes());validate_result(result,item,plan['period'])
            row={'receipt_sha256':digest(receipts[0]),'result':result}
            if threshold:
                shutil.copyfile(verify(source_dir/'native_futures_threshold_probe.py',THRESHOLD_PIN),fixture/'native_futures_threshold_probe.py')
                run_container(threshold_command(item,fixture,receipts[0].name,metadata,tiers),fixture,'.hyperopt-container-id')
                h=fixture/'native-public-futures-hyperopt-receipt.json';value=json.loads(h.read_bytes())
                if (value.get('schema')!='native-public-futures-hyperopt-threshold-proof-v1' or value.get('pair')!=item['pair'] or value.get('period')!=plan['period'] or len(value.get('native_epochs',[]))!=3 or value.get('funding_source_sha256')!=item['funding']['sha256'] or value.get('actual_c11_wallet_evaluation') is not False or value.get('net_return_claim') is not False):raise ValueError('hyperopt proof custody mismatch')
                row['threshold_receipt_sha256']=digest(h);row['threshold_result']=value
            results.append(row)
        # Temporary scripts, predictions and model files removed here before next pair.
    payload = {'schema':'native-public-multisymbol-proof-v1','plan_sha256':hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
               'image':IMAGE,'period':plan['period'],'results':results,'actual_c11_wallet_evaluation':False,
               'native_futures_hyperopt_executed':threshold,'net_return_claim':False}
    with output.open('x') as f:
        os.fchmod(f.fileno(),0o600);json.dump(payload,f,sort_keys=True,separators=(',',':'));f.flush();os.fsync(f.fileno())


def main():
    p=argparse.ArgumentParser();p.add_argument('--source-receipt',type=Path,required=True);p.add_argument('--sha',required=True)
    p.add_argument('--symbols',nargs='+',default=DEFAULT_SYMBOLS);p.add_argument('--period',default='20261103-20261105')
    p.add_argument('--execute',action='store_true');p.add_argument('--scratch',type=Path);p.add_argument('--output',type=Path);p.add_argument('--metadata',type=Path);p.add_argument('--tiers',type=Path)
    a=p.parse_args();plan=prepare(a.source_receipt,a.sha,tuple(a.symbols),a.period)
    if a.execute:
        if a.scratch is None or a.output is None: p.error('assigned external scratch and output required')
        execute(plan,a.output,a.scratch,a.metadata,a.tiers)
    else:
        print(json.dumps({'pairs':[x['symbol'] for x in plan['pairs']], 'period':plan['period'], 'source_receipt_sha':plan['source_receipt_sha'], 'image':IMAGE,'execution':False},sort_keys=True))
if __name__ == '__main__':main()
