"""Offline keyed comparison against an independently pinned frozen replay."""
import argparse
from collections import Counter
import gzip
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import sys
import time
from zipfile import ZipFile

from nov_partition_benchmark import KEYS, N, OI, OI_SHA, ROUTES, SOURCE, SOURCE_SHA, extract
from nov_sixteen_day_source_reader import manifest

ORIGIN_RUN = 47427110711
ORIGIN_HEAD = 'f1d3bc8b91bcaf60d154a62068c15499e4bf30c6'
# These pins come from independently verified completed run 47427110711 and
# saved bytes at commit 35ca99a, not from the candidate or adjacent manifest.
BASELINE_MANIFEST_SHA = 'efe3ff7b9be21fdc07f5b6fc11d9ead5e9bda73dac4966d20f00227ec3ddd78f'
BASELINE_TRACE_SHA = 'c79bc73ffd39ac3c84e1a9d6629624e4a413512bce0fb0d4b21ca02463155a51'
PACKAGE_RUN = 47406362246
PACKAGE_ID = 15880505823
PACKAGE_ZIP = '8b731774fb6995a1c715cac160e8e6a93fc46536f859ee86f5a647e4b56de59c'
IMAGE_ID = 'sha256:909798769dc65b9e605d4905db1bb5d765d609d53b571d9a1933d8cb21cda0f9'
PERIOD = {
    'tz': 'Asia/Taipei', 'start': '2026-11-01T00:00:00+08:00',
    'stop_exclusive': '2026-11-17T00:00:00+08:00',
    'clocks': 4608, 'candidates': KEYS, 'routes': list(ROUTES),
    'authority': 'historical modeled-roster replay; not a wallet or production order',
}
ROW_FILES = ('primary.jsonl', 'modeled.jsonl')
CANDIDATE_PARTITIONS = 10
HEX = re.compile(r'^[a-f0-9]{64}$')


