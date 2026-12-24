"""Inert full-history CI contract; requires independently bound builder and job custody."""
from ast import literal_eval
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

OCT_MARKER = 'C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS '
PRIMARY_MARKER = 'C11_NOV16_INDEPENDENT_TRACE_COUNTS '
MODELED_MARKER = 'C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED '
PARTS = ('cached-blank', 'pinned-remote-stale', 'auto-stale', 'prepared-return',
         'early-roster-return', 'mixed-blank', 'mixed-unusable', 'warm-terminal-gap')
OCT_CASE = 'cached-stale'
INPUT_PINS = {
    'c11-october-primary-day-00-v1.tar': 'a15d6d940fadda4aa06bb65904256c97fdd84aa7debbfb25a4711eec26e4fe9c',
    'c11-nov-16-source-shards-v1.tar': 'eaf1da04a47e5c5bacaedd3139edf92d6596c5e343e20510ad3ced6709058156',
    'c11-nov-16-original-oi-inputs-v1.tar': 'ff32571e1e02867e1ebe5d0dec6f5b424621146d1b9154e6b156932dbf1eb42e',
}
CASE_FILES = {OCT_CASE: (next(iter(INPUT_PINS)),), **{x: tuple(INPUT_PINS)[1:] for x in PARTS}}
SHA40 = re.compile(r'[0-9a-f]{40}\Z')
SHA64 = re.compile(r'[0-9a-f]{64}\Z')
IID = re.compile(r'sha256:[0-9a-f]{64}\Z')


def need(ok, code):
    if not ok:
        raise ValueError(code)


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def verified_frozen_input(directory, name, destination=None):
    """Verify one local seed, or copy its pinned open FD into an exclusive destination."""
    need(type(name) is str and name in INPUT_PINS, 'C11_FRESH_FULL_UNKNOWN_FIXTURE')
    need(isinstance(directory, Path) and directory.is_absolute() and directory.resolve() == directory,
         'C11_FRESH_FULL_BAD_PRESEED_DIRECTORY')
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        owner = os.fstat(fd)
        need(os.path.samestat(owner, directory.lstat()) and owner.st_uid == os.getuid()
             and not owner.st_mode & 0o022, 'C11_FRESH_FULL_PRESEED_DIRECTORY_DRIFT')
        out = None
        created = None
        try:
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                                  dir_fd=fd), 'rb') as stream:
                before = os.fstat(stream.fileno())
                need(stat.S_ISREG(before.st_mode) and before.st_uid == owner.st_uid
                     and before.st_nlink == 1 and not before.st_mode & 0o022
                     and 0 < before.st_size <= 200_000_000, 'C11_FRESH_FULL_BAD_PRESEED_FILE')
                if destination is not None:
                    need(isinstance(destination, Path) and destination.is_absolute()
                         and destination.parent.resolve() == destination.parent,
                         'C11_FRESH_FULL_BAD_SCRATCH_DESTINATION')
                    out = os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                            os.O_NOFOLLOW | os.O_CLOEXEC, 0o600), 'wb')
                    created = os.fstat(out.fileno())
                value = sha256()
                count = 0
                for block in iter(lambda: stream.read(1_048_576), b''):
                    count += len(block)
                    need(count <= before.st_size, 'C11_FRESH_FULL_PRESEED_FILE_DRIFT')
                    value.update(block)
                    if out is not None:
                        out.write(block)
                after = os.fstat(stream.fileno())
                same = os.stat(name, dir_fd=fd, follow_symlinks=False)
                pin = lambda x: (x.st_dev, x.st_ino, x.st_size, x.st_mtime_ns, x.st_ctime_ns, x.st_mode)
                need(count == before.st_size and pin(before) == pin(after) == pin(same)
                     and os.path.samestat(owner, directory.lstat()), 'C11_FRESH_FULL_PRESEED_FILE_DRIFT')
                need(value.hexdigest() == INPUT_PINS[name], 'C11_FRESH_FULL_PRESEED_DIGEST_MISMATCH')
                if out is not None:
                    out.flush()
                    os.fchmod(out.fileno(), 0o444)
                    os.fsync(out.fileno())
                    need(os.path.samestat(created,destination.lstat()), 'C11_FRESH_FULL_SCRATCH_REPLACED')
            return destination if destination is not None else directory / name
        except BaseException:
            if created is not None:
                try:
                    if os.path.samestat(created,destination.lstat()):
                        destination.unlink()
                except FileNotFoundError:
                    pass
            raise
        finally:
            if out is not None:
                out.close()
    finally:
        os.close(fd)


