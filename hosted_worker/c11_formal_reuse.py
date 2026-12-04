"""Authenticated prior proof for untouched C11 executable trees."""
import json
import os
import re
import subprocess
import sys

from c11_doc_fast_proof import REPO, SHA, gh, need, prove, run

SAVED_JOBS = ('C11 packaged ARM64 Worker regression suite',
              'Diff every row against independently frozen reference')


def check_old_cases(jobs, cases):
    need(len(cases)==len(set(cases)) and {'package-entry','warm'}<=set(cases),
         'FORMAL_CASE_LIST_NOT_CLOSED')
    names = SAVED_JOBS + tuple(f'C11 replay ({case})' for case in cases)
    for name in names:
        found = [j for j in jobs if j.get('name') == name]
        need(len(found)==1 and found[0].get('status')=='completed'
             and found[0].get('conclusion')=='success','FORMAL_FRESH_BASELINE_CASES_MISSING')


def gate_mode(exact, reused, plan_result, built_result, outcomes, smoke='success'):
    need(SHA.fullmatch(exact) is not None and plan_result=='success' and built_result=='success',
         'FORMAL_FRESH_SOURCE_UNVERIFIED')
    if reused:
        need(reused==exact and outcomes==('skipped',)*3 and smoke=='success',
             'FORMAL_SNAPSHOT_BINDING_MISMATCH')
        return 'verified-snapshot'
    need(outcomes==('success',)*3,'FORMAL_FRESH_CASES_FAILED')
    return 'fresh'


def plan(exact):
    need(os.environ.get('GITHUB_REPOSITORY')==REPO and os.environ.get('GITHUB_EVENT_NAME')=='pull_request'
         and os.environ.get('GITHUB_BASE_REF')=='main','FORMAL_NOT_PROTECTED_MAIN_PR')
    need(SHA.fullmatch(exact) and exact==os.environ.get('GITHUB_SHA'),'FORMAL_BAD_CANDIDATE')
    parents=run('git','rev-list','--parents','-n','1',exact).decode('ascii').split()
    need(len(parents)==3 and parents[0]==exact,'FORMAL_NOT_SYNTHETIC_MERGE')
    base=parents[1]
    receipt=prove(base,exact)
    wf=run('git','show',base+':.github/workflows/c11-ci.yml').decode()
    rows=re.findall(r'(?m)^ +case: \[([^\n]+)\]$',wf)
    need(len(rows)==1,'FORMAL_CASE_LIST_NOT_CLOSED')
    cases=tuple(x.strip() for x in rows[0].split(','))
    path=f"actions/runs/{receipt['baseline_run']}/attempts/{receipt['baseline_attempt']}/jobs?per_page=100"
    page=gh(path)
    need(len(page['jobs'])==page['total_count']<=100,'FORMAL_CASE_LIST_INCOMPLETE')
    check_old_cases(page['jobs'],cases)
    # Only independently fresh evidence seeds reuse, never another skip.
    need(gh('branches/main')['commit']['sha']==base,'FORMAL_BASE_MOVED')
    return receipt | {'independent_fresh_cases':len(cases)+len(SAVED_JOBS)}


def main():
    if len(sys.argv)!=3:
        raise SystemExit(64)
    exact=sys.argv[2]
    if sys.argv[1]=='plan':
        try:
            proof=plan(exact)
        except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError,IndexError) as error:
            cause=str(error)
            if not cause.startswith('C11_DOC_FAST_'):
                cause=type(error).__name__
            print(f'C11_FORMAL_FRESH_REQUIRED {cause}')
            return
        print(json.dumps(proof,sort_keys=True))
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:
            out.write('reused='+exact+'\n')
    elif sys.argv[1]=='gate':
        mode=gate_mode(exact,os.environ['REUSE_SHA'],os.environ['PLAN_RESULT'],
                       os.environ['BUILD_RESULT'],
                       tuple(os.environ[k] for k in ('CASE_RESULT','PACKAGED_RESULT','NOVEMBER_RESULT')),
                       os.environ['SMOKE_RESULT'])
        print('C11_FORMAL_GATE '+mode+' '+exact)
    else:
        raise SystemExit(64)


if __name__=='__main__':
    main()
