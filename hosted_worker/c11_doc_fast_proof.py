"""Latest version-record-only validation with a real protected CI baseline.

Read-only proof producer. It does not post commit statuses, merge or stage a
release. A failed check, stale source, missing GitHub proof or any
non-document change is never a green cache result.
"""
from pathlib import Path
import json,re,subprocess,sys,time

REPO='devilbats80224-pixel/c11-dry-run'
API='repos/'+REPO
WORKFLOW='.github/workflows/c11-ci.yml'
REQ=('Portable checks (no full Worker replay)','ARM64 full C11 Worker replay')
BUILD='Build one disabled ARM64 C11 artifact'
SHA=re.compile('[a-f0-9]{40}')
DOC=re.compile(rb'docs/version-records/[a-z0-9][a-z0-9-]*\.md')
STAMP=r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z +'
ANSI=re.compile(r'\x1b\[[0-9;]*m')


def need(ok,reason):
    if not ok:
        raise ValueError('C11_DOC_FAST_'+reason)


def parse_checkout_sha(log):
    lines=ANSI.sub('',log).splitlines()
    cmds=[i for i,l in enumerate(lines)
          if re.fullmatch(STAMP+r'\[command\]/usr/bin/git log -1 --format=%H',l)]
    need(len(cmds)==1 and cmds[0]+1<len(lines),'EXACT_CHECKOUT_UNPROVED')
    result=re.fullmatch(STAMP+r'([a-f0-9]{40})',lines[cmds[0]+1])
    need(result is not None,'EXACT_CHECKOUT_UNPROVED')
    return result[1]


def verify_baseline(*,base,branch,pr,run,jobs,required,main_tree,tested_tree,protected_tip=None):
    need(branch.get('protected') is True and branch.get('commit',{}).get('sha')==(base if protected_tip is None else protected_tip),
         'CURRENT_PROTECTED_MAIN_REQUIRED')
    need(pr.get('merged') is True and pr.get('merge_commit_sha')==base
         and pr.get('base',{}).get('ref')=='main'
         and pr['base'].get('repo',{}).get('full_name')==REPO
         and pr.get('head',{}).get('repo',{}).get('full_name')==REPO,'BASELINE_MERGE_NOT_PROVED')
    need(run.get('event')=='pull_request' and run.get('path')==WORKFLOW
         and run.get('head_sha')==pr['head']['sha']
         and (run.get('status'),run.get('conclusion'))==('completed','success')
         and run.get('repository',{}).get('full_name')==REPO
         and run.get('head_repository',{}).get('full_name')==REPO,'BASELINE_CI_NOT_PROVED')
    need(type(required) is list and set(required)==set(REQ) and len(required)==len(REQ),
         'REQUIRED_CHECKS_CHANGED')
    for n in required:
        matches=[j for j in jobs if j.get('name')==n]
        need(len(matches)==1 and
             (matches[0].get('status'),matches[0].get('conclusion'))==('completed','success'),
             'BASELINE_REQUIRED_JOB_NOT_GREEN')
    need(type(main_tree) is str and SHA.fullmatch(main_tree) and main_tree==tested_tree,
         'TESTED_TREE_IS_NOT_MERGED_TREE')
    return True


def run(*args):
    return subprocess.check_output(args,timeout=12)


def gh(path):
    return json.loads(run('gh','api',API+'/'+path))


def required_from_branch(branch):
    """Use the same independently fetched protected-main state, without admin API."""
    protection=branch.get('protection') or {}
    statuses=protection.get('required_status_checks') or {}
    rows=statuses.get('checks')
    contexts=statuses.get('contexts')
    need(branch.get('protected') is True and protection.get('enabled') is True
         and statuses.get('enforcement_level')=='everyone'
         and type(rows) is list and len(rows)==len(REQ)
         and all(type(row) is dict and row.get('app_id')==15368 for row in rows)
         and type(contexts) is list and len(contexts)==len(REQ)
         and set(contexts)=={r.get('context') for r in rows}==set(REQ),
         'REQUIRED_POLICY_NOT_VERIFIABLE')
    return contexts


def find_exact_merged_pr(base, *, api=gh):
    """Find an exact merged PR even before GitHub backfills its association."""
    def exact(rows):
        return [p for p in rows if p.get('merge_commit_sha')==base and p.get('merged_at')
                and p.get('base',{}).get('ref')=='main'
                and p.get('base',{}).get('repo',{}).get('full_name')==REPO]
    candidates=exact(api('commits/'+base+'/pulls?per_page=100'))
    if not candidates:
        candidates=exact(api('pulls?state=closed&base=main&sort=updated&direction=desc&per_page=25'))
    need(len(candidates)==1 and type(candidates[0].get('number')) is int,'BASELINE_MERGE_NOT_PROVED')
    return candidates[0]


