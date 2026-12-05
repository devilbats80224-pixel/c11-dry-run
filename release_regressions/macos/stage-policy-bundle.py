"""Stage an unsigned, non-enrolled Mac application. Never register or install it."""
from hashlib import sha256
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import zipfile

root = Path(__file__).resolve().parents[2]
here = root/'release_regressions/macos'
sys.path.insert(0, str(here.parent))
from launcher_policy_relay import expected_mac_policy_service_spec  # noqa: E402


def main(app):
    if app.name != 'PaperRelease.app' or app.exists() or app.is_symlink():
        raise ValueError('C11_MAC_STAGE_REQUIRES_NEW_PATH')
    if app.absolute() in (Path('/Library/Application Support/Pokadot/PaperRelease.app'),
                          Path('/Applications/PaperRelease.app')):
        raise PermissionError('C11_MAC_STAGE_NEVER_INSTALLS')
    mac = app/'Contents/MacOS'
    mac.mkdir(parents=True)
    res = app/'Contents/Resources'
    res.mkdir()
    daemons = app/'Contents/Library/LaunchDaemons'
    daemons.mkdir(parents=True)
    (daemons/'org.pokadot.paper-release.plist').write_bytes(
        plistlib.dumps(expected_mac_policy_service_spec()))
    (app/'Contents/Info.plist').write_bytes(plistlib.dumps(dict(
        CFBundleIdentifier='org.pokadot.paper-release',
        CFBundleExecutable='paper-release-policy', CFBundlePackageType='APPL',
        CFBundleVersion='1', CFBundleShortVersionString='1.0')))
    allowlist = [here.parent/'mac_policy_boot.py', here.parent/'launcher_policy_relay.py',
                 here.parent/'mac_admin_registration.py',
                 here.parent/'mac_release_issuance.py', here.parent/'mac_protected_issuer_entry.py',
                 here.parent/'independent_release_review.py', here.parent/'host_release_readiness.py',
                 root/'hosted_worker/source/c11_owned_modules/binding.py',
                 root/'hosted_worker/source/c11_owned_modules/standing_release_receipt.py',
                 root/'hosted_worker/source/c11_worker/exact_symbol.py']
    archive = res/'paper-policy.pyz'
    entry = '''import sys
assert sys.flags.isolated and sys.flags.no_site
from mac_policy_boot import probe_installed_service, run_service, safe_bootstrap_failure
if sys.argv[1:] == ["--inspect"]:
    print("C11_MAC_POLICY_BOOTSTRAP_PACKAGED_NOT_ENROLLED")
else:
    try:
        if sys.argv[1:] == ["--probe-connection"]:
            print(probe_installed_service())
        else:
            run_service()
    except Exception as exc:
        sys.stderr.write(safe_bootstrap_failure(exc) + "\\n")
        sys.exit(2)
'''
    with zipfile.ZipFile(archive, 'x') as z:
        for src in allowlist:
            z.writestr(zipfile.ZipInfo(src.name), src.read_bytes())
        z.writestr(zipfile.ZipInfo('__main__.py'), entry)
    with tempfile.TemporaryDirectory() as scratch:
        pins = Path(scratch)/'PayloadPin.swift'
        pins.write_text('let embeddedPayloadDigest = "'+sha256(archive.read_bytes()).hexdigest()+'"\n')
        for source, output, more in (
            ('verify-pinned-signature.swift', 'verify-pinned-signature', []),
            ('sign-current-policy.swift', 'sign-current-policy', []),
            ('register-paper-service.swift', 'register-paper-service', ['-parse-as-library']),
            ('paper-release-policy.swift', 'paper-release-policy', [str(pins)]),
        ):
            subprocess.run(['/usr/bin/swiftc', str(here/source), *more, '-o', str(mac/output)], check=True)
    print('C11_MAC_POLICY_BUNDLE_STAGED_UNSIGNED_NOT_ENROLLED')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: stage-policy-bundle.py /new/staging/PaperRelease.app')
    main(Path(sys.argv[1]).resolve())
