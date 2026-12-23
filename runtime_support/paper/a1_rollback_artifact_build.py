"""Held-account rollback worker package, not launch or signature authority.

Reuse the verified hosted build's public seed/archive inputs. Check the
reconstructed prior manifest before building, then verify exact emitted OCI
and use the native no-network review entry. No Docker calls in prepare mode.
"""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

from .a1_rollback_baseline import CHANGEABLE, OLD_SOURCE, OLD_TREE, OLD_RUNTIME, check_export, require
from .a1_rollback_source_build import SOURCE_ROOT,build as materialize

BASE='sha256:1bb9a6b11a4dae39444331aa324b139dcd635f6a1c586ce9ecccac17994edc0c'
PREPARED='002fd0a569094afef11b4ae6b14722e616598aaff20b4ed8734b5934f10cb820'
FIXTURE='566dcb2865792e8f7ffdab8e0b223fb273ba303ecd8c3710fd10c7e66fac9b6a'
WARM='078ac05c01d6fd2b1aed5910adf21e7f99ed9c13f86c626edf61adbec5341f9c'
ENTRY=['python','-B','/opt/c11_owned_modules/release_stage.py']


def _canonical(data):
    return json.dumps(data,sort_keys=True,separators=(',',':')).encode()+b'\n'


def _git(checkout,*args):
    return subprocess.check_output(['git','-C',str(checkout),*args],stderr=subprocess.DEVNULL)


def _hashed(path):
    h=sha256()
    with path.open('rb') as reader:
        for buf in iter(lambda:reader.read(1<<20),b''):
            h.update(buf)
    return h.hexdigest()


def old_stage_argv(*, stage, output, seed_catalog, cold_archives, prepared):
    """c6169b4 stage.py consumes seed catalog in argv[4], archives argv[5]."""
    return [sys.executable,'-I','-B',str(stage/'stage.py'),str(stage/'source'),str(output),
            BASE,str(seed_catalog),str(cold_archives),str(prepared),PREPARED]


def _stage(checkout,root,output,*,seed_catalog,cold_archives):
    stage=root/'hosted_worker'
    for name in ('stage.py','stage_archive_cache.py','fixtures/jct-reviewed-prefix.json'):
        path=stage/name
        path.parent.mkdir(exist_ok=True)
        with path.open('xb') as handle:
            handle.write(_git(checkout,'show',OLD_SOURCE+':hosted_worker/'+name))
    prepared=stage/'fixtures/jct-reviewed-prefix.json'
    require(_hashed(prepared)==PREPARED)
    subprocess.run(old_stage_argv(stage=stage,output=output,seed_catalog=seed_catalog,
                                  cold_archives=cold_archives,prepared=prepared),check=True,timeout=90)


def raw_config(tar_path,image):
    require(type(image) is str and re.fullmatch(r'sha256:[a-f0-9]{64}',image))
    with tarfile.open(tar_path,'r:') as archive:
        def object_bytes(name,cap):
            matches=[member for member in archive.getmembers() if member.name==name]
            require(len(matches)==1 and matches[0].isreg() and 0<matches[0].size<=cap)
            with archive.extractfile(matches[0]) as handle:
                raw=handle.read(cap+1)
            require(len(raw)==matches[0].size)
            return raw
        layout=json.loads(object_bytes('manifest.json',65536))
        require(type(layout) is list and len(layout)==1 and type(layout[0]) is dict)
        config=layout[0]['Config']
        require(type(config) is str and re.fullmatch(r'(?:blobs/sha256/[a-f0-9]{64}|[a-f0-9]{64}\.json)',config))
        data=object_bytes(config,1_000_000)
        require('sha256:'+sha256(data).hexdigest()==image)
        row=json.loads(data)
        require(row['architecture']=='arm64' and row['os']=='linux' and row['config']['User']=='1000:2000'
                and row['config']['Entrypoint']==ENTRY)
        return config


