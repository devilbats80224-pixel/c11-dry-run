"""Hosted workflow binding for the exact A1 fresh-full archival route."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import re
from subprocess import SubprocessError
import sys

from c11_doc_fast_proof import API, BUILD, REPO, WORKFLOW, gh, parse_checkout_sha, run
from c11_fresh_full_contract import (
    BuildBinding, CASE_FILES, INPUT_PINS, IID, SHA40, SHA64, approved_a1_graph,
    canon, need, run_receipt, verify_complete, verified_frozen_input,
)

BUILDER = 'C11_FRESH_FULL_BUILDER_V1 '
SEED = 'C11_FRESH_FULL_FROZEN_INPUTS_V1 '
MATRIX = 'C11_FRESH_FULL_MATRIX_BINDING_V1 '
PASS = 'C11_FRESH_FULL_AUTHENTIC_HISTORY_V1 '
SEED_JOB = 'C11 exact frozen-history input fanout'
STAMP = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z ')


def stdout(log):
    # Unstamped lookalikes, GitHub command lines and unrelated log prefixes
    # cannot supply authentic stdout to the marker parser.
    return '\n'.join(x[m.end():] for x in log.splitlines() if (m := STAMP.match(x)))


def marker(log, prefix):
    rows = [l[len(prefix):] for l in stdout(log).splitlines() if l.startswith(prefix)]
    need(len(rows)==1 and len(rows[0])<=4096,'C11_FRESH_FULL_ACTION_MARKER_NOT_UNIQUE')
    return json.loads(rows[0])


def emit(prefix,value):
    print(prefix+canon(value).decode(),flush=True)


def exact_job(jobs,name,run_id,attempt,read,head,exact):
    found=[j for j in jobs if j.get('name')==name]
    need(len(found)==1,'C11_FRESH_FULL_REQUIRED_JOB_INVENTORY')
    j=found[0]
    need(type(j['id']) is int and j['id']>0 and j['run_id']==run_id and j['run_attempt']==attempt
         and j['status']=='completed' and j['conclusion']=='success'
         and j['head_sha']==head,'C11_FRESH_FULL_REQUIRED_JOB_NOT_PROVED')
    log=read(j['id'])
    need(parse_checkout_sha(log)==exact,'C11_FRESH_FULL_JOB_CHECKOUT_MISMATCH')
    return j['id'],log


def verify_actions(*,binding,head,status='in_progress',api=gh,read=None):
    b=binding.checked()
    need(type(head) is str and SHA40.fullmatch(head) and status in ('in_progress','completed'),
         'C11_FRESH_FULL_RUN_SCOPE')
    at=api(f'actions/runs/{binding.run}/attempts/{binding.attempt}')
    need(at.get('id')==binding.run and at.get('run_attempt')==binding.attempt
         and at.get('event')=='pull_request' and at.get('path')==WORKFLOW
         and at.get('repository',{}).get('full_name')==REPO
         and at.get('head_repository',{}).get('full_name')==REPO
         and at.get('head_sha')==head and at.get('status')==status
         and ((status=='completed' and at.get('conclusion')=='success')
              or (status=='in_progress' and at.get('conclusion') is None)),
         'C11_FRESH_FULL_RUN_SCOPE')
    c=api(f'git/commits/{binding.merge}')
    need(c.get('sha')==binding.merge and c.get('tree',{}).get('sha')==binding.tree
         and [p['sha'] for p in c.get('parents',[]) ]==[binding.base,head],
         'C11_FRESH_FULL_TESTED_TREE_MISMATCH')
    listed=api(f'actions/runs/{binding.run}/attempts/{binding.attempt}/jobs?per_page=100')
    jobs=listed['jobs']
    need(len(jobs)==listed['total_count']<=100 and len({j['id'] for j in jobs})==len(jobs),
         'C11_FRESH_FULL_JOB_INVENTORY')
    read=read or (lambda i: run('gh','api','--allow-escape-sequences',API+f'/actions/jobs/{i}/logs').decode())
    one=lambda name:exact_job(jobs,name,binding.run,binding.attempt,read,head,binding.merge)
    builder_id,build_log=one(BUILD); seed_id,seed_log=one(SEED_JOB)
    need(marker(build_log,BUILDER)=={k:b[k] for k in ('merge','tree','image','launch_manifest')},
         'C11_FRESH_FULL_BUILDER_OUTPUT_MISMATCH')
    need(marker(seed_log,SEED)=={'merge':binding.merge,'run':binding.run,'attempt':binding.attempt,'pins':INPUT_PINS},
         'C11_FRESH_FULL_FROZEN_SOURCE_MISMATCH')

    def part(case):
        job,log=one(f'C11 replay ({case})')
        need(marker(log,MATRIX)=={'case':case,'build':b},'C11_FRESH_FULL_MATRIX_IDENTITY_MISMATCH')
        raw=stdout(log)
        return case,job,raw,run_receipt(raw,case,binding)

    with ThreadPoolExecutor(max_workers=4) as pool:
        parts=list(pool.map(part,CASE_FILES))
    need(len({builder_id,seed_id,*(p[1] for p in parts)})==len(CASE_FILES)+2,
         'C11_FRESH_FULL_JOB_ID_OVERLAP')
    digest=verify_complete(binding,{case:log for case,_,log,_ in parts},[receipt for _,_,_,receipt in parts])
    return {'build':b,'digest':digest,'builder_job':builder_id,'preseed_job':seed_id,
            'history_jobs':{case:job for case,job,_,_ in parts}}


def identity():
    exact=os.environ['GITHUB_SHA']
    parents=run('git','show','-s','--format=%P',exact).decode().split()
    need(len(parents)==2 and all(SHA40.fullmatch(x) for x in parents),
         'C11_FRESH_FULL_CHECKOUT_DEPTH_OR_PARENT_SCOPE')
    parent,head=parents
    tree=run('git','show','-s','--format=%T',exact).decode().strip()
    need(run('git','rev-parse','HEAD').decode().strip()==exact and SHA40.fullmatch(tree),'C11_FRESH_FULL_LOCAL_CHECKOUT')
    return exact,parent,head,tree


def staged_binding(snapshot_env):
    exact,base,head,tree=identity()
    manifest=os.environ[snapshot_env].split(':')
    need(len(manifest)==2 and manifest[0]==exact and SHA64.fullmatch(manifest[1]),'C11_FRESH_FULL_BUILD_MANIFEST')
    return BuildBinding(exact,tree,base,int(os.environ['GITHUB_RUN_ID']),int(os.environ['GITHUB_RUN_ATTEMPT']),
                        os.environ['C11_BUILDER_IMAGE'],manifest[1],os.environ['C11_FRESH_FULL_GRAPH']),head


def main():
    mode=sys.argv[1]
    if mode=='seed':
        import fetch_release_fixture as fetch
        exact,_,_,_=identity(); root=Path(sys.argv[2])
        root.mkdir(mode=0o700)
        need('C11_FRESH_FULL_PRESEED' not in os.environ,'C11_FRESH_FULL_PRESEED_RECURSION')
        for name,pin in INPUT_PINS.items():
            need(fetch.fetch(fetch.ROOT+name,pin,root/name)==0,'C11_FRESH_FULL_SEALED_TRANSFER_REFUSED')
            verified_frozen_input(root,name)
        emit(SEED,{'merge':exact,'run':int(os.environ['GITHUB_RUN_ID']),
                   'attempt':int(os.environ['GITHUB_RUN_ATTEMPT']),'pins':INPUT_PINS})
    elif mode=='builder':
        exact,_,_,tree=identity()
        root=Path(sys.argv[2]); image=(root/'image.iid').read_text().strip()
        with (root/'SHA256SUMS').open('rb') as f:
            from hashlib import file_digest
            manifest=file_digest(f,'sha256').hexdigest()
        need(IID.fullmatch(image) and (root/'source.sha').read_text().strip()==exact,
             'C11_FRESH_FULL_WRONG_IMAGE')
        emit(BUILDER,{'merge':exact,'tree':tree,'image':image,'launch_manifest':manifest})
    elif mode=='matrix':
        case=sys.argv[2]; b,_=staged_binding('C11_LAUNCH_SNAPSHOT')
        need(case in CASE_FILES,'C11_FRESH_FULL_WRONG_CASE')
        root=Path(os.environ['C11_FRESH_FULL_PRESEED'])
        for name in CASE_FILES[case]:verified_frozen_input(root,name)
        emit(MATRIX,{'case':case,'build':b.checked()})
    elif mode=='verify':
        b,head=staged_binding('C11_FRESH_FULL_PROOF_SNAPSHOT')
        need(approved_a1_graph(b.base,b.merge)==b.graph,'C11_FRESH_FULL_GRAPH_CHANGED')
        emit(PASS,verify_actions(binding=b,head=head))
    else:raise ValueError('C11_FRESH_FULL_BAD_COMMAND')


if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError,IndexError,SyntaxError,SubprocessError) as err:
        print(str(err) if re.fullmatch(r'C11_[A-Z0-9_]+',str(err)) else
              'C11_FRESH_FULL_ACTIONS_OR_INPUT_REFUSED',file=sys.stderr)
        raise SystemExit(1)