@dataclass(frozen=True)
class BuildBinding:
    merge: str
    tree: str
    base: str
    run: int
    attempt: int
    image: str
    launch_manifest: str
    graph: str

    def checked(self):
        need(all(type(s) is str and SHA40.fullmatch(s) for s in (self.merge, self.tree, self.base))
             and all(type(s) is int and s > 0 for s in (self.run,self.attempt))
             and type(self.image) is str and IID.fullmatch(self.image)
             and all(type(s) is str and SHA64.fullmatch(s) for s in (self.launch_manifest,self.graph)),
             'C11_FRESH_FULL_WRONG_BUILD_BINDING')
        return vars(self).copy()


def unique_line(log, marker):
    rows = [line[len(marker):] for line in log.splitlines() if line.startswith(marker)]
    need(len(rows) == 1 and len(rows[0]) <= 65_536, 'C11_FRESH_FULL_REQUIRED_MARKER_NOT_UNIQUE')
    return rows[0]


def run_receipt(log, case, binding):
    """Build only from successful exact runner output; job provenance is separately required."""
    need(type(binding) is BuildBinding and case in CASE_FILES and type(log) is str,
         'C11_FRESH_FULL_BAD_CASE')
    row = {'schema':'C11_FRESH_FULL_CASE_V1','case':case,'build':binding.checked(),
           'pins':{name: INPUT_PINS[name] for name in CASE_FILES[case]}}
    if case == OCT_CASE:
        line = unique_line(log,OCT_MARKER)
        values, callbacks = line.rsplit(' ',1)
        counts = literal_eval(values)
        need(type(counts) is dict and all(type(k) is str and type(n) is int and n >= 0 for k,n in counts.items())
             and counts.get('NOT_DUE') == 3024 and sum(counts.values()) == 4527
             and callbacks.isascii() and callbacks.isdecimal() and 0 < int(callbacks) <= 1503,
             'C11_FRESH_FULL_OCTOBER_COUNTS')
        row['october'] = {'readback_sha':sha256(line.encode()).hexdigest(),'rows':4527,'callbacks':int(callbacks)}
    else:
        part = PARTS.index(case)
        a = json.loads(unique_line(log,PRIMARY_MARKER)); b = json.loads(unique_line(log,MODELED_MARKER))
        need(type(a['partition']) is int and a['partition'] == part and type(a['partitions']) is int
             and a['partitions'] == 8 and type(b['partition']) is int and b['partition'] == part
             and all(type(x) is int and x > 0 for x in (a['expected_keys'],a['expected_due'],
                     a['counts']['actual_callbacks'],b['keys'],b['rows']))
             and a['counts']['actual_callbacks'] <= a['expected_due'] <= a['expected_keys']
             and a['counts']['NOT_DUE'] == a['expected_keys'] - a['expected_due']
             and b['rows'] == 2*b['keys'] and all(type(x['trace_sha256']) is str and SHA64.fullmatch(x['trace_sha256']) for x in (a,b)),
             'C11_FRESH_FULL_NOVEMBER_PARTITION_MISMATCH')
        row.update(partition=part, primary=a['trace_sha256'], modeled=b['trace_sha256'])
    return row


def verify_complete(binding, logs, receipts):
    """Exact nine successful named jobs' authentic marker logs go in; reject synthetic absence.

    Caller must fetch/validate GitHub run/attempt, builder identity and successful jobs
    by the protected workflow, not accept PR text, uploaded filenames, or self-attested IDs.
    """
    expected = binding.checked()
    need(type(logs) is dict and set(logs) == set(CASE_FILES) and type(receipts) is list
         and len(receipts) == len(CASE_FILES), 'C11_FRESH_FULL_INCOMPLETE_INVENTORY')
    seen = set()
    for row in receipts:
        need(type(row) is dict and type(row.get('case')) is str and row['case'] in CASE_FILES
             and row['case'] not in seen and row.get('build') == expected,
             'C11_FRESH_FULL_WRONG_OR_DUPLICATE_RECEIPT')
        case = row['case']
        need(row == run_receipt(logs[case],case,binding), 'C11_FRESH_FULL_MARKER_RECEIPT_MISMATCH')
        seen.add(case)
    need(seen == set(CASE_FILES), 'C11_FRESH_FULL_INCOMPLETE_INVENTORY')
    return sha256(canon(sorted(receipts,key=lambda row:row['case']))).hexdigest()


