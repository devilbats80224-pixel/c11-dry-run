"""Test-only November balanced partition plan, replay, and exact trace comparison."""
import argparse
from collections import Counter
import gzip
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import sys
import tarfile

from nov_sixteen_day_source_reader import manifest, partition_owner

N = 8
KEYS = 45860
SOURCE_SHA = 'eaf1da04a47e5c5bacaedd3139edf92d6596c5e343e20510ad3ced6709058156'
OI_SHA = 'ff32571e1e02867e1ebe5d0dec6f5b424621146d1b9154e6b156932dbf1eb42e'
SOURCE = {'manifest.json', *(f'day{i:02d}/prototype.jsonl.gz' for i in range(1,17))}
OI = {'manifest.json','issues.json', *(f'day{i:02d}.json.gz' for i in range(1,17))}
ROUTES = ('c11_primary', 'c11_nw5', 'c11_supplement')


def extract(archive, expected_sha, expected_names, dest):
    with archive.open('rb') as f:
        if file_digest(f,'sha256').hexdigest() != expected_sha:
            raise ValueError('ARCHIVE_PIN_MISMATCH')
        f.seek(0)
        with tarfile.open(fileobj=f, mode='r') as tar:
            members = tar.getmembers()
            if (len(members) != len(expected_names) or {m.name for m in members} != expected_names
                    or any(not m.isfile() or not 0 < m.size < 12_000_000 for m in members)):
                raise ValueError('ARCHIVE_LAYOUT_MISMATCH')
            for m in members:
                p = dest/m.name
                p.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as stream, p.open('xb') as out:
                    shutil.copyfileobj(stream,out)
                p.chmod(0o444)


def make_plan(source):
    doc = manifest(source)
    bars, candidates = Counter(), Counter()
    expected = set()
    for entry in doc['days']:
        file = source/entry['relative_path']
        with file.open('rb') as f:
            if file_digest(f, 'sha256').hexdigest() != entry['gzip_sha256']:
                raise ValueError('INPUT_SHARD_DIGEST')
            f.seek(0)
            with gzip.open(f,'rb') as stream:
                next(stream)
                for line in stream:
                    row = json.loads(line)
                    if 'close_clock' in row:
                        for s in row['modeled_oi']:
                            k=(row['close_clock'],s)
                            if k in expected:
                                raise ValueError('DUPLICATE_SOURCE_KEY')
                            expected.add(k)
                            candidates[s] += 1
                    else:
                        bars[row['symbol']] += 1
    if (len(expected) != KEYS or not candidates.keys() <= bars.keys() or
            sum(bars.values()) != sum(d['rows'] for d in doc['days'])):
        raise ValueError('SOURCE_CANDIDATE_OR_MINUTE_COVERAGE')
    old, balanced = [[] for _ in range(N)], [[] for _ in range(N)]
    weights = Counter()
    for s in bars:
        old[partition_owner(s,N)].append(s)
        weights[s] = bars[s] + 40*candidates[s]
    loads = [0]*N
    for s in sorted(bars, key=lambda s:(-weights[s],s)):
        j=min(range(N), key=lambda i:(loads[i],i))
        balanced[j].append(s)
        loads[j] += weights[s]
    def plan(groups):
        if len([s for g in groups for s in g]) != len(bars) or {s for g in groups for s in g} != bars.keys():
            raise ValueError('INVALID_PLAN_COVERAGE')
        return [sorted(g) for g in groups]
    return {'old':plan(old), 'balanced':plan(balanced), 'expected':sorted(expected)}


def compare(plan_dir, input_dir):
    plan=json.loads((plan_dir/'plan.json').read_bytes())
    expected={(e,s,r) for e,s in plan['expected'] for r in ROUTES}
    def collect(mode):
        rows={}
        seconds=[]
        for part in range(N):
            folder=input_dir/f'nov-pair-{part}'/mode
            seconds.append(float((folder/'seconds.txt').read_text()))
            symbols=set(plan[mode][part])
            for filename in ('primary.jsonl','modeled.jsonl'):
                with (folder/filename).open() as f:
                    for line in f:
                        row=json.loads(line)
                        k=(row['bar_E'],row['symbol'],row['route'])
                        if k not in expected or k in rows or k[1] not in symbols:
                            raise ValueError(f'UNEXPECTED_OR_DUPLICATE_TRACE_KEY {mode} {part} {k}')
                        rows[k]=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        if rows.keys()!=expected:
            raise ValueError(f'TRACE_COVERAGE_MISMATCH {mode} missing={len(expected-rows.keys())}')
        return rows,seconds
    old,a=collect('old')
    balanced,b=collect('balanced')
    for k in sorted(expected):
        if old[k]!=balanced[k]:
            raise ValueError(f'FIRST_TRACE_DIFFERENCE {k}')
    print(f'Exact equality: {len(expected):,} trace rows (all fields), {KEYS:,} candidates, all 16 days')
    print(f'Original maximum per-group replay: {max(a):.1f}s; balanced: {max(b):.1f}s')
    print(f'Original per-group: {a}; balanced: {b}')
    print('Paired compute timing only; excludes runner wait, fixture/image transfer and artifact upload.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('prepare','primary','modeled','compare'))
    parser.add_argument('root',type=Path)
    parser.add_argument('parameter')
    parser.add_argument('part',type=int,nargs='?')
    a=parser.parse_args()
    root=a.root
    if a.mode=='prepare':
        output=Path(a.parameter)
        extract(root/'source.tar',SOURCE_SHA,SOURCE,output/'source')
        extract(root/'oi.tar',OI_SHA,OI,output/'oi')
        (output/'plan.json').write_text(json.dumps(make_plan(output/'source')))
    elif a.mode=='compare':
        compare(root,Path(a.parameter))
    else:
        if a.parameter not in ('old','balanced') or a.part not in range(N):
            raise ValueError('GROUP_SCOPE')
        plan=json.loads((root/'plan.json').read_text())
        symbols=frozenset(plan['balanced'][a.part]) if a.parameter=='balanced' else None
        # Use the same explicit packaged import roots and user-site dependencies as required CI.
        sys.path[:0]=['/opt/c11_owned_modules','/opt/c11_worker','/opt/c11_worker/ports',
                      '/opt/c11_worker/strategy']
        if a.mode=='primary':
            from nov_sixteen_day_native_primary import run
            run(root/'source',Path('/out/primary.jsonl'),partition_index=a.part,
                partition_count=N,partition_symbols=symbols)
        else:
            from nov_modeled_nw5_sweep import run
            from nov_no_shift_oi_selector import MANIFEST_PIN
            run(root/'source',root/'oi',MANIFEST_PIN,Path('/out/modeled.jsonl'),a.part,N,
                partition_symbols=symbols)


if __name__=='__main__':
    main()
