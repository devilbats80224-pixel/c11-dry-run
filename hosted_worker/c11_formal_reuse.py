"""Authenticated prior proof for untouched C11 executable trees."""
import json
import os
import re
import subprocess
import sys

from c11_doc_fast_proof import BUILD, DOC, REPO, SHA, gh, need, review_remote_base, run

SAVED_JOBS = (BUILD,)
SPLIT_PACKAGED = 'C11 packaged Worker proof'


# This single standalone fixture is run by fresh portable CI against its
# pinned Freqtrade image, and is not a packaged Worker or archive input.
PORTABLE_ONLY = b'release_regressions/public_freqtrade_replay.py'


# Pure Mac control-plane files, not mounted by any market/Worker fixture.
# Shared relays, Docker checkers, strategy, data, workflow, and build inputs
# deliberately do not qualify. Existing production pin and case proofs still
# have to be found on protected main, and current Mac/Worker entry tests rerun.
MAC_ONLY = frozenset((
    b'release_regressions/mac_protected_issuer_entry.py',
    b'release_regressions/mac_release_issuance.py',
    b'release_regressions/test_mac_protected_issuer_entry.py',
    b'release_regressions/test_mac_release_issuance.py',
))


# These are host-only comparison / Docker CLI planning files, not installed
# into the Worker. The exact current PR always runs that planner's own tests
# in macos-native-signature and a new sealed Worker startup before reuse.
DOCKER_HOST_ONLY = frozenset((
    b'release_regressions/paper_docker_handoff.py',
    b'release_regressions/test_paper_docker_handoff.py',
))


def compare_replay_scope(changes):
    notes = [p for flag,p in changes if flag==b'A' and DOC.fullmatch(p)]
    need(len(notes)==1 and len(set(changes))==len(changes),'FORMAL_SCOPE_NOT_CLOSED')
    other=[(flag,path) for flag,path in changes if path!=notes[0]]
    normal=other in ([],[(b'M',PORTABLE_ONLY)])
    mac_only=bool(other) and all(flag==b'M' and path in MAC_ONLY for flag,path in other)
    docker_host_only=bool(other) and all(flag==b'M' and path in DOCKER_HOST_ONLY for flag,path in other)
    need(normal or mac_only or docker_host_only,'FORMAL_SCOPE_NOT_CLOSED')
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


class SnapshotRequired(ValueError):
    """This unchanged scope may not silently fall back to an expensive run."""


def approved_snapshot_or_stop(prove):
    try:
        return prove()
    except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError,IndexError) as error:
        reason=str(error).splitlines()[0] if str(error) else ''
        if not re.fullmatch(r'C11_DOC_FAST_[A-Z0-9_]+',reason):
            reason=type(error).__name__
        raise SnapshotRequired(reason) from None


def plan(exact):
    need(os.environ.get('GITHUB_REPOSITORY')==REPO and os.environ.get('GITHUB_EVENT_NAME')=='pull_request'
         and os.environ.get('GITHUB_BASE_REF')=='main','FORMAL_NOT_PROTECTED_MAIN_PR')
    need(SHA.fullmatch(exact) and exact==os.environ.get('GITHUB_SHA'),'FORMAL_BAD_CANDIDATE')
    parents=run('git','rev-list','--parents','-n','1',exact).decode('ascii').split()
    need(len(parents)==3 and parents[0]==exact,'FORMAL_NOT_SYNTHETIC_MERGE')
    base=parents[1]
    scope=git_scope(base,exact)
    # A byte-identical runtime gets either genuine archived proof or an
    # actionable hold. Never silently kick off its old long tests.
    return approved_snapshot_or_stop(lambda: prove_snapshot(base,exact,scope))


def fresh_anchor(base):
    """Walk only strictly eligible snapshot hops on the protected main line."""
    trace=run('git','rev-list','--first-parent',base).decode('ascii').splitlines()
    need(len(trace)>=2 and trace[0]==base and len(set(trace))==len(trace)
         and all(SHA.fullmatch(commit) for commit in trace),'FORMAL_FRESH_ANCESTRY_UNPROVED')
    for skipped,(tip,parent) in enumerate(zip(trace,trace[1:])):
        try:
            git_scope(parent,tip)
        except ValueError as error:
            if str(error)!='C11_DOC_FAST_FORMAL_SCOPE_NOT_CLOSED':
                raise
            return tip,skipped
    need(False,'FORMAL_NO_FRESH_ANCHOR')


def prove_snapshot(base,exact,scope):
    protected_tip=review_remote_base(base)
    anchor,skipped=fresh_anchor(base)
    receipt=protected_tip if anchor==base else review_remote_base(anchor,protected_tip=base)
    wf=run('git','show',anchor+':.github/workflows/c11-ci.yml').decode()
    rows=re.findall(r'(?m)^ +case: \[([^\n]+)\]$',wf)
    need(len(rows)==1,'FORMAL_CASE_LIST_NOT_CLOSED')
    cases=tuple(x.strip() for x in rows[0].split(','))
    path=f"actions/runs/{receipt['baseline_run']}/attempts/{receipt['baseline_attempt']}/jobs?per_page=100"
    page=gh(path)
    need(len(page['jobs'])==page['total_count']<=100,'FORMAL_CASE_LIST_INCOMPLETE')
    check_old_cases(page['jobs'],cases)
    packaged_name=SPLIT_PACKAGED if '\n  packaged-proof:\n' in wf else BUILD
    packaged=[j for j in page['jobs'] if j.get('name')==packaged_name]
    need(len(packaged)==1 and packaged[0].get('status')=='completed'
         and packaged[0].get('conclusion')=='success','FORMAL_FRESH_PACKAGED_SUITE_MISSING')
    raw=run('gh','api','--allow-escape-sequences',
            f'repos/{REPO}/actions/jobs/{packaged[0]["id"]}/logs').decode()
    # The protected base uses the combined builder; its original full suite
    # must have actually reached its last native case. Snapshot-only builds do
    # not seed evidence for the next PR.
    need(re.search(r'(?m)^\S+ +C11_KAVA_RECENT_GAP_AND_ORIGINAL_LISTING_PROOF\s*$',raw)
         is not None,'FORMAL_BASE_COMBINED_SUITE_NOT_FRESH')
    # Only independently fresh evidence seeds reuse, never another skip.
    need(gh('branches/main')['commit']['sha']==base,'FORMAL_BASE_MOVED')
    return receipt | scope | {'candidate':exact, 'activation_authorized':False,
                              'current_protected_base':base, 'verified_snapshot_hops':skipped,
                              'independent_fresh_cases':len(cases)+len(SAVED_JOBS)}


def main():
    if len(sys.argv)!=3:
        raise SystemExit(64)
    exact=sys.argv[2]
    if sys.argv[1]=='plan':
        try:
            proof=plan(exact)
        except SnapshotRequired as error:
            message=('### Required strategy snapshot is unavailable\n'
                'Step: independently verify the protected, complete original Worker results.\n'
                'Expected: one unchanged scope and an authentic passing baseline.\n'
                f'Actual / first confirmed cause: {error}. No repeated strategy tests started.\n')
            print(message,end='')
            summary=os.environ.get('GITHUB_STEP_SUMMARY')
            if summary:
                with open(summary,'a',encoding='utf-8') as stream:
                    stream.write(message)
            raise SystemExit(1) from None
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