def prepare(checkout,reviewed,scratch,seed,cold,seed_envelope,warm_envelope):
    require(not scratch.exists() and seed.is_dir() and cold.is_dir())
    require(seed_envelope.is_file() and not seed_envelope.is_symlink()
            and warm_envelope.is_file() and not warm_envelope.is_symlink()
            and _hashed(seed_envelope)==FIXTURE and _hashed(warm_envelope)==WARM)
    scratch.mkdir(mode=0o700,parents=False)
    old,derived=scratch/'old-git',scratch/'reviewed-git'
    materialize(checkout,reviewed,old,original=True)
    compiled=materialize(checkout,reviewed,derived)
    old_stage,selected_stage=scratch/'old-stage',scratch/'selected-stage'
    _stage(checkout,old,old_stage,seed_catalog=seed,cold_archives=cold)
    _stage(checkout,derived,selected_stage,seed_catalog=seed,cold_archives=cold)
    expected={p:compiled['files'][SOURCE_ROOT+p.removeprefix('/opt/')] for p in CHANGEABLE}
    result=check_export(checkout,old_stage/'opt',selected_stage/'opt',expected)
    require(result['prior_runtime']==OLD_RUNTIME)
    require(_hashed(old_stage/'Dockerfile')==_hashed(selected_stage/'Dockerfile'))
    result|={'old_source_tree':OLD_TREE,'selected_source':compiled['selected'],
             'stage_recipe_sha256':_hashed(old/'hosted_worker/stage.py'),
             'archive_recipe_sha256':_hashed(old/'hosted_worker/stage_archive_cache.py'),
             'selected_source_manifest_sha256':_hashed(derived/'rollback-source.json'),
             'frozen_checkpoint_sha256':PREPARED,'base_image':BASE,
             'public_fixture_envelope_sha256':FIXTURE,'public_warm_envelope_sha256':WARM,
             'image_recipe_sha256':_hashed(selected_stage/'Dockerfile')}
    return result,selected_stage


def package(stage,scratch,output,proof):
    require(not output.exists())
    output.mkdir(mode=0o700,parents=False)
    iid=output/'image.iid'
    subprocess.run(['docker','build','--pull=false','--network=none','--iidfile',str(iid),str(stage)],
                   env=os.environ|{'DOCKER_BUILDKIT':'0'},check=True,timeout=600)
    image=iid.read_text().strip()
    require(re.fullmatch(r'sha256:[a-f0-9]{64}',image))
    native=subprocess.run(['docker','run','--rm','--pull','never','--network','none','--read-only','--cap-drop','ALL',
                           '--security-opt=no-new-privileges',image,'--review-self-check'],
                          check=True,timeout=150,stdout=subprocess.PIPE).stdout
    image_tar=scratch/'verified-rollback-image.tar'
    subprocess.run(['docker','save','-o',str(image_tar),image],check=True,timeout=180)
    config=raw_config(image_tar,image)
    archive=output/'image.tar.gz'
    with image_tar.open('rb') as source, archive.open('xb') as dest:
        with gzip.GzipFile(filename='',mode='wb',compresslevel=1,fileobj=dest,mtime=0) as packed:
            shutil.copyfileobj(source,packed,length=1<<20)
    archive_raw=sha256()
    with gzip.open(archive,'rb') as check:
        for fragment in iter(lambda:check.read(1<<20),b''):
            archive_raw.update(fragment)
    require(archive_raw.hexdigest()==_hashed(image_tar))
    proof|=dict(image=image,oci_config_member=config,disabled_native_review_sha256=sha256(native).hexdigest(),
                selected_native_ack_verified=False)
    (output/'rollback-release-subject.json').write_bytes(_canonical(proof))
    paths=('image.tar.gz','image.iid','rollback-release-subject.json')
    (output/'SHA256SUMS').write_text(''.join(f'{_hashed(output/p)}  {p}\n' for p in paths))
    image_tar.unlink()  # own verified disposable duplicate; exact compressed archive retained
    return proof


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('checkout',type=Path)
    parser.add_argument('reviewed_exact_sha')
    parser.add_argument('new_scratch',type=Path)
    parser.add_argument('--seed-catalog',type=Path,required=True)
    parser.add_argument('--cold-archives',type=Path,required=True)
    parser.add_argument('--verified-seed-envelope',type=Path,required=True)
    parser.add_argument('--verified-warm-envelope',type=Path,required=True)
    parser.add_argument('--artifact-dir',type=Path)
    args=parser.parse_args()
    require(re.fullmatch(r'[a-f0-9]{40}',args.reviewed_exact_sha))
    proof,stage=prepare(args.checkout,args.reviewed_exact_sha,args.new_scratch,
                        args.seed_catalog,args.cold_archives,
                        args.verified_seed_envelope,args.verified_warm_envelope)
    if args.artifact_dir is not None:
        proof=package(stage,args.new_scratch,args.artifact_dir,proof)
    print(_canonical(proof).decode().strip())


if __name__=='__main__':
    main()