A1_DIAGNOSTIC_BASE = 'ec214f7fe433c74c680ee2fdd5895427ca827db7'
A1_DIAGNOSTIC_SCOPE = {
    'hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py': (
        '524f9947dac5a4c3bdf818be47e127448c5c7dc8b9f805753e554820c4f020e6',
        'eb2077bfc5e5121c1b66b3d24a9224efcd912b6e12ebde65a7250785f5a5ceed'),
    'hosted_worker/source/c11_owned_modules/retained_diagnostic.py': (
        'f22ca2c684aced72f355aded00e4bcf9b158c6c78e4d2c9bd3929d33d2455a50',
        'd5ce2f383576d10c49327604ea98ae48146a4cfaf50de015cee3c07b5baad867'),
    'hosted_worker/source/c11_worker/causal_exit_basis.py': (
        '8893cc610b8bff44d79b5059144be63a1e3755d502308ac090cc681d59e7e335',
        '139ca97af8af712297c7dfdfbdf21977e1a135b30609cae4e808916369949981'),
    'hosted_worker/source/c11_worker/native_worker.py': (
        'f314ade99e8e6d00fcb5f5ce920d986bffdc51c1c92bb915f23bd30fc2fca7a7',
        'cf3c390241715e6c011c830382ab3b39a4c79ada4ecdcb7b065ad85d862d3023'),
    'hosted_worker/source/c11_worker/ports/c11_native_paper_runner.py': (
        '8314e0e28df9c7d784b48d6516d3f79f8e93fd0e2314161400384a6591808ce2',
        'b5fdc8db65418b3fc4cd5990e2f992ebd208b1b9ad80f88ba27eae95e46f068d'),
}


