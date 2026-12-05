"""Authenticated prior proof for untouched C11 executable trees."""
import json
import os
import re
import subprocess
import sys

from c11_doc_fast_proof import BUILD, DOC, REPO, SHA, gh, need, review_remote_base, run

SAVED_JOBS = (BUILD,)


# This single standalone fixture is run by fresh portable CI against its
# pinned Freqtrade image, and is not a packaged Worker or archive input.
PORTABLE_ONLY = b'release_regressions/public_freqtrade_replay.py'


def compare_replay_scope(changes):
    notes = [p for flag,p in changes if flag==b'A' and DOC.fullmatch(p)]
    need(len(notes)==1 and len(changes) in (1,2),'FORMAL_SCOPE_NOT_CLOSED')
    for flag,path in changes:
        need((flag,path) in ((b'A',notes[0]),(b'M',PORTABLE_ONLY)),
             'FORMAL_SCOPE_NOT_CLOSED')
    need(len(set(changes))==len(changes),'FORMAL_SCOPE_NOT_CLOSED')
    return notes[0]


def git_scope(base, exact):
    raw=run('git','diff','--name-status','-z','--no-renames',base,exact,'--')
    rows=raw.split(b'\0')[:-1]
    need(len(rows)%2==0,'FORMAL_SCOPE_NOT_CLOSED')
    changes=list(zip(rows[::2],rows[1::2]))
    note=compare_replay_scope(changes)
    for flag,path in changes:
        for revision in ((exact,) if flag==b'A' else (base,exact)):
            row=run('git','ls-tree','-z',revision,'--',path.decode('ascii'))
            need(row.startswith(b'100644 blob '),'FORMAL_SCOPE_MODE_CHANGED')
    run(sys.executable,'-I','-B','release_regressions/check_version_record.py',base,exact)
    return {'changed_note':note.decode('ascii'),
            'fresh_portable_fixture':(b'M',PORTABLE_ONLY) in changes}


def check_old_cases(jobs, cases):
    need(len(cases)==len(set(cases)) and {'package-entry','warm'}<=set(cases),
         'FORMAL_CASE_LIST_NOT_CLOSED')
    names = SAVED_JOBS + tuple(f'C11 replay ({case})' for case in cases)
    for name in names:
        found = [j for j in jobs if j.get('name') == name]
        need(len(found)==1 and found[0].get('status')=='completed'
             and found[0].get('conclusion')=='success','FORMAL_FRESH_BASELINE_CASES_MISSING')


def gate_mode(exact, reused, plan_result, built_result, outcomes, smoke):
    need(SHA.fullmatch(exact) is not None and plan_result=='success' and built_result=='success',
         'FORMAL_FRESH_SOURCE_UNVERIFIED')
    if reused:
        need(reused==exact and outcomes==('skipped',) and smoke==exact,
             'FORMAL_SNAPSHOT_BINDING_MISMATCH')
        return 'verified-snapshot'
    need(outcomes==('success',),'FORMAL_FRESH_CASES_FAILED')
    return 'fresh'


def first_parent(revision):
    result=run('git','rev-list','--parents','-n','1',revision).decode('ascii').split()
    need(2<=len(result)<=3 and result[0]==revision and SHA.fullmatch(result[1]),
         'FORMAL_PROTECTED_PARENT_INVALID')
    return result[1]


def find_fresh_baseline(tip, *, review, is_fresh, parent, prove_unchanged, max_hops=3):
    """Only cross authenticated protected merges, checking each diff, never net diff."""
    current=tip
    for hop in range(max_hops+1):
        receipt=review(current,tip)
        if is_fresh(receipt):
            return receipt,hop
        if hop<max_hops:
            earlier=parent(current)
            prove_unchanged(earlier,current)
            current=earlier
    need(False,'FORMAL_LINEAGE_NO_FRESH_PROOF')


def has_independent_fresh_cases(receipt, cases):
    path=f"actions/runs/{receipt['baseline_run']}/attempts/{receipt['baseline_attempt']}/jobs?per_page=100"
    page=gh(path)
    need(len(page['jobs'])==page['total_count']<=100,'FORMAL_CASE_LIST_INCOMPLETE')
    try:
        check_old_cases(page['jobs'],cases)
    except ValueError as reason:
        if str(reason)!='C11_DOC_FAST_FORMAL_FRESH_BASELINE_CASES_MISSING':
            raise
        # An authenticated green required run may intentionally have reused.
        # Its own result never qualifies as independently fresh.
        return False
    builder=next(j for j in page['jobs'] if j['name']==BUILD)
    raw=run('gh','api','--allow-escape-sequences',
            f'repos/{REPO}/actions/jobs/{builder["id"]}/logs').decode()
    return re.search(r'(?m)^\S+ +C11_KAVA_RECENT_GAP_AND_ORIGINAL_LISTING_PROOF\s*$',raw) is not None


def plan(exact):
    need(os.environ.get('GITHUB_REPOSITORY')==REPO and os.environ.get('GITHUB_EVENT_NAME')=='pull_request'
         and os.environ.get('GITHUB_BASE_REF')=='main','FORMAL_NOT_PROTECTED_MAIN_PR')
    need(SHA.fullmatch(exact) and exact==os.environ.get('GITHUB_SHA'),'FORMAL_BAD_CANDIDATE')
    parents=run('git','rev-list','--parents','-n','1',exact).decode('ascii').split()
    need(len(parents)==3 and parents[0]==exact,'FORMAL_NOT_SYNTHETIC_MERGE')
    base=parents[1]
    scope=git_scope(base,exact)
    wf=run('git','show',base+':.github/workflows/c11-ci.yml').decode()
    rows=re.findall(r'(?m)^ +case: \[([^\n]+)\]$',wf)
    need(len(rows)==1,'FORMAL_CASE_LIST_NOT_CLOSED')
    cases=tuple(x.strip() for x in rows[0].split(','))
    receipt,hops=find_fresh_baseline(
        base,review=review_remote_base,is_fresh=lambda proof:has_independent_fresh_cases(proof,cases),
        parent=first_parent,prove_unchanged=git_scope)
    need(gh('branches/main')['commit']['sha']==base,'FORMAL_BASE_MOVED')
    return receipt | scope | {'candidate':exact, 'protected_tip':base,
                              'protected_reuse_hops':hops, 'activation_authorized':False,
                              'independent_fresh_cases':len(cases)+len(SAVED_JOBS)}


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
        need(exact==os.environ['BUILT_SHA'],'FORMAL_CURRENT_BUILD_SOURCE_CHANGED')
        mode=gate_mode(exact,os.environ['REUSE_SHA'],os.environ['PLAN_RESULT'],
                       os.environ['BUILD_RESULT'],(os.environ['CASE_RESULT'],),
                       os.environ['SMOKE_SHA'])
        print('C11_FORMAL_GATE '+mode+' '+exact)
    else:
        raise SystemExit(64)


if __name__=='__main__':
    main()
