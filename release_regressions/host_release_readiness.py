"""Read-only protected-main release evidence. Never authorizes or starts a service."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json
import re
import subprocess
import tarfile
import zipfile


REPO='devilbats80224-pixel/c11-dry-run'
SHA=re.compile(r'[a-f0-9]{40}')
SHA256=re.compile(r'sha256:[a-f0-9]{64}')
PROVENANCE_TYPE='https://github.com/'+REPO+'/release-artifact/v1'
PROVENANCE_SIGNER_WORKFLOW='c11-release-provenance-signer.yml'
MAC_PROVENANCE_TYPE='https://github.com/'+REPO+'/mac-staging-artifact/v1'
MAC_PROVENANCE_SIGNER_WORKFLOW='c11-mac-provenance-signer.yml'
PROVENANCE_CHECKS=('macOS native release signature verifier',
                   'Portable checks (no full Worker replay)',
                   'ARM64 full C11 Worker replay')



class ReadinessError(ValueError):
    pass


def file_digest(stream, algorithm):
    """Hash from the stream position; works on the Mac system Python 3.9."""
    if algorithm != 'sha256':
        raise ValueError('C11_HOST_HASH_ALGORITHM_NOT_SUPPORTED')
    value=sha256()
    for chunk in iter(lambda:stream.read(1024*1024),b''):
        value.update(chunk)
    return value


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


def verify_github_provenance(checked, artifact, signer_revision, *, gh_cli, staging_mac=False):
    """Extra exact-byte provenance through GitHub; not paper execution authority.

    The stable signer workflow revision and GH tool path must belong to the
    independent host installation. Do not get either from the candidate.
    This verifies no claims about a ledger, CI success, or user consent.
    """
    import os
    import stat

    workflow=MAC_PROVENANCE_SIGNER_WORKFLOW if staging_mac else PROVENANCE_SIGNER_WORKFLOW
    predicate=MAC_PROVENANCE_TYPE if staging_mac else PROVENANCE_TYPE
    expected_workflow = REPO+'/.github/workflows/'+workflow
    state='MAC_STAGING_CHECKS_VERIFIED_NOT_AUTHORIZED' if staging_mac else 'CHECKS_VERIFIED_NOT_AUTHORIZED'
    require(type(checked) is dict and checked.get('state')==state,
            'C11_HOST_CI_EVIDENCE_REQUIRED')
    merged=checked.get('merged')
    digest=checked.get('github_artifact_digest')
    require(all(type(k) is str and SHA.fullmatch(k) for k in (merged,signer_revision))
            and type(digest) is str and SHA256.fullmatch(digest),
            'C11_HOST_ATTESTATION_PINS_REQUIRED')
    require(type(gh_cli) is str and Path(gh_cli).is_absolute() and str(Path(gh_cli))==gh_cli,
            'C11_HOST_ATTESTATION_GH_PATH_REQUIRED')
    require(artifact.is_absolute() and artifact==artifact.resolve(strict=True),
            'C11_HOST_ATTESTATION_ARTIFACT_PATH')
    def fingerprint():
        def sig(s):
            return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns
        with os.fdopen(os.open(artifact,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
            b=os.fstat(f.fileno())
            require(stat.S_ISREG(b.st_mode) and b.st_nlink==1,
                    'C11_HOST_ATTESTATION_ARTIFACT_PATH')
            require('sha256:'+file_digest(f,'sha256').hexdigest()==digest
                    and sig(b)==sig(os.fstat(f.fileno())),
                    'C11_HOST_ATTESTATION_ARTIFACT_CHANGED')
        return sig(b)
    identity=fingerprint()
    try:
        command(gh_cli,'attestation','verify',str(artifact),'--repo',REPO,
                '--signer-workflow',expected_workflow,'--signer-digest',signer_revision,
                '--source-ref','refs/heads/main','--source-digest',merged,
                '--deny-self-hosted-runners','--predicate-type',predicate)
    except (OSError,subprocess.SubprocessError) as exc:
        raise ReadinessError('C11_HOST_ATTESTATION_NOT_VERIFIED') from exc
    require(fingerprint()==identity,'C11_HOST_ATTESTATION_ARTIFACT_CHANGED')
    return 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED'


def verify_fresh_host_payload(checked, artifact, signer_revision, *, gh_cli):
    """Read attested Linux installable bytes; never enroll or promote a role."""
    import os
    import stat

    denied='C11_A1_FRESH_HOST_PAYLOAD_INVALID'
    source=checked.get('packaged_source') if type(checked) is dict else None
    require(type(source) is str and SHA.fullmatch(source), denied)
    names={'image.tar.gz','image.iid','runtime.sha','source.sha','input.tgz','warm-input.tgz',
           'a1-fresh-boot.pyz','a1-fresh-supervise.pyz'}
    pin=lambda st:(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    try:
        with os.fdopen(os.open(artifact,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as stream:
            before=os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_nlink==1,denied)
            verify_github_provenance(checked,artifact,signer_revision,gh_cli=gh_cli)
            require(pin(before)==pin(artifact.stat()),denied)
            with zipfile.ZipFile(stream) as arc:
                listing=arc.infolist()
                require(len(listing)==len(names)+1 and {i.filename for i in listing}==names|{'SHA256SUMS'}
                        and all(not i.is_dir() and (i.external_attr >> 16)&0o170000 in (0,0o100000)
                                for i in listing),denied)
                def read(name,maximum):
                    require(0<arc.getinfo(name).file_size<=maximum,denied)
                    return arc.read(name)
                require(read('source.sha',41)==(source+'\n').encode('ascii'),denied)
                lines=read('SHA256SUMS',1024).decode('ascii').splitlines()
                entries=[re.fullmatch('([a-f0-9]{64})  ([a-z0-9.-]+)',line) for line in lines]
                require(len(entries)==len(names) and all(entries),denied)
                seals={m[2]:m[1] for m in entries}
                require(set(seals)==names,denied)
                output={}
                for name,field in (('a1-fresh-boot.pyz','launcher_sha256'),
                                   ('a1-fresh-supervise.pyz','supervisor_sha256')):
                    digest=sha256(read(name,1048576)).hexdigest()
                    require(digest==seals[name],denied)
                    output[field]=digest
            require(pin(before)==pin(os.fstat(stream.fileno()))==pin(artifact.stat()),denied)
    except (OSError,UnicodeError,zipfile.BadZipFile,RuntimeError) as exc:
        raise ReadinessError(denied) from exc
    return dict(state='A1_FRESH_HOST_PAYLOAD_VERIFIED_NOT_AUTHORIZED',
                readback=output,packaged_source=source,merged=checked['merged'],
                archive_digest=checked['github_artifact_digest'])


def discover_release():
    branch=f'repos/{REPO}/branches/main'
    info=gh('api',branch)
    require(info.get('protected') is True, 'C11_HOST_MAIN_NOT_PROTECTED')
    merged=info['commit']['sha']
    require(type(merged) is str and SHA.fullmatch(merged),'C11_HOST_MAIN_COMMIT_INVALID')
    prs=gh('api',f'repos/{REPO}/commits/{merged}/pulls?per_page=100')
    if prs==[]:
        prs=gh('api',f'repos/{REPO}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=25')
    expected=_main_merge_pr(merged,prs)['head']['sha']
    runs=gh('api',f'repos/{REPO}/actions/workflows/c11-ci.yml/runs?event=pull_request&head_sha={expected}&per_page=100')
    pr,run=select_release(merged,prs,runs)
    require(gh('api',branch)['commit']['sha']==merged,'C11_HOST_MAIN_CHANGED_RETRY_DISCOVERY')
    return dict(pr=pr,run=run,merged=merged)


def provenance_subject(event_commit, selection, pr, run, collection, *, staging_mac=False):
    """Select immutable, successfully replayed bytes for a main-only attestation."""
    require(type(event_commit) is str and SHA.fullmatch(event_commit)
            and selection.get('merged')==event_commit
            and pr.get('baseRefName')=='main' and pr.get('state')=='MERGED'
            and pr.get('mergeCommit')=={'oid':event_commit},
            'C11_PROVENANCE_NOT_CURRENT_MERGED_MAIN')
    require(type(pr.get('headRefOid')) is str and SHA.fullmatch(pr['headRefOid'])
            and run.get('headSha')==pr['headRefOid'] and run.get('event')=='pull_request'
            and run.get('status')=='completed' and run.get('conclusion')=='success',
            'C11_PROVENANCE_NOT_EXACT_GREEN')
    for name in PROVENANCE_CHECKS:
        matches=[j for j in run['jobs'] if j.get('name')==name]
        require(len(matches)==1 and matches[0].get('status')=='completed'
                and matches[0].get('conclusion')=='success',
                'C11_PROVENANCE_MISSING_REQUIRED_CHECK')
    entries=collection['artifacts']
    require(len(entries)==collection['total_count']<=100, 'C11_PROVENANCE_ARTIFACT_LIST_INCOMPLETE')
    name='c11-macos-policy-staging-unsigned' if staging_mac else 'c11-arm64-replay-image'
    matches=[a for a in entries if a.get('name')==name]
    require(len(matches)==1,'C11_PROVENANCE_ARTIFACT_AMBIGUOUS')
    a=matches[0]
    require(a.get('expired') is False and type(a.get('id')) is int and a['id']>0
            and type(a.get('size_in_bytes')) is int
            and 1<=a['size_in_bytes']<=(8_388_608 if staging_mac else 1_073_741_824)
            and type(a.get('digest')) is str and SHA256.fullmatch(a['digest'])
            and a.get('workflow_run',{}).get('id')==selection['run']
            and (not staging_mac or a.get('workflow_run',{}).get('head_sha')==pr['headRefOid']),
            'C11_PROVENANCE_ARTIFACT_REJECTED')
    return a


def publishable_provenance(event_commit, output, *, staging_mac=False):
    """Download trusted GitHub release bytes into a new output, never execute them."""
    current=discover_release()
    require(event_commit==current['merged'],'C11_PROVENANCE_NOT_CURRENT_MERGED_MAIN')
    pr=gh('pr','view',str(current['pr']),'-R',REPO,'--json','state,baseRefName,headRefOid,mergeCommit')
    run=gh('run','view',str(current['run']),'-R',REPO,'--json','event,headSha,status,conclusion,jobs')
    collection=gh('api',f'repos/{REPO}/actions/runs/{current["run"]}/artifacts?per_page=100')
    a=provenance_subject(event_commit,current,pr,run,collection,staging_mac=staging_mac)
    with output.open('xb') as f:
        subprocess.run(['gh','api',f'repos/{REPO}/actions/artifacts/{a["id"]}/zip'],
                       stdout=f,stderr=subprocess.DEVNULL,timeout=150,check=True)
    with output.open('rb') as f:
        require('sha256:'+file_digest(f,'sha256').hexdigest()==a['digest'],
                'C11_PROVENANCE_ARCHIVE_BYTES_MISMATCH')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            require(z.namelist().count('source.sha')==1 and z.getinfo('source.sha').file_size==41,
                    'C11_PROVENANCE_SOURCE_MISSING')
            source=z.read('source.sha').decode('ascii').rstrip('\n')
            require(type(source) is str and SHA.fullmatch(source),'C11_PROVENANCE_SOURCE_MISSING')
            image=None if staging_mac else package_manifest_id(z,package_image_id(z))
        if staging_mac:
            from mac_staging_archives import MAX_BYTES, validate_staging_zip
            f.seek(0)
            validate_staging_zip(f.read(MAX_BYTES+1),a['digest'],source)
    run_git=gh('api',f'repos/{REPO}/git/commits/{source}')
    live_git=gh('api',f'repos/{REPO}/git/commits/{event_commit}')
    parents=run_git['parents']
    require(run_git.get('sha')==source and live_git.get('sha')==event_commit
            and len(parents)==2 and parents[1].get('sha')==pr['headRefOid']
            and run_git['tree']['sha']==live_git['tree']['sha'],
            'C11_PROVENANCE_WRONG_TESTED_TREE')
    require(discover_release()==current,'C11_PROVENANCE_RELEASE_CHANGED')
    if staging_mac:
        return dict(artifact=a['digest'],run=current['run'],tested_source=source,
                    state='MAC_STAGING_PROVENANCE_NOT_AUTHORIZED')
    return dict(artifact=a['digest'],image=image,run=current['run'])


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
    return dict(result,packaged_source=package_source,github_artifact_digest=expected,github_artifact_id=artifacts[0]['id'],
                packaged_config_id=pinned_image,packaged_manifest_id=manifest_id,verified_local_image_id=local_image)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('pr',type=int,nargs='?')
    p.add_argument('run',type=int,nargs='?')
    p.add_argument('artifact',type=Path,nargs='?')
    p.add_argument('repository',nargs='?')
    p.add_argument('--discover-only',action='store_true',help='Find exact protected-main PR and CI without fetching an image')
    p.add_argument('--local-image', help='Compare an already-loaded image by immutable ID, read-only')
    p.add_argument('--attestation-signer-revision', help='Verify the same archive against a separately enrolled workflow revision')
    p.add_argument('--fresh-linux-host',action='store_true',
                   help='Read exact attested fresh Linux package digests, not authority or enrollment')
    p.add_argument('--attestation-gh',help='Absolute trusted gh executable path for Linux proof')
    a=p.parse_args()
    try:
        if a.discover_only:
            if any(v is not None for v in (a.pr,a.run,a.artifact,a.repository,a.local_image,a.attestation_gh)) or a.fresh_linux_host:
                p.error('discovery does not accept caller-selected release inputs')
            print(json.dumps(discover_release(),sort_keys=True))
        else:
            if any(v is None for v in (a.pr,a.run,a.artifact,a.repository)) or a.pr<=0 or a.run<=0:
                p.error('positive PR, run, artifact and repository required')
            checked=inspect(a.pr,a.run,a.artifact,a.repository,a.local_image)
            if a.fresh_linux_host:
                if a.attestation_signer_revision is None or a.attestation_gh is None:
                    p.error('fresh Linux proof requires reviewed signer revision and absolute gh')
                checked=verify_fresh_host_payload(checked,a.artifact,a.attestation_signer_revision,
                                                 gh_cli=a.attestation_gh)
            elif a.attestation_signer_revision is not None:
                checked['attestation']=verify_github_provenance(checked,a.artifact,
                    a.attestation_signer_revision,gh_cli='/opt/homebrew/bin/gh')
            print(json.dumps(checked,sort_keys=True))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,AttributeError,TypeError,tarfile.TarError,zipfile.BadZipFile) as e:
        raise SystemExit(str(e) if isinstance(e,ReadinessError) else 'C11_HOST_EVIDENCE_UNAVAILABLE') from None