# Exact reviewed native-entry refusal diagnostics only. The changed receipt
# and strategy module are reachable from frozen history, so this is a
# mandatory fresh-full build, not a historical evidence reuse exception.
NATIVE_ENTRY_DIAGNOSTIC_BASE = '1b175b13f3e48b0af29310aa08dd934006e8a89f'
NATIVE_ENTRY_DIAGNOSTIC_SCOPE = {
    'hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py': (
        'eb2077bfc5e5121c1b66b3d24a9224efcd912b6e12ebde65a7250785f5a5ceed',
        'c52cbe8e49bdde36a31b3c2cbf2863f34e267b9dd4d092cd8a06bbc1720130bd'),
    'hosted_worker/source/c11_worker/native_worker.py': (
        'cf3c390241715e6c011c830382ab3b39a4c79ada4ecdcb7b065ad85d862d3023',
        'fa80760e48c66edb81d0a4fe11ca7d601ddc8138d746ebb349d9f8e61f2f9bc4'),
    'hosted_worker/source/c11_worker/ports/c11_native_paper_runner.py': (
        'b5fdc8db65418b3fc4cd5990e2f992ebd208b1b9ad80f88ba27eae95e46f068d',
        'e3627b6f2a347fe3d86b64ae6abb1fcc8e3a73ec90e753603076f1c8faf06ad8'),
    'hosted_worker/source/c11_worker/ports/c11_paper_exchange.py': (
        '77c1018c90985d196de5121de7a104702e1b4cf80a024e28a80e054e7dda47c2',
        '50b199159c3c2cc36e692551a22837400d2a8d0486903709c9b12705d4b653b7'),
    'hosted_worker/source/c11_worker/strategy/C11NativePaperCandidate.py': (
        'd16230faafa558d59746e017a58c4208c80888648ded7932826e5aa6470c4981',
        '4ab0c1835fa7cfe2ea0b4db91f07d7a217112dc3e7d4e114221414552f475ec0'),
    'hosted_worker/test_paper_entry_slippage.py': (
        'a609e9cc018e587318d889876ace9dc7fb8962194c78ffa9bf2770b9276f7a2b',
        '5cce12bf39994e7cd78a109ea392888cd65c22a6aadc8792717d97c430ac706a'),
}
NATIVE_ENTRY_DIAGNOSTIC_CONTRACT_FILES = frozenset((
    'hosted_worker/c11_fresh_full_contract.py',
    'hosted_worker/c11_archival_reuse.py',
    'hosted_worker/test_c11_fresh_full_contract.py',
))
NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD = 'docs/version-records/a1-native-entry-refusal-detail.md'
NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD_SHA = '5bc95da1d96145f4145595b2e93ec241d8d2009aac451ca39fe88948c8064729'
# Exact independently reviewed incumbent-detail diagnostics and additive
# mandatory packaged fixture. Not compatible with historical reuse.
INCUMBENT_DETAIL_BASE='b8ad0dbc63eccf431c832a8a122d215b55859802'
INCUMBENT_DETAIL_SCOPE={
    'hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py':(
        'c52cbe8e49bdde36a31b3c2cbf2863f34e267b9dd4d092cd8a06bbc1720130bd',
        'ecb5c68e3bb0e2bb1e8331904da7f4a2046607ea1bbfe63841cda2c115a579cb'),
    'hosted_worker/source/c11_worker/runtime_facts.py':(
        '21d42e35d10ca04f4c93676fb8ed41fe0e05909b11313242627c661e9b4b7c49',
        '8245a8e31247561d12c054a07ec5bea31d86509bee4fe40d0c0bed9af5b5a88a'),
    'hosted_worker/source/c11_worker/standalone_policy.py':(
        '38b3080c11b6a6811ea04eaefad43be004ee4f183d5ae4e98576833695093791',
        '1a7bd11441ec082575a8048da7987789c88dd393302389ee2072ebe11d324765'),
    'hosted_worker/run-github-replay.sh':(
        '4701665a09df06a8a91711e675bb073bc9b12e9d35d728065fd8a5091b8bcb6d',
        'd468a59bc0dda2e0a5d7a411979fb998d7e994acc53accaee0e323e0cd090dec'),
    'hosted_worker/test_incumbent_position_detail.py':(
        None,'460e6c213d6b7e930fb63e970e66a59b39c87cf91cc494764ce9b4691823ded4'),
    'docs/version-records/a1-incumbent-position-detail.md':(
        None,'acccec6093d209b662e5064b78e77eca70c9ba92608251cf5f80a396ad14ffd8'),
}
INCUMBENT_DETAIL_CONTRACT_FILES=frozenset(('hosted_worker/c11_fresh_full_contract.py',
                                           'hosted_worker/test_c11_fresh_full_contract.py'))
FRESH_FULL_BASES = (INCUMBENT_DETAIL_BASE,NATIVE_ENTRY_DIAGNOSTIC_BASE,A1_DIAGNOSTIC_BASE)


def approved_incumbent_detail_graph(base,exact):
    from c11_archival_reuse import ENTRY,INPUTS,checkout,describe,run
    need(base==INCUMBENT_DETAIL_BASE and type(exact) is str and SHA40.fullmatch(exact),
         'C11_FRESH_FULL_INCUMBENT_PROTECTED_BASE_MISMATCH')
    show=lambda revision,path:run('git','show',revision+':'+path)
    changed=set(run('git','diff','--name-only','-z',base,exact).decode().split('\0')[:-1])
    need(changed==set(INCUMBENT_DETAIL_SCOPE)|INCUMBENT_DETAIL_CONTRACT_FILES,
         'C11_FRESH_FULL_INCUMBENT_CHANGED_PATHS_MISMATCH')
    for path,(old_sha,new_sha) in INCUMBENT_DETAIL_SCOPE.items():
        if old_sha is None:
            need(not run('git','ls-tree',base,'--',path),'C11_FRESH_FULL_INCUMBENT_LEAF_DIGEST_MISMATCH')
        else:need(sha256(show(base,path)).hexdigest()==old_sha,'C11_FRESH_FULL_INCUMBENT_LEAF_DIGEST_MISMATCH')
        need(sha256(show(exact,path)).hexdigest()==new_sha,'C11_FRESH_FULL_INCUMBENT_LEAF_DIGEST_MISMATCH')
    need(all(show(base,p)==show(exact,p) for p in INPUTS+('hosted_worker/fetch_release_fixture.py',)),
         'C11_FRESH_FULL_INCUMBENT_FIXTURE_CHANGED')
    old,new=checkout(base),checkout(exact)
    leaf='hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py'
    expected={root:{leaf} if root!='test_nov_modeled_route_trace' else set() for root in ENTRY}
    graph={}
    for root in ENTRY:
        result=describe(old,new,root)
        need(set(result['changed_direct_or_transitive_sources'])==expected[root],
             'C11_FRESH_FULL_INCUMBENT_REACHABLE_SOURCE_MISMATCH')
        unresolved=[]
        for flag in result['unresolved']:
            need(flag.startswith('ambiguous:'),'C11_FRESH_FULL_GRAPH_OPEN')
            module=flag.split(':',1)[1]
            a={p:v for p,v in old.items() if p.endswith('/'+module+'.py')}
            b={p:v for p,v in new.items() if p.endswith('/'+module+'.py')}
            need(len(a)>1 and a==b,'C11_FRESH_FULL_GRAPH_RESOLUTION_CHANGED')
            unresolved.append(flag)
        graph[root]={'changed':sorted(expected[root]),'unchanged_ambiguous':sorted(unresolved)}
    return sha256(canon(graph)).hexdigest()