def packed(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def digest(path):
    with path.open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def key(row):
    return row['bar_E'], row['symbol'], row['route']


def key_hash(keys):
    return sha256(b''.join(packed(row) + b'\n' for row in sorted(keys))).hexdigest()


def read_trace(lines, rows, symbols=None, route_file=None):
    for line in lines:
        row = json.loads(line)
        k = key(row)
        if (type(k[0]) is not int or not isinstance(k[1], str) or not k[1]
                or k[2] not in ROUTES or k in rows
                or (symbols is not None and k[1] not in symbols)
                or (route_file is not None and (k[2]=='c11_primary') != (route_file=='primary.jsonl'))):
            raise ValueError(f'INVALID_OR_DUPLICATE_TRACE_KEY {k}')
        if row.get('actual_production_offer') not in (False, None) or row.get('historical_rank_receipt') not in (False, None):
            raise ValueError(f'TRACE_AUTHORITY {k}')
        rows[k] = row


def expected_keys(plan):
    keys = {(clock, symbol) for clock, symbol in plan['expected']}
    if len(keys) != len(plan['expected']) or len(keys) != KEYS:
        raise ValueError('SOURCE_CANDIDATE_COUNT')
    return {(clock, symbol, route) for clock, symbol in keys for route in ROUTES}


def diff(old, new, sample=15):
    missing, added = sorted(old.keys()-new.keys()), sorted(new.keys()-old.keys())
    changed = []
    for k in sorted(old.keys() & new.keys()):
        a, b = old[k], new[k]
        if packed(a) != packed(b):
            fields = sorted((a.keys() ^ b.keys()) | {f for f in a.keys() & b.keys() if packed(a[f]) != packed(b[f])})
            changed.append((k, fields))
    return {'old':len(old), 'new':len(new), 'missing':len(missing), 'added':len(added),
            'changed':len(changed), 'missing_keys':missing[:sample], 'added_keys':added[:sample],
            'changed_keys_and_fields':changed[:sample]}


def verify_reference(origin, snapshot, plan, *, source_sha, oi_sha, expected_strategy):
    if (sha256(packed(origin)+b'\n').hexdigest()!=BASELINE_MANIFEST_SHA
            or origin.get('snapshot_sha256')!=BASELINE_TRACE_SHA
            or origin.get('schema')!='C11_NOVEMBER_GOLDEN_V1' or origin.get('period')!=PERIOD
            or origin.get('independent_run')!=ORIGIN_RUN or origin.get('independent_head')!=ORIGIN_HEAD
            or origin.get('source_fixture_sha256')!=source_sha or origin.get('oi_fixture_sha256')!=oi_sha
            or origin.get('package_zip_sha256')!=expected_strategy
            or origin.get('expected_keys_sha256')!=key_hash(expected_keys(plan))
            or origin.get('snapshot_sha256')!=digest(snapshot)):
        raise ValueError('GOLDEN_REFERENCE_MISMATCH (pins, period, strategy or expected keys)')
    old = {}
    with gzip.open(snapshot,'rt',encoding='utf-8') as f:
        read_trace(f,old)
    if old.keys()!=expected_keys(plan):
        raise ValueError('GOLDEN_REFERENCE_COVERAGE')
    return old


def seal(directory, output):
    # Remote run and artifact IDs/digests were fetched read-only by the caller.
    # No candidate CI job can regenerate or replace its own golden reference.
    run = json.loads((directory/'run.json').read_bytes())
    if (run['id']!=ORIGIN_RUN or run['head_sha']!=ORIGIN_HEAD or run['status']!='completed'
            or run['conclusion']!='success' or run['run_attempt']!=1
            or run['path']!='.github/workflows/c11-replay-speed-benchmark.yml'):
        raise ValueError('UNTRUSTED_BASELINE_RUN')
    by_name={a['name']:a for a in json.loads((directory/'artifacts.json').read_bytes())['artifacts']}
    names={'nov-prepared-benchmark-input',*(f'nov-pair-{i}' for i in range(N))}
    if by_name.keys()!=names:
        raise ValueError('BASELINE_ARTIFACT_INVENTORY')
    provenance={}
    for name, artifact in by_name.items():
        h=artifact['digest'].removeprefix('sha256:')
        if (not HEX.fullmatch(h) or digest(directory/f'{name}.zip')!=h
                or artifact['workflow_run']['id']!=ORIGIN_RUN or artifact['workflow_run']['head_sha']!=ORIGIN_HEAD):
            raise ValueError('UNTRUSTED_BASELINE_ARTIFACT')
        provenance[name]={'id':artifact['id'],'sha256':h}
    with ZipFile(directory/'nov-prepared-benchmark-input.zip') as z:
        plan=json.loads(z.read('plan.json'))
    old,new={},{}
    for part in range(N):
        with ZipFile(directory/f'nov-pair-{part}.zip') as z:
            for mode, rows in (('old',old),('balanced',new)):
                symbols=set(plan[mode][part])
                for f in ROW_FILES:
                    read_trace(z.read(f'{mode}/{f}').splitlines(),rows,symbols,f)
    d=diff(old,new)
    if old.keys()!=expected_keys(plan) or any(d[x] for x in ('missing','added','changed')):
        raise ValueError(f'BASELINE_TRACE_MISMATCH {d}')
    output.mkdir(parents=True,exist_ok=True)
    dest=output/'november.jsonl.gz'
    with dest.open('xb') as raw, gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as stream:
        for k in sorted(old):
            stream.write(packed(old[k])+b'\n')
    rec=dict(schema='C11_NOVEMBER_GOLDEN_V1',period=PERIOD,
             independent_run=ORIGIN_RUN, independent_head=ORIGIN_HEAD, artifacts=provenance,
             source_fixture_sha256=SOURCE_SHA, oi_fixture_sha256=OI_SHA, package_run=PACKAGE_RUN,
             package_id=PACKAGE_ID, package_zip_sha256=PACKAGE_ZIP, image_id=IMAGE_ID,
             expected_keys_sha256=key_hash(expected_keys(plan)), snapshot_sha256=digest(dest))
    with (output/'manifest.json').open('xb') as f:
        f.write(packed(rec)+b'\n')
    print('C11_GOLDEN_SEALED',len(old),rec['snapshot_sha256'])


def prepare_candidate(archives, out):
    extract(archives/'source.tar',SOURCE_SHA,SOURCE,out/'source')
    extract(archives/'oi.tar',OI_SHA,OI,out/'oi')
    source=out/'source'
    doc=manifest(source)
    bars, closes, keys=Counter(), Counter(), set()
    for day in doc['days']:
        p=source/day['relative_path']
        if digest(p)!=day['gzip_sha256']:
            raise ValueError('INPUT_SHARD_DIGEST')
        with gzip.open(p,'rt',encoding='utf-8') as f:
            next(f)
            for line in f:
                r=json.loads(line)
                if 'close_clock' not in r:
                    bars[r['symbol']]+=1
                    continue
                for symbol in r['modeled_oi']:
                    k=(r['close_clock'],symbol)
                    if k in keys:
                        raise ValueError('DUPLICATE_SOURCE_KEY')
                    keys.add(k)
                    closes[symbol]+=1
    weights={s:bars[s]+40*closes[s] for s in bars}
    if not closes.keys() <= weights.keys() or len(keys)!=KEYS:
        raise ValueError('INVALID_CANDIDATE_INPUT_COVERAGE')
    bins=[[] for _ in range(CANDIDATE_PARTITIONS)]
    loads=[0]*CANDIDATE_PARTITIONS
    for s in sorted(weights,key=lambda s:(-weights[s],s)):
        place=min(range(CANDIDATE_PARTITIONS),key=lambda i:(loads[i],i))
        bins[place].append(s)
        loads[place]+=weights[s]
    if not all(bins) or sum(map(len,bins))!=len(weights):
        raise ValueError('CANDIDATE_SHARD_COVERAGE')
    (out/'plan.json').write_bytes(packed({'expected':sorted(keys),'balanced':bins}))


def run_candidate(root, lane, part):
    if not 0<=part<CANDIDATE_PARTITIONS:
        raise ValueError('SHARD_SCOPE')
    plan=json.loads((root/'plan.json').read_bytes())
    symbols=frozenset(plan['balanced'][part])
    sys.path[:0]=['/opt/c11_owned_modules','/opt/c11_worker','/opt/c11_worker/ports',
                  '/opt/c11_worker/strategy']
    if lane=='primary':
        from nov_sixteen_day_native_primary import run
        run(root/'source',Path('/out/primary.jsonl'),partition_index=part,
            partition_count=CANDIDATE_PARTITIONS,partition_symbols=symbols)
    else:
        from nov_modeled_nw5_sweep import run
        from nov_no_shift_oi_selector import MANIFEST_PIN
        if part == 0:
            from test_nov_no_shift_oi_selector import check
            check(root/'source', root/'oi')
        run(root/'source',root/'oi',MANIFEST_PIN,Path('/out/modeled.jsonl'),part,
            CANDIDATE_PARTITIONS,partition_symbols=symbols)


def check_current_shard(folder, part, plan, exact_sha, exact_image):
    if ((folder/'source.sha').read_text().strip() != exact_sha
            or (folder/'image.iid').read_text().strip() != exact_image):
        raise ValueError(f'C11_CURRENT_REPLAY_IMAGE_OR_SOURCE_MISMATCH {part}')
    logs = {lane: (folder/f'{lane}.log').read_text().splitlines() for lane in ('primary','modeled')}
    primary_prefix = 'C11_NOV16_PACKAGED_PRIMARY '
    primary = [json.loads(x[len(primary_prefix):]) for x in logs['primary'] if x.startswith(primary_prefix)]
    modeled = [json.loads(x) for x in logs['modeled'] if x.startswith('{"authority":')]
    if len(primary)!=1 or len(modeled)!=1:
        raise ValueError(f'C11_MISSING_EXACT_PACKAGED_RECEIPTS {part}')
    symbols = set(plan['balanced'][part])
    keys = [(clock,symbol) for clock,symbol in plan['expected'] if symbol in symbols]
    due = sum(clock % 900_000 == 0 for clock,_ in keys)
    p, m = primary[0], modeled[0]
    for receipt in (p,m):
        coverage = receipt['coverage']
        if (receipt['orders']!=0 or receipt['historical_rank_receipts']!=0
                or (coverage['clocks'], coverage['modeled_keys'], coverage['nw15_due'],
                    coverage['partition_index'], coverage['partition_count'])
                != (4608, len(keys), due, part, CANDIDATE_PARTITIONS)):
            raise ValueError(f'C11_EXACT_PACKAGED_RECEIPT_SCOPE {part}')
    if (p['counts'].get('actual_callbacks',0)<=0 or p['counts'].get('NOT_DUE')!=len(keys)-due
            or p['canonical_wide_bar_equivalence']!='NOT_ESTABLISHED'
            or m['authority']!='MODELED_ORIGINAL_ROSTER_NO_OPENMARKET_RECEIPT'
            or (part==0 and sum(line.startswith('C11_NOV16_ORIGINAL_OI_SELECTOR_SEAMS_UNKNOWN ')
                               for line in logs['modeled'])!=1)):
        raise ValueError(f'C11_EXACT_PACKAGED_RECEIPT_OUTCOME {part}')


def compare_runs(reference, production_plan, inputs, measured_from, exact_sha=None, exact_image=None):
    start=time.perf_counter()
    origin=json.loads((reference/'manifest.json').read_bytes())
    plan=json.loads((production_plan/'plan.json').read_bytes())
    frozen=verify_reference(origin,reference/'november.jsonl.gz',plan,
                            source_sha=SOURCE_SHA,oi_sha=OI_SHA,expected_strategy=PACKAGE_ZIP)
    new, runtimes={},[]
    for part in range(CANDIDATE_PARTITIONS):
        folder=inputs/f'nov-candidate-{part}'
        if exact_sha is not None:
            check_current_shard(folder, part, plan, exact_sha, exact_image)
        runtimes.append(round(float((folder/'seconds.txt').read_text()),3))
        for f in ROW_FILES:
            with (folder/f).open(encoding='utf-8') as lines:
                read_trace(lines,new,set(plan['balanced'][part]),f)
    result=diff(frozen,new)
    result.update(compare_seconds=round(time.perf_counter()-start,3),candidate_runtime_per_group=runtimes,
                  candidate_compute_critical_seconds=max(runtimes),wall_before_compare_seconds=round(time.time()-measured_from,3),
                  scope='November route replay only; no orders, wallet, or P&L')
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return any(result[k] for k in ('missing','added','changed'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='mode',required=True)
    s=sub.add_parser('seal')
    s.add_argument('inputs',type=Path)
    s.add_argument('output',type=Path)
    prep=sub.add_parser('prepare')
    prep.add_argument('archives',type=Path)
    prep.add_argument('output',type=Path)
    runner=sub.add_parser('run')
    runner.add_argument('root',type=Path)
    runner.add_argument('lane',choices=('primary','modeled'))
    runner.add_argument('part',type=int)
    c=sub.add_parser('compare')
    for f in ('reference','production_plan','inputs'):
        c.add_argument(f,type=Path)
    c.add_argument('measured_from',type=float)
    c.add_argument('--exact-sha')
    c.add_argument('--exact-image')
    a=p.parse_args()
    if a.mode=='seal':
        seal(a.inputs,a.output)
    elif a.mode=='prepare':
        prepare_candidate(a.archives,a.output)
    elif a.mode=='run':
        run_candidate(a.root,a.lane,a.part)
    else:
        sys.exit(compare_runs(a.reference,a.production_plan,a.inputs,a.measured_from,a.exact_sha,a.exact_image))
