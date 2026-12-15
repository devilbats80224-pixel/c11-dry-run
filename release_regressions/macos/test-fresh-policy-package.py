"""Smoke a temporary package, never an app, LaunchDaemon or installable grant."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
HOST=ROOT/'release_regressions'
FIXED=('launcher_policy_relay.py','independent_release_review.py','host_release_readiness.py',
       'pin_postmerge_parent.py','paper_docker_handoff.py','mac_admin_registration.py',
       'check_effective_launch.py','test_fresh_policy_broker.py','test_paper_docker_handoff.py',
       'test_independent_release_review.py','test_mac_admin_registration.py','test_mac_policy_boot.py',
       'mac_policy_boot.py','mac_protected_issuer_entry.py')
RUNTIME=(('hosted_worker/source/c11_owned_modules/binding.py','binding.py'),
         ('hosted_worker/source/c11_owned_modules/standing_release_receipt.py','standing_release_receipt.py'),
         ('hosted_worker/source/c11_worker/exact_symbol.py','exact_symbol.py'))
EXPECTED='C11_FRESH_EPHEMERAL_RELEASE_POLICY_CONSUME_ROLE_SEPARATION_PASS'


def hashed(root):
    result={}
    for path in sorted(root.rglob('*')):
        relative=path.relative_to(root)
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise ValueError('C11_FRESH_PACKAGE_UNSAFE_ENTRY')
        if path.is_file() and relative.as_posix()!='manifest.json':
            result[relative.as_posix()]=sha256(path.read_bytes()).hexdigest()
    return result


def review(root, expected):
    raw=(root/'manifest.json').read_bytes()
    manifest=json.loads(raw)
    require=set(manifest)=={'schema','status','allows_install','allows_activation','files'} \
        and manifest['schema']=='C11_FRESH_OFFLINE_REVIEW_PACKAGE_V1' \
        and manifest['status']=='EPHEMERAL_NOT_REGISTERABLE' \
        and manifest['allows_install'] is False and manifest['allows_activation'] is False \
        and manifest['files']==expected==hashed(root)
    if not require:
        raise ValueError('C11_FRESH_PACKAGE_DRIFT')


def main(signing_probe,verification_binary):
    with TemporaryDirectory(prefix='c11-fresh-offline-review-') as tmp:
        root=Path(tmp)
        pkg=root/'review'
        pkg.mkdir()
        py=pkg/'release_regressions'
        py.mkdir()
        for name in FIXED:
            shutil.copyfile(HOST/name,py/name)
        for source,name in RUNTIME:
            shutil.copyfile(ROOT/source,py/name)
        for source,name in ((signing_probe,'fresh-epoch-probe'),(verification_binary,'signature-verifier')):
            binary=pkg/name
            shutil.copyfile(source,binary)
            binary.chmod(0o500)
        expected=hashed(pkg)
        manifest=dict(schema='C11_FRESH_OFFLINE_REVIEW_PACKAGE_V1',status='EPHEMERAL_NOT_REGISTERABLE',
                      allows_install=False,allows_activation=False,files=expected)
        (pkg/'manifest.json').write_text(json.dumps(manifest,sort_keys=True,separators=(',',':')))
        review(pkg,expected)
        # Defects are detected from the independently recorded manifest; a
        # recalculated on-disk manifest cannot authorize modified bytes.
        damaged=py/'launcher_policy_relay.py'
        original=damaged.read_bytes()
        damaged.write_bytes(original+b'# drift')
        try:
            review(pkg,expected)
        except ValueError as exc:
            if str(exc)!='C11_FRESH_PACKAGE_DRIFT':
                raise
        else:
            raise AssertionError('C11_FRESH_PACKAGE_DRIFT_NOT_CAUGHT')
        damaged.write_bytes(original)
        review(pkg,expected)
        native=subprocess.check_output([str(pkg/'fresh-epoch-probe'),'--self-test-isolated-signers'],text=True).strip()
        if native!=EXPECTED:
            raise ValueError('C11_FRESH_PACKAGED_NATIVE_WITNESS_UNPROVEN')
        subprocess.run([str(pkg/'signature-verifier'),'--self-test'],check=True,capture_output=True)
        # Explicit package-only imports, no inherited Python environment.
        subprocess.run([sys.executable,'-I','-B','-c',
            'import sys,unittest;sys.path[:0]=[sys.argv[1],sys.argv[2]];'
            'unittest.main(module=None,argv=["unittest",*sys.argv[3:]])',
            str(pkg),str(py),'release_regressions.test_fresh_policy_broker',
            'release_regressions.test_paper_docker_handoff','release_regressions.test_independent_release_review',
            'release_regressions.test_mac_admin_registration'],cwd=root,check=True)
        review(pkg,expected)
        print('C11_FRESH_OFFLINE_PACKAGE_HASHED_AND_EXERCISED_NOT_REGISTERABLE')


if __name__=='__main__':
    if len(sys.argv)!=3:
        raise SystemExit('requires isolated signing-probe and signature-verifier binaries')
    main(*map(Path,sys.argv[1:]))