def approved_native_entry_diagnostic_graph(base, exact):
    from c11_archival_reuse import ENTRY, INPUTS, checkout, describe, run
    need(base == NATIVE_ENTRY_DIAGNOSTIC_BASE and type(exact) is str and SHA40.fullmatch(exact),
         'C11_FRESH_FULL_PROTECTED_BASE_MISMATCH')
    show = lambda revision,path: run('git','show',revision+':'+path)
    changed = set(run('git','diff','--name-only','-z',base,exact).decode().split('\0')[:-1])
    need(changed == (set(NATIVE_ENTRY_DIAGNOSTIC_SCOPE) | NATIVE_ENTRY_DIAGNOSTIC_CONTRACT_FILES
                     | {NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD}),
         'C11_FRESH_FULL_NATIVE_DETAIL_CHANGED_PATHS_MISMATCH')
    need(sha256(show(exact,NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD)).hexdigest()
         == NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD_SHA, 'C11_FRESH_FULL_NATIVE_DETAIL_VERSION_RECORD_MISMATCH')
    need(all(tuple(sha256(show(rev,p)).hexdigest() for rev in (base,exact))
             == NATIVE_ENTRY_DIAGNOSTIC_SCOPE[p] for p in NATIVE_ENTRY_DIAGNOSTIC_SCOPE),
         'C11_FRESH_FULL_NATIVE_DETAIL_LEAF_DIGEST_MISMATCH')
    need(all(show(base,p)==show(exact,p) for p in INPUTS + (
        'hosted_worker/run-github-replay.sh','hosted_worker/fetch_release_fixture.py')),
        'C11_FRESH_FULL_FIXTURE_OR_RUNNER_CHANGED')
    old,new=checkout(base),checkout(exact)
    leaves={'hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py',
            'hosted_worker/source/c11_worker/strategy/C11NativePaperCandidate.py'}
    expected={root: leaves if root!='test_nov_modeled_route_trace' else set() for root in ENTRY}
    graph={}
    for root in ENTRY:
        result=describe(old,new,root)
        need(set(result['changed_direct_or_transitive_sources'])==expected[root],
             'C11_FRESH_FULL_REACHABLE_SOURCE_MISMATCH')
        unresolved=[]
        for flag in result['unresolved']:
            need(flag.startswith('ambiguous:'),'C11_FRESH_FULL_GRAPH_OPEN')
            module=flag.split(':',1)[1]
            a={p:v for p,v in old.items() if p.endswith('/'+module+'.py')}
            b={p:v for p,v in new.items() if p.endswith('/'+module+'.py')}
            need(len(a)>1 and a==b,'C11_FRESH_FULL_GRAPH_RESOLUTION_CHANGED')
            unresolved.append(flag)
        graph[root]={'changed':sorted(expected[root]),'unchanged_ambiguous':sorted(unresolved)}
    return sha256(canon(graph)).hexdigest()


