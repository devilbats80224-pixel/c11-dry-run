"""Verify protected historical coverage while running current handoff cases fresh."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import sys

from c11_doc_fast_proof import (
    API, BUILD, REPO, REQ, SHA, WORKFLOW, gh, need, parse_checkout_sha,
    review_remote_base, run,
)
from c11_hist_replay_change_audit import checkout, describe

PARTS=('cached-blank','pinned-remote-stale','auto-stale','prepared-return',
       'early-roster-return','mixed-blank','mixed-unusable','warm-terminal-gap')
ENTRY=('nov_sixteen_day_native_primary','nov_modeled_nw5_sweep','test_nov_modeled_route_trace',
       'october_full_primary_native','test_october_full_primary_native')
INPUTS=('hosted_worker/run-nov-sixteen-day-primary.sh',
        'hosted_worker/run-nov-sixteen-day-modeled-routes.sh','hosted_worker/run-october-primary-day-zero.sh',
        'hosted_worker/stage.py','hosted_worker/build_prepared_checkpoint.py',
        'hosted_worker/fixtures/jct-reviewed-prefix.json','hosted_worker/verify_prepared_reproduction.py')
ALLOWED=frozenset('hosted_worker/source/c11_owned_modules/'+p+'.py' for p in (
    'history_startup_receipt','one_shot','release_stage','standing_launch_wire',
    'standing_release_gate','standing_release_receipt'))
MARKERS=('C11_NOV16_INDEPENDENT_TRACE_COUNTS','C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED')
OCT='C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS'
FRESH_ANCHOR='1743a8b34a8fa17eae4edce44d74833968067b01'
FRESH_RUN=47457836669


def checked_rows(log, part):
    for name in MARKERS:
        rows=re.findall(r'(?m)^\S+ '+name+r' (\{[^\n]+\})\s*$',log)
        need(len(rows)==1 and json.loads(rows[0])['partition']==part,'ARCHIVE_PARTITION_PROOF_MISSING')


def checked_october(log):
    rows=re.findall(r'(?m)^\S+ '+OCT+r' (\{[^\n]+\}) (\d+)\s*$',log)
    need(len(rows)==1 and 0<int(rows[0][1])<=1503,'ARCHIVE_OCTOBER_PROOF_MISSING')


def verify_scope(base,exact):
    def show(sha,name):
        return run('git','show',f'{sha}:{name}')
    for name in INPUTS:
        need(show(base,name)==show(exact,name),'ARCHIVE_TEST_OR_INPUT_CHANGED')
    backup=show(base,'hosted_worker/fetch_release_fixture.py')
    current=show(exact,'hosted_worker/fetch_release_fixture.py')
    extra=b"                                            'c11-full-official-history-v1.tar.gz',\n"
    need(backup==current or (current.count(extra)==1 and backup==current.replace(extra,b'')),
         'ARCHIVE_FETCH_VALIDATION_CHANGED')
    name='hosted_worker/run-github-replay.sh'
    def recipe(value):
        chunk=value.split(b'    mkdir -p "$artifact"\n')[1].split(b'else\n    # The envelope')[0]
        pins=tuple(line for line in value.splitlines() if line.startswith((b'base=',b'fixture_sha=',b'warm_sha=')))
        return pins,chunk
    need(recipe(show(base,name))==recipe(show(exact,name)),'ARCHIVE_IMAGE_RECIPE_CHANGED')
    changed=run('git','diff','--name-only','-z',base,exact,'--','hosted_worker/source',
                'native_ccxt_projection','native_history_scheduler').decode().split('\x00')[:-1]
    need(set(changed)<=ALLOWED,'ARCHIVE_RUNTIME_SCOPE_CHANGED')
    old,new=checkout(base),checkout(exact)
    for target in ENTRY:
        result=describe(old,new,target)
        need(not result['changed_direct_or_transitive_sources'],'ARCHIVE_REACHABLE_MODULE_CHANGED')
        for flag in result['unresolved']:
            need(flag.startswith('ambiguous:'),'ARCHIVE_IMPORT_NOT_CLOSED')
            module=flag.split(':',1)[1]
            before={p:v for p,v in old.items() if p.endswith('/'+module+'.py')}
            after={p:v for p,v in new.items() if p.endswith('/'+module+'.py')}
            need(len(before)>1 and before==after,'ARCHIVE_MODULE_RESOLUTION_CHANGED')


def prior_jobs(proof):
    prior=proof['baseline_run']
    attempt=proof['baseline_attempt']
    raw=gh(f'actions/runs/{prior}/attempts/{attempt}/jobs?per_page=100')
    need(len(raw['jobs'])==raw['total_count']<=100,'ARCHIVE_JOB_INVENTORY_INVALID')
    def logs(name):
        rows=[j for j in raw['jobs'] if j.get('name')==f'C11 replay ({name})']
        need(len(rows)==1 and rows[0].get('status')=='completed'
             and rows[0].get('conclusion')=='success','ARCHIVE_BASELINE_RED')
        return run('gh','api','--allow-escape-sequences',
                   API+'/actions/jobs/'+str(rows[0]['id'])+'/logs').decode()
    def check(pair):
        part, name=pair
        checked_rows(logs(name),part)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check,enumerate(PARTS)))
    checked_october(logs('cached-stale'))


def anchor_through_protected_lineage(base, current_receipt):
    """Follow bounded first-parent merges back to fresh evidence; never use a cache as an anchor."""
    if base==FRESH_ANCHOR:
        need(current_receipt['baseline_run']==FRESH_RUN,'ARCHIVE_FRESH_ANCHOR_CHANGED')
        return current_receipt
    hops=run('git','rev-list','--first-parent','--ancestry-path',
             FRESH_ANCHOR+'..'+base).decode().splitlines()
    need(0<len(hops)<=12 and hops[0]==base,'ARCHIVE_LINEAGE_OUTSIDE_SUPPORTED_ANCHOR')
    for new,old in zip(hops,hops[1:]+[FRESH_ANCHOR],strict=True):
        need(run('git','rev-parse',new+'^1').decode().strip()==old,'ARCHIVE_LINEAGE_PARENT_CHANGED')
        prs=gh('commits/'+new+'/pulls?per_page=100')
        matches=[p for p in prs if p.get('merge_commit_sha')==new
                 and p.get('merged_at') and p.get('base',{}).get('ref')=='main'
                 and p.get('base',{}).get('repo',{}).get('full_name')==REPO]
        need(len(matches)==1,'ARCHIVE_LINEAGE_NOT_MERGED_MAIN')
        verify_scope(old,new)
    pr=gh('pulls/208')
    attempt=gh(f'actions/runs/{FRESH_RUN}')
    jobs=gh(f'actions/runs/{FRESH_RUN}/attempts/1/jobs?per_page=100')
    need(pr.get('merged') is True and pr.get('merge_commit_sha')==FRESH_ANCHOR
         and pr.get('base',{}).get('ref')=='main'
         and pr.get('base',{}).get('repo',{}).get('full_name')==REPO
         and attempt.get('event')=='pull_request' and attempt.get('path')==WORKFLOW
         and attempt.get('head_sha')==pr.get('head',{}).get('sha')
         and attempt.get('head_repository',{}).get('full_name')==REPO
         and attempt.get('repository',{}).get('full_name')==REPO
         and attempt.get('status')=='completed' and attempt.get('conclusion')=='success'
         and attempt.get('run_attempt')==1 and len(jobs['jobs'])==jobs['total_count']<=100,
         'ARCHIVE_FRESH_ANCHOR_RUN_NOT_TRUSTED')
    for name in (*REQ,BUILD):
        matches=[j for j in jobs['jobs'] if j.get('name')==name]
        need(len(matches)==1 and matches[0].get('status')=='completed'
             and matches[0].get('conclusion')=='success','ARCHIVE_FRESH_ANCHOR_CHECK_NOT_GREEN')
    build=next(j for j in jobs['jobs'] if j['name']==BUILD)
    log=run('gh','api','--allow-escape-sequences',API+'/actions/jobs/'+str(build['id'])+'/logs')
    tested=parse_checkout_sha(log.decode('utf-8'))
    test_tree=gh('git/commits/'+tested)
    need(test_tree.get('sha')==tested
         and pr['head']['sha'] in [p['sha'] for p in test_tree['parents']]
         and test_tree['tree']['sha']==gh('git/commits/'+FRESH_ANCHOR)['tree']['sha'],
         'ARCHIVE_FRESH_ANCHOR_TREE_MISMATCH')
    return {'baseline_run':FRESH_RUN,'baseline_attempt':1}


def main():
    try:
        exact=sys.argv[1]
        need(SHA.fullmatch(exact) and run('git','rev-parse','HEAD').decode().strip()==exact,
             'ARCHIVE_BAD_CANDIDATE')
        current=os.environ.get('GITHUB_EVENT_NAME')=='pull_request'
        parents=run('git','rev-list','--parents','-n','1',exact).decode().split()
        if current:
            need(os.environ.get('GITHUB_SHA')==exact and os.environ.get('GITHUB_BASE_REF')=='main'
                 and os.environ.get('GITHUB_REPOSITORY')==REPO and len(parents)==3,'ARCHIVE_NOT_EXACT_PR')
            base=parents[1]
        else:
            base=sys.argv[2]
        need(SHA.fullmatch(base) is not None,'ARCHIVE_BAD_BASE')
        verify_scope(base,exact)
        proof=review_remote_base(base)
        anchor=anchor_through_protected_lineage(base,proof)
        prior_jobs(anchor)
        need(gh('branches/main')['commit']['sha']==base,'ARCHIVE_PROTECTED_BASE_MOVED')
        if current:
            with open(os.environ['GITHUB_OUTPUT'],'a',encoding='ascii') as f:
                f.write(f'archived_sha={exact}\n')
        print('C11_PROTECTED_ARCHIVE_EVIDENCE_REBOUND',exact,anchor['baseline_run'])
    except (ValueError,OSError,KeyError,IndexError,TypeError) as error:
        print('C11_NO_VALID_ARCHIVE_RECEIPTS',error,file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
