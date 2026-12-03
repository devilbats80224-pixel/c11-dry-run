"""Read-only protected-main release evidence. Never authorizes or starts a service."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
from pathlib import Path
import json
import re
import subprocess
import tarfile
import zipfile


REPO='devilbats80224-pixel/c11-dry-run'
SHA=re.compile(r'[a-f0-9]{40}')
SHA256=re.compile(r'sha256:[a-f0-9]{64}')


class ReadinessError(ValueError):
    pass


def require(value, label):
    if not value:
        raise ReadinessError(label)


def compare_paper_snapshot(before, current):
    """Compare two trusted readonly restore receipts; never grant authority."""
    digest=re.compile(r'[a-f0-9]{64}')
    names={'trades.c11.paper.sqlite','intents.sqlite'}
    is_digest=lambda x: type(x) is str and digest.fullmatch(x)
    for r in (before,current):
        require(type(r) is dict and r.get('source_db_versions_stable') is True,
                'C11_HOST_LEDGER_NOT_STABLE')
        require(type(r.get('open')) is int and r['open']>=0,
                'C11_HOST_HOLD_COUNT_UNVERIFIED')
        require(all(type(r.get(k)) is int and r[k]==0 for k in ('orders_open','unconfirmed')),
                'C11_HOST_PENDING_OR_UNCONFIRMED')
        require(all(is_digest(r.get(k)) for k in ('ledger_binding','held_position_fingerprint')),
                'C11_HOST_LEDGER_IDENTITY_UNVERIFIED')
        hashes=r.get('restored_full_logical_hashes')
        require(type(hashes) is dict and set(hashes)==names and all(is_digest(x) for x in hashes.values()),
                'C11_HOST_RESTORE_HASH_UNVERIFIED')
    require(all(before[k]==current[k] for k in ('ledger_binding','open','held_position_fingerprint',
                                                'restored_full_logical_hashes')),
            'C11_HOST_PAPER_CHANGED_BEFORE_START')
    return current['open']


def plan_paper_launch(ci, backup, current, rollback_id):
    """Build a version-neutral handoff plan from verified evidence, not consent."""
    require(type(ci) is dict and ci.get('state')=='CHECKS_VERIFIED_NOT_AUTHORIZED',
            'C11_HOST_CI_EVIDENCE_REQUIRED')
    image=ci.get('verified_local_image_id')
    merged=ci.get('merged')
    require(all(type(v) is str and SHA256.fullmatch(v) for v in (image,rollback_id))
            and image!=rollback_id and type(merged) is str and SHA.fullmatch(merged),
            'C11_HOST_VERIFIED_CANDIDATE_AND_ROLLBACK_REQUIRED')
    return dict(state='PAPER_LAUNCH_PLAN_NOT_AUTHORIZED',image=image,merged=merged,
                rollback=rollback_id,open=compare_paper_snapshot(backup,current))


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


def package_image_id(archive):
    require(archive.namelist().count('image.iid')==1
            and archive.getinfo('image.iid').file_size in (71,72),'C11_HOST_PACKAGE_IMAGE_ID_MISSING')
    raw=archive.read('image.iid')
    iid=raw.removesuffix(b'\n').decode('ascii',errors='replace')
    require(SHA256.fullmatch(iid),'C11_HOST_PACKAGE_IMAGE_ID_INVALID')
    return iid


def package_manifest_id(archive, config_id):
    # BuildKit's image.iid is the config digest. Docker Desktop's
    # containerd image store identifies this archive by its manifest digest.
    require(archive.namelist().count('image.tar.gz')==1,'C11_HOST_IMAGE_ARCHIVE_MISSING')
    small={}
    with archive.open('image.tar.gz') as raw, tarfile.open(fileobj=raw,mode='r|gz') as tar:
        for member in tar:
            name=member.name
            if name!='index.json' and not re.fullmatch(r'blobs/sha256/[a-f0-9]{64}',name):
                continue
            if not member.isfile() or member.size>65536:
                continue
            require(len(small)<128 and name not in small,'C11_HOST_OCI_METADATA_AMBIGUOUS')
            with tar.extractfile(member) as f:
                small[name]=f.read()
    index=json.loads(small.get('index.json',b'{}'))
    items=index.get('manifests')
    require(type(items) is list and len(items)==1,'C11_HOST_OCI_INDEX_AMBIGUOUS')
    desc=items[0]
    manifest_id=desc.get('digest')
    mime='application/vnd.oci.image.manifest.v1+json'
    require(type(manifest_id) is str and SHA256.fullmatch(manifest_id)
            and desc.get('mediaType')==mime,'C11_HOST_OCI_DESCRIPTOR_INVALID')
    body=small.get('blobs/'+manifest_id.replace(':','/'),b'')
    require(len(body)==desc.get('size') and 'sha256:'+sha256(body).hexdigest()==manifest_id,
            'C11_HOST_OCI_MANIFEST_DIGEST_MISMATCH')
    manifest=json.loads(body)
    require(manifest.get('mediaType')==mime and manifest.get('config',{}).get('digest')==config_id,
            'C11_HOST_OCI_CONFIG_MISMATCH')
    return manifest_id


def verify_local_image(config_id, manifest_id, requested, observed):
    require(all(type(x) is str and SHA256.fullmatch(x) for x in (config_id,manifest_id,requested))
            and requested in (config_id,manifest_id),'C11_HOST_IMAGE_NOT_PINNED_TO_ARTIFACT')
    require(type(observed) is list and len(observed)==1 and type(observed[0]) is dict,
            'C11_HOST_EXACT_LOCAL_IMAGE_MISSING')
    actual=observed[0]
    descriptor=actual.get('Descriptor')
    require(actual.get('Id')==requested and actual.get('Os')=='linux'
            and actual.get('Architecture')=='arm64'
            and (requested==config_id or isinstance(descriptor,dict) and descriptor.get('digest')==manifest_id),
            'C11_HOST_LOCAL_IMAGE_MISMATCH')
    return requested


def _main_merge_pr(merged, prs):
    require(type(merged) is str and SHA.fullmatch(merged)
            and type(prs) is list and len(prs)<100, 'C11_HOST_MAIN_PR_EVIDENCE_INCOMPLETE')
    matches=[p for p in prs if p.get('merge_commit_sha')==merged and p.get('state')=='closed'
             and p.get('merged_at') and p.get('base',{}).get('ref')=='main'
             and p.get('base',{}).get('repo',{}).get('full_name')==REPO]
    require(len(matches)==1,'C11_HOST_MAIN_PR_AMBIGUOUS')
    pr=matches[0]
    require(type(pr.get('number')) is int and pr['number']>0 and
            type(pr.get('head',{}).get('sha')) is str and SHA.fullmatch(pr['head']['sha']),
            'C11_HOST_MAIN_PR_HEAD_UNVERIFIED')
    return pr


def select_release(merged, prs, runs):
    """Identify the exact CI source. This does not authorize a deployment."""
    pr=_main_merge_pr(merged,prs)
    rows=runs.get('workflow_runs')
    require(type(rows) is list and type(runs.get('total_count')) is int
            and len(rows)==runs['total_count'], 'C11_HOST_RELEASE_RUN_LIST_INCOMPLETE')
    exact=[r for r in rows if r.get('event')=='pull_request' and r.get('head_sha')==pr['head']['sha']
           and r.get('path')=='.github/workflows/c11-ci.yml']
    require(exact and all(type(r.get('id')) is int and r['id']>0 for r in exact)
            and len({r['id'] for r in exact})==len(exact),'C11_HOST_RELEASE_RUN_AMBIGUOUS')
    latest=max(exact,key=lambda r:r['id'])
    require((latest.get('status'),latest.get('conclusion'))==('completed','success'),
            'C11_HOST_LATEST_RELEASE_RUN_NOT_GREEN')
    return pr['number'],latest['id']


def discover_release():
    branch=f'repos/{REPO}/branches/main'
    info=gh('api',branch)
    require(info.get('protected') is True, 'C11_HOST_MAIN_NOT_PROTECTED')
    merged=info['commit']['sha']
    require(type(merged) is str and SHA.fullmatch(merged),'C11_HOST_MAIN_COMMIT_INVALID')
    prs=gh('api',f'repos/{REPO}/commits/{merged}/pulls?per_page=100')
    expected=_main_merge_pr(merged,prs)['head']['sha']
    runs=gh('api',f'repos/{REPO}/actions/workflows/c11-ci.yml/runs?event=pull_request&head_sha={expected}&per_page=100')
    pr,run=select_release(merged,prs,runs)
    require(gh('api',branch)['commit']['sha']==merged,'C11_HOST_MAIN_CHANGED_RETRY_DISCOVERY')
    return dict(pr=pr,run=run,merged=merged)


def inspect(pr_number, run_id, downloaded, repo, local_image=None):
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
            pinned_image=package_image_id(z)
            manifest_id=None
            if local_image is not None:
                manifest_id=package_manifest_id(z,pinned_image)
                require(local_image in (pinned_image,manifest_id),'C11_HOST_IMAGE_NOT_PINNED_TO_ARTIFACT')
                observed=json.loads(command('docker','image','inspect',local_image))
                verify_local_image(pinned_image,manifest_id,local_image,observed)
    merged=pr['mergeCommit']['oid']
    head=pr['headRefOid']
    require(type(package_source) is str and SHA.fullmatch(package_source),'C11_HOST_PACKAGED_COMMIT_INVALID')
    expected_parents=command('git','-C',repo,'rev-list','--parents','-n','1',package_source).strip().split()
    require(len(expected_parents)==3 and expected_parents[0]==package_source and expected_parents[2]==head,
            'C11_HOST_SYNTHETIC_MERGE_PARENTS_MISMATCH')
    result=verify(pr,run,names,head,merged,expected_parents[0],package_source,tree(repo,merged),tree(repo,package_source))
    return dict(result,github_artifact_digest=expected,github_artifact_id=artifacts[0]['id'],
                packaged_config_id=pinned_image,packaged_manifest_id=manifest_id,verified_local_image_id=local_image)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('pr',type=int,nargs='?')
    p.add_argument('run',type=int,nargs='?')
    p.add_argument('artifact',type=Path,nargs='?')
    p.add_argument('repository',nargs='?')
    p.add_argument('--discover-only',action='store_true',help='Find exact protected-main PR and CI without fetching an image')
    p.add_argument('--local-image', help='Compare an already-loaded image by immutable ID, read-only')
    a=p.parse_args()
    try:
        if a.discover_only:
            if any(v is not None for v in (a.pr,a.run,a.artifact,a.repository,a.local_image)):
                p.error('discovery does not accept caller-selected release inputs')
            print(json.dumps(discover_release(),sort_keys=True))
        else:
            if any(v is None for v in (a.pr,a.run,a.artifact,a.repository)) or a.pr<=0 or a.run<=0:
                p.error('positive PR, run, artifact and repository required')
            print(json.dumps(inspect(a.pr,a.run,a.artifact,a.repository,a.local_image),sort_keys=True))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,AttributeError,TypeError,tarfile.TarError,zipfile.BadZipFile) as e:
        raise SystemExit(str(e) if isinstance(e,ReadinessError) else 'C11_HOST_EVIDENCE_UNAVAILABLE') from None