def approved_a1_graph(base, exact):
    """Reviewed source leaf tuples, never permission for arbitrary historical code."""
    if base == INCUMBENT_DETAIL_BASE:
        return approved_incumbent_detail_graph(base,exact)
    if base == NATIVE_ENTRY_DIAGNOSTIC_BASE:
        return approved_native_entry_diagnostic_graph(base, exact)
    from c11_archival_reuse import ENTRY, INPUTS, checkout, describe, run
    need(base == A1_DIAGNOSTIC_BASE and type(exact) is str and SHA40.fullmatch(exact),
         'C11_FRESH_FULL_PROTECTED_BASE_MISMATCH')
    show = lambda revision,path: run('git','show',revision+':'+path)
    changed = run('git','diff','--name-only','-z',base,exact,'--','hosted_worker/source',
                  'native_ccxt_projection','native_history_scheduler').decode().split('\0')[:-1]
    need(set(changed) == set(A1_DIAGNOSTIC_SCOPE), 'C11_FRESH_FULL_SOURCE_LEAF_SET_MISMATCH')
    need(all(tuple(sha256(show(rev,p)).hexdigest() for rev in (base,exact)) == A1_DIAGNOSTIC_SCOPE[p]
             for p in changed), 'C11_FRESH_FULL_SOURCE_LEAF_DIGEST_MISMATCH')
    need(all(show(base,p) == show(exact,p) for p in INPUTS + (
        'hosted_worker/run-github-replay.sh',
    )), 'C11_FRESH_FULL_FIXTURE_OR_RUNNER_CHANGED')
    fetch = 'hosted_worker/fetch_release_fixture.py'
    before, after = show(base,fetch),show(exact,fetch)
    anchor=b'    if url not in REVIEWED or re.fullmatch'
    need(before==after or (before.count(anchor)==1 and after==before.replace(anchor, FETCH_PRESEED_HOOK+anchor)),
         'C11_FRESH_FULL_FIXTURE_OR_RUNNER_CHANGED')
    old,new = checkout(base),checkout(exact)
    receipt = 'hosted_worker/source/c11_owned_modules/entry_verdict_receipt.py'
    holding = 'hosted_worker/source/c11_worker/causal_exit_basis.py'
    expected = {
        'nov_sixteen_day_native_primary': {receipt},
        'nov_modeled_nw5_sweep': {receipt,holding},
        'test_nov_modeled_route_trace': set(),
        'october_full_primary_native': {receipt},
        'test_october_full_primary_native': {receipt},
    }
    graph={}
    for root in ENTRY:
        result=describe(old,new,root)
        leaves=set(result['changed_direct_or_transitive_sources'])
        need(leaves==expected[root],'C11_FRESH_FULL_REACHABLE_SOURCE_MISMATCH')
        unresolved=[]
        for flag in result['unresolved']:
            need(flag.startswith('ambiguous:'),'C11_FRESH_FULL_GRAPH_OPEN')
            module=flag.split(':',1)[1]
            a={p:v for p,v in old.items() if p.endswith('/'+module+'.py')}
            b={p:v for p,v in new.items() if p.endswith('/'+module+'.py')}
            need(len(a)>1 and a==b,'C11_FRESH_FULL_GRAPH_RESOLUTION_CHANGED')
            unresolved.append(flag)
        graph[root]={'changed':sorted(leaves),'unchanged_ambiguous':sorted(unresolved)}
    return sha256(canon(graph)).hexdigest()


# The only authorized fetch difference: exact workflow-only preseed ownership; no added URL.
FETCH_PRESEED_HOOK = b'''    import os
    seed = os.environ.get('C11_FRESH_FULL_PRESEED')
    name = url.removeprefix(ROOT)
    if seed is not None and name in (
            'c11-october-primary-day-00-v1.tar', 'c11-nov-16-source-shards-v1.tar',
            'c11-nov-16-original-oi-inputs-v1.tar'):
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from c11_fresh_full_contract import INPUT_PINS, verified_frozen_input
            if url != ROOT+name or INPUT_PINS.get(name) != pin:
                raise ValueError('C11_FRESH_FULL_FIXTURE_PIN_MISMATCH')
            verified_frozen_input(Path(seed), name, target.absolute())
            print('C11_FRESH_FULL_PRESEED_VERIFIED', name, flush=True)
            return 0
        except (OSError, ValueError):
            print('C11_FRESH_FULL_PRESEED_REFUSED', name, file=sys.stderr)
            return 1
'''
