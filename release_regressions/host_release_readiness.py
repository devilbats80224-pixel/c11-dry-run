"""Read-only protected-main release evidence. Never authorizes or starts a service."""
from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
import json
import re
import subprocess
import zipfile


REPO='devilbats80224-pixel/c11-dry-run'
SHA=re.compile(r'[a-f0-9]{40}')
SHA256=re.compile(r'sha256:[a-f0-9]{64}')


class ReadinessError(ValueError):
    pass


def require(value, label):
    if not value:
        raise ReadinessError(label)


def verify(pr, run, names, head, merged, effective, packaged_source, merged_tree, packaged_tree):
    require(all(type(s) is str and SHA.fullmatch(s) for s in (
        head, merged, effective, packaged_source, merged_tree, packaged_tree)), 'C11_HOST_GIT_PINS_INVALID')
    require(pr.get('state')=='MERGED' and pr.get('baseRefName')=='main'
            and pr.get('headRefOid')==head and pr.get('mergeCommit')=={'oid':merged},
            'C11_HOST_MERGED_PR_MISMATCH')
    require(run.get('event')=='pull_request' and run.get('headSha')==head
            and run.get('status')=='completed' and run.get('conclusion')=='success',
            'C11_HOST_EXACT_CI_NOT_SUCCESSFUL')
    require(bool(names) and all(type(n) is str and n for n in names)
            and len(set(names))==len(names), 'C11_HOST_REQUIRED_CHECKS_UNKNOWN')
    jobs=run.get('jobs',[])
    for name in names:
        matches=[j for j in jobs if j.get('name')==name]
        require(len(matches)==1 and matches[0].get('status')=='completed'
                and matches[0].get('conclusion')=='success', 'C11_HOST_REQUIRED_CHECK_NOT_SUCCESSFUL')
    require(effective==packaged_source and merged_tree==packaged_tree,
            'C11_HOST_PACKAGED_SOURCE_NOT_MERGED_TREE')
    return dict(state='CHECKS_VERIFIED_NOT_AUTHORIZED',head=head,merged=merged,
                tree=merged_tree,required=sorted(names))


def command(*argv):
    return subprocess.check_output(argv,text=True,timeout=15)


def gh(*argv):
    return json.loads(command('gh',*argv))


def tree(repo, commit):
    require(type(commit) is str and SHA.fullmatch(commit), 'C11_HOST_COMMIT_BAD_FORMAT')
    return command('git','-C',repo,'rev-parse','--verify',commit+'^{tree}').strip()


def inspect(pr_number, run_id, downloaded, repo):
    pr=gh('pr','view',str(pr_number),'-R',REPO,'--json','state,baseRefName,headRefOid,mergeCommit')
    run=gh('run','view',str(run_id),'-R',REPO,'--json','event,headSha,status,conclusion,jobs')
    branch=gh('api',f'repos/{REPO}/branches/main/protection/required_status_checks')
    require(branch.get('strict') is True,'C11_HOST_MAIN_NOT_STRICTLY_PROTECTED')
    names=tuple(c['context'] for c in branch.get('checks',()))
    require(set(names)==set(branch.get('contexts',())), 'C11_HOST_REQUIRED_CHECKS_INCONSISTENT')
    items=gh('api',f'repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100')
    require(type(items.get('total_count')) is int and items['total_count']<=100
            and len(items['artifacts'])==items['total_count'],'C11_HOST_ARTIFACT_LIST_INCOMPLETE')
    artifacts=[x for x in items['artifacts'] if x.get('name')=='c11-arm64-replay-image']
    require(len(artifacts)==1 and artifacts[0].get('expired') is False,'C11_HOST_ARTIFACT_NOT_CURRENT')
    expected=artifacts[0].get('digest')
    require(type(expected) is str and SHA256.fullmatch(expected),'C11_HOST_ARTIFACT_PIN_UNAVAILABLE')
    require(not downloaded.is_symlink() and downloaded.is_file(),'C11_HOST_ARTIFACT_PATH_INVALID')
    with downloaded.open('rb') as f:
        actual='sha256:'+file_digest(f,'sha256').hexdigest()
        require(actual==expected,'C11_HOST_GITHUB_ARTIFACT_DIGEST_MISMATCH')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            require(z.namelist().count('source.sha')==1 and z.getinfo('source.sha').file_size==41,
                    'C11_HOST_ARTIFACT_SOURCE_MISSING')
            package_source=z.read('source.sha').decode('ascii').rstrip('\n')
    merged=pr['mergeCommit']['oid']
    head=pr['headRefOid']
    require(type(package_source) is str and SHA.fullmatch(package_source),'C11_HOST_PACKAGED_COMMIT_INVALID')
    expected_parents=command('git','-C',repo,'rev-list','--parents','-n','1',package_source).strip().split()
    require(len(expected_parents)==3 and expected_parents[0]==package_source and expected_parents[2]==head,
            'C11_HOST_SYNTHETIC_MERGE_PARENTS_MISMATCH')
    result=verify(pr,run,names,head,merged,expected_parents[0],package_source,tree(repo,merged),tree(repo,package_source))
    return dict(result,github_artifact_digest=expected,github_artifact_id=artifacts[0]['id'])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('pr',type=int)
    p.add_argument('run',type=int)
    p.add_argument('artifact',type=Path)
    p.add_argument('repository')
    a=p.parse_args()
    if a.pr<=0 or a.run<=0:
        p.error('positive PR and run IDs required')
    try:
        print(json.dumps(inspect(a.pr,a.run,a.artifact,a.repository),sort_keys=True))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        raise SystemExit(str(e) if isinstance(e,ReadinessError) else 'C11_HOST_EVIDENCE_UNAVAILABLE') from None