def review_remote_base(base, *, protected_tip=None):
    tip=base if protected_tip is None else protected_tip
    need(all(type(x) is str and SHA.fullmatch(x) for x in (base,tip)),'BASELINE_HEAD_INVALID')
    branch=gh('branches/main')
    need(branch.get('protected') is True and branch['commit']['sha']==tip,
         'CURRENT_PROTECTED_MAIN_REQUIRED')
    if base!=tip:
        lineage=run('git','rev-list','--first-parent',tip).decode('ascii').splitlines()
        need(lineage and lineage[0]==tip and lineage.count(base)==1,'BASELINE_NOT_PROTECTED_ANCESTOR')
    pr=gh('pulls/'+str(find_exact_merged_pr(base)['number']))
    prior=pr['head']['sha']
    need(type(prior) is str and SHA.fullmatch(prior),'BASELINE_HEAD_INVALID')
    result=gh('actions/workflows/c11-ci.yml/runs?event=pull_request&head_sha='+prior+'&per_page=100')
    runs=result['workflow_runs']
    need(0<len(runs)==result['total_count']<=100,'BASELINE_RUN_INVENTORY_INVALID')
    latest=max(runs,key=lambda x:x['id'])
    need(type(latest['id']) is int and type(latest['run_attempt']) is int,'BASELINE_RUN_ID_INVALID')
    listed=gh('actions/runs/'+str(latest['id'])+'/attempts/'+str(latest['run_attempt'])+'/jobs?per_page=100')
    jobs=listed['jobs']
    need(len(jobs)==listed['total_count']<=100,'BASELINE_JOB_INVENTORY_INVALID')
    builder=[j for j in jobs if j.get('name')==BUILD and j.get('status')=='completed'
             and j.get('conclusion')=='success' and type(j.get('id')) is int]
    need(len(builder)==1,'BASELINE_BUILD_NOT_PROVED')
    raw=run('gh','api','--allow-escape-sequences',API+'/actions/jobs/'+str(builder[0]['id'])+'/logs')
    tested=parse_checkout_sha(raw.decode('utf-8'))
    tested_commit=gh('git/commits/'+tested)
    need(prior in [p['sha'] for p in tested_commit['parents']],'BASELINE_TESTED_COMMIT_PARENTS')
    merged_tree=gh('git/commits/'+base)['tree']['sha']
    names=required_from_branch(branch)
    verify_baseline(base=base,branch=branch,pr=pr,run=latest,jobs=jobs,required=names,
                    main_tree=merged_tree,tested_tree=tested_commit['tree']['sha'],protected_tip=tip)
    after=gh('branches/main')
    need(after['commit']['sha']==tip and required_from_branch(after)==names,'PROTECTED_BASE_MOVED')
    return dict(base=base,baseline_run=latest['id'],baseline_attempt=latest['run_attempt'],
                tested_source=tested,baseline_tree=merged_tree,required=sorted(names))


def doc_path(base,head,*,git=lambda *args:run("git",*args)):
    need(type(base) is str and SHA.fullmatch(base) and type(head) is str and SHA.fullmatch(head),
         'WANT_IMMUTABLE_GIT_OBJECTS')
    need(git('merge-base',base,head).decode().strip()==base,'CANDIDATE_BASE_NOT_ANCESTOR')
    rows=[x for x in git('diff','--name-status','-z','--no-renames',base,head,'--').split(b'\0') if x]
    need(len(rows)==2 and rows[0]==b'A' and DOC.fullmatch(rows[1]),'ONLY_ONE_NEW_VERSION_NOTE')
    raw=git('ls-tree','-z',head,'--',rows[1].decode('ascii'))
    need(raw.startswith(b'100644 blob '),'NOTE_MUST_BE_PLAIN_FILE')
    return rows[1].decode('ascii')


def classify_protected_tip(source,tip,*,git=lambda *args:run("git",*args)):
    """Shadow-only: can intervening notes preserve the prior release identity?

    The caller must verify protected branch identity and immutable release
    provenance separately. This routine cannot select or start a release.
    """
    need(all(type(v) is str and SHA.fullmatch(v) for v in (source,tip)),
         'WANT_IMMUTABLE_GIT_OBJECTS')
    prior=tip
    notes=0
    while prior!=source:
        need(notes<32,'NOTE_LINEAGE_LIMIT')
        parents=git('rev-list','--parents','-n','1',prior).decode('ascii').split()
        need(2<=len(parents)<=3 and parents[0]==prior,'NOTE_LINEAGE_NOT_FIRST_PARENT')
        # Reject every changed hop, not merely a net diff. This also prevents
        # a temporarily changed runtime followed by a revert from being reused.
        doc_path(parents[1],prior,git=git)
        prior=parents[1]
        notes+=1
    return dict(source=source,tip=tip,notes=notes,activation_authorized=False)


def prove(base,head):
    start=time.perf_counter()
    path=doc_path(base,head)
    checker=Path(__file__).resolve().parents[1]/'release_regressions/check_version_record.py'
    run(sys.executable,'-I','-B',str(checker),base,head)
    p=review_remote_base(base)
    return p|dict(state='C11_DOC_ONLY_VERIFIED_BASELINE_NO_HEAVY_RERUN',candidate=head,
                  changed_note=path,activation_authorized=False,wall_seconds=round(time.perf_counter()-start,3))


if __name__=='__main__':
    try:
        need(len(sys.argv)==3,'WANT_IMMUTABLE_GIT_OBJECTS')
        print(json.dumps(prove(*sys.argv[1:]),sort_keys=True))
    except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError,IndexError) as e:
        # Do not echo network responses or arbitrary text into CI.
        print(json.dumps(dict(state='FULL_CHECKS_REQUIRED',
                    reason=str(e) if type(e) is ValueError and str(e).startswith('C11_DOC_FAST_')
                    else type(e).__name__)))
        sys.exit(2)
